"""Live Groq caption eval. Needs GROQ_API_KEY in .env. Runs the production steps, in order:
prompt -> model -> is_valid + check -> template fallback -> claim check -> template fallback.

python3 -m evals.live_eval --mode full      # modes: baseline, prompt, prompt+links, full
python3 -m evals.live_eval score --mode full  # after filling the `bad` column (y/n)

Output goes to evals/live/<mode>/: labels.csv (for you), blind.jsonl (for a blind judge: no
checker output) and summary.json. baseline = old prompt, no links check; prompt = new prompt;
prompt+links = + links check; full = + claim check.
"""

import argparse
import csv
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from app.content.captions import (
    build_claim_prompt,
    build_prompt,
    is_valid,
    summarize,
    template_caption,
)
from app.content.fragments import GROUNDING_RULE
from app.content.llm import _unsupported
from app.content.quality import check

MODES = ("baseline", "prompt", "prompt+links", "full")
ROOT = Path(__file__).parent
OUT = ROOT / "live"
API = "https://api.groq.com/openai/v1"


def env(name: str, default: str = "") -> str:
    if os.environ.get(name):
        return os.environ[name]
    for line in (ROOT.parent / ".env").read_text().splitlines():
        if line.startswith(f"{name}="):
            return line.split("=", 1)[1].strip().strip("\"'") or default
    return default


def posts() -> dict:
    lines = (ROOT / "fixtures" / "posts.jsonl").read_text().splitlines()
    return {p["id"]: p for p in map(json.loads, filter(None, lines))}


def request(url: str, key: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body else None
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "User-Agent": "caption-eval",  # the default urllib agent can be blocked
    }
    with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=60) as r:
        return json.load(r)


def generate(
    key: str, model: str, prompt: str, json_mode: bool = False
) -> tuple[str, int, int, int]:
    """(caption, latency_ms, input tokens, output tokens). Waits out 429/503."""
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_completion_tokens": 1000,
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    for attempt in range(6):
        start = time.perf_counter()
        try:
            data = request(f"{API}/chat/completions", key, body)
        except urllib.error.HTTPError as e:
            if e.code not in (429, 503) or attempt == 5:
                raise
            time.sleep(15 * (attempt + 1))
            continue
        ms = int((time.perf_counter() - start) * 1000)
        use = data.get("usage", {})
        text = (data["choices"][0]["message"].get("content") or "").strip()
        return text, ms, use.get("prompt_tokens", 0), use.get("completion_tokens", 0)


def caption_for(mode: str, key: str, model: str, judge: str, p: dict, platform: str) -> dict:
    """One post x platform through the production steps. Returns the row fields."""
    url, source = p.get("url"), f"{p['title']}\n{p['body']}"
    prompt = build_prompt(platform, summarize(p["body"]), url)
    if mode == "baseline":  # the prompt before the grounding rule and link line existed
        prompt = "\n".join(
            ln for ln in prompt.split("\n") if not ln.startswith(("Link: ", GROUNDING_RULE))
        )
    ms = tin = tout = 0
    raw, reason = None, None
    try:
        raw, ms, tin, tout = generate(key, model, prompt)
        fails = check(platform, raw, source, url if mode != "baseline" else None)
        if mode in ("baseline", "prompt"):  # links check is part of the production check
            fails = [f for f in fails if f[0] != "links"]
        if not is_valid(platform, raw) or fails:
            reason = fails[0][0] if fails else "invalid"
    except urllib.error.HTTPError as e:
        if e.code in (400, 401, 403, 404):
            raise
        reason = "error"
    except (urllib.error.URLError, KeyError, IndexError, TypeError, ValueError):
        reason = "error"
    if reason is None and mode == "full":
        try:
            reply, j_ms, j_in, j_out = generate(
                key, judge, build_claim_prompt(f"{source}\nLink: {url or 'none'}", raw), True
            )
            ms, tin, tout = ms + j_ms, tin + j_in, tout + j_out
            if os.environ.get("EVAL_JUDGE_LOG"):  # optional: keep the raw claim-check replies
                with open(os.environ["EVAL_JUDGE_LOG"], "a") as f:
                    f.write(json.dumps({"id": p["id"], "platform": platform, "reply": reply}) + "\n")
            if _unsupported(reply):
                reason = "unsupported_claim"
        except (urllib.error.URLError, KeyError, IndexError, TypeError, ValueError):
            reason = "unsupported_claim"
    published = (
        raw if reason is None else template_caption(platform, p["title"], summarize(p["body"]), url)
    )
    return dict(caption=published, raw=raw or "", reason=reason or "", ms=ms, tin=tin, tout=tout)


def run(mode: str) -> None:
    key, model = env("GROQ_API_KEY"), env("GROQ_MODEL", "openai/gpt-oss-120b")
    judge = env("GROQ_JUDGE_MODEL") or model
    out = OUT / mode
    if not key:
        sys.exit("Add GROQ_API_KEY to .env first.")
    if (out / "labels.csv").exists():
        sys.exit(f"{out / 'labels.csv'} exists. Move it first so your labels are not lost.")
    rows = []
    try:
        for pid, p in posts().items():
            for platform in ("x", "instagram"):
                r = caption_for(mode, key, model, judge, p, platform)
                rows.append(
                    dict(
                        id=f"{pid}-{platform}",
                        platform=platform,
                        title=p["title"],
                        source=p["body"],
                        url=p.get("url") or "",
                        bad="",
                        **r,
                    )
                )
                print(f"{len(rows):3} {pid} {platform} {r['ms']} ms {r['reason']}", flush=True)
                time.sleep(float(env("GROQ_DELAY_SECONDS", "8")))
    except urllib.error.HTTPError as e:
        print(f"Stopped: HTTP {e.code} {e.read().decode()[:300]}")
    if not rows:
        sys.exit(1)
    out.mkdir(parents=True, exist_ok=True)
    with (out / "labels.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    blind = ("id", "platform", "title", "source", "url", "caption")
    (out / "blind.jsonl").write_text(
        "".join(json.dumps({k: r[k] for k in blind}) + "\n" for r in rows)
    )
    lat, n = sorted(r["ms"] for r in rows), len(rows)
    summary = dict(
        mode=mode,
        model=model,
        judge_model=judge if mode == "full" else None,
        captions=n,
        fallback_rate=round(sum(bool(r["reason"]) for r in rows) / n, 3),
        p95_ms=lat[math.ceil(n * 0.95) - 1],
        avg_tokens_per_caption=sum(r["tin"] + r["tout"] for r in rows) // n,
    )
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print("\n" + json.dumps(summary, indent=2))
    print(f"Blind-judge {out / 'blind.jsonl'}; flaw rate comes from `score --mode {mode}`.")


def flags(row: dict) -> list:
    return check(row["platform"], row["caption"], f"{row['title']}\n{row['source']}", row["url"])


def score(mode: str) -> None:
    with (OUT / mode / "labels.csv").open(newline="") as f:
        rows = list(csv.DictReader(f))
    if any(r["bad"].strip().lower() not in ("y", "n") for r in rows):
        sys.exit("Every row needs y or n in the `bad` column.")
    n = len(rows)
    bad = [r["bad"].strip().lower() == "y" for r in rows]
    hit = [bool(flags(r)) for r in rows]
    caught = sum(b and h for b, h in zip(bad, hit, strict=True))
    print(f"mode {mode}, captions published: {n}")
    print(f"flawed after fallback: {sum(bad)} ({sum(bad) / n:.1%})")
    print(f"flawed and passed the rule checks: {sum(bad) - caught} ({(sum(bad) - caught) / n:.1%})")
    print(f"recall: {caught}/{sum(bad)}   precision: {caught}/{sum(hit)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("action", nargs="?", choices=["run", "score"], default="run")
    ap.add_argument("--mode", choices=MODES, default="full")
    a = ap.parse_args()
    score(a.mode) if a.action == "score" else run(a.mode)

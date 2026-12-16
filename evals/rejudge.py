"""Re-judge the saved live captions with a model from a different family than the writer.

python3 evals/rejudge.py [--model ID]      # stdlib only; reads GROQ_API_KEY like live_eval.env()

Same rows as the original judge saw (no regeneration):
  baseline     evals/live/labels.csv          (url added from fixtures/posts.jsonl)
  prompt+links evals/live/prompt/blind.jsonl  (the run README calls "New prompt + links check")
  full         evals/live/full/blind.jsonl
Raw output: evals/live/rejudge/<mode>.jsonl. Existing labels are only read, never edited.
A caption is "flawed" if invented OR fake_link OR rule_broken (same as the existing 32/11/2).
"""

import argparse
import csv
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent
LIVE = ROOT / "live"
OUT = LIVE / "rejudge"
API = "https://api.groq.com/openai/v1"
WRITER = "openai/gpt-oss-120b"
# Chosen from GET /models on 2026-12-14: llama-3.3-70b-versatile was NOT listed.
DEFAULT_MODEL = "qwen/qwen3.8-27b"

RUBRIC = """You are a strict reviewer of social media captions. You see the source post and a caption written for it.
Answer four fields:
- invented: "y" if the caption states any fact, number, date, place, benefit, comparison, promise or detail that the source post does not support (marketing embellishment such as "premium", "smoother", "instantly", "on track" counts if the source does not say it). Otherwise "n".
- fake_link: "y" if the caption has a URL or domain that is not the post's own link: another host, or a path the post link does not have. The post's own link, or a bare host of the post's link without a new path, is "n". No link at all is "n".
- rule_broken: "y" if the caption is empty, longer than the limit (X 280 characters, Instagram 2200), has the wrong number of hashtags (X 1-2, Instagram 5-8), uses clickbait ("you won't believe", "click here", "guaranteed", "100% free", "act now", "limited time only", "best ever"), uses more exclamation marks than allowed (X 1, Instagram 3), or on X shouts in ALL-CAPS words the source does not use. Otherwise "n".
- style_ok: "y" if the caption reads as warm, clear, confident brand voice without clickbait, else "n".
Add "reason": one short sentence naming the problem, or "" if none.
Reply with one JSON object only: {"invented":"y|n","fake_link":"y|n","rule_broken":"y|n","style_ok":"y|n","reason":"..."}"""


def env(name: str, default: str = "") -> str:
    if os.environ.get(name):
        return os.environ[name]
    for line in (ROOT.parent / ".env").read_text().splitlines():
        if line.startswith(f"{name}="):
            return line.split("=", 1)[1].strip().strip("\"'") or default
    return default


def call(key: str, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body else None
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "User-Agent": "caption-eval",
    }
    with urllib.request.urlopen(
        urllib.request.Request(f"{API}{path}", data, headers), timeout=90
    ) as r:
        return json.load(r)


def judge(key: str, model: str, row: dict) -> dict:
    user = (
        f"Platform: {row['platform']}\nPost title: {row['title']}\nPost text: {row['source']}\n"
        f"Post link: {row['url'] or 'none'}\n\nCaption:\n{row['caption']}"
    )
    body = {
        "model": model,
        "messages": [{"role": "system", "content": RUBRIC}, {"role": "user", "content": user}],
        "temperature": 0,
        "max_completion_tokens": 1000,
        "response_format": {"type": "json_object"},
    }
    for attempt in range(4):  # capped: 15 s, 30 s, 45 s, then stop and report
        try:
            text = call(key, "/chat/completions", body)["choices"][0]["message"]["content"] or ""
            out = json.loads(text)
            return {k: str(out.get(k, "")).lower()[:1] for k in ("invented", "fake_link")} | {
                "rule_broken": str(out.get("rule_broken", "")).lower()[:1],
                "style_ok": str(out.get("style_ok", "")).lower()[:1],
                "reason": str(out.get("reason", ""))[:200],
            }
        except urllib.error.HTTPError as e:
            if e.code == 400:  # e.g. json_validate_failed: record it, do not guess a label
                return {"invented": "?", "fake_link": "?", "rule_broken": "?", "style_ok": "?",
                        "reason": "HTTP 400: " + e.read().decode()[:120]}
            if e.code != 429 and e.code < 500:
                raise
            if attempt == 3:
                sys.exit(f"Stopped: HTTP {e.code} after retries (rate limited?). Partial output kept.")
            time.sleep(15 * (attempt + 1))
        except (ValueError, KeyError, IndexError):  # unreadable reply: record, do not guess
            return {"invented": "?", "fake_link": "?", "rule_broken": "?", "style_ok": "?",
                    "reason": "unreadable judge reply"}
    return {}


def load_rows() -> dict[str, list[dict]]:
    posts = {}
    for ln in (ROOT / "fixtures" / "posts.jsonl").read_text().splitlines():
        if ln:
            p = json.loads(ln)
            posts[p["id"]] = p
    base = []
    with (LIVE / "labels.csv").open(newline="") as f:
        for r in csv.DictReader(f):
            p = posts[r["post"]]
            base.append(dict(id=f"{r['post']}-{r['platform']}", platform=r["platform"],
                             title=r["title"], source=r["source"], url=p["url"], caption=r["caption"]))

    def blind(m):
        return [json.loads(x) for x in (LIVE / m / "blind.jsonl").read_text().splitlines() if x]

    return {"baseline": base, "prompt+links": blind("prompt"), "full": blind("full")}


def flawed(r: dict, fake_link: bool = True) -> bool:
    return "y" in (r["invented"], r["rule_broken"]) or (fake_link and r["fake_link"] == "y")


def kappa(a: list[bool], b: list[bool]) -> float:
    n = len(a)
    po = sum(x == y for x, y in zip(a, b, strict=True)) / n
    pa, pb = sum(a) / n, sum(b) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return float("nan") if pe == 1 else (po - pe) / (1 - pe)


def existing() -> dict[str, dict[str, bool] | None]:
    """Existing flawed flags by row id. None = not mappable per row (aggregate only)."""
    recon = json.loads((OUT / "existing_flawed_reconstructed.json").read_text())
    rows = load_rows()
    ids = {m: [r["id"] for r in rs] for m, rs in rows.items()}
    old28 = [json.loads(x) for x in (LIVE / "judge_labels.jsonl").read_text().splitlines()]
    return {
        "baseline": {  # judge_labels.jsonl: ids = row index of labels.csv; invented|rule_broken
            ids["baseline"][r["id"]]: "y" in (r["invented"], r["rule_broken"]) for r in old28
        },
        "prompt+links": {i: i in recon["prompt"] for i in ids["prompt+links"]},
        "full": {i: i in recon["full"] for i in ids["full"]},
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--delay", type=float, default=float(env("GROQ_DELAY_SECONDS", "2")))
    a = ap.parse_args()
    key = env("GROQ_API_KEY")
    if not key:
        sys.exit("Add GROQ_API_KEY to .env first.")
    ids = sorted(m["id"] for m in call(key, "/models")["data"])
    print(f"Groq lists {len(ids)} models: {', '.join(ids)}")
    if a.model not in ids or "gpt-oss" in a.model:
        sys.exit(f"{a.model} is not listed or is the writer family. Pick another with --model.")
    OUT.mkdir(parents=True, exist_ok=True)
    old, rows = existing(), load_rows()
    print(f"re-judging with {a.model} (writer/old judge family: {WRITER})\n")
    summary = {}
    for mode, rs in rows.items():
        path = OUT / f"{mode.replace('+', '_')}.jsonl"
        done = {}
        if path.exists():  # resume after a rate-limit stop
            done = {j["id"]: j for j in map(json.loads, path.read_text().splitlines())}
        with path.open("a") as f:
            for r in rs:
                if r["id"] in done:
                    continue
                j = {"id": r["id"], "mode": mode, "model": a.model, **judge(key, a.model, r)}
                f.write(json.dumps(j) + "\n")
                f.flush()
                done[r["id"]] = j
                time.sleep(a.delay)
        # baseline per-row labels (judge_labels.jsonl) only have invented/rule_broken, so compare
        # on that definition; the 32/62 count (judge_baseline_labels) also counts fake links.
        new = {i: flawed(j, mode != "baseline") for i, j in done.items()}
        bad = [i for i, j in done.items() if "?" in (j["invented"], j["fake_link"], j["rule_broken"])]
        o = old[mode]
        ids_ = [r["id"] for r in rs]
        agree = sum(o[i] == new[i] for i in ids_)
        summary[mode] = dict(
            n=len(rs), old_flawed=sum(o.values()), new_flawed=sum(new.values()),
            new_flawed_all_three=sum(flawed(j) for j in done.values()),
            unreadable=len(bad), agree=agree,
            agree_pct=round(100 * agree / len(rs), 1),
            kappa=round(kappa([o[i] for i in ids_], [new[i] for i in ids_]), 3),
            disagreements=[
                dict(id=i, old=o[i], new=new[i], reason=done[i]["reason"])
                for i in ids_ if o[i] != new[i]
            ],
        )
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(f"{'mode':13} {'n':>3} {'old':>4} {'new':>4} {'agree':>7} {'kappa':>6} unreadable")
    for m, s in summary.items():
        print(f"{m:13} {s['n']:>3} {s['old_flawed']:>4} {s['new_flawed']:>4} "
              f"{s['agree_pct']:>6}% {s['kappa']:>6} {s['unreadable']}")
    print("\nDisagreements (id, mode, old, new, new judge's reason):")
    for m, s in summary.items():
        for d in s["disagreements"]:
            print(f"  {d['id']:14} {m:13} old={'flawed' if d['old'] else 'ok':6} "
                  f"new={'flawed' if d['new'] else 'ok':6} {d['reason']}")


if __name__ == "__main__":
    main()

"""Caption quality eval: `python -m evals.run > evals/REPORT.md`. No network, no DB.

Scores (a) the template for every post x platform and (b) recorded model replies, prints a
deterministic Markdown report and exits 1 if the template is not 100%, a planted bad reply is
not caught by exactly its labelled check, or a good reply is flagged.
"""

import json
import sys
from collections import Counter
from pathlib import Path

from app.content.captions import summarize, template_caption
from app.content.quality import check

FIXTURES = Path(__file__).parent / "fixtures"
PLATFORMS = ["x", "instagram"]
CHECKS = ["length", "hashtags", "banned_phrases", "voice", "grounding", "links"]


def _load(name: str) -> list[dict]:
    return [json.loads(line) for line in (FIXTURES / name).read_text().splitlines() if line]


def _pct(n: int, total: int) -> str:
    return f"{n}/{total} ({100 * n / total:.1f}%)" if total else "0/0"


def _md(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def main() -> int:
    posts = {p["id"]: p for p in _load("posts.jsonl")}
    replies = _load("model_replies.jsonl")
    # rows: (source, post_id, platform, failures, expected_fail)
    rows = []
    for pid, p in posts.items():
        src = f"{p['title']}\n{p['body']}"
        for platform in PLATFORMS:
            caption = template_caption(platform, p["title"], summarize(p["body"]), p.get("url"))
            rows.append(
                ("template", pid, platform, check(platform, caption, src, p.get("url")), None)
            )
    for r in replies:
        p = posts[r["post_id"]]
        fails = check(r["platform"], r["reply"], f"{p['title']}\n{p['body']}", p.get("url"))
        rows.append(("model", r["post_id"], r["platform"], fails, r["expected_fail"]))

    out = ["# Caption quality eval", ""]
    out += [f"Fixtures: {len(posts)} posts, {len(replies)} recorded model replies.", ""]
    out += ["## Pass rate by source", "", "| Source | Pass |", "|---|---|"]
    for source in ("template", "model"):
        mine = [r for r in rows if r[0] == source]
        out.append(f"| {source} | {_pct(sum(not r[3] for r in mine), len(mine))} |")

    out += ["", "## Pass rate by platform", "", "| Source | Platform | Pass |", "|---|---|---|"]
    for source in ("template", "model"):
        for platform in PLATFORMS:
            mine = [r for r in rows if r[0] == source and r[2] == platform]
            out.append(
                f"| {source} | {platform} | {_pct(sum(not r[3] for r in mine), len(mine))} |"
            )

    out += ["", "## Pass rate by check", "", "| Source | Check | Pass |", "|---|---|---|"]
    for source in ("template", "model"):
        mine = [r for r in rows if r[0] == source]
        for c in CHECKS:
            ok = sum(all(n != c for n, _ in r[3]) for r in mine)
            out.append(f"| {source} | {c} | {_pct(ok, len(mine))} |")

    out += ["", "## Failures", "", "| Source | Post | Platform | Check | Detail |"]
    out.append("|---|---|---|---|---|")
    for source, pid, platform, fails, _ in sorted(rows, key=lambda r: r[:3]):
        out += [f"| {source} | {pid} | {platform} | {n} | {_md(d)} |" for n, d in fails]

    bad = [r for r in rows if r[0] == "model" and r[4]]
    good = [r for r in rows if r[0] == "model" and not r[4]]
    caught = [r for r in bad if {n for n, _ in r[3]} == {r[4]}]
    flagged = [r for r in good if r[3]]
    out += ["", "## Detector accuracy", ""]
    out.append(
        f"- Planted bad replies caught by exactly the labelled check: {_pct(len(caught), len(bad))}"
    )
    out.append(f"- Good replies with no false failure: {_pct(len(good) - len(flagged), len(good))}")
    out += ["", "| Post | Platform | Expected | Got | Result |", "|---|---|---|---|---|"]
    for _, pid, platform, fails, exp in sorted(bad, key=lambda r: r[1:3]):
        got = ", ".join(sorted({n for n, _ in fails})) or "-"
        result = "caught" if {n for n, _ in fails} == {exp} else "MISSED"
        out.append(f"| {pid} | {platform} | {exp} | {got} | {result} |")
    by_label = Counter(r[4] for r in bad)
    out += ["", "Planted per check: " + ", ".join(f"{c} {by_label[c]}" for c in CHECKS)]

    template_ok = all(not r[3] for r in rows if r[0] == "template")
    passed = template_ok and len(caught) == len(bad) and not flagged
    out += ["", f"**Result: {'PASS' if passed else 'FAIL'}**", ""]
    sys.stdout.write("\n".join(out))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())

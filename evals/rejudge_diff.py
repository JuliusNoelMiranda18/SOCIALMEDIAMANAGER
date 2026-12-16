"""Score the verifier != writer run (evals/live/full_diff_verifier/blind.jsonl) with rejudge's rubric.

PYTHONPATH=. python3 evals/rejudge_diff.py --model qwen/qwen3.8-27b
The old labels have no recorded rubric, so they cannot be applied to new captions. Output:
evals/live/rejudge/full_diff_verifier__<model>.jsonl (resumes; never touches other files).
"""

import argparse
import json
import sys
import time

from evals.rejudge import LIVE, OUT, env, flawed, judge

ap = argparse.ArgumentParser()
ap.add_argument("--model", required=True)
ap.add_argument("--delay", type=float, default=2)
a = ap.parse_args()
key = env("GROQ_API_KEY")
if not key:
    sys.exit("Add GROQ_API_KEY to .env first.")
rows = [json.loads(x) for x in (LIVE / "full_diff_verifier" / "blind.jsonl").read_text().splitlines() if x]
path = OUT / f"full_diff_verifier__{a.model.replace('/', '_')}.jsonl"
done = {j["id"]: j for j in map(json.loads, path.read_text().splitlines())} if path.exists() else {}
with path.open("a") as f:
    for r in rows:
        if r["id"] in done:
            continue
        j = {"id": r["id"], "model": a.model, **judge(key, a.model, r)}
        f.write(json.dumps(j) + "\n")
        f.flush()
        done[r["id"]] = j
        time.sleep(a.delay)
unread = [i for i, j in done.items() if "?" in (j["invented"], j["fake_link"], j["rule_broken"])]
bad = [i for i, j in done.items() if flawed(j)]
print(f"{a.model}: flawed {len(bad)}/{len(rows)} unreadable {len(unread)}")
for i in bad:
    print(f"  {i:14} {done[i]['reason']}")

"""Build the hand-label sheet from the 32 rows where the old labels and the second judge disagree.

python3 evals/handlabel_make.py     # writes evals/live/handlabel.csv + handlabel_key.json
Refuses to overwrite an existing sheet. The sheet does not say which judge said what.
"""

import csv
import json
import random
import sys
from pathlib import Path

from evals.rejudge import LIVE, OUT, load_rows

SHEET, KEY = LIVE / "handlabel.csv", LIVE / "handlabel_key.json"
COLS = ["id", "mode", "platform", "post title", "source text", "caption",
        "concerns raised (unattributed)", "flawed (y/n)", "why"]


def main() -> None:
    if SHEET.exists() or KEY.exists():
        sys.exit(f"{SHEET} or {KEY} exists. Move it first so labels are not lost.")
    summary = json.loads((OUT / "summary.json").read_text())
    rows = load_rows()
    old_reason = {  # only the baseline file maps by row; prompt/full old reasons do not map
        f"{rows['baseline'][r['id']]['id']}": r["reason"]
        for r in map(json.loads, (LIVE / "judge_labels.jsonl").read_text().splitlines())
    }
    sheet, key = [], []
    agreed_flawed = {}
    for mode, s in summary.items():
        by_id = {r["id"]: r for r in rows[mode]}
        new = {j["id"]: j for j in map(json.loads, (OUT / f"{mode.replace('+', '_')}.jsonl").read_text().splitlines())}
        dis = s["disagreements"]
        agreed_flawed[mode] = s["old_flawed"] - sum(d["old"] for d in dis)
        for d in dis:
            r = by_id[d["id"]]
            concerns = [t for t in (new[d["id"]]["reason"], old_reason.get(d["id"]) if mode == "baseline" else "") if t]
            random.Random(d["id"]).shuffle(concerns)
            sheet.append({"id": d["id"], "mode": mode, "platform": r["platform"], "post title": r["title"],
                          "source text": r["source"], "caption": r["caption"],
                          "concerns raised (unattributed)": " | ".join(concerns), "flawed (y/n)": "", "why": ""})
            key.append({"id": d["id"], "mode": mode, "old_flawed": d["old"], "qwen_flawed": d["new"]})
    order = list(range(len(sheet)))
    random.Random(20261215).shuffle(order)
    with SHEET.open("w", newline="") as f:
        w = csv.DictWriter(f, COLS)
        w.writeheader()
        w.writerows(sheet[i] for i in order)
    KEY.write_text(json.dumps({"agreed_flawed": agreed_flawed, "n_per_mode": {m: s["n"] for m, s in summary.items()},
                               "rows": [key[i] for i in order]}, indent=2) + "\n")
    print(f"wrote {len(sheet)} rows to {SHEET} and {KEY}")


if __name__ == "__main__":
    main()

"""Score the filled hand-label sheet against the old labels and the second judge.

python3 evals/handlabel_score.py [--sheet PATH] [--key PATH]     # or: make handlabel
Refuses to run if any row is blank or not y/n. Every sheet row is one where the two judges
disagreed, so for each row exactly one judge agrees with the human.
"flawed total (estimate)" = rows both judges flagged (agreed rows, assumed right) + human y.
"""

import argparse
import csv
import json
import sys
from pathlib import Path

LIVE = Path(__file__).parent / "live"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sheet", default=str(LIVE / "handlabel.csv"))
    ap.add_argument("--key", default=str(LIVE / "handlabel_key.json"))
    a = ap.parse_args()
    with open(a.sheet, newline="") as f:
        sheet = list(csv.DictReader(f))
    key = json.loads(Path(a.key).read_text())
    labels = [r["flawed (y/n)"].strip().lower() for r in sheet]
    blank = [r["id"] for r, v in zip(sheet, labels, strict=True) if v not in ("y", "n")]
    if blank:
        sys.exit(f"{len(blank)} of {len(sheet)} rows are blank or not y/n (first: {blank[0]}). Fill every row.")
    truth = {(r["id"], r["mode"]): v == "y" for r, v in zip(sheet, labels, strict=True)}
    if len(truth) != len(key["rows"]) or set(truth) != {(k["id"], k["mode"]) for k in key["rows"]}:
        sys.exit("Sheet rows do not match the answer key (ids or modes changed).")
    print(f"{'mode':13} {'rows':>4} {'human=old':>9} {'human=qwen':>10} {'human y':>7} "
          f"{'flawed total (estimate)':>24}")
    for mode in key["n_per_mode"]:
        ks = [k for k in key["rows"] if k["mode"] == mode]
        h = [truth[(k["id"], mode)] for k in ks]
        old = sum(k["old_flawed"] == y for k, y in zip(ks, h, strict=True))
        new = sum(k["qwen_flawed"] == y for k, y in zip(ks, h, strict=True))
        total = key["agreed_flawed"][mode] + sum(h)
        print(f"{mode:13} {len(ks):>4} {old:>9} {new:>10} {sum(h):>7} "
              f"{total:>10}/{key['n_per_mode'][mode]}")


if __name__ == "__main__":
    main()

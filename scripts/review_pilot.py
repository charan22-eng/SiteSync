"""Generate blinded synthetic review sheets and score completed decisions locally."""
import argparse
import csv
import json
from pathlib import Path

from scripts.evaluate import SAMPLES, matching, report, spreadsheet


def cases():
    with (SAMPLES / "evaluation_cases.csv").open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def prepare(folder, reverse=False):
    schedule, errors = spreadsheet((SAMPLES / "baseline.csv").read_bytes(), "baseline.csv", "schedule")
    if errors:
        raise ValueError("Invalid baseline")
    tasks = [task for _, task in schedule]
    rows = cases()
    # Alternate within each class so both sheets contain genuine review cases.
    groups = [[], []]
    for known in (True, False):
        subset = [row for row in rows if bool(row["expected_wbs"]) == known]
        for index, row in enumerate(subset):
            groups[(index + int(reverse) + int(known)) % 2].append(row)
    folder.mkdir(parents=True, exist_ok=False)
    for mode, group in zip(("manual", "assisted"), groups):
        columns = [k for k in rows[0] if k != "expected_wbs"]
        if mode == "assisted":
            columns.append("suggestion")
        with (folder / (mode + ".csv")).open("w", encoding="utf-8-sig", newline="") as out:
            writer = csv.DictWriter(out, columns + ["decision"], extrasaction="ignore")
            writer.writeheader()
            for row in sorted(group, key=lambda r: r["reference"]):
                if mode == "assisted":
                    row["suggestion"] = matching(report(row), tasks) or "REVIEW"
                writer.writerow(row)


def assess(folder):
    expected = {r["reference"]: r["expected_wbs"] or "REVIEW" for r in cases()}
    summary = {}
    for mode in ("manual", "assisted"):
        correct = wrong = holds = unnecessary = 0
        with (folder / (mode + ".csv")).open(encoding="utf-8-sig", newline="") as source:
            for row in csv.DictReader(source):
                ref = row["reference"]
                answer = (row["decision"] or "").strip().upper()
                if not answer or ref not in expected:
                    raise ValueError(f"Missing decision, duplicate or unknown reference at {ref}")
                target = expected.pop(ref)
                if answer == "REVIEW":
                    holds += target == answer
                    unnecessary += target != answer
                elif answer == target:
                    correct += 1
                else:
                    wrong += 1
        if correct + wrong + holds + unnecessary != 12:
            raise ValueError("Expected 12 decisions per sheet")
        summary[mode] = dict(correct_links=correct, wrong_links=wrong,
                             correct_reviews=holds, unnecessary_reviews=unnecessary)
    if expected:
        raise ValueError("Incomplete session")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "score"])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.folder, args.reverse)
    else:
        print(json.dumps(assess(args.folder), indent=2))

"""Paired perturbations of 12 synthetic schedule activities, independent of ranking."""
import csv
from collections import defaultdict

from sitesync.core import report, spreadsheet
from scripts.evaluate import SAMPLES, matching, score

# Each tuple contains a human paraphrase, a Hindi/English note and an
# unrelated observation from the same discipline that should go to review.
NOTES = {
    "CIV.110": ("North trench excavation", "उत्तर की खाई की खुदाई जारी", "Survey markers checked"),
    "CIV.120": ("Concrete poured for foundations", "नींव में concrete डाला", "Rebar delivery received"),
    "CIV.130": ("Anchor bolt installation", "एंकर बोल्ट लगाए", "Torque wrench collected"),
    "CIV.140": ("South trench backfilled", "दक्षिण की खाई भरी", "Haul truck serviced"),
    "MEC.210": ("Cooling line 24 erection", "कूलिंग पाइप 24 लगा रहे हैं", "Crane booking confirmed"),
    "MEC.220": ("Steam line 25 welded", "लाइन 25 की welding जारी", "Welder induction complete"),
    "MEC.230": ("Cooling pipe 24 pressure testing", "लाइन 24 का pressure test जारी", "Gauge sent for repair"),
    "ELE.310": ("Level 1 cable trays fitted", "लेवल 1 पर cable tray लगाई", "Ladder inspected"),
    "ELE.320": ("Tray installation on level 2", "दूसरी मंजिल पर ट्रे लगाई", "Lighting survey complete"),
    "ELE.330": ("Control cable pulling", "कंट्रोल केबल खींची", "Cable reels delivered"),
    "INS.410": ("Flow instrument calibration", "फ्लो मीटर calibration जारी", "Toolbox audited"),
    "INS.420": ("Temperature instruments tested", "तापमान सेंसर जाँचा", "Vendor drawings submitted"),
}


def dataset():
    rows, errors = spreadsheet((SAMPLES / "baseline.csv").read_bytes(), "baseline.csv", "schedule")
    tasks = [task for _, task in rows]
    if errors or len(tasks) != len(NOTES) or {t["wbs"] for t in tasks} != NOTES.keys():
        raise ValueError("Baseline changed. Review the paired labels.")
    groups = defaultdict(list)
    with (SAMPLES / "evaluation_cases.csv").open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            groups["original"].append((report(row), row["expected_wbs"]))
    for task in tasks:
        code, name = task["wbs"], task["task"]
        short, bilingual, unrelated = NOTES[code]
        zone = task["zone"]
        variants = [
            ("valid_id", short, code, zone, code),
            ("paraphrase", short, "", zone, code),
            ("transcription", name.replace(" ", "  ").swapcase() + " !!!", "", zone, code),
            ("bilingual", bilingual, "", zone, code),
            ("bilingual_id", bilingual, code, zone, code),
            ("unknown_id", name, "BAD.999", zone, ""),
            ("wrong_zone", name, code, "External Yard", ""),
            ("unrelated", unrelated, "", zone, ""),
        ]
        for group, activity, given, location, expected in variants:
            entry = report(dict(reference=group + "-" + code, observed=task["planned_start"],
                                team=task["team"], zone=location, wbs=given, activity=activity, progress=45))
            groups[group].append((entry, expected))
    return tasks, dict(groups)


def evaluate():
    tasks, groups = dataset()
    groups["total"] = [pair for cases in groups.values() for pair in cases]
    results = {}
    for label, cases in groups.items():
        predictions = {entry["reference"]: matching(entry, tasks) for entry, _ in cases}
        if len(predictions) != len(cases):
            raise ValueError("Duplicate evaluation reference")
        metrics = score(cases, lambda row: predictions[row["reference"]])
        metrics.update(rows=len(cases), expected_holds=sum(not w for _, w in cases))
        if not metrics["correct_links"] + metrics["wrong_links"]:
            metrics["precision"] = None
        if metrics["expected_holds"] == len(cases):
            metrics["recall"] = None
        metrics["errors"] = [
            dict(reference=row["reference"], expected=wanted or "review",
                 actual=predictions[row["reference"]] or "review")
            for row, wanted in cases if predictions[row["reference"]] != wanted
        ]
        results[label] = metrics
    return results


if __name__ == "__main__":
    import json
    print(json.dumps(evaluate(), indent=2))

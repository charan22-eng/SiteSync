"""New synthetic schedule and field notes, separate from the glossary examples."""
import json
from sitesync.core import automatic_candidate, report, suggest, task

# Each activity has a Hindi note, a mixed-language note, and an ambiguous
# or conflicting description where making a recommendation is unsafe.
CASES = [
    ("Civil", "Excavate west trench", "पश्चिम की खाई की खुदाई", "west trench की खुदाई", "Trench"),
    ("Civil", "Excavate east trench", "पूर्व की खाई खोदी", "east trench खोदी", "खाई की खुदाई"),
    ("Electrical", "Install cable tray level 3", "लेवल ३ में केबल ट्रे लगाई", "level 3 पर tray installed", "केबल ट्रे"),
    ("Electrical", "Install cable tray level 4", "चौथी मंजिल पर केबल ट्रे", "लेवल 4 cable tray", "level ५ cable tray"),
    ("Mechanical", "Weld steam line 41", "भाप लाइन ४१ की वेल्डिंग", "steam line 41 पर welding", "लाइन ४३ welding"),
    ("Mechanical", "Weld steam line 42", "लाइन ४२ पर वेल्डिंग", "भाप line 42 welded", "steam welding"),
    ("Instrumentation", "Test pressure sensor unit 7", "दबाव सेंसर ७ का परीक्षण", "unit 7 pressure सेंसर test", "pressure sensor"),
    ("Instrumentation", "Test pressure sensor unit 8", "आठवें यूनिट का दबाव सेंसर जाँचा", "unit 8 सेंसर testing", "unit 9 pressure sensor test"),
]


def evaluate():
    tasks = [task(dict(wbs=f"P.{i}", task=name, team=team, zone="West Annex",
                       planned_start="2026-11-01", planned_finish="2026-11-07"))
             for i, (team, name, *_) in enumerate(CASES, 1)]
    rows = []
    for t, (_, name, hindi, mixed, unclear) in zip(tasks, CASES):
        for group, note, supplied in [
                ("hindi", hindi, ""), ("mixed", mixed, ""), ("ambiguous", unclear, ""),
                ("hindi_id", hindi, t["wbs"]), ("negated", name + " not completed", t["wbs"]),
                ("negated_hi", name + " पूरा नहीं हुआ", t["wbs"])]:
            entry = report(dict(reference=group + "-" + t["wbs"], activity=note,
                                observed="2026-11-03", event="finish", wbs=supplied,
                                zone=t["zone"], team=t["team"]))
            tag, candidates = suggest(entry, tasks)
            link = candidates[0]["wbs"] if tag in {"Strong suggestion", "Exact WBS"} else ""
            rows.append(dict(group=group, expected="" if group == "ambiguous" else t["wbs"],
                             suggested=link, automatic=bool(automatic_candidate(entry, tag, candidates))))
    results = {}
    for name in sorted({r["group"] for r in rows}):
        group = [r for r in rows if r["group"] == name]
        results[name] = dict(cases=len(group),
                             correct_links=sum(bool(r["suggested"]) and r["suggested"] == r["expected"] for r in group),
                             wrong_links=sum(bool(r["suggested"]) and r["suggested"] != r["expected"] for r in group),
                             held=sum(not r["suggested"] for r in group),
                             automatic=sum(r["automatic"] for r in group))
    return results


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2))

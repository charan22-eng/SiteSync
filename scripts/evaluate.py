"""Run a comparison on authored, synthetic labels; no field-accuracy claim."""
import csv
from pathlib import Path

from sitesync.core import place, report, spreadsheet, suggest

ROOT=Path(__file__).resolve().parents[1]
SAMPLES=ROOT/"samples"
PROMPT={"Exact WBS","Strong suggestion"}


def score(cases,predict):
    true=false=miss=review=0
    for entry,wanted in cases:
        found=predict(entry)
        if found==wanted and wanted:
            true+=1
        elif found and found!=wanted:
            false+=1
            miss+=bool(wanted)
        elif wanted:
            miss+=1
        else:
            review+=1
    return dict(correct_links=true,wrong_links=false,missed_links=miss,correct_hold=review,
                precision=round(100*true/max(1,true+false),1),recall=round(100*true/max(1,true+miss),1))


def matching(entry,tasks):
    status,candidates=suggest(entry,tasks)
    return candidates[0]["wbs"] if status in PROMPT else ""


def main():
    rows, errors=spreadsheet((SAMPLES/"baseline.csv").read_bytes(),"baseline.csv","schedule")
    assert not errors
    tasks=[x[1] for x in rows]
    by_wbs={x["wbs"]:x for x in tasks}
    with (SAMPLES/"evaluation_cases.csv").open(encoding="utf-8",newline="") as f:
        cases=[(report(x),x["expected_wbs"]) for x in csv.DictReader(f)]

    def exact(entry):
        t=by_wbs.get(entry["wbs"])
        return t["wbs"] if t and t["team"]==entry["team"] and place(t["zone"])==place(entry["zone"]) else ""

    print(f"Synthetic fixtures only: {len(cases)} rows, {sum(bool(x[1]) for x in cases)} with a known link.")
    for title,fn in (("Exact WBS + context only",exact),("SiteSync recommendations",lambda e:matching(e,tasks))):
        print(title+": "+str(score(cases,fn)))
    for entry,wanted in cases:
        found=matching(entry,tasks)
        if found!=wanted:
            status,_=suggest(entry,tasks)
            print(f"  {entry['reference']}: expected {wanted or 'review'}; got {found or 'review'} ({status})")
    print("This comparison measures recommendations. The automatic-application rules also require explicit actuals and timeline checks.")


if __name__=="__main__":
    main()

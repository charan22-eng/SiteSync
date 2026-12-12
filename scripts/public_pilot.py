"""Fetch current NYC Parks records and exercise SiteSync's P6 handoff over HTTP."""
from __future__ import annotations

import argparse
import base64
import csv
import io
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from threading import Thread
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from sitesync import core, pilot
from sitesync.server import Server
from sitesync.store import ROOT, Store

FEED = "https://data.cityofnewyork.us/resource/4hcv-tc5r.json"
ADVISORY = "https://socratessculpturepark.org/about-us/seawall-reconstruction/"
IDS = ("5165", "7001", "1004")
FIELDS = ("trackerid", "title", "borough", "constructionstart", "constructionprojectedcom",
          "constructionactualcompletion", "constructionpercentcomplete", "lastupdated", "currentphase")
PLANNER = "Public pilot scripted planner"


def fetch_records():
    params = {"$select": ",".join(FIELDS), "$where": "trackerid in ('5165','7001','1004')", "$limit": "3"}
    url = FEED + "?" + urlencode(params)
    with urlopen(url, timeout=15) as response:
        raw = response.read(128_000)
        meta = {"url": url, "http_last_modified": response.headers.get("Last-Modified"),
                "retrieved_utc": datetime.now(timezone.utc).isoformat(), "sha256": pilot.digest(raw)}
    rows = {r["trackerid"]: r for r in json.loads(raw)}
    if set(rows) != set(IDS):
        raise ValueError("The public feed must supply the three selected projects.")
    return [rows[code] for code in IDS], raw, meta


def fetch_advisory():
    with urlopen(ADVISORY, timeout=15) as response:
        raw = response.read(1_000_000)
        meta = {"url": ADVISORY, "http_last_modified": response.headers.get("Last-Modified"),
                "retrieved_utc": datetime.now(timezone.utc).isoformat(), "sha256": pilot.digest(raw)}
    text = " ".join(re.sub(r"<[^>]*>", " ", raw.decode(errors="replace")).split())
    if "set to begin in June 2026" not in text:
        raise ValueError("The Socrates Park advisory changed. Recheck the plan-only verification case.")
    meta["finding"] = "The public advisory describes a planned June 2026 start for the seawall reconstruction."
    return meta


def iso(row, field):
    return core.date((row.get(field) or "")[:10], field)


def formats(rows, include_advisory=False):
    report_days = [iso(row, "lastupdated") for row in rows]
    cutoff = max(report_days)
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(("Entry ID", "Work Date", "WBS Code", "Activity", "Zone", "Completion %",
                     "Actual Start", "Actual Finish", "Remarks"))
    facts = []
    for row in rows:
        facts.append(dict(id="NYC-" + row["trackerid"], title=core.text(row["title"], "Activity"),
                          zone=core.text(row["borough"], "Borough", 60), start=iso(row, "constructionstart"),
                          planned=iso(row, "constructionprojectedcom"), observed=iso(row, "lastupdated"),
                          progress=core.percent(row["constructionpercentcomplete"]),
                          finish=core.date((row.get("constructionactualcompletion") or "")[:10], "Actual finish", False)))
    sheet, prose, diary = facts
    if not 0 < sheet["progress"] < 100 or not 0 < prose["progress"] < 100 or not (diary["finish"] and diary["progress"] == 100):
        raise ValueError("Public project state changed. Re-select projects with two active phases and one completed phase.")

    def source(fact):
        return f"NYC Parks tracker {fact['id'][4:]} updated {fact['observed']}. Phase-level public record."

    writer.writerow(("PUBLIC-CSV", sheet["observed"], sheet["id"], sheet["title"], sheet["zone"], sheet["progress"],
                     sheet["start"], sheet["finish"], source(sheet)))
    prose_report = f"""Date: {prose['start']}
Civil at {prose['zone']}: Started {prose['title']} ({prose['id']}); notes: {source(prose)}
Date: {prose['observed']}
Civil at {prose['zone']}: {prose['title']} to {prose['progress']:g}% ; notes: {source(prose)}
"""
    if include_advisory:
        prose_report += f"Civil at {prose['zone']}: Planned to begin seawall reconstruction in June 2026; notes: Public park advisory {ADVISORY}\n"
    diary_report = f"""Reference: PUBLIC-DIARY
Observed: {diary['observed']}
Team: Civil
Zone: {diary['zone']}
WBS: {diary['id']}
Event: finish
Started: {diary['start']}
Finished: {diary['finish']}
{diary['title']}
{source(diary)}
"""
    lines = [f"ERMHDR\t23.12\t{cutoff}\tProject\tSITESYNC-PUBLIC\tPilot\tUSD"]

    def table(name, fields, records):
        lines.extend([f"%T\t{name}", "%F\t" + "\t".join(fields.split())])
        lines.extend("%R\t" + "\t".join(map(str, r)) for r in records)

    table("PROJECT", "proj_id proj_short_name last_recalc_date", [(77, "NYC-PARKS-PILOT", cutoff)])
    table("PROJWBS", "wbs_id proj_id parent_wbs_id wbs_short_name wbs_name", [
        (1,77,"","NYC-PILOT","Public park projects"), (2,77,1,"DPR","NYC Parks"),
        (3,77,2,"CAPITAL","Capital works"), (4,77,3,"CIVIL","Construction phases")])
    table("ACTVTYPE", "actv_code_type_id actv_code_type", [(10,"Discipline"),(20,"Location")])
    table("ACTVCODE", "actv_code_id actv_code_type_id short_name actv_code_name", [(100,10,"CIV","Civil")] +
          [(200+i,20,f["zone"],f["zone"]) for i,f in enumerate(facts)])
    table("TASK", "task_id proj_id wbs_id task_code task_name task_type status_code target_start_date target_end_date "
          "complete_pct_type act_start_date act_end_date phys_complete_pct", [
              (1000+i,77,4,f["id"],f["title"],"TT_Task","TK_NotStart",f["start"],f["planned"],"CP_Phys","","",0)
              for i,f in enumerate(facts)])
    table("TASKACTV", "task_id proj_id actv_code_type_id actv_code_id", [
        item for i in range(len(facts)) for item in ((1000+i,77,10,100),(1000+i,77,20,200+i))])
    return cutoff, facts, {"public-baseline.xer": ("schedule", ("\n".join(lines + ["%E", ""])).encode()),
                           "parks-progress.csv": ("civil", buf.getvalue().encode()),
                           "parks-field-note.txt": ("text", prose_report.encode()),
                           "parks-closeout-diary.txt": ("diary", diary_report.encode())}


def exercise(directory, cutoff, facts, files):
    store = Store(directory / "pilot.db", "NYC Parks public P6 pilot")
    with Server(0, store) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .03}, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"

        def call(path, payload=None, binary=False):
            req = Request(base + path, data=json.dumps(payload).encode() if payload is not None else None,
                          headers={"Content-Type": "application/json", "X-SiteSync": "1"})
            with urlopen(req, timeout=10) as response:
                blob = response.read()
                return blob if binary else json.loads(blob)

        try:
            intake = {}
            for name, (profile, content) in files.items():
                (directory / name).write_bytes(content)
                intake[name] = call("/api/import", {"profile": profile, "filename": name,
                                                    "content": base64.b64encode(content).decode(), "auto_apply": False})
                issues = intake[name]["errors"]
                advisory_input = profile == "text" and ADVISORY.encode() in content
                expected_hold = advisory_input and len(issues) == 1 and "planned" in issues[0]["reason"]
                if (issues and not expected_hold) or (advisory_input and not expected_hold):
                    raise RuntimeError(intake[name])
            held = call(f"/api/p6/preview?as_of={cutoff}")
            assert not held["changes"], held
            decisions = []
            queue = call("/api/reports")["reports"]
            assert len(queue) == 4, queue
            for report in queue:
                expected = report["wbs"] or facts[1]["id"]
                assert report["candidates"] and report["candidates"][0]["wbs"] == expected, report
                decisions.append(call(f"/api/reports/{report['id']}/decision", {"action": "approve", "reviewer": PLANNER,
                    "wbs": expected, "note": "Verified against the selected NYC Parks source record for this pilot."}))
            proposed = call(f"/api/p6/preview?as_of={cutoff}")
            assert len(proposed["changes"]) == len(facts) and not proposed["held"], proposed
            batch = call("/api/p6/publish", {"planner": PLANNER, "cutoff": cutoff, "token": proposed["token"]})
            path = directory / "verified-working-copy.xer"
            path.write_bytes(call(f"/export/p6/{batch['id']}.xer", binary=True))
            independent_check(path, facts)
            readback = call(f"/api/p6/batches/{batch['id']}/verify", {"filename": path.name,
                            "content": base64.b64encode(path.read_bytes()).decode()})
            assert readback["verified"] and readback["activities"] == len(facts), readback
            (directory / "p6-evidence-pack.zip").write_bytes(call(f"/export/p6/{batch['id']}.zip", binary=True))
            return dict(intake=intake, decisions=decisions, proposal=proposed, batch=batch, readback=readback)
        finally:
            server.shutdown()
            thread.join()


def independent_check(path, facts):
    table, fields, actuals = "", [], {}
    with path.open(encoding="utf-8", newline="") as source:
        for marker, *fields_or_values in csv.reader(source, delimiter="\t", quoting=csv.QUOTE_NONE):
            if marker == "%T":
                table = fields_or_values[0]
            elif marker == "%F" and table == "TASK":
                fields = fields_or_values
            elif marker == "%R" and table == "TASK":
                row = dict(zip(fields, fields_or_values))
                actuals[row["task_code"]] = row
    assert set(actuals) == {f["id"] for f in facts}, actuals
    for fact in facts:
        row = actuals[fact["id"]]
        assert row["act_start_date"] == fact["start"] and row["act_end_date"] == fact["finish"], row
        assert float(row["phys_complete_pct"]) == fact["progress"], row
        assert row["status_code"] == ("TK_Complete" if fact["finish"] else "TK_Active"), row
        assert row["target_end_date"] == fact["planned"], row


def mpxj_check(path, facts):
    import mpxj  # Registers the bundled Java reader on JPype's classpath.
    import jpype
    import jpype.imports

    jvm = os.environ.get("SITESYNC_JVM")
    jpype.startJVM(jvm) if jvm else jpype.startJVM()
    from org.mpxj.primavera import PrimaveraXERFileReader

    reader = PrimaveraXERFileReader()
    reader.setIgnoreErrors(False)
    tasks = {str(task.getActivityID()): task for task in reader.read(str(path.resolve())).getTasks()}
    checks = []
    for fact in facts:
        task = tasks[fact["id"]]
        start, finish = task.getActualStart(), task.getActualFinish()
        observed = dict(activity=fact["id"], start=str(start.toLocalDate()) if start else "",
                        finish=str(finish.toLocalDate()) if finish else "", progress=float(task.getPhysicalPercentComplete()))
        assert (observed["start"], observed["finish"], observed["progress"]) == (fact["start"], fact["finish"], fact["progress"]), observed
        checks.append(observed)
    return checks


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=ROOT / "data" / ("public-pilot-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")))
    p.add_argument("--mpxj", action="store_true", help="Also verify the XER with MPXJ and Java (optional dependencies).")
    args = p.parse_args()
    rows, raw, source = fetch_records()
    advisory = fetch_advisory()
    cutoff, facts, files = formats(rows, include_advisory=True)
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "nyc-parks-source.json").write_bytes(raw)
    (args.out / "source.json").write_text(json.dumps(source, indent=2), encoding="utf-8")
    (args.out / "seawall-advisory.json").write_text(json.dumps(advisory, indent=2), encoding="utf-8")
    result = exercise(args.out, cutoff, facts, files)
    if args.mpxj:
        result["mpxj"] = mpxj_check(args.out / "verified-working-copy.xer", facts)
        print(f"MPXJ independently verified {len(result['mpxj'])} activities.")
    (args.out / "verification.json").write_text(json.dumps(dict(source=source, advisory=advisory, facts=facts, **result), indent=2), encoding="utf-8")
    print(f"Verified {result['readback']['activities']} activities in the detached XER. {len(result['decisions'])} reports approved.")
    for fact in facts:
        print(f"{fact['id']} {fact['progress']:g}% | source updated {fact['observed']} | {fact['title']}")
    print(args.out.resolve())


if __name__ == "__main__":
    main()

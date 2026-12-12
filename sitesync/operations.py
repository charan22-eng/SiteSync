"""Asset completion, reported blockers, and evidence for future estimates."""
from __future__ import annotations

import json
import statistics
import base64
import binascii

from . import core

SCHEMA = """
CREATE TABLE IF NOT EXISTS report_aliases (
 team TEXT NOT NULL, zone TEXT NOT NULL, phrase TEXT NOT NULL,
 wbs TEXT NOT NULL REFERENCES tasks(wbs), reviewer TEXT NOT NULL, report_id INTEGER NOT NULL REFERENCES reports(id),
 PRIMARY KEY(team,zone,phrase)
);
CREATE TABLE IF NOT EXISTS credit_rules (
 wbs TEXT PRIMARY KEY REFERENCES tasks(wbs), units INTEGER NOT NULL CHECK(units>0), stages TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS asset_claims (
 id INTEGER PRIMARY KEY, wbs TEXT NOT NULL REFERENCES tasks(wbs), asset TEXT NOT NULL,
 stage TEXT NOT NULL, weight REAL NOT NULL, report INTEGER NOT NULL REFERENCES reports(id),
 actor TEXT NOT NULL, created TEXT NOT NULL, revoked INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS asset_claim_once ON asset_claims(wbs,asset,stage) WHERE revoked=0;
CREATE VIEW IF NOT EXISTS valid_asset_claims AS SELECT * FROM asset_claims WHERE revoked=0;
CREATE TABLE IF NOT EXISTS blocker_actions (
 area TEXT NOT NULL, reason TEXT NOT NULL, owner TEXT NOT NULL, due TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('open','resolved')), resolution TEXT NOT NULL,
 PRIMARY KEY(area,reason)
);
CREATE TABLE IF NOT EXISTS report_photos (
 report INTEGER PRIMARY KEY REFERENCES reports(id), mime TEXT NOT NULL, content BLOB NOT NULL
);
"""


def photo(value):
    if value is None:
        return None
    try:
        blob = base64.b64decode(value, validate=True)
    except (TypeError, ValueError, binascii.Error):
        raise core.Problem("The evidence photo could not be decoded.") from None
    if not 0 < len(blob) <= 1_000_000:
        raise core.Problem("Attach one photo up to 1 MB.", 413)
    for signature, mime in ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg")):
        if blob.startswith(signature):
            return mime, blob
    raise core.Problem("Evidence photos must be PNG or JPEG.")


def rules(db, body):
    code = core.id_value(body.get("wbs"), "Activity ID")
    target = db.execute("SELECT * FROM tasks WHERE wbs=?", (code,)).fetchone()
    if not target or not core.linkable(dict(target)):
        raise core.Problem("Choose an executable baseline activity.")
    try:
        units = int(str(body.get("units")))
        if not 1 <= units <= 10000:
            raise ValueError
    except ValueError:
        raise core.Problem("Use 1 to 10,000 planned assets.") from None
    stages_input = body.get("stages")
    if not isinstance(stages_input, list) or not 1 <= len(stages_input) <= 12 or any(not isinstance(row, dict) for row in stages_input):
        raise core.Problem("Enter between one and twelve ordered stages.")
    stages = {core.id_value(row.get("stage"), "Stage code"): core.percent(row.get("weight")) for row in stages_input}
    if len(stages) != len(stages_input) or not all(stages.values()) or abs(sum(stages.values()) - 100) > .000001:
        raise core.Problem("Stage codes must be unique and their positive weights must total 100.")
    if db.execute("SELECT 1 FROM asset_claims WHERE wbs=? LIMIT 1", (code,)).fetchone():
        raise core.Problem("Completion rules are locked after evidence is recorded.", 409)
    db.execute("INSERT INTO credit_rules VALUES(?,?,?) ON CONFLICT(wbs) DO UPDATE SET units=excluded.units,stages=excluded.stages",
               (code, units, json.dumps(stages)))
    return dict(wbs=code, units=units, stages=stages)


def claim(db, body, actor, when):
    code = core.id_value(body.get("wbs"), "Activity ID")
    asset = core.id_value(body.get("asset"), "Asset tag")
    stage = core.id_value(body.get("stage"), "Stage code")
    row = db.execute("SELECT * FROM credit_rules WHERE wbs=?", (code,)).fetchone()
    if not row:
        raise core.Problem("Set completion rules for this activity first.")
    stages = json.loads(row["stages"])
    if stage not in stages:
        raise core.Problem("Choose a stage in the activity's completion rules.")
    evidence = str(body.get("report", ""))
    report = db.execute("""SELECT id,reference,observed,observed_time FROM reports WHERE id=? AND linked_wbs=?
        AND status='approved' AND NOT EXISTS(SELECT 1 FROM reports newer WHERE newer.supersedes=reports.id AND newer.status='approved')""",
                        (evidence, code)).fetchone()
    if not report:
        raise core.Problem("Choose an active approved report for this activity.")
    claims = {r["stage"]: r for r in db.execute("""SELECT c.*,r.observed,r.observed_time FROM valid_asset_claims c
        JOIN reports r ON r.id=c.report WHERE c.wbs=? AND c.asset=?""", (code, asset))}
    old = claims.get(stage)
    if old:
        if old["report"] == report["id"]:
            return dict(id=old["id"], repeated=True, wbs=code, asset=asset, stage=stage)
        raise core.Problem("This asset and stage already have credited evidence.", 409)
    required = list(stages)[:list(stages).index(stage)]
    if any(key not in claims or core.after((claims[key]["observed"], claims[key]["observed_time"]),
                                           (report["observed"], report["observed_time"])) for key in required):
        raise core.Problem("Record earlier stages with evidence dated on or before this stage.", 409)
    count = db.execute("SELECT COUNT(DISTINCT asset) FROM valid_asset_claims WHERE wbs=?", (code,)).fetchone()[0]
    if not claims and count >= row["units"]:
        raise core.Problem("The number of distinct assets already equals the planned quantity.", 409)
    id_ = db.execute("""INSERT INTO asset_claims(wbs,asset,stage,weight,report,actor,created) VALUES(?,?,?,?,?,?,?)""",
                     (code, asset, stage, stages[stage], report["id"], actor, when)).lastrowid
    return dict(id=id_, repeated=False, wbs=code, asset=asset, stage=stage, reference=report["reference"])


def credits(db):
    result = []
    for row in db.execute("SELECT c.*,t.task FROM credit_rules c JOIN tasks t ON t.wbs=c.wbs ORDER BY c.wbs"):
        claims = [dict(claim) for claim in db.execute("""SELECT c.*,r.reference FROM valid_asset_claims c JOIN reports r
            ON r.id=c.report WHERE c.wbs=? ORDER BY c.asset,c.id""", (row["wbs"],))]
        result.append(dict(row, stages=json.loads(row["stages"]), claims=claims,
                           progress=round(sum(c["weight"] for c in claims)/row["units"], 2)))
    return result


def blockers(db):
    groups = {}
    for r in db.execute("""SELECT id,reference,zone,delay_reason,observed,linked_wbs,status FROM reports r
        WHERE delay_reason!='' AND status!='rejected' AND NOT EXISTS(SELECT 1 FROM reports newer
        WHERE newer.supersedes=r.id AND newer.status='approved') ORDER BY observed DESC,id DESC"""):
        key = (core.place(r["zone"]), r["delay_reason"].casefold())
        group = groups.setdefault(key, dict(area=r["zone"], reason=r["delay_reason"], owner="", due="",
                                            status="open", resolution="", evidence=[]))
        group["evidence"].append(dict(r))
    for r in db.execute("SELECT * FROM blocker_actions"):
        group = groups.get((r["area"], r["reason"]))
        if group:
            group.update({key: r[key] for key in ("owner", "due", "status", "resolution")})
    return list(groups.values())


def assign(db, body):
    area = core.text(body.get("area"), "Location", 60)
    reason = core.text(body.get("reason"), "Reported blocker", 100)
    key = (core.place(area), reason.casefold())
    if not any((core.place(row["area"]), row["reason"].casefold()) == key for row in blockers(db)):
        raise core.Problem("Choose a blocker reported in this workspace.", 404)
    owner = core.text(body.get("owner"), "Owner", 60)
    due = core.date(body.get("due"), "Due date")
    status = core.text(body.get("status"), "Status", 15)
    if status not in {"open", "resolved"}:
        raise core.Problem("Choose open or resolved.")
    resolution = core.text(body.get("resolution"), "Resolution", 550, status == "resolved")
    db.execute("""INSERT INTO blocker_actions VALUES(?,?,?,?,?,?) ON CONFLICT(area,reason) DO UPDATE SET owner=excluded.owner,
               due=excluded.due,status=excluded.status,resolution=excluded.resolution""", (*key, owner, due, status, resolution))
    return dict(area=area, reason=reason, owner=owner, due=due, status=status, resolution=resolution)


def comparable(rows, unit="", condition=""):
    unit = core.text(unit, "Unit", 25, False).casefold()
    condition = core.text(condition, "Work condition", 100, False).casefold()
    eligible = [row for row in rows if (not unit or row["unit"] == unit)
                and condition in (row.get("work_condition") or "").casefold()]

    def summary(values):
        return dict(count=len(values), median=statistics.median(values) if values else None,
                    low=min(values) if values else None, high=max(values) if values else None)

    return dict(rows=eligible, days=summary([row["observed_days"] for row in eligible if row["observed_days"] is not None]),
                elapsed=summary([row["elapsed_hours"] for row in eligible if row["elapsed_hours"] is not None]),
                crew_hours=summary([row["crew_hours"] for row in eligible if row.get("crew_hours") is not None]))

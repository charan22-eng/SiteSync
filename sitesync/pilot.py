"""Planner-approved changes to a detached, versioned Primavera XER working copy."""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal, InvalidOperation

from . import core, exchange

SCHEMA = """
CREATE TABLE IF NOT EXISTS p6_revisions (
 id INTEGER PRIMARY KEY, parent INTEGER REFERENCES p6_revisions(id), project_key TEXT NOT NULL,
 filename TEXT NOT NULL, digest TEXT NOT NULL, content BLOB NOT NULL, created TEXT NOT NULL, actor TEXT NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('uploaded','published'))
);
CREATE TABLE IF NOT EXISTS p6_bindings (
 revision INTEGER NOT NULL REFERENCES p6_revisions(id), wbs TEXT NOT NULL REFERENCES tasks(wbs),
 actor TEXT NOT NULL, reason TEXT NOT NULL, PRIMARY KEY(revision,wbs)
);
CREATE TABLE IF NOT EXISTS p6_batches (
 id INTEGER PRIMARY KEY, source INTEGER NOT NULL REFERENCES p6_revisions(id),
 result INTEGER NOT NULL UNIQUE REFERENCES p6_revisions(id), token TEXT NOT NULL UNIQUE,
 cutoff TEXT NOT NULL, planner TEXT NOT NULL, created TEXT NOT NULL, changes TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS p6_readbacks (
 id INTEGER PRIMARY KEY, batch INTEGER NOT NULL REFERENCES p6_batches(id),
 digest TEXT NOT NULL, filename TEXT NOT NULL, created TEXT NOT NULL, differences TEXT NOT NULL
);
"""
STATUS = "status_code"
START = "act_start_date"
FINISH = "act_end_date"
PERCENT = "phys_complete_pct"
REMAINING = "remain_drtn_hr_cnt"
CONTROLLED = (STATUS, START, FINISH, PERCENT)


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


class Xer:
    def __init__(self, blob):
        self.encoding = "utf-8-sig" if blob.startswith(b"\xef\xbb\xbf") else "utf-8"
        try:
            body = blob.decode(self.encoding)
        except UnicodeDecodeError:
            self.encoding = "cp1252"
            try:
                body = blob.decode(self.encoding)
            except UnicodeDecodeError:
                raise core.Problem("Use a UTF-8 or Windows-1252 XER export.") from None
        self.lines = body.splitlines(keepends=True)
        if not self.lines or not self.lines[0].startswith("ERMHDR\t"):
            raise core.Problem("Use a Primavera XER export.")
        self.tasks, self.projects, self.steps = {}, {}, set()
        self.headings = []
        table, fields = "", []
        for i, line in enumerate(self.lines):
            marker, *parts = line.rstrip("\r\n").split("\t")
            if marker == "%E":
                break
            if marker == "%T":
                table, fields = parts[0].upper() if parts else "", []
            if marker == "%F" and table in {"PROJECT", "TASK", "TASKPROC"}:
                fields = [field.lower() for field in parts]
                if len(fields) != len(set(fields)):
                    raise core.Problem(f"Duplicate columns in {table}.")
                if table == "TASK":
                    if self.headings:
                        raise core.Problem("The working copy needs one TASK table.")
                    self.headings = fields
            if marker != "%R" or table not in {"PROJECT", "TASK", "TASKPROC"}:
                continue
            if not fields or len(parts) > len(fields):
                raise core.Problem(f"Malformed {table} row on line {i + 1}.")
            row = dict(zip(fields, parts))
            if table == "PROJECT":
                self.projects[row.get("proj_id")] = row
            elif table == "TASKPROC":
                self.steps.add(row.get("task_id"))
            else:
                code = row.get("task_code", "").upper()
                if not code or not row.get("task_id") or code in self.tasks:
                    raise core.Problem("XER activities require unique codes and task IDs.")
                self.tasks[code] = (i, row)
        else:
            raise core.Problem("The XER export is missing its end marker.")
        if len(self.projects) != 1 or not self.tasks or len({r["task_id"] for _, r in self.tasks.values()}) != len(self.tasks):
            raise core.Problem("Use one XER project with unique activities.")
        project_id, self.project = next(iter(self.projects.items()))
        if not project_id or any(r.get("proj_id") != project_id for _, r in self.tasks.values()):
            raise core.Problem("The XER contains activities outside the selected project.")
        self.key = f"{project_id}:{self.project.get('proj_short_name', '')}"

    def write(self, changes):
        lines = self.lines.copy()
        for change in changes:
            i, row = self.tasks[change["activity"]]
            fields = dict(row, **change["after"])
            ending = lines[i][len(lines[i].rstrip("\r\n")):]
            lines[i] = "\t".join(["%R", *(fields.get(key, "") for key in self.headings)]) + ending
        return "".join(lines).encode(self.encoding)


def latest(db):
    return db.execute("SELECT * FROM p6_revisions ORDER BY id DESC LIMIT 1").fetchone()


def metadata(row):
    return {k: row[k] for k in row.keys() if k != "content"} if row else None


def register(db, blob, filename, actor, when, kind="uploaded", parsed=None):
    xer = parsed or Xer(blob)
    current = latest(db)
    sha = digest(blob)
    if current and xer.key != current["project_key"]:
        raise core.Problem("This XER belongs to a different P6 project. Open its own workspace.", 409)
    if current and current["digest"] == sha:
        return current["id"], False
    prior = db.execute("SELECT id FROM p6_revisions WHERE digest=?", (sha,)).fetchone()
    if prior and kind == "uploaded":
        raise core.Problem("This is an earlier working copy. Upload the current P6 export.", 409)
    number = db.execute("""INSERT INTO p6_revisions(parent,project_key,filename,digest,content,created,actor,kind)
                           VALUES(?,?,?,?,?,?,?,?)""", (current["id"] if current else None, xer.key, filename,
                                                          sha, blob, when, actor, kind)).lastrowid
    return number, True


def canonical(field, value):
    if field in {START, FINISH}:
        value = value.replace("T", " ")
        if len(value) == 10:
            return value + " 00:00:00"
        if len(value) == 16:
            return value + ":00"
        return value
    if field in {PERCENT, REMAINING} and value:
        try:
            return Decimal(value)
        except InvalidOperation:
            pass
    return value


def after_fields(task, current, cutoff, credit, allow_correction):
    def actual(day, clock, basis):
        return (f"{day} {clock}" if clock else day) if basis == "Reported" else ""

    if current.get("complete_pct_type") != "CP_Phys":
        raise core.Problem("Physical percent complete must be configured on the destination activity.")
    started = actual(task["actual_start"], task["actual_start_time"], task["actual_start_basis"])
    ended = actual(task["actual_finish"], task["actual_finish_time"], task["actual_finish_basis"])
    if not started and not current.get(START):
        raise core.Problem("Supply a reported actual start or use an existing P6 actual start.")
    proposed = {START: started or current.get(START, ""), FINISH: ended if allow_correction else ended or current.get(FINISH, "")}
    if current.get(FINISH) and not proposed[FINISH]:
        raise core.Problem("Reopening a finished activity requires a remaining-duration decision in P6.")
    if any(value[:10] > cutoff for value in proposed.values()):
        raise core.Problem("Actual dates must be within the batch cut-off.")
    if not allow_correction and any(current.get(field) and canonical(field, current[field]) != canonical(field, value)
                                    for field, value in proposed.items()):
        raise core.Problem("A reported date conflicts with an existing P6 actual.")
    progress = credit if credit is not None else task["progress"]
    if proposed[FINISH] and (progress != 100 or proposed[FINISH] < proposed[START]):
        raise core.Problem("Completion needs 100% verified progress and a finish on or after the start.")
    if progress == 100 and not proposed[FINISH]:
        raise core.Problem("100% progress needs a reported actual finish for exchange.")
    if not allow_correction and progress < core.percent(current.get(PERCENT) or 0):
        raise core.Problem("The proposed percent is below the working copy's physical progress.")
    proposed.update({STATUS: "TK_Complete" if proposed[FINISH] else "TK_Active", PERCENT: f"{progress:g}"})
    if proposed[FINISH] and REMAINING in current:
        proposed[REMAINING] = "0"
    return proposed


def preview(db, schedule, cutoff):
    revision = latest(db)
    if not revision:
        return {"revision": None, "cutoff": cutoff, "changes": [], "held": [], "token": ""}
    xer = Xer(revision["content"])
    # Reuse the baseline reader for WBS ancestry while checking the actuals against the raw XER rows.
    outline = {row["wbs"].upper(): row for _, row in exchange.p6_rows(revision["content"], {}) if row.get("wbs")}
    bindings = {row[0] for row in db.execute("SELECT wbs FROM p6_bindings WHERE revision=?", (revision["id"],))}
    previous = db.execute("SELECT changes FROM p6_batches WHERE result=?", (revision["id"],)).fetchone()
    previous_rows = {row["activity"]: {event["id"] for event in row["evidence"]}
                     for row in json.loads(previous[0])} if previous else {}
    corrections = {row["linked_wbs"] for row in db.execute("""SELECT id,linked_wbs FROM reports
        WHERE supersedes IS NOT NULL AND status='approved' AND observed<=?""", (cutoff,))
        if row["linked_wbs"] in previous_rows and row["id"] not in previous_rows[row["linked_wbs"]]}
    rules = {row[0]: row[1] for row in db.execute("SELECT wbs,units FROM credit_rules")}
    credit_evidence = {}
    for row in db.execute("""SELECT a.wbs,a.asset,a.stage,a.weight,a.report,r.reference FROM valid_asset_claims a
                             JOIN reports r ON r.id=a.report WHERE r.observed<=? ORDER BY a.id""", (cutoff,)):
        credit_evidence.setdefault(row["wbs"], []).append(dict(row))
    changes, held = [], []
    for task in schedule:
        if task["schedule_source"] != "primavera_p6" or not task["provenance"]:
            continue
        code = task["wbs"]
        _, row = xer.tasks.get(code, (None, {}))
        reference = outline.get(code)
        try:
            if not reference or not core.linkable(reference) or row.get("task_id") != task["external_uid"]:
                raise core.Problem("Activity was removed, moved outside L5/L6, or its identity changed.")
            if code not in bindings and (" ".join((reference["task"] or "").split()) != task["task"] or
                                         " ".join(reference["wbs_path"].split()) != task["wbs_path"]):
                raise core.Problem("The activity name or WBS changed. Confirm the activity on this revision.")
            if any(field not in xer.headings for field in CONTROLLED) or row["task_id"] in xer.steps:
                raise core.Problem("Use a full activity export and resolve any P6-controlled activity steps in P6.")
            claimed = credit_evidence.get(code, [])
            earned = round(sum(item["weight"] for item in claimed)/rules[code], 2) if code in rules else None
            proposed = after_fields(task, row, cutoff, earned, code in corrections)
        except core.Problem as error:
            held.append({"activity": code, "task": task["task"], "reason": str(error),
                         "confirmable": bool(reference and row.get("task_id") == task["external_uid"] and
                                             str(error).startswith("The activity name"))})
            continue
        before = {key: row.get(key, "") for key in proposed}
        if any(canonical(key, before[key]) != canonical(key, value) for key, value in proposed.items()):
            changes.append(dict(activity=code, task=task["task"], uid=row["task_id"], before=before,
                                after=proposed, evidence=task["provenance"], credit_evidence=claimed))
    token = digest(json.dumps([revision["id"], revision["digest"], cutoff, changes, held], sort_keys=True).encode())
    return dict(revision=metadata(revision), cutoff=cutoff, changes=changes, held=held, token=token)


def differences(xer, changes):
    result = []
    for change in changes:
        code = change["activity"]
        _, row = xer.tasks.get(code, (None, {}))
        if row.get("task_id") != change["uid"]:
            result.append(dict(activity=code, field="task_id", expected=change["uid"], actual=row.get("task_id", "")))
            continue
        for key, expected in change["after"].items():
            value = row.get(key, "")
            if canonical(key, value) != canonical(key, expected):
                result.append(dict(activity=code, field=key, expected=expected, actual=value))
    return result

"""Transactional SQLite storage, provenance and historical schedule projections."""
from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import sqlite3
import uuid
import zipfile
from contextlib import contextmanager
from pathlib import Path

from . import capture, core, exchange, memory, operations, pilot

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
 wbs TEXT PRIMARY KEY, task TEXT NOT NULL, team TEXT NOT NULL, zone TEXT NOT NULL,
 planned_start TEXT NOT NULL, planned_finish TEXT NOT NULL, CHECK(planned_start<=planned_finish)
);
CREATE TABLE IF NOT EXISTS imports (
 id INTEGER PRIMARY KEY, profile TEXT NOT NULL, filename TEXT NOT NULL, digest TEXT NOT NULL,
 created TEXT NOT NULL, accepted INTEGER NOT NULL DEFAULT 0, skipped INTEGER NOT NULL DEFAULT 0,
 errors TEXT NOT NULL DEFAULT '[]', UNIQUE(profile,digest)
);
CREATE TABLE IF NOT EXISTS reports (
 id INTEGER PRIMARY KEY, batch INTEGER REFERENCES imports(id), source TEXT NOT NULL, line INTEGER,
 reference TEXT NOT NULL, observed TEXT NOT NULL, activity TEXT NOT NULL, zone TEXT NOT NULL,
 wbs TEXT NOT NULL, team TEXT NOT NULL, progress REAL NOT NULL CHECK(progress BETWEEN 0 AND 100),
 started TEXT NOT NULL DEFAULT '', finished TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected')),
 linked_wbs TEXT REFERENCES tasks(wbs), reviewer TEXT, decision_note TEXT, decided TEXT, created TEXT NOT NULL,
 UNIQUE(team,reference),
 CHECK ((status='approved' AND linked_wbs IS NOT NULL) OR (status!='approved' AND linked_wbs IS NULL))
);
CREATE INDEX IF NOT EXISTS reports_status ON reports(status,id);
CREATE TABLE IF NOT EXISTS audit (
 id INTEGER PRIMARY KEY, created TEXT NOT NULL, action TEXT NOT NULL, actor TEXT NOT NULL,
 report_id INTEGER REFERENCES reports(id), batch INTEGER REFERENCES imports(id), detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workspace (id INTEGER PRIMARY KEY CHECK(id=1), project_id TEXT NOT NULL, name TEXT NOT NULL);
"""
ADDED_COLUMNS = {
    "tasks": {"wbs_path": "TEXT NOT NULL DEFAULT ''", "level": "INTEGER",
              "schedule_source": "TEXT NOT NULL DEFAULT 'spreadsheet'", "external_uid": "TEXT NOT NULL DEFAULT ''"},
    "imports": {"auto_applied": "INTEGER NOT NULL DEFAULT 0"},
    "reports": {"observed_time": "TEXT NOT NULL DEFAULT ''", "started_time": "TEXT NOT NULL DEFAULT ''",
                "finished_time": "TEXT NOT NULL DEFAULT ''", "event": "TEXT NOT NULL DEFAULT 'progress'",
                "delay_reason": "TEXT NOT NULL DEFAULT ''", "quantity": "REAL", "unit": "TEXT NOT NULL DEFAULT ''",
                "source_text": "TEXT NOT NULL DEFAULT ''", "capture_method": "TEXT NOT NULL DEFAULT ''",
                "confidence": "INTEGER", "decision_mode": "TEXT", "match_tag": "TEXT",
                "match_reasons": "TEXT NOT NULL DEFAULT '[]'", "applied_seq": "INTEGER",
                "review_reason": "TEXT NOT NULL DEFAULT ''", "supersedes": "INTEGER REFERENCES reports(id)",
                "crew_hours": "REAL", "work_condition": "TEXT NOT NULL DEFAULT ''"},
}
ACTIVE = "NOT EXISTS(SELECT 1 FROM reports newer WHERE newer.supersedes=r.id AND newer.status='approved')"


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class Store:
    def __init__(self, path, project=None, history_path=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.history_path = Path(history_path) if history_path else self.path.parent / "execution-history.sqlite3"
        db = sqlite3.connect(self.path, timeout=10)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA + pilot.SCHEMA + operations.SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            for table, columns in ADDED_COLUMNS.items():
                existing = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
                for name, definition in columns.items():
                    if name not in existing:
                        db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
                if table == "reports" and "applied_seq" not in existing:
                    db.execute("""UPDATE reports SET decision_mode='planner', applied_seq=(
                               SELECT MAX(a.id) FROM audit a WHERE a.report_id=reports.id AND a.action='approved'
                               ) WHERE status!='pending'""")
            db.execute("DROP INDEX IF EXISTS reports_approved_per_day")
            db.execute("""CREATE INDEX IF NOT EXISTS reports_approved_timeline ON reports(linked_wbs,observed,applied_seq)
                          WHERE status='approved'""")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS reports_feed_sequence ON reports(applied_seq) WHERE applied_seq IS NOT NULL")
            label = core.text(project or self.path.stem, "Project name", 100)
            db.execute("INSERT OR IGNORE INTO workspace VALUES(1,?,?)", (uuid.uuid4().hex, label))
            if project:
                db.execute("UPDATE workspace SET name=? WHERE id=1", (label,))
            self.project_id, self.project_name = db.execute("SELECT project_id,name FROM workspace").fetchone()
            db.commit()
        finally:
            db.close()

    @contextmanager
    def connect(self, write=False):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            if write:
                db.execute("BEGIN IMMEDIATE")
            else:
                db.execute("BEGIN")
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def log(db, action, detail, actor="System", report_id=None, batch=None):
        return db.execute("INSERT INTO audit(created,action,actor,report_id,batch,detail) VALUES(?,?,?,?,?,?)",
                          (now(), action, actor, report_id, batch, json.dumps(detail, ensure_ascii=False))).lastrowid

    @staticmethod
    def _add_report(db, entry, profile, batch=None, line=None):
        cur = db.execute("""INSERT INTO reports(batch,source,line,reference,observed,activity,zone,wbs,team,
                         progress,started,finished,notes,created,observed_time,started_time,finished_time,
                         event,delay_reason,quantity,unit,source_text,capture_method,crew_hours,work_condition,supersedes)
                         VALUES(:batch,:source,:line,:reference,:observed,:activity,:zone,:wbs,:team,
                         :progress,:started,:finished,:notes,:created,:observed_time,:started_time,:finished_time,
                         :event,:delay_reason,:quantity,:unit,:source_text,:capture_method,:crew_hours,:work_condition,:supersedes)
                         ON CONFLICT(team,reference) DO NOTHING""",
                         {"source_text": "", "capture_method": profile, "supersedes": None, **entry, "batch": batch,
                          "source": profile, "line": line, "created": now()})
        return cur.lastrowid if cur.rowcount else None

    def ingest(self, profile, raw_name, blob, auto_apply=False, team="", zone=""):
        if not isinstance(profile,str) or profile not in {"schedule", "civil", "mep", "diary", "text", "scan"}:
            raise core.Problem("Unknown import format.")
        filename = core.text(str(raw_name or "").replace("\\", "/").rsplit("/", 1)[-1], "File name", 110)
        if not blob or len(blob) > core.MAX_BYTES:
            raise core.Problem("File must contain data and be no larger than 2 MB.", 413)
        digest = hashlib.sha256(blob).hexdigest()
        with self.connect() as db:
            found = db.execute("SELECT * FROM imports WHERE profile=? AND digest=?", (profile, digest)).fetchone()
            if found:
                return dict(found, errors=json.loads(found["errors"]), repeated=True)
        context = {"team": core.team(team) if team else "", "zone": core.text(zone, "Default location", 60, False)}
        if profile in {"text", "scan"}:
            rows, errors = capture.narrative(blob, filename, context, scanned=profile == "scan")
        elif profile == "diary":
            rows, errors = core.diary(blob, filename)
        elif profile == "schedule" and Path(filename).suffix.lower() in {".xer", ".xml"}:
            rows, errors = exchange.read(blob, filename, context)
        else:
            rows, errors = core.spreadsheet(blob, filename, profile)
        with self.connect(write=True) as db:
            found = db.execute("SELECT * FROM imports WHERE profile=? AND digest=?", (profile, digest)).fetchone()
            if found:
                return dict(found, errors=json.loads(found["errors"]), repeated=True)
            batch = db.execute("INSERT INTO imports(profile,filename,digest,created) VALUES(?,?,?,?)",
                               (profile, filename, digest, now())).lastrowid
            accepted = skipped = 0
            new_reports = set()
            for line, row in rows:
                if profile == "schedule":
                    prior = db.execute("SELECT * FROM tasks WHERE wbs=?", (row["wbs"],)).fetchone()
                    if prior:
                        if dict(prior) == row:
                            skipped += 1
                        else:
                            errors.append({"line": line, "reason": f'{row["wbs"]} already has a different baseline; kept original.'})
                        continue
                    db.execute("""INSERT INTO tasks(wbs,task,team,zone,planned_start,planned_finish,wbs_path,level,
                                 schedule_source,external_uid) VALUES(:wbs,:task,:team,:zone,:planned_start,
                                 :planned_finish,:wbs_path,:level,:schedule_source,:external_uid)""", row)
                else:
                    existing = db.execute("SELECT * FROM reports WHERE team=? AND reference=?",
                                          (row["team"], row["reference"])).fetchone()
                    if existing:
                        if any(existing[key] != value for key, value in row.items() if key not in {"source_text", "capture_method"}):
                            errors.append({"line": line, "reason":
                                           f'{row["reference"]} already exists under {row["team"]} with different data; kept original.'})
                        else:
                            skipped += 1
                        continue
                    new_reports.add(self._add_report(db, row, profile, batch, line))
                accepted += 1
            payload = sorted(errors, key=lambda e: e["line"])
            if profile == "schedule" and filename.lower().endswith(".xer") and accepted and not payload and not pilot.latest(db):
                try:
                    working = pilot.Xer(blob)
                except core.Problem as error:
                    self.log(db, "p6_registration_held", {"name": filename, "note": str(error)}, batch=batch)
                else:
                    pilot.register(db, blob, filename, "Baseline import", now(), parsed=working)
            applied = self._auto_apply(db, new_reports) if auto_apply is True and profile != "scan" and new_reports else 0
            db.execute("UPDATE imports SET accepted=?,skipped=?,errors=?,auto_applied=? WHERE id=?",
                       (accepted, skipped, json.dumps(payload), applied, batch))
            self.log(db, "baseline_import" if profile == "schedule" else "reports_import",
                     {"filename": filename, "profile": profile, "imported": accepted, "duplicates": skipped,
                       "invalid": len(payload), "auto_applied": applied}, batch=batch)
            row = db.execute("SELECT * FROM imports WHERE id=?", (batch,)).fetchone()
            return dict(row, errors=payload, repeated=False)

    def quick(self, data, offline=False):
        if offline and data.get("project") != self.project_id:
            raise core.Problem("This queued report belongs to another workspace.", 409)
        entry = core.report(data)
        image = operations.photo(data.get("photo"))
        with self.connect(write=True) as db:
            source = "offline" if offline else "manual"
            report_id = self._add_report(db, entry, source)
            if not report_id:
                if offline:
                    prior = db.execute("SELECT * FROM reports WHERE team=? AND reference=?", (entry["team"], entry["reference"])).fetchone()
                    stored = db.execute("SELECT mime,content FROM report_photos WHERE report=?", (prior["id"],)).fetchone()
                    if (prior["source"] == source and all(prior[key] == value for key, value in entry.items()) and
                            (tuple(stored) if stored else None) == image):
                        return prior["id"]
                raise core.Problem(f'{entry["reference"]} already exists under {entry["team"]}.', 409)
            if image:
                db.execute("INSERT INTO report_photos VALUES(?,?,?)", (report_id, *image))
            self.log(db, "report_logged", {"reference": entry["reference"], "team": entry["team"]},
                     actor="Manual entry", report_id=report_id)
            return report_id

    def agent_log(self, data):
        if data.get("project") is not None and data["project"] != self.project_id:
            raise core.Problem("This conversation belongs to another workspace.", 409)
        draft = capture.draft_data(data.get("draft"))
        if not draft.get("event"):
            raise core.Problem("Confirm the event type before saving the field log.")
        entry = core.report(draft)
        raw = data.get("transcript")
        if not isinstance(raw, str) or not raw.strip() or len(raw) > capture.MAX_TRANSCRIPT:
            raise core.Problem(f"The field conversation must contain 1 to {capture.MAX_TRANSCRIPT} characters.")
        method = "ollama" if data.get("method") == "ollama" else "rules"
        entry = dict(entry, source_text=raw, capture_method=method)
        with self.connect(write=True) as db:
            report_id = self._add_report(db, entry, "time_agent")
            if not report_id:
                previous = db.execute("SELECT * FROM reports WHERE team=? AND reference=?",
                                      (entry["team"], entry["reference"])).fetchone()
                if previous["source"] == "time_agent" and all(previous[key] == value for key, value in entry.items()):
                    return dict(id=previous["id"], status=previous["status"], wbs=previous["linked_wbs"], repeated=True)
                raise core.Problem("That reference belongs to a different report. Start a new conversation.", 409)
            self.log(db, "report_logged", {"reference": entry["reference"], "team": entry["team"], "method": method},
                     "Time agent", report_id)
            if data.get("auto_apply") is True:
                self._auto_apply(db, {report_id})
            row = db.execute("SELECT status,linked_wbs FROM reports WHERE id=?", (report_id,)).fetchone()
            return dict(id=report_id, status=row["status"], wbs=row["linked_wbs"], repeated=False)

    @staticmethod
    def _check_timeline(db, entry, wbs):
        history = sorted(db.execute(f"SELECT r.* FROM reports r WHERE linked_wbs=? AND status='approved' AND {ACTIVE}",
                                    (wbs,)), key=Store._chronology, reverse=True)
        Store._check_after(history, entry, wbs)

    @staticmethod
    def _check_after(history, entry, wbs):
        if not history:
            return
        last = history[0]
        day, clock = entry["observed"], entry["observed_time"]
        same_day = day == last["observed"]
        last_clock = next((row["observed_time"] for row in history
                           if row["observed"] == day and row["observed_time"]), "")
        if day < last["observed"] or same_day and clock and last_clock and clock <= last_clock:
            raise core.Problem(f"A later or identical observation is already approved for {wbs}. Approve reports in date order, including time.", 409)
        if same_day and entry["event"] == last["event"] == "progress" and (not clock or not last["observed_time"]):
            raise core.Problem(f"Approve date-only progress reports in date order, one per activity per day for {wbs}.", 409)
        if last["progress"] == 100:
            raise core.Problem(f"{wbs} is already complete. This observation needs review.", 409)
        if entry["progress"] < last["progress"]:
            raise core.Problem(f'Completion cannot fall below the approved {last["progress"]:g}%.', 409)

        explicit = [(row["started"], row["started_time"]) for row in history if row["started"]]
        if entry["event"] == "start" and (explicit or any(row["progress"] > 0 for row in history)):
            raise core.Problem(f"{wbs} already has start evidence. Review this additional start event.", 409)
        if entry["started"]:
            start = entry["started"], entry["started_time"]
            if any(core.after(start, other) or core.after(other, start) for other in explicit):
                raise core.Problem("Actual start conflicts with an earlier reported start.", 409)
            if any(row["progress"] > 0 and core.after(start, (row["observed"], row["observed_time"])) for row in history):
                raise core.Problem("Actual start cannot follow an earlier in-progress observation.", 409)
        if entry["finished"]:
            finish = entry["finished"], entry["finished_time"]
            if any(core.after(observed, finish) for observed in explicit):
                raise core.Problem("Actual finish cannot precede the reported start.", 409)
            if any(core.after((row["observed"], row["observed_time"]), finish) for row in history):
                raise core.Problem("Actual finish cannot precede an approved incomplete observation.", 409)

    def _save_decision(self, db, entry, wbs, reviewer, note, mode, tag, candidate):
        status = "approved" if wbs else "rejected"
        score = candidate["score"] if candidate else 0 if wbs else None
        reasons = candidate["why"] if candidate else []
        seq = self.log(db, status, {"reference": entry["reference"], "wbs": wbs, "note": note,
                       "as_reported_wbs": entry["wbs"], "observed": entry["observed"], "event": entry["event"],
                       "observed_time": entry["observed_time"], "started": entry["started"], "finished": entry["finished"],
                       "started_time": entry["started_time"], "finished_time": entry["finished_time"],
                       "progress": entry["progress"], "team": entry["team"], "source": entry["source"],
                       "line": entry["line"], "confidence": score, "match_tag": tag, "match_reasons": reasons,
                       "mode": mode, "supersedes": entry["supersedes"]}, reviewer, entry["id"], entry["batch"])
        db.execute("""UPDATE reports SET status=?,linked_wbs=?,reviewer=?,decision_note=?,decided=?,decision_mode=?,
                      confidence=?,match_tag=?,match_reasons=?,applied_seq=?,review_reason='' WHERE id=?""",
                   (status, wbs, reviewer, note, now(), mode, score, tag, json.dumps(reasons),
                    seq if wbs else None, entry["id"]))
        return {"id": entry["id"], "status": status, "wbs": wbs, "confidence": score, "decision_mode": mode}

    def _auto_apply(self, db, new_ids):
        tasks = self.tasks(db)
        blocked = set()
        applied = 0
        pending = db.execute("""SELECT * FROM reports WHERE status='pending' ORDER BY observed,
                             CASE WHEN observed_time!='' THEN observed_time
                                  WHEN event='finish' THEN '24:00:00' ELSE '' END,id""").fetchall()
        for entry in pending:
            tag, candidates = core.suggest(dict(entry), tasks)
            if entry["id"] in new_ids:
                candidate = core.automatic_candidate(entry, tag, candidates)
                reason = core.date_review_reason(entry) or "The match or actual dates need planner review."
                if candidate:
                    wbs = candidate["wbs"]
                    if wbs in blocked:
                        reason = "An earlier pending report may affect this activity. Review it first."
                    else:
                        try:
                            self._check_timeline(db, entry, wbs)
                        except core.Problem as error:
                            reason = str(error)
                        else:
                            self._save_decision(db, entry, wbs, "SiteSync", "Explicit actuals and a high-confidence match.",
                                                "automatic", tag, candidate)
                            applied += 1
                            continue
                db.execute("UPDATE reports SET review_reason=? WHERE id=?", (reason, entry["id"]))
            blocked.update(c["wbs"] for c in candidates if c["exact"] or c["same_context"] and c["score"] >= 58)
        return applied

    def decide(self, report_id, body):
        action = body.get("action")
        if action not in ("approve", "reject"):
            raise core.Problem("Choose approve or reject.")
        reviewer = core.text(body.get("reviewer"), "Reviewer name", 60)
        note = core.text(body.get("note"), "Decision note", 550, required=action == "reject")
        with self.connect(write=True) as db:
            entry = db.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()
            if not entry:
                raise core.Problem("Report not found.", 404)
            if entry["status"] != "pending":
                raise core.Problem("This report was already reviewed. Refresh the queue.", 409)
            wbs = None
            tag, candidates = self.match(db, dict(entry), self.tasks(db))
            candidate = candidates[0] if candidates else None
            if action == "approve":
                wbs = core.id_value(body.get("wbs"), "Destination WBS")
                target = db.execute("SELECT * FROM tasks WHERE wbs=?", (wbs,)).fetchone()
                if not target:
                    raise core.Problem("Choose a WBS code from the imported schedule.")
                if not core.linkable(dict(target)):
                    raise core.Problem("Choose an executable L5/L6 activity from the schedule.")
                override = (entry["wbs"] and entry["wbs"] != wbs or
                            entry["team"] != target["team"] or core.place(entry["zone"]) != core.place(target["zone"]) or
                            not candidates or wbs != candidates[0]["wbs"] or
                            tag not in {"Exact WBS", "Strong suggestion"})
                if override and not note:
                    raise core.Problem("Add a reason when confirming an uncertain match or overriding the suggested task.")
                if body.get("allow_late") is True:
                    if not note:
                        raise core.Problem("Explain why the late observation should be inserted.")
                    self._check_replay(db, entry, wbs)
                else:
                    self._check_timeline(db, entry, wbs)
                candidate = next((item for item in candidates if item["wbs"] == wbs), None)
                if body.get("save_alias") is True and entry["team"] == target["team"] and core.place(entry["zone"]) == core.place(target["zone"]) and not entry["wbs"]:
                    db.execute("""INSERT INTO report_aliases VALUES(?,?,?,?,?,?) ON CONFLICT(team,zone,phrase)
                        DO UPDATE SET wbs=excluded.wbs,reviewer=excluded.reviewer,report_id=excluded.report_id""",
                               (entry["team"], core.place(entry["zone"]), self._phrase(entry["activity"]), wbs, reviewer, report_id))
            return self._save_decision(db, entry, wbs, reviewer, note, "planner", tag, candidate)

    @staticmethod
    def _phrase(activity):
        return " ".join(activity.casefold().split())

    @staticmethod
    def _check_replay(db, entry, wbs, excluded=None):
        rows = [row for row in db.execute(f"SELECT r.* FROM reports r WHERE linked_wbs=? AND status='approved' AND {ACTIVE}",
                                         (wbs,)) if row["id"] != excluded]
        rows.append(entry)
        replay = []
        for row in sorted(rows, key=Store._chronology):
            Store._check_after(replay, row, wbs)
            replay.insert(0, row)

    @staticmethod
    def _chronology(row):
        time = row["observed_time"] or ("24:00:00" if row["event"] == "finish" else "")
        return row["observed"], time, row["applied_seq"] or row["id"], row["id"]

    def correct(self, report_id, body):
        reviewer = core.text(body.get("reviewer"), "Planner", 60)
        reason = core.text(body.get("note"), "Correction reason", 550)
        fields = body.get("fields")
        if not isinstance(fields, dict):
            raise core.Problem("Provide the corrected observation fields.")
        with self.connect(write=True) as db:
            old = db.execute(f"SELECT r.* FROM reports r WHERE id=? AND status='approved' AND {ACTIVE}", (report_id,)).fetchone()
            if not old:
                raise core.Problem("Choose the currently approved version of the report.", 409)
            destination = core.id_value(body.get("destination") or old["linked_wbs"], "Destination activity")
            target = db.execute("SELECT * FROM tasks WHERE wbs=?", (destination,)).fetchone()
            if not target or not core.linkable(dict(target)):
                raise core.Problem("Choose an executable baseline activity for the correction.")
            allowed = {"observed", "observed_time", "started", "started_time", "finished", "finished_time",
                       "event", "progress", "notes", "delay_reason", "quantity", "unit", "crew_hours", "work_condition"}
            changes = {key: value for key, value in fields.items() if key in allowed}
            replaced = {**dict(old), **changes, "reference": f"CORR-{report_id}-{uuid.uuid4().hex[:10]}"}
            entry = core.report(replaced)
            if destination == old["linked_wbs"] and all(entry[key] == old[key] for key in allowed):
                raise core.Problem("The correction must change an observation value or the linked activity.")
            replacement_id = self._add_report(db, dict(entry, supersedes=report_id, source_text=old["source_text"]),
                                              "correction", old["batch"], old["line"])
            replacement = db.execute("SELECT * FROM reports WHERE id=?", (replacement_id,)).fetchone()
            self._check_replay(db, replacement, destination, report_id)
            result = self._save_decision(db, replacement, destination, reviewer, reason, "correction", "Corrected report", None)
            db.execute("INSERT INTO report_photos SELECT ?,mime,content FROM report_photos WHERE report=?", (replacement_id, report_id))
            db.execute("""UPDATE asset_claims SET revoked=1 WHERE EXISTS(SELECT 1 FROM asset_claims c
                          WHERE c.report=? AND c.asset=asset_claims.asset AND c.wbs=asset_claims.wbs)""", (report_id,))
            return result

    def match(self, db, entry, tasks):
        tag, candidates = core.suggest(entry, tasks)
        if not entry.get("wbs") and tag != "Multiple activities":
            alias = db.execute("SELECT * FROM report_aliases WHERE team=? AND zone=? AND phrase=?",
                               (entry["team"], core.place(entry["zone"]), self._phrase(entry["activity"]))).fetchone()
            target = next((t for t in tasks if alias and t["wbs"] == alias["wbs"] and core.linkable(t)), None)
            if target:
                saved = dict(wbs=target["wbs"], task=target["task"], score=90,
                             why=["Planner-confirmed wording for this discipline and location"])
                return "Saved alias", [saved, *[c for c in candidates if c["wbs"] != target["wbs"]]][:3]
        return tag, candidates

    @staticmethod
    def tasks(db):
        return [dict(row) for row in db.execute("SELECT * FROM tasks ORDER BY wbs")]

    def overview(self, as_of="", if_revision=None):
        with self.connect() as db:
            revision = db.execute("SELECT COALESCE(MAX(id),0) FROM audit").fetchone()[0]
            if revision == if_revision:
                return {"revision": revision, "unchanged": True}
            latest = db.execute("SELECT MAX(observed) AS latest FROM reports").fetchone()[0]
            cutoff = core.date(as_of, "As-of date", False) or latest or dt.date.today().isoformat()
            result = self.schedule(db, cutoff)
            counts = {k: 0 for k in ("pending","approved","rejected")}
            counts.update({r["status"]: r["n"] for r in db.execute("SELECT status,COUNT(*) AS n FROM reports GROUP BY status")})
            return dict(as_of=cutoff, default_date=latest or cutoff, tasks=result, report_counts=counts, revision=revision,
                        project=dict(id=self.project_id, name=self.project_name),
                        dates=[r[0] for r in db.execute("SELECT DISTINCT observed FROM reports ORDER BY observed")],
                        counts=dict(tasks=len(result), completed=sum(x["progress"] == 100 for x in result),
                                    at_risk=sum(x["state"] in ("Overdue", "Behind plan") for x in result)))

    @staticmethod
    def schedule(db, cutoff):
        actuals = {}
        sql = f"""SELECT r.*,b.filename,b.digest FROM reports r LEFT JOIN imports b ON r.batch=b.id
                 WHERE r.status='approved' AND r.observed<=? AND {ACTIVE}"""
        for row in sorted(db.execute(sql, (cutoff,)), key=Store._chronology):
            actuals.setdefault(row["linked_wbs"], []).append(row)
        end = dt.date.fromisoformat(cutoff)
        items = []
        for task in Store.tasks(db):
            start, finish = [dt.date.fromisoformat(task[k]) for k in ("planned_start","planned_finish")]
            pct = round(100 * min(1, max(0, ((end-start).days+1)/((finish-start).days+1))), 1)
            history = actuals.get(task["wbs"], [])
            in_progress = [x for x in history if 0 < x["progress"] < 100]
            done = next((x for x in history if x["progress"] == 100), None)
            explicit = [(x["started"], x["started_time"], "Reported") for x in history if x["started"]]
            first = [(in_progress[0]["observed"], in_progress[0]["observed_time"], "First observed")] if in_progress else []
            evidence = explicit + first
            started, started_time, started_kind = min(evidence, key=lambda item: (item[0], item[2] != "Reported", item[1] or "~")) if evidence else ("", "", "")
            finished = (done["finished"] or done["observed"]) if done else ""
            finished_time = (done["finished_time"] if done["finished"] else done["observed_time"]) if done else ""
            elapsed = None
            if started_kind == "Reported" and started_time and done and done["finished"] and finished_time:
                begin = dt.datetime.fromisoformat(f"{started}T{started_time}")
                end_actual = dt.datetime.fromisoformat(f"{finished}T{finished_time}")
                elapsed = round((end_actual - begin).total_seconds() / 3600, 3)
            latest = history[-1] if history else None
            measured = next((row for row in reversed(history) if row["quantity"] is not None), None)
            labor = next((row["crew_hours"] for row in reversed(history) if row["crew_hours"] is not None), None)
            work_condition = next((row["work_condition"] for row in reversed(history) if row["work_condition"]), "")
            delay_reasons = {row["delay_reason"].casefold(): row["delay_reason"] for row in history if row["delay_reason"]}
            progress = latest["progress"] if latest else 0
            finish_slip = (dt.date.fromisoformat(finished) - finish).days if finished else None
            state = ("Outline context" if not core.linkable(task) else "Complete" if finished else "Overdue" if end > finish else "Not started" if end < start and progress == 0
                     else "Behind plan" if progress < pct - 10 else "On track")
            provenance = [{field: row[field] for field in ("id", "reference", "observed", "observed_time", "event",
                           "progress", "source", "filename", "digest", "line", "reviewer", "decided", "confidence",
                           "decision_mode", "started", "started_time", "finished", "finished_time", "supersedes", "created")} for row in history]
            items.append(dict(task, plan_progress=pct, progress=progress, variance=round(progress-pct,2),
                              actual_start=started, actual_start_time=started_time, actual_start_basis=started_kind,
                              actual_finish=finished, actual_finish_time=finished_time, elapsed_hours=elapsed,
                              actual_finish_basis="Reported" if done and done["finished"] else "First observed" if done else "",
                              delay_reasons=list(delay_reasons.values()), quantity=measured["quantity"] if measured else None,
                              unit=measured["unit"] if measured else "",
                              crew_hours=labor, work_condition=work_condition,
                              observed_days=(dt.date.fromisoformat(finished)-dt.date.fromisoformat(started)).days+1
                                if finished and started else None,
                              finish_slip_days=finish_slip, state=state, last_report=latest["reference"] if latest else "",
                              last_observed=latest["observed"] if latest else "", provenance=provenance,
                              confidence=latest["confidence"] if latest else None, decision_mode=latest["decision_mode"] if latest else None))
        return items

    def review(self, status="pending"):
        if status not in {"pending", "approved", "rejected", "all"}:
            raise core.Problem("Invalid review status.")
        with self.connect() as db:
            tasks = self.tasks(db)
            query = f"""SELECT r.*,b.filename,NOT ({ACTIVE}) AS superseded,
                        EXISTS(SELECT 1 FROM report_photos p WHERE p.report=r.id) AS has_photo
                        FROM reports r LEFT JOIN imports b ON r.batch=b.id"""
            rows = db.execute(query+" ORDER BY r.observed,r.id" if status == "all"
                              else query+" WHERE r.status=? ORDER BY r.observed,r.id", () if status == "all" else (status,))
            reports = []
            for r in rows:
                bucket, candidates = self.match(db, dict(r), tasks) if r["status"] == "pending" else ("Reviewed", [])
                reports.append(dict(r, tag=bucket, candidates=candidates, match_reasons=json.loads(r["match_reasons"]),
                                    clarification=core.clarification(bucket, candidates)))
            return dict(reports=reports,tasks=[t for t in tasks if core.linkable(t)])

    def imports(self):
        with self.connect() as db:
            return [dict(x, errors=json.loads(x["errors"])) for x in db.execute("SELECT * FROM imports ORDER BY id DESC")]

    def audit(self):
        with self.connect() as db:
            return [dict(x, detail=json.loads(x["detail"])) for x in db.execute("SELECT * FROM audit ORDER BY id DESC LIMIT 250")]

    def updates(self, cutoff=""):
        cutoff = core.date(cutoff,"As-of date",False) or "9999-12-31"
        with self.connect() as db:
            return self._update_rows(db, f"r.observed<=? AND {ACTIVE} ORDER BY r.observed,r.applied_seq,r.id", (cutoff,))

    def _update_rows(self, db, condition, params):
        query = """SELECT r.linked_wbs AS wbs,r.linked_wbs AS activity_id,r.wbs AS as_reported_wbs,r.reference,
                   r.id AS report_id,r.applied_seq AS event_id,r.observed,r.observed_time,r.team,r.zone,r.event,
                   r.progress,r.started,r.started_time,r.finished,r.finished_time,r.activity,r.notes,r.delay_reason,
                   r.quantity,r.unit,r.crew_hours,r.work_condition,r.supersedes,r.source,r.capture_method,b.filename,b.digest,r.line,r.reviewer,r.decision_note,
                   r.created AS received,r.decided,r.confidence,r.decision_mode,r.match_tag,r.match_reasons,t.team AS planned_team,
                   t.wbs_path,t.level,t.schedule_source,t.external_uid FROM reports r JOIN tasks t ON t.wbs=r.linked_wbs
                   LEFT JOIN imports b ON r.batch=b.id WHERE r.status='approved' AND """ + condition
        return [dict(row, project_id=self.project_id, project=self.project_name, match_reasons=json.loads(row["match_reasons"]))
                for row in db.execute(query, params)]

    def progress_feed(self, after, limit):
        with self.connect() as db:
            rows = self._update_rows(db, "r.applied_seq>? ORDER BY r.applied_seq LIMIT ?", (after, limit + 1))
        items = rows[:limit]
        return dict(events=items, next_after=items[-1]["event_id"] if items else after, has_more=len(rows) > limit)

    def p6_source(self, blob, name, actor):
        self._check_xer_upload(blob, name)
        actor = core.text(actor, "Planner", 60)
        with self.connect(write=True) as db:
            if not db.execute("SELECT 1 FROM tasks WHERE schedule_source='primavera_p6' LIMIT 1").fetchone():
                raise core.Problem("Import the baseline XER before uploading a working revision.", 409)
            if not pilot.latest(db):
                existing = {row["wbs"]: row["external_uid"] for row in self.tasks(db) if row["schedule_source"] == "primavera_p6"}
                candidate = pilot.Xer(blob)
                if not any(code in candidate.tasks and candidate.tasks[code][1]["task_id"] == uid for code, uid in existing.items()):
                    raise core.Problem("The working copy must share activity identities with the imported baseline.", 409)
            revision, created = pilot.register(db, blob, name, actor, now())
            if created:
                self.log(db, "p6_revision", {"revision": revision, "name": name, "digest": pilot.digest(blob)}, actor)
            return {"revision": pilot.metadata(pilot.latest(db)), "repeated": not created}

    @staticmethod
    def _check_xer_upload(blob, name):
        if not isinstance(name, str) or not name.lower().endswith(".xer") or not 0 < len(blob) <= core.MAX_BYTES:
            raise core.Problem("Choose an XER file of at most 2 MB.")
        core.text(name, "XER filename", 110)

    def p6_confirm(self, body):
        code = core.id_value(body.get("activity"), "Activity ID")
        actor = core.text(body.get("planner"), "Planner", 60)
        reason = core.text(body.get("reason"), "Revision mapping reason", 550)
        with self.connect(write=True) as db:
            current = pilot.latest(db)
            target = db.execute("SELECT * FROM tasks WHERE wbs=? AND schedule_source='primavera_p6'", (code,)).fetchone()
            if not current or current["id"] != body.get("revision") or not target:
                raise core.Problem("Refresh the working copy and choose one of its activities.", 409)
            _, row = pilot.Xer(current["content"]).tasks.get(code, (None, {}))
            if row.get("task_id") != target["external_uid"]:
                raise core.Problem("The destination needs the same stable task ID.", 409)
            db.execute("INSERT OR REPLACE INTO p6_bindings VALUES(?,?,?,?)", (current["id"], code, actor, reason))
            self.log(db, "p6_mapping", {"revision": current["id"], "wbs": code, "note": reason}, actor)
            return {"activity": code, "revision": current["id"]}

    def p6_preview(self, cutoff=""):
        with self.connect() as db:
            cutoff = self._p6_cutoff(db, cutoff)
            proposal = pilot.preview(db, self.schedule(db, cutoff), cutoff)
            proposal["batches"] = [dict(r) for r in db.execute("""SELECT b.id,b.source,b.result,b.cutoff,b.planner,b.created,
                (SELECT CASE WHEN v.differences='[]' THEN 'matched' ELSE 'differences' END FROM p6_readbacks v
                 WHERE v.batch=b.id ORDER BY v.id DESC LIMIT 1) AS readback FROM p6_batches b ORDER BY b.id DESC LIMIT 20""")]
            return proposal

    @staticmethod
    def _p6_cutoff(db, cutoff):
        return (core.date(cutoff, "P6 reporting cut-off", False) or db.execute("SELECT MAX(observed) FROM reports").fetchone()[0]
                or dt.date.today().isoformat())

    def p6_publish(self, body):
        planner = core.text(body.get("planner"), "Planner", 60)
        cutoff = core.date(body.get("cutoff"), "P6 reporting cut-off")
        token = core.text(body.get("token"), "Preview token", 64)
        with self.connect(write=True) as db:
            existing = db.execute("SELECT id,result FROM p6_batches WHERE token=?", (token,)).fetchone()
            if existing:
                return dict(existing, repeated=True)
            proposed = pilot.preview(db, self.schedule(db, cutoff), cutoff)
            if not proposed["changes"] or proposed["token"] != token:
                raise core.Problem("The preview changed. Review the latest revision and approved evidence before publishing.", 409)
            current = pilot.latest(db)
            copy = pilot.Xer(current["content"]).write(proposed["changes"])
            saved = pilot.Xer(copy)
            if pilot.differences(saved, proposed["changes"]):
                raise core.Problem("The generated XER did not pass its activity value check.", 500)
            when = now()
            output, _ = pilot.register(db, copy, f"sitesync-r{current['id']}-actuals.xer", planner, when, "published", saved)
            # Carry confirmed rename mappings across this file-only update.
            db.execute("INSERT INTO p6_bindings SELECT ?,wbs,actor,reason FROM p6_bindings WHERE revision=?", (output, current["id"]))
            batch = db.execute("INSERT INTO p6_batches(source,result,token,cutoff,planner,created,changes) VALUES(?,?,?,?,?,?,?)",
                               (current["id"], output, token, cutoff, planner, when, json.dumps(proposed["changes"]))).lastrowid
            self.log(db, "p6_batch", {"batch": batch, "source_revision": current["id"], "result_revision": output,
                                      "activities": [row["activity"] for row in proposed["changes"]]}, planner)
            return {"id": batch, "result": output, "repeated": False}

    def p6_download(self, batch):
        with self.connect() as db:
            row = db.execute("SELECT r.content FROM p6_revisions r JOIN p6_batches b ON b.result=r.id WHERE b.id=?", (batch,)).fetchone()
            if not row:
                raise core.Problem("P6 batch not found.", 404)
            return row[0]

    def p6_evidence(self, batch):
        output = io.BytesIO()
        with self.connect() as db, zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            row = db.execute("""SELECT b.*,r.content,r.digest,r.project_key FROM p6_batches b
                               JOIN p6_revisions r ON r.id=b.result WHERE b.id=?""", (batch,)).fetchone()
            if not row:
                raise core.Problem("P6 batch not found.", 404)
            changes = json.loads(row["changes"])
            evidence = []
            ids = {item["id"] for change in changes for item in change["evidence"]}
            for report_id in sorted(ids):
                item = dict(db.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone())
                photo = db.execute("SELECT mime,content FROM report_photos WHERE report=?", (report_id,)).fetchone()
                if photo:
                    photo_name = f"evidence/report-{report_id}.{'png' if photo['mime']=='image/png' else 'jpg'}"
                    archive.writestr(photo_name, photo["content"])
                    item.update(photo=photo_name, photo_sha256=pilot.digest(photo["content"]))
                evidence.append(item)
            archive.writestr("working-schedule.xer", row["content"])
            reports = json.dumps(evidence, ensure_ascii=False, indent=2).encode("utf-8")
            archive.writestr("approved-evidence.json", reports)
            manifest = {key: row[key] for key in ("id", "source", "result", "cutoff", "planner", "created", "digest", "project_key")}
            manifest["changes"] = changes
            manifest["evidence_sha256"] = pilot.digest(reports)
            manifest["readbacks"] = [dict(r) for r in db.execute("SELECT * FROM p6_readbacks WHERE batch=? ORDER BY id", (batch,))]
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        return output.getvalue()

    def report_photo(self, report_id):
        with self.connect() as db:
            row = db.execute("SELECT mime,content FROM report_photos WHERE report=?", (report_id,)).fetchone()
            if not row:
                raise core.Problem("Evidence photo not found.", 404)
            return tuple(row)

    def p6_verify(self, batch, blob, name):
        self._check_xer_upload(blob, name)
        parsed = pilot.Xer(blob)
        with self.connect(write=True) as db:
            row = db.execute("""SELECT b.changes,r.project_key FROM p6_batches b JOIN p6_revisions r ON r.id=b.result
                                WHERE b.id=?""", (batch,)).fetchone()
            if not row:
                raise core.Problem("P6 batch not found.", 404)
            if row["project_key"] != parsed.key:
                raise core.Problem("Read-back XER belongs to another project.", 409)
            changes = json.loads(row["changes"])
            differences = pilot.differences(parsed, changes)
            sha = pilot.digest(blob)
            last = db.execute("SELECT digest FROM p6_readbacks WHERE batch=? ORDER BY id DESC LIMIT 1", (batch,)).fetchone()
            if not last or last["digest"] != sha:
                db.execute("INSERT INTO p6_readbacks(batch,digest,filename,created,differences) VALUES(?,?,?,?,?)",
                           (batch, sha, name, now(), json.dumps(differences)))
                self.log(db, "p6_readback", {"batch": batch, "digest": sha, "differences": differences})
            return dict(batch=batch, verified=not differences, activities=len(changes), differences=differences)

    def field_operations(self):
        with self.connect() as db:
            return dict(credits=operations.credits(db), blockers=operations.blockers(db),
                        tasks=[t for t in self.tasks(db) if core.linkable(t)],
                        evidence=[dict(r) for r in db.execute(f"""SELECT r.id,r.linked_wbs,r.reference,r.observed FROM reports r
                            WHERE r.status='approved' AND {ACTIVE} ORDER BY r.observed DESC,id DESC""")])

    def field_action(self, action, body):
        actor = core.text(body.get("reviewer"), "Planner", 60)
        with self.connect(write=True) as db:
            if action == "rules":
                result = operations.rules(db, body)
            elif action == "claim":
                result = operations.claim(db, body, actor, now())
            else:
                result = operations.assign(db, body)
            if not result.get("repeated"):
                self.log(db, action, result, actor)
            return result

    def execution_history(self, team="", search="", project=""):
        current = memory.records(self.overview()["tasks"], self.project_name, self.project_id)
        return memory.query(self.history_path, current, self.project_id, team, search, project)

    def archive_history(self):
        current = memory.records(self.overview()["tasks"], self.project_name, self.project_id)
        return dict(archived=memory.archive(self.history_path, current, now()), completed=len(current))

    def sample(self):
        plan = (("schedule","baseline.csv"),("civil","civil_daily.csv"),("mep","mep_weekly.csv"),("diary","supervisor_diary.txt"))
        return [self.ingest(p,f,(ROOT/"samples"/f).read_bytes()) for p,f in plan]

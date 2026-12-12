"""Completed-activity records shared explicitly between local project workspaces."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from statistics import median

from . import core

SCHEMA = """
CREATE TABLE IF NOT EXISTS completed_activities (
 project_id TEXT NOT NULL, project TEXT NOT NULL, wbs TEXT NOT NULL, wbs_path TEXT NOT NULL,
 level INTEGER, task TEXT NOT NULL, team TEXT NOT NULL, zone TEXT NOT NULL,
 schedule_source TEXT NOT NULL, external_uid TEXT NOT NULL,
 planned_start TEXT NOT NULL, planned_finish TEXT NOT NULL, planned_days INTEGER NOT NULL,
 actual_start TEXT NOT NULL, actual_start_time TEXT NOT NULL, actual_start_basis TEXT NOT NULL,
 actual_finish TEXT NOT NULL, actual_finish_time TEXT NOT NULL, actual_finish_basis TEXT NOT NULL,
 observed_days INTEGER, elapsed_hours REAL, finish_slip_days INTEGER NOT NULL,
 delay_reasons TEXT NOT NULL, quantity REAL, unit TEXT NOT NULL, quantity_per_day REAL,
 last_report TEXT NOT NULL, observations INTEGER NOT NULL, archived_at TEXT NOT NULL,
 crew_hours REAL, work_condition TEXT NOT NULL DEFAULT '',
 PRIMARY KEY(project_id, wbs)
);
CREATE INDEX IF NOT EXISTS completed_activities_team ON completed_activities(team, actual_finish);
"""
COLUMNS = ("project_id", "project", "wbs", "wbs_path", "level", "task", "team", "zone", "schedule_source",
           "external_uid", "planned_start", "planned_finish", "planned_days", "actual_start", "actual_start_time",
           "actual_start_basis", "actual_finish", "actual_finish_time", "actual_finish_basis", "observed_days",
           "elapsed_hours", "finish_slip_days", "delay_reasons", "quantity", "unit", "quantity_per_day",
           "last_report", "observations", "archived_at", "crew_hours", "work_condition")


def records(tasks, project, project_id):
    rows = []
    for task in tasks:
        if not task["actual_finish"]:
            continue
        start, finish = map(dt.date.fromisoformat, (task["planned_start"], task["planned_finish"]))
        days = task["observed_days"]
        quantity = task["quantity"]
        row = {**task, "project": project, "project_id": project_id, "planned_days": (finish - start).days + 1,
               "archived_at": "", "observations": len(task["provenance"]),
               "quantity_per_day": round(quantity / days, 2) if days and quantity is not None else None}
        rows.append({key: row[key] for key in COLUMNS})
    return rows


def archive(path, rows, timestamp):
    if not rows:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = ",".join(COLUMNS)
    values = ",".join(f":{name}" for name in COLUMNS)
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.executescript(SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        available = {row[1] for row in db.execute("PRAGMA table_info(completed_activities)")}
        if "crew_hours" not in available:
            db.execute("ALTER TABLE completed_activities ADD COLUMN crew_hours REAL")
        if "work_condition" not in available:
            db.execute("ALTER TABLE completed_activities ADD COLUMN work_condition TEXT NOT NULL DEFAULT ''")
        changes = db.total_changes
        saved = [key for key in COLUMNS if key not in {"project_id", "wbs"}]
        assignments = ",".join(f"{key}=excluded.{key}" for key in saved)
        changed = " OR ".join(f"{key} IS NOT excluded.{key}" for key in saved if key != "archived_at")
        db.executemany(f"""INSERT INTO completed_activities({columns}) VALUES({values})
                        ON CONFLICT(project_id,wbs) DO UPDATE SET {assignments} WHERE {changed}""",
                       (dict(row, delay_reasons=json.dumps(row["delay_reasons"], ensure_ascii=False),
                             archived_at=timestamp) for row in rows))
        return db.total_changes - changes


def query(path, current, project_id, team="", search="", project=""):
    discipline = core.team(team) if team and team != "Unassigned" else team
    project = core.text(project, "Project filter", 100, False)
    search = core.text(search, "History search", 120, False).casefold()
    archived = []
    if path.is_file():
        try:
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)) as db:
                db.row_factory = sqlite3.Row
                archived = [dict({"crew_hours": None, "work_condition": ""} | dict(row), delay_reasons=json.loads(row["delay_reasons"])) for row in db.execute(
                    "SELECT * FROM completed_activities WHERE project_id!=?", (project_id,))]
        except sqlite3.OperationalError as error:
            if "no such table" not in str(error):
                raise
    all_rows = current + archived
    projects = sorted({(row["project_id"], row["project"]) for row in all_rows}, key=lambda item: (item[1].casefold(), item[0]))
    rows = [row for row in all_rows if (not discipline or row["team"] == discipline)
            and (not project or row["project_id"] == project)
            and search in " ".join((row["wbs"], row["wbs_path"], row["task"], row["zone"],
                                   row["project"], *row["delay_reasons"])).casefold()]
    rows.sort(key=lambda row: (row["actual_finish"], row["project"], row["wbs"]), reverse=True)
    by_team, delays = defaultdict(list), defaultdict(list)
    for row in rows:
        by_team[row["team"]].append(row)
        for reason in row["delay_reasons"]:
            delays[reason.casefold()].append(reason)
    return {"rows": rows, "projects": [dict(id=uid, name=name) for uid, name in projects],
            "disciplines": sorted({row["team"] for row in all_rows}),
            "delays": [dict(reason=values[0], count=len(values)) for values in sorted(delays.values(), key=lambda v: (-len(v), v[0].casefold()))],
            "summary": [summarize(name, items) for name, items in sorted(by_team.items())]}


def summarize(discipline, rows):
    known = [row for row in rows if row["observed_days"] is not None]
    return dict(team=discipline, completed=len(rows), duration_samples=len(known),
                median_planned_days=median([row["planned_days"] for row in known]) if known else None,
                median_actual_days=median([row["observed_days"] for row in known]) if known else None,
                finished_late=sum(row["finish_slip_days"] > 0 for row in rows))

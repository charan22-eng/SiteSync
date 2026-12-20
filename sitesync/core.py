"""Pure normalization, matching, validation and spreadsheet helpers."""
from __future__ import annotations

import csv
import datetime as dt
import io
import math
import re
import zipfile
from pathlib import PurePath

MAX_BYTES = 2_000_000
MAX_ROWS = 2_000
MAX_COLS = 35
TEAMS = ("Civil", "Piping", "Static Equipment", "Rotating Equipment", "Electrical", "Instrumentation", "HSE", "Mechanical")
TEAM_NAMES = {name.casefold(): name for name in TEAMS} | {
    "civ": "Civil", "mech": "Mechanical", "pipe": "Piping", "pip": "Piping",
    "elec": "Electrical", "ele": "Electrical", "e&i": "Instrumentation", "inst": "Instrumentation",
    "static": "Static Equipment", "rotating": "Rotating Equipment", "safety": "HSE",
}
EVENTS = ("start", "progress", "finish")
REPORT_FIELDS = {
    "event": ("event", "event type"), "delay_reason": ("delay reason", "delay cause"),
    "quantity": ("quantity", "completed quantity"), "unit": ("unit", "quantity unit"),
    "observed_time": ("report time", "observation time"),
    "started_time": ("actual start time",), "finished_time": ("actual finish time", "actual end time"),
    "crew_hours": ("crew hours", "cumulative crew hours"), "work_condition": ("work condition", "conditions"),
}
SCHEMAS = {
    "schedule": {
        "wbs": ("activity id", "task id"),
        "wbs_path": ("wbs path", "wbs", "wbs code", "outline number"),
        "level": ("level", "activity level", "outline level"),
        "task": ("task", "task name", "activity name", "activity"),
        "team": ("team", "discipline"),
        "zone": ("zone", "area", "location"),
        "planned_start": ("planned start", "baseline start", "start"),
        "planned_finish": ("planned finish", "baseline finish", "finish"),
    },
    "civil": {
        **REPORT_FIELDS,
        "reference": ("entry id", "report id", "reference"),
        "observed": ("work date", "report date", "date"),
        "wbs": ("wbs code", "activity id", "wbs"),
        "activity": ("activity", "task"),
        "zone": ("zone", "area", "location"),
        "progress": ("completion %", "progress", "percent complete"),
        "notes": ("remarks", "notes"),
        "started": ("actual start",),
        "finished": ("actual finish", "actual end"),
    },
    "mep": {
        **REPORT_FIELDS,
        "reference": ("ticket", "report id", "reference"),
        "observed": ("date", "report date"),
        "wbs": ("link id", "activity id", "wbs"),
        "activity": ("package", "activity", "task"),
        "zone": ("location", "zone", "area"),
        "team": ("discipline", "team"),
        "progress": ("pct complete", "progress", "percent complete"),
        "notes": ("notes", "remarks"),
        "started": ("actual start",),
        "finished": ("actual finish", "actual end"),
    },
}
REQUIRED = {"schedule": {"wbs", "task", "team", "zone", "planned_start", "planned_finish"},
            "civil": {"reference", "observed", "activity", "zone"},
            "mep": {"reference", "observed", "activity", "zone", "team"}}


class Problem(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def text(value, field, limit=160, required=True):
    if value is None:
        value = ""
    if not isinstance(value, (str, int, float)):
        raise Problem(f"{field} must be text.")
    cleaned = " ".join(str(value).split())
    if not cleaned and required:
        raise Problem(f"{field} is required.")
    if len(cleaned) > limit:
        raise Problem(f"{field} must be at most {limit} characters.")
    return cleaned


def date(value, field, required=True):
    if isinstance(value, dt.datetime):
        value = value.date()
    if isinstance(value, dt.date):
        value = value.isoformat()
    value = text(value, field, required=required)
    if not value:
        return ""
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError
        return dt.date.fromisoformat(value).isoformat()
    except ValueError:
        raise Problem(f"{field} must be a valid YYYY-MM-DD date.") from None


def team(value):
    v = text(value, "Discipline", limit=30).casefold()
    if v not in TEAM_NAMES:
        raise Problem("Choose a supported discipline: " + ", ".join(TEAMS) + ".")
    return TEAM_NAMES[v]


def stamp(value, clock, label, required=False):
    if isinstance(value, dt.datetime):
        value = value.isoformat(timespec="seconds")
    if isinstance(value, dt.date):
        value = value.isoformat()
    value = text(value, label, 40, required=required)
    day, _, embedded = value.replace("T", " ", 1).partition(" ")
    day = date(day, label, required)
    if isinstance(clock, dt.time):
        clock = clock.isoformat(timespec="seconds")
    clock = text(clock, f"{label} time", 12, required=False)
    if embedded and clock:
        raise Problem(f"Supply {label.lower()} time once.")
    clock = embedded or clock
    if clock:
        if not day or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?", clock):
            raise Problem(f"{label} time needs a date and a site-local HH:MM or HH:MM:SS time.")
        clock = dt.time.fromisoformat(clock).isoformat()
    return day, clock


def after(first, second):
    """Compare dates, using clock times only when both sources actually report one."""
    day, clock = first
    other_day, other_clock = second
    return day > other_day or bool(day == other_day and clock and other_clock and clock > other_clock)


def id_value(value, label, optional=False):
    v = text(value, label, 45, required=not optional).upper()
    if v and not re.fullmatch(r"[A-Z0-9][A-Z0-9_.-]*", v):
        raise Problem(f"{label} can contain letters, numbers, periods, underscores, and hyphens.")
    return v


def percent(value):
    if isinstance(value, bool):
        raise Problem("Completion must be 0 to 100.")
    try:
        p = float(str(value).strip().removesuffix("%").strip())
        if not math.isfinite(p) or not 0 <= p <= 100:
            raise ValueError
        return round(p, 2)
    except (ValueError, TypeError):
        raise Problem("Completion must be a number from 0 to 100.") from None


def report(data, assumed_team=None):
    ref = id_value(data.get("reference"), "Report reference")
    event = text(data.get("event"), "Event type", 15, False).lower() or "progress"
    if event not in EVENTS:
        raise Problem("Event type must be start, progress, or finish.")
    observed, observed_time = stamp(data.get("observed"), data.get("observed_time"), "Report date", True)
    started, started_time = stamp(data.get("started"), data.get("started_time"), "Actual start")
    finished, finished_time = stamp(data.get("finished"), data.get("finished_time"), "Actual finish")
    if event == "start" and not started:
        started, started_time = observed, observed_time
    if event == "finish" and not finished:
        finished, finished_time = observed, observed_time
    value = data.get("progress")
    if value in (None, "") and event != "progress":
        value = 100 if event == "finish" else 0
    progress = percent(value)
    if after((started, started_time), (observed, observed_time)) or after((finished, finished_time), (observed, observed_time)):
        raise Problem("An actual start/finish cannot be after the report date.")
    if started and finished and after((started, started_time), (finished, finished_time)):
        raise Problem("Actual start must not be after actual finish.")
    if finished and progress != 100:
        raise Problem("An explicit actual finish requires 100% completion.")
    if event == "start" and progress == 100:
        raise Problem("Record completed work as a finish event.")
    if started and progress == 0 and event != "start":
        raise Problem("An explicit actual start requires progress greater than zero.")
    quantity = data.get("quantity")
    unit = text(data.get("unit"), "Quantity unit", 25, False).casefold()
    if quantity not in (None, ""):
        try:
            if isinstance(quantity, bool) or not 0 <= float(quantity) <= 1_000_000_000:
                raise ValueError
            quantity = float(quantity)
        except (TypeError, ValueError):
            raise Problem("Completed quantity needs a nonnegative number.") from None
    else:
        quantity = None
    if (quantity is not None) != bool(unit):
        raise Problem("Provide both the cumulative completed quantity and its unit.")
    hours = data.get("crew_hours")
    if hours not in (None, ""):
        try:
            hours = float(hours)
            if not 0 <= hours <= 1_000_000_000:
                raise ValueError
        except (ValueError, TypeError):
            raise Problem("Use a nonnegative number for cumulative crew-hours.") from None
    else:
        hours = None
    return dict(reference=ref, observed=observed, activity=text(data.get("activity"), "Activity"),
                zone=text(data.get("zone"), "Location", 60),
                wbs=id_value(data.get("wbs"), "WBS code", True), team=assumed_team or team(data.get("team")),
                progress=progress, started=started, finished=finished,
                observed_time=observed_time, started_time=started_time, finished_time=finished_time,
                event=event, delay_reason=text(data.get("delay_reason"), "Delay reason", 100, False),
                quantity=quantity, unit=unit, crew_hours=hours,
                work_condition=text(data.get("work_condition"), "Work condition", 100, False),
                notes=text(data.get("notes"), "Notes", 550, False))


def task(data):
    start = date(data.get("planned_start"), "Planned start")
    finish = date(data.get("planned_finish"), "Planned finish")
    if finish < start:
        raise Problem("Planned finish must not be before planned start.")
    level = text(data.get("level"), "Activity level", 4, False).upper().removeprefix("L")
    if level and not re.fullmatch(r"[1-9]\d?", level):
        raise Problem("Activity level must be L1 through L99.")
    discipline = data.get("team")
    location = data.get("zone")
    source = data.get("schedule_source", "spreadsheet")
    return dict(wbs=id_value(data.get("wbs"), "Activity ID"), task=text(data.get("task"), "Task"),
                team=team(discipline) if discipline or source == "spreadsheet" else "Unassigned",
                zone=text(location, "Location", 60, required=source == "spreadsheet"),
                planned_start=start, planned_finish=finish, wbs_path=text(data.get("wbs_path"), "WBS path", 200, False),
                level=int(level) if level else None, schedule_source=source,
                external_uid=text(data.get("external_uid"), "Task UID", 80, False))


def linkable(task):
    return task.get("level") in (None, 5, 6)


def header(value):
    return re.sub(r"[\s_-]+", " ", str(value or "").strip().casefold())


def csv_rows(blob):
    try:
        source = io.StringIO(blob.decode("utf-8-sig"), newline="")
        reader = csv.reader(source, strict=True)
        for row in reader:
            yield reader.line_num, row
    except UnicodeDecodeError:
        raise Problem("Use UTF-8 CSV (in Excel choose CSV UTF-8).") from None
    except csv.Error as e:
        raise Problem(f"Invalid CSV: {e}.") from None


def xlsx_rows(blob):
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise Problem("XLSX support is optional. Install requirements-xlsx.txt, or save the sheet as CSV UTF-8.", 415) from None
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            entries = archive.infolist()
            if len(entries) > 160 or sum(x.file_size for x in entries) > 18_000_000:
                raise Problem("The expanded Excel workbook is too large; use a smaller first sheet.")
            for entry in entries:
                if entry.filename.lower().endswith((".xml", ".rels")):
                    markup = archive.read(entry).replace(b"\x00", b"").upper()
                    if b"<!DOCTYPE" in markup or b"<!ENTITY" in markup:
                        raise Problem("XML declarations defining entities are not accepted in workbook uploads.")
        book = load_workbook(io.BytesIO(blob), read_only=True, data_only=False, keep_links=False)
        try:
            if not book.worksheets:
                raise Problem("The workbook has no worksheets.")
            sheet = book.worksheets[0]
            if (sheet.max_column or 0) > MAX_COLS or (sheet.max_row or 0) > MAX_ROWS + 1:
                raise Problem(f"Excel first sheet must be at most {MAX_ROWS} data rows by {MAX_COLS} columns.")
            for i, cells in enumerate(sheet.iter_rows(max_row=min(sheet.max_row or MAX_ROWS+1, MAX_ROWS+1),
                                                       max_col=min(sheet.max_column or MAX_COLS, MAX_COLS)), 1):
                values = []
                for cell in cells:
                    if cell.data_type == "f":
                        raise Problem(f"Row {i}: replace Excel formulas with values before importing.")
                    value = cell.value
                    if isinstance(value, (int, float)) and isinstance(cell.number_format, str) and "%" in cell.number_format:
                        value = round(value * 100, 6)
                    if isinstance(value, dt.datetime) and not re.search(r"[hs]", cell.number_format or "", re.I):
                        value = value.date()
                    values.append(value)
                yield i, values
        finally:
            book.close()
    except Problem:
        raise
    except Exception:
        raise Problem("Could not read this .xlsx workbook. Save its first sheet as CSV UTF-8 and retry.") from None


def spreadsheet(blob, filename, profile):
    suffix = PurePath(filename.lower()).suffix
    if suffix not in {".csv", ".xlsx"}:
        raise Problem("Choose a .csv or .xlsx file.", 415)
    source = iter(csv_rows(blob) if suffix == ".csv" else xlsx_rows(blob))
    try:
        _, headings = next(source)
    except StopIteration:
        raise Problem("The file is empty.") from None
    if len(headings) > MAX_COLS:
        raise Problem(f"At most {MAX_COLS} columns are supported.")
    normalized = [header(x) for x in headings]
    seen = [x for x in normalized if x]
    if len(seen) != len(set(seen)):
        raise Problem("The header contains duplicate column names.")
    positions = {}
    for column, aliases in SCHEMAS[profile].items():
        hits = [i for i, label in enumerate(normalized) if label in aliases]
        if len(hits) > 1:
            raise Problem(f"Too many columns match {column.replace('_', ' ')}.")
        if hits:
            positions[column] = hits[0]
    if profile == "schedule" and "wbs" not in positions and "wbs_path" in positions:
        positions["wbs"] = positions.pop("wbs_path")  # Legacy sheets use WBS as the activity identifier.
    missing = sorted(REQUIRED[profile] - positions.keys())
    if profile != "schedule" and not {"progress", "event"} & positions.keys():
        missing.append("progress")
    if missing:
        names = [SCHEMAS[profile][x][0] for x in missing]
        raise Problem("Missing required columns: " + ", ".join(names) + ".")
    rows, errors = [], []
    for number, row in source:
        if number > MAX_ROWS+1:
            raise Problem(f"At most {MAX_ROWS} data rows per file.")
        if not any(v is not None and str(v).strip() for v in row):
            continue
        if len(row) > len(headings):
            errors.append({"line": number, "reason": "More values than header columns."})
            continue
        values = {col: row[n] if n < len(row) else "" for col, n in positions.items()}
        try:
            item = task(values) if profile == "schedule" else report(values, "Civil" if profile == "civil" else None)
            rows.append((number, item))
        except Problem as e:
            errors.append({"line": number, "reason": str(e)})
    return rows, errors


def diary(blob, filename):
    if PurePath(filename.lower()).suffix != ".txt":
        raise Problem("Choose a UTF-8 .txt diary.", 415)
    try:
        raw = blob.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise Problem("The diary must be UTF-8 text.") from None
    allowed = {"reference", "observed", "team", "zone", "wbs", "progress", "started", "finished", *REPORT_FIELDS}
    rows, errors = [], []
    lines = raw.splitlines()
    if len(lines) > 250_000:
        raise Problem("The diary contains too many lines.")
    blocks = {}
    start = None
    for n, line in enumerate(lines, 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line == "---":
            start = None
            continue
        if start is None:
            start = n
            blocks[n] = []
            if len(blocks) > MAX_ROWS:
                raise Problem(f"At most {MAX_ROWS} diary entries per file.")
        blocks[start].append(line)
    for n, lines in blocks.items():
        fields, narrative = {}, []
        try:
            for line in lines:
                key, sep, val = line.partition(":")
                key = key.strip().casefold().replace(" ", "_")
                if sep and key in allowed:
                    if key in fields:
                        raise Problem(f"Duplicate diary field: {key}.")
                    fields[key] = val.strip()
                elif sep and key == "work":
                    narrative.append(val.strip())
                else:
                    narrative.append(line)
            fields["activity"] = narrative[0] if narrative else ""
            fields["notes"] = " ".join(narrative[1:])
            rows.append((n, dict(report(fields), source_text="\n".join(lines), capture_method="diary")))
        except Problem as e:
            errors.append({"line": n, "reason": str(e)})
    return rows, errors


SYNONYMS = {
    "erected": "erect", "erection": "erect", "installed": "install", "installation": "install",
    "installing": "install", "laid": "lay", "laying": "lay", "pulled": "pull",
    "pulling": "pull", "cabling": "cable", "trays": "tray", "concreted": "concrete",
    "concreting": "concrete", "poured": "pour", "casting": "pour", "cast": "pour",
    "footings": "footing", "foundations": "foundation", "trenches": "trench",
    "pipes": "pipe", "piping": "pipe", "spool": "pipe", "spools": "pipe",
    "routing": "route", "welding": "weld", "welded": "weld", "tested": "test",
    "testing": "test", "calibration": "calibrate", "calibrated": "calibrate",
    "instruments": "instrument", "excavated": "excavate", "excavation": "excavate",
    "anchors": "anchor", "bolts": "bolt", "supports": "support", "panelboard": "panel",
    "backfilled": "backfill", "backfilling": "backfill", "earthfill": "backfill",
    "erecting": "erect", "excavating": "excavate", "pouring": "pour", "calibrating": "calibrate",
    "pressurizing": "pressure", "commissioning": "commission",
}
STOP = {"a", "an", "at", "for", "the", "of", "in", "and", "on", "with", "work", "done", "to"}


# Normalize complete field terms only. Keep the original report for review.
FIELD_TERMS = {
    "उत्तर": "north", "दक्षिण": "south", "खाई": "trench", "खुदाई": "excavation",
    "नींव": "foundation", "कंक्रीट": "concrete", "एंकर": "anchor", "बोल्ट": "bolt",
    "कूलिंग": "cooling", "पाइप": "pipe", "लाइन": "line", "वेल्डिंग": "welding",
    "लेवल": "level", "मंजिल": "level", "मंज़िल": "level", "ट्रे": "tray",
    "कंट्रोल": "control", "केबल": "cable", "फ्लो": "flow", "मीटर": "meter",
    "तापमान": "temperature", "सेंसर": "sensor", "परीक्षण": "test",
    "दबाव": "pressure", "भाप": "steam",
}


def normalize_terms(text):
    text = re.sub(r"[०-९]", lambda m: str(int(m[0])), text)
    return re.sub(r"[\u0900-\u0963\u0971-\u097f]+", lambda m: " " + FIELD_TERMS.get(m[0], m[0]) + " ", text)


def tokens(value):
    value = normalize_terms(value)
    value = re.sub(r"\blev[ -]?([0-9]+)\b", r"level \1", value.casefold())
    return {SYNONYMS.get(w, w) for w in re.findall(r"[a-z0-9]+", value) if w not in STOP}


def place(s):
    return re.sub(r"[^a-z0-9]", "", s.casefold())


def conflicting_assets(first, second):
    first, second = normalize_terms(first), normalize_terms(second)
    pattern = r"\b(line|level|train|unit)\s*[- ]?\s*(\d+[a-z]?)\b"
    first = re.sub(r"\blev\b", "level", first.casefold())
    second = re.sub(r"\blev\b", "level", second.casefold())
    left, right = set(re.findall(pattern, first)), set(re.findall(pattern, second))
    return any(a == b and x != y for a, x in left for b, y in right)


def multiple_activities(entry, tasks):
    clauses = re.split(r"\s+(?:and|और)\s+|[;]", entry["activity"], flags=re.I)
    if len(clauses) < 2:
        return False
    matches = set()
    for clause in clauses:
        terms = tokens(clause)
        if len(terms) < 2:
            continue
        hits = {t["wbs"] for t, words in tasks if len(terms & words) >= 2 and
                2 * len(terms & words) >= .75 * (len(terms) + len(words))}
        if len(hits) == 1:
            matches.update(hits)
    return len(matches) > 1


def suggest(entry, tasks):
    entry_terms = tokens(entry["activity"])
    observed = entry["observed"]
    given = entry.get("wbs", "")
    scored, context_tasks = [], []
    for t in tasks:
        if not linkable(t):
            continue
        exact = bool(given and given == t["wbs"])
        same_team = entry["team"] == t["team"]
        same_zone = bool(t["zone"] and place(entry["zone"]) == place(t["zone"]))
        planned_window = t["planned_start"] <= observed <= t["planned_finish"]
        activity_terms = tokens(t["task"])
        if same_team and same_zone:
            context_tasks.append((t, activity_terms))
        overlap = entry_terms & activity_terms
        asset_conflict = conflicting_assets(entry["activity"], t["task"])
        shared = tuple(sorted(overlap))
        sim = 2 * len(overlap) / max(1, len(entry_terms) + len(activity_terms))
        if not exact and (asset_conflict or (not same_team and not same_zone and sim < .75) or not overlap):
            continue
        score = (round(61*sim + 21*same_team + 13*same_zone + 5*planned_window) if not exact
                 else 100 if same_team and same_zone and not asset_conflict else 72)
        if score >= 30 or exact:
            reason = ["Exact WBS supplied"] if exact else []
            if same_team:
                reason.append("Same discipline")
            if same_zone:
                reason.append("Same location")
            if shared:
                reason.append("Terms: " + ", ".join(shared))
            if planned_window and not exact:
                reason.append("Within baseline dates")
            if exact and not (same_team and same_zone):
                reason.append("Reported discipline or location conflicts")
            if asset_conflict:
                reason.append("Reported asset identifier conflicts")
            scored.append({"wbs": t["wbs"], "task": t["task"], "score": score, "why": reason, "exact": exact, "text_similarity": round(sim, 3), "same_context": same_team and same_zone})
    scored.sort(key=lambda x: (-x["exact"], -x["score"], x["wbs"]))
    items = scored[:3]
    if given and not any(x["exact"] for x in items):
        return "Unknown WBS", items
    if not items or (items[0]["score"] < 56 and not items[0]["exact"]):
        return "Unmatched", items
    top = items[0]
    if multiple_activities(entry, context_tasks):
        top["why"].append("The report describes more than one baseline activity")
        return "Multiple activities", items
    if top["exact"]:
        contradicts = any(x["same_context"] and x["score"] >= 85 and
                          x["text_similarity"] - top["text_similarity"] >= .40 for x in items[1:])
        if contradicts:
            top["why"].append("Activity description fits another WBS better")
        return ("Exact WBS" if top["score"] == 100 and not contradicts else "WBS conflict"), items
    margin = top["score"] - (items[1]["score"] if len(items) > 1 else 0)
    if top["same_context"] and top["score"] >= 74 and margin >= 12:
        return "Strong suggestion", items
    return "Needs review", items


def date_review_reason(entry):
    """A confident activity match alone cannot establish an actual date."""
    note = entry["notes"] if "notes" in entry.keys() else ""
    words = (entry["activity"] + " " + (note or "")).casefold()
    if re.search(r"[\u0900-\u097f]", words):
        return "Confirm the reported dates with a planner. The glossary only identifies activities."
    if re.search(r"\b(?:not|never|unfinished|incomplete|cancelled|canceled|postponed|"
                 r"pending|planned|scheduled|tentative|awaiting|blocked|on hold|no progress|"
                 r"no work|no start|no finish)\b|n['’]t\b", words):
        return "The wording may contradict the reported dates. Confirm the actual work with the crew."
    return ""


def automatic_candidate(entry, tag, candidates):
    if date_review_reason(entry):
        return None
    if not candidates or not (entry["started"] or entry["finished"]):
        return None
    best = candidates[0]
    if tag == "Exact WBS" and best["text_similarity"] >= .65:
        return best
    margin = best["score"] - (candidates[1]["score"] if len(candidates) > 1 else 0)
    if tag == "Strong suggestion" and best["score"] >= 92 and margin >= 16:
        return best
    return None


def clarification(tag, candidates):
    if tag == "Multiple activities":
        return "Which separate activities did the crew work on? Submit one observation per activity."
    if tag in {"Unknown WBS", "WBS conflict", "Unmatched"}:
        return "Which activity ID, asset tag, or work area does this observation belong to?"
    if tag == "Needs review" and len(candidates) >= 2:
        levels = [re.search(r"\blevel\s+(\d+)\b", item["task"], re.I) for item in candidates[:2]]
        if all(levels) and levels[0][1] != levels[1][1]:
            return f"Which level did the crew work on, {levels[0][1]} or {levels[1][1]}?"
        return f"Does the report refer to {candidates[0]['wbs']} or {candidates[1]['wbs']}?"
    return ""


def csv_cell(v):
    if isinstance(v, str) and (v.startswith(("\t", "\r", "\n")) or v.lstrip().startswith(("=", "+", "-", "@"))):
        return "'" + v
    return v


def as_csv(cols, rows):
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: csv_cell(v) for k, v in row.items()})
    return buf.getvalue().encode("utf-8-sig")

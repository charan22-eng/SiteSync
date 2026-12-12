"""Read executable activities from detached P6 and Microsoft Project exports."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import PurePath

from . import core

P6_TABLES = {"TASK", "PROJWBS", "ACTVTYPE", "ACTVCODE", "TASKACTV"}
MSP_NS = "http://schemas.microsoft.com/project"


def native_context(tags, defaults):
    discipline = (tags.get("discipline") or "").strip().casefold()
    return dict(team=core.TEAM_NAMES.get(discipline) or defaults.get("team"),
                zone=tags.get("location") or tags.get("area") or tags.get("zone") or defaults.get("zone"))


def p6_rows(blob, context):
    try:
        body = blob.decode("utf-8-sig")
    except UnicodeDecodeError:
        body = blob.decode("cp1252", errors="replace")
    lines = body.splitlines()
    if not lines or not lines[0].startswith("ERMHDR\t"):
        raise core.Problem("This file does not have a Primavera XER header.")
    tables = defaultdict(list)
    name, fields = "", []
    for line, raw in enumerate(lines[1:], 2):
        marker, *parts = raw.split("\t")
        if marker == "%E":
            break
        if marker == "%T":
            name, fields = parts[0].upper() if parts else "", []
        elif marker == "%F" and name in P6_TABLES:
            fields = [value.casefold() for value in parts]
        elif marker == "%R" and name in P6_TABLES:
            if not fields or len(parts) > len(fields):
                raise core.Problem(f"Malformed XER table {name} at line {line}.")
            tables[name].append((line, dict(zip(fields, parts))))
    else:
        raise core.Problem("The XER export is missing its end marker.")

    tasks = tables["TASK"]
    if not tasks:
        raise core.Problem("The XER export has no TASK rows.")
    if len({r.get("proj_id") for _, r in tasks}) > 1:
        raise core.Problem("Export one P6 project per SiteSync workspace.")
    wbs = {row.get("wbs_id"): row for _, row in tables["PROJWBS"]}
    types = {row.get("actv_code_type_id"): (row.get("actv_code_type") or "").casefold()
             for _, row in tables["ACTVTYPE"]}
    codes = {row.get("actv_code_id"): row for _, row in tables["ACTVCODE"]}
    assignments = defaultdict(dict)
    for _, row in tables["TASKACTV"]:
        code = codes.get(row.get("actv_code_id"), {})
        label = types.get(row.get("actv_code_type_id") or code.get("actv_code_type_id"))
        name = code.get("actv_code_name") or code.get("short_name")
        if label and name:
            assignments[row.get("task_id")][label] = name
    for line, row in tasks:
        if row.get("task_type") in {"TT_WBS", "TT_LOE", "TT_Mile", "TT_FinMile"}:
            continue
        path, seen = [], set()
        uid = row.get("wbs_id")
        while uid in wbs and uid not in seen:
            seen.add(uid)
            node = wbs[uid]
            path.append(node.get("wbs_short_name") or uid)
            uid = node.get("parent_wbs_id")
        if uid in seen or len(path) >= 99:
            raise core.Problem(f"Invalid P6 WBS hierarchy at line {line}.")
        tags = assignments[row.get("task_id")]
        yield line, dict(wbs=row.get("task_code"), task=row.get("task_name"),
                         planned_start=row.get("target_start_date"), planned_finish=row.get("target_end_date"),
                         wbs_path=" / ".join(reversed(path)), level=len(path) + 1 if path else None,
                         external_uid=row.get("task_id"), schedule_source="primavera_p6", **native_context(tags, context))


def project_rows(blob, context):
    check = blob.replace(b"\x00", b"").upper()
    if b"<!DOCTYPE" in check or b"<!ENTITY" in check:
        raise core.Problem("Project XML cannot contain document type or entity declarations.")
    try:
        root = ET.fromstring(blob)
    except (ET.ParseError, LookupError, ValueError):
        raise core.Problem("Could not parse this Microsoft Project XML export.") from None
    ns = {"": MSP_NS} if root.tag == f"{{{MSP_NS}}}Project" else {}
    if root.tag not in ("Project", f"{{{MSP_NS}}}Project"):
        raise core.Problem("Expected a Microsoft Project XML export with a Project root.")

    def value(node, name):
        return (node.findtext(name, default="", namespaces=ns) or "").strip()

    fields = {value(node, "FieldID"): value(node, "Alias").casefold()
              for node in root.findall("ExtendedAttributes/ExtendedAttribute", ns)}
    tasks = root.findall("Tasks/Task", ns)
    if not tasks:
        raise core.Problem("The XML export has no Microsoft Project tasks.")
    for number, node in enumerate(tasks, 1):
        uid = value(node, "UID")
        if uid == "0" or any(value(node, field).lower() in {"1", "true"}
                             for field in ("Summary", "Milestone", "ExternalTask", "IsNull")):
            continue
        tags = {fields.get(value(item, "FieldID")): value(item, "Value")
                for item in node.findall("ExtendedAttribute", ns)}
        baseline = next((item for item in node.findall("Baseline", ns) if value(item, "Number") == "0"), None)
        start = value(baseline, "Start") if baseline is not None else ""
        finish = value(baseline, "Finish") if baseline is not None else ""
        yield number, dict(wbs=f"MSP-{uid}" if re.fullmatch(r"[1-9]\d*", uid) else "", task=value(node, "Name"),
                           planned_start=start or value(node, "Start"), planned_finish=finish or value(node, "Finish"),
                           wbs_path=value(node, "WBS") or value(node, "OutlineNumber"),
                           level=value(node, "OutlineLevel"), external_uid=uid, schedule_source="ms_project",
                           **native_context(tags, context))


def read(blob, filename, context):
    suffix = PurePath(filename.lower()).suffix
    reader = {".xer": p6_rows, ".xml": project_rows}[suffix]
    rows, errors = [], []
    for number, fields in reader(blob, context):
        if len(rows) + len(errors) >= core.MAX_ROWS:
            raise core.Problem(f"At most {core.MAX_ROWS} executable baseline activities are supported.")
        try:
            for key in ("planned_start", "planned_finish"):
                raw = fields[key] or ""
                if re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:[T ].*)?", raw):
                    fields[key] = raw[:10]
            rows.append((number, core.task(fields)))
        except core.Problem as error:
            errors.append({"line": number, "reason": str(error)})
    if not rows and not errors:
        raise core.Problem("The schedule contains no executable activities.")
    return rows, errors

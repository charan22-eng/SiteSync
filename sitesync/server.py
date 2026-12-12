"""Loopback-only HTTP API. No external services or telemetry."""
from __future__ import annotations

import base64
import binascii
import json
import logging
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from . import __version__, capture, core, memory, operations
from .store import ROOT

STATIC = {
    "/": ("home.html", "text/html; charset=utf-8"),
    "/workspace": ("index.html", "text/html; charset=utf-8"),
    "/home.js": ("home.js", "text/javascript; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/brand.css": ("brand.css", "text/css; charset=utf-8"),
    "/home.css": ("home.css", "text/css; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
    "/offline.js": ("offline.js", "text/javascript; charset=utf-8"),
    "/public-sans.woff2": ("public-sans.woff2", "font/woff2"),
    "/archivo-narrow.woff2": ("archivo-narrow.woff2", "font/woff2"),
    "/space-grotesk.woff2": ("space-grotesk.woff2", "font/woff2"),
    "/pipe-rack.webp": ("pipe-rack.webp", "image/webp"),
    "/workspace-icon.svg": ("workspace-icon.svg", "image/svg+xml"),
    "/viaduct.webp": ("viaduct.webp", "image/webp"),
    "/site-supervisor.webp": ("site-supervisor.webp", "image/webp"),
}
SAMPLES = {"baseline.csv", "civil_daily.csv", "mep_weekly.csv", "mep_weekly.xlsx", "supervisor_diary.txt",
           "daily_report.txt", "scanned_diary.png", "primavera_sample.xer", "ms_project_sample.xml"}
CONTENT_LIMIT = ((core.MAX_BYTES + 2)//3)*4 + 4096
SCHEDULE_COLUMNS = ("wbs","task","team","zone","planned_start","planned_finish","plan_progress","progress",
                    "variance","state","actual_start","actual_start_basis","actual_finish","actual_finish_basis",
                    "observed_days","finish_slip_days","last_report","last_observed","as_of","wbs_path","level",
                    "schedule_source","external_uid","actual_start_time","actual_finish_time","elapsed_hours",
                    "quantity","unit","delay_reasons","confidence","decision_mode")
REPORT_COLUMNS = ("wbs","reference","observed","team","zone","progress","started","finished","activity",
                  "notes","source","filename","line","reviewer","decision_note","decided","activity_id",
                  "event_id","report_id","as_reported_wbs","event","observed_time","started_time","finished_time",
                  "confidence","decision_mode","match_tag","match_reasons","delay_reason","quantity","unit",
                  "capture_method","digest","wbs_path","level","schedule_source","external_uid","planned_team",
                  "project_id","project","supersedes","crew_hours","work_condition","received")
ACTUALS_COLUMNS = ("project_id","project","schedule_source","external_uid","activity_id","wbs_path","level",
                   "team","zone","actual_start_local","actual_finish_local","progress","actual_start_basis",
                   "actual_finish_basis","last_observed","last_report","confidence","decision_mode","as_of")


def site_value(day, clock):
    return f"{day}T{clock}" if day and clock else day


def csv_lists(rows, *columns):
    for row in rows:
        yield dict(row, **{name: " | ".join(row[name]) for name in columns})


def uploaded(data):
    try:
        return base64.b64decode(data.get("content", ""), validate=True)
    except (ValueError, TypeError, binascii.Error):
        raise core.Problem("The uploaded file could not be decoded.") from None


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, store, model=None):
        self.store = store
        self.model = model
        super().__init__(("127.0.0.1", port), Handler)


class Handler(BaseHTTPRequestHandler):
    server_version = "SiteSync/" + __version__
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def log_message(self, format, *args):
        logging.getLogger("sitesync.http").debug(format, *args)

    def send_bytes(self, body, content_type, status=200, filename=None):
        self.send_response(status)
        for name, value in {
            "Content-Type": content_type,
            "Content-Length": str(len(body)),
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-store",
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                                        "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"),
        }.items():
            self.send_header(name, value)
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(body)

    def json(self, data, status=200):
        self.send_bytes(json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", status)

    def host_check(self):
        port = self.server.server_port
        accepted = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if port == 80:
            accepted.update(("127.0.0.1", "localhost"))
        host = self.headers.get("Host", "")
        if host not in accepted:
            raise core.Problem("Open this app at the local URL printed in your terminal.", 403)
        origin = self.headers.get("Origin")
        if origin is not None and origin != "http://" + host:
            raise core.Problem("Requests from a different origin are not allowed.", 403)

    def body(self):
        if self.headers.get_content_type() != "application/json" or self.headers.get("X-SiteSync") != "1":
            raise core.Problem("Send application/json with X-SiteSync: 1.", 415)
        if self.headers.get("Transfer-Encoding"):
            raise core.Problem("Unsupported transfer encoding.", 400)
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            raise core.Problem("Missing or invalid Content-Length.") from None
        if not 0 < length <= CONTENT_LIMIT:
            raise core.Problem("Request body is too large or empty.", 413)
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError, RecursionError):
            raise core.Problem("Request body must be valid JSON.") from None
        if not isinstance(data, dict):
            raise core.Problem("Request body must be a JSON object.")
        return data

    def route(self, write):
        self.host_check()
        u = urlsplit(self.path)
        if u.netloc or u.scheme:
            raise core.Problem("Expected a relative URL.")
        p = u.path
        query = parse_qs(u.query, max_num_fields=8)
        cutoff = query.get("as_of", [""])[0]
        filters = {key: query.get(key, [""])[0] for key in ("team", "search", "project")}
        db = self.server.store
        if write:
            data = self.body()
            if p == "/api/import":
                return self.json(db.ingest(data.get("profile"), data.get("filename"), uploaded(data),
                                           data.get("auto_apply"), data.get("team"), data.get("zone")))
            if p == "/api/demo":
                return self.json({"batches": db.sample()})
            if p == "/api/quick":
                return self.json({"id": db.quick(data)}, 201)
            if p == "/api/field-sync":
                return self.json({"id": db.quick(data, offline=True)}, 201)
            if p == "/api/agent/preview":
                result = capture.agent_preview(data, self.server.model)
                if "entry" in result:
                    with db.connect() as conn:
                        tag, candidates = db.match(conn, result["entry"], db.tasks(conn))
                    result.update(tag=tag, candidates=candidates, clarification=core.clarification(tag, candidates))
                return self.json(result)
            if p == "/api/agent/log":
                return self.json(db.agent_log(data), 201)
            if p == "/api/history/archive":
                return self.json(db.archive_history())
            if p == "/api/p6/source":
                return self.json(db.p6_source(uploaded(data), data.get("filename"), data.get("planner")))
            if p == "/api/p6/confirm-mapping":
                return self.json(db.p6_confirm(data))
            if p == "/api/p6/publish":
                return self.json(db.p6_publish(data), 201)
            verify = re.fullmatch(r"/api/p6/batches/([1-9][0-9]{0,10})/verify", p)
            if verify:
                return self.json(db.p6_verify(int(verify[1]), uploaded(data), data.get("filename")))
            field_action = re.fullmatch(r"/api/field/(rules|claim|blocker)", p)
            if field_action:
                return self.json(db.field_action(field_action[1], data))
            decision = re.fullmatch(r"/api/reports/([1-9][0-9]{0,10})/decision", p)
            if decision:
                return self.json(db.decide(int(decision[1]), data))
            correction = re.fullmatch(r"/api/reports/([1-9][0-9]{0,10})/correct", p)
            if correction:
                return self.json(db.correct(int(correction[1]), data), 201)
        else:
            if p in STATIC:
                f, kind = STATIC[p]
                return self.send_bytes((ROOT/"static"/f).read_bytes(), kind)
            if p.startswith("/samples/") and p[len("/samples/"):] in SAMPLES:
                f = p[len("/samples/"):]
                kind = ("text/csv; charset=utf-8" if f.endswith(".csv") else
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" if f.endswith(".xlsx")
                        else "image/png" if f.endswith(".png") else "application/xml" if f.endswith(".xml")
                        else "text/plain; charset=utf-8")
                return self.send_bytes((ROOT/"samples"/f).read_bytes(), kind, filename=f)
            if p == "/api/health":
                return self.json({"status":"ok","version":__version__})
            if p == "/api/dashboard":
                revision = query.get("if_revision", [None])[0]
                return self.json(db.overview(cutoff, int(revision) if revision is not None else None))
            if p == "/api/config":
                return self.json({"disciplines": core.TEAMS, "time_agent": "ollama" if self.server.model else "rules"})
            if p == "/api/reports":
                return self.json(db.review(query.get("status",["pending"])[0]))
            if p == "/api/imports":
                return self.json({"imports":db.imports()})
            if p == "/api/audit":
                return self.json({"events":db.audit()})
            if p == "/api/history":
                return self.json(db.execution_history(**filters))
            if p == "/api/history/compare":
                return self.json(operations.comparable(db.execution_history(**filters)["rows"], query.get("unit", [""])[0],
                                                       query.get("condition", [""])[0]))
            if p == "/api/field":
                return self.json(db.field_operations())
            if p == "/api/p6/preview":
                return self.json(db.p6_preview(cutoff))
            download = re.fullmatch(r"/export/p6/([1-9][0-9]{0,10})\.xer", p)
            if download:
                return self.send_bytes(db.p6_download(int(download[1])), "application/octet-stream", filename=f"sitesync-batch-{download[1]}.xer")
            evidence = re.fullmatch(r"/export/p6/([1-9][0-9]{0,10})\.zip", p)
            if evidence:
                return self.send_bytes(db.p6_evidence(int(evidence[1])), "application/zip", filename=f"sitesync-batch-{evidence[1]}-evidence.zip")
            photo = re.fullmatch(r"/api/reports/([1-9][0-9]{0,10})/photo", p)
            if photo:
                mime, content = db.report_photo(int(photo[1]))
                ext = "png" if mime == "image/png" else "jpg"
                return self.send_bytes(content, mime, filename=f"report-{photo[1]}.{ext}")
            if p == "/api/progress":
                after = int(query.get("after", ["0"])[0])
                limit = int(query.get("limit", ["100"])[0])
                if not 0 <= after < 2**63 or not 1 <= limit <= 250:
                    raise core.Problem("Use a nonnegative event cursor and a limit from 1 to 250.")
                return self.json(db.progress_feed(after, limit))
            if p == "/export/schedule.csv":
                state = db.overview(cutoff)
                rows = [dict(t, as_of=state["as_of"]) for t in state["tasks"]]
                return self.send_bytes(core.as_csv(SCHEDULE_COLUMNS, csv_lists(rows, "delay_reasons")),
                                       "text/csv; charset=utf-8", filename="sitesync_schedule.csv")
            if p == "/export/approved.csv":
                state = db.overview(cutoff)
                return self.send_bytes(core.as_csv(REPORT_COLUMNS, csv_lists(db.updates(state["as_of"]), "match_reasons")),
                                       "text/csv; charset=utf-8", filename="sitesync_approved_updates.csv")
            if p == "/export/actuals.csv":
                state = db.overview(cutoff)
                rows = [dict(t, project_id=state["project"]["id"], project=state["project"]["name"],
                             activity_id=t["wbs"], as_of=state["as_of"],
                             actual_start_local=site_value(t["actual_start"], t["actual_start_time"]),
                             actual_finish_local=site_value(t["actual_finish"], t["actual_finish_time"]))
                        for t in state["tasks"] if t["provenance"]]
                return self.send_bytes(core.as_csv(ACTUALS_COLUMNS, rows), "text/csv; charset=utf-8", filename="sitesync_pmis_actuals.csv")
            if p == "/export/history.csv":
                rows = db.execution_history(**filters)["rows"]
                return self.send_bytes(core.as_csv(memory.COLUMNS, csv_lists(rows, "delay_reasons")),
                                       "text/csv; charset=utf-8", filename="sitesync_execution_history.csv")
        raise core.Problem("Page or endpoint not found.",404)

    def handle_route(self, write):
        try:
            self.route(write)
        except (BrokenPipeError, ConnectionResetError):
            return
        except (core.Problem, ValueError, TimeoutError) as e:
            status = getattr(e, "status", 400)
            self.json({"error": str(e) if isinstance(e, core.Problem) else "Invalid request."}, status)
        except Exception:
            logging.getLogger("sitesync").exception("Local API error")
            self.json({"error":"Unexpected local server error. Check the terminal for details."},500)

    def do_GET(self):
        self.handle_route(False)

    def do_POST(self):
        self.handle_route(True)

import base64
import csv
import importlib.util
import io
import json
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from urllib.request import Request, urlopen

from sitesync import capture, core
from sitesync.server import Server
from sitesync.store import ROOT, Store


class PrototypeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "project.db"
        self.store = Store(self.path, "Synthetic Project A")

    def load(self, profile, filename, auto=False):
        return self.store.ingest(profile, filename, (ROOT / "samples" / filename).read_bytes(), auto)

    def task(self, code, cutoff=""):
        return next(task for task in self.store.overview(cutoff)["tasks"] if task["wbs"] == code)

    def test_prose_lifecycle_writes_timestamps_and_retains_uncertain_reports(self):
        self.store.sample()
        batch = self.load("text", "daily_report.txt", True)
        self.assertEqual((batch["accepted"], batch["auto_applied"], len(batch["errors"])), (4, 2, 1))
        self.assertIn("planned", batch["errors"][0]["reason"])
        task = self.task("CIV.140")
        self.assertEqual((task["actual_start_time"], task["actual_finish_time"]), ("08:00:00", "14:30:00"))
        self.assertEqual(task["elapsed_hours"], 6.5)
        self.assertEqual(task["progress"], 100)
        self.assertEqual(self.task("CIV.140", "2026-12-09")["provenance"], [])
        held = [row for row in self.store.review()["reports"] if row["source"] == "text"]
        self.assertEqual({row["tag"] for row in held}, {"Needs review", "Unmatched"})
        events = self.store.progress_feed(0, 20)["events"]
        self.assertEqual([event["event"] for event in events], ["start", "finish"])
        self.assertTrue(all(event["confidence"] == 100 and event["decision_mode"] == "automatic" for event in events))
        self.assertEqual(events[1]["delay_reason"], "Permit release")
        self.assertEqual(events[1]["digest"], batch["digest"])
        self.assertTrue(self.load("text", "daily_report.txt", True)["repeated"])
        self.assertEqual(len(self.store.updates()), 2)

    def test_lifecycle_sheet_supports_clock_order_and_stale_auto_updates_stay_pending(self):
        self.load("schedule", "baseline.csv")
        columns = "Entry ID,Work Date,Report Time,WBS Code,Activity,Zone,Event\n"
        raw = columns + (
            "SHIFT-END,2026-12-09,14:30,CIV.130,Install anchor bolts,North Pad,finish\n"
            "SHIFT-START,2026-12-09,08:00,CIV.130,Install anchor bolts,North Pad,start\n"
        )
        batch = self.store.ingest("civil", "timed.csv", raw.encode(), True)
        self.assertEqual(batch["auto_applied"], 2)
        self.assertEqual([row["reference"] for row in self.store.updates()], ["SHIFT-START", "SHIFT-END"])
        stale = columns + "LATE-START,2026-12-09,07:55,CIV.130,Install anchor bolts,North Pad,start\n"
        again = self.store.ingest("civil", "late.csv", stale.encode(), True)
        self.assertEqual(again["auto_applied"], 0)
        self.assertIn("date order", self.store.review()["reports"][0]["review_reason"])
        self.assertEqual(self.task("CIV.130")["actual_start_time"], "08:00:00")

    def test_pending_predecessor_and_wrong_asset_block_automatic_writes(self):
        self.store.sample()
        raw = b"Report date: 2026-12-11\nCivil at North Pad finished excavating the north trench at 10:15 (CIV.110).\nElectrical at Control Building finished installing cable tray level 2 at 12:00 (ELE.310)."
        self.assertEqual(self.store.ingest("text", "conflicts.txt", raw, True)["auto_applied"], 0)
        held = [row for row in self.store.review()["reports"] if row["source"] == "text"]
        self.assertIn("earlier pending", held[0]["review_reason"])
        self.assertEqual(held[1]["tag"], "WBS conflict")
        self.assertEqual(self.store.updates(), [])

    def test_p6_and_project_xml_use_native_ids_and_baseline_hierarchy(self):
        self.assertEqual(self.load("schedule", "primavera_sample.xer")["accepted"], 2)
        self.assertEqual(self.load("schedule", "ms_project_sample.xml")["accepted"], 1)
        p6 = self.task("PIP-102")
        self.assertEqual((p6["level"], p6["external_uid"], p6["team"], p6["zone"]), (6, "502", "Piping", "Utility Block"))
        self.assertTrue(p6["wbs_path"].endswith("LINE24 / TEST"))
        ms = self.task("MSP-34")
        self.assertEqual((ms["level"], ms["external_uid"], ms["planned_start"]), (5, "34", "2026-12-10"))
        with self.assertRaisesRegex(core.Problem, "entity declarations"):
            self.store.ingest("schedule", "bad.xml", b'<!DOCTYPE Project [<!ENTITY value "bad">]><Project/>')

    def test_l4_items_are_visible_but_are_never_link_targets(self):
        self.load("schedule", "baseline.csv")
        self.store.ingest("schedule", "summary.csv", b"Activity ID,Task Name,Discipline,Zone,Planned Start,Planned Finish,Level\nSUM-4,Execute trench works,Civil,South Yard,2026-12-01,2026-12-15,L4")
        raw = b"Report date: 2026-12-10\nCivil at South Yard finished trench works at 14:30 (SUM-4)."
        self.assertEqual(self.store.ingest("text", "summary.txt", raw, True)["auto_applied"], 0)
        self.assertEqual(self.task("SUM-4")["level"], 4)
        queue = self.store.review()
        self.assertNotIn("SUM-4", [task["wbs"] for task in queue["tasks"]])
        with self.assertRaisesRegex(core.Problem, "L5/L6"):
            self.store.decide(queue["reports"][0]["id"], {"action": "approve", "reviewer": "Planner", "wbs": "SUM-4", "note": "Try summary"})

    def test_execution_archive_is_idempotent_and_searchable_from_a_new_workspace(self):
        self.load("schedule", "baseline.csv")
        self.load("text", "daily_report.txt", True)
        self.assertEqual(self.store.archive_history()["archived"], 1)
        self.assertEqual(self.store.archive_history()["archived"], 0)
        next_project = Store(self.path.with_name("other.db"), "Synthetic Project B")
        result = next_project.execution_history(team="Civil", search="permit")
        self.assertEqual(result["delays"], [{"reason": "Permit release", "count": 1}])
        self.assertEqual(result["rows"][0]["project"], "Synthetic Project A")
        self.assertEqual(result["rows"][0]["quantity_per_day"], 48)
        self.assertTrue(result["rows"][0]["archived_at"])
        self.assertEqual(result["summary"][0]["median_actual_days"], 1)
        self.assertEqual(next_project.execution_history(team="Electrical")["rows"], [])

    @unittest.skipUnless(importlib.util.find_spec("rapidocr_onnxruntime"), "OCR adapter is optional")
    def test_bundled_scan_extracts_two_timed_events_for_planner_review(self):
        self.load("schedule", "baseline.csv")
        batch = self.load("scan", "scanned_diary.png", True)
        self.assertEqual((batch["accepted"], batch["auto_applied"], batch["errors"]), (2, 0, []))
        rows = self.store.review()["reports"]
        self.assertEqual([(row["event"], row["observed_time"], row["wbs"]) for row in rows],
                         [("start", "08:10:00", "INS.420"), ("finish", "12:20:00", "INS.420")])
        self.assertTrue(all(row["capture_method"] == "ocr" and row["source_text"] for row in rows))

    def test_legacy_workspace_migrates_in_place(self):
        self.store.sample()
        entry = self.store.review()["reports"][0]
        self.store.decide(entry["id"], {"action": "approve", "reviewer": "Legacy planner", "wbs": "CIV.110"})
        # Simulate the v1 schema by removing the added columns from a populated temporary database.
        from sitesync.store import ADDED_COLUMNS
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DROP INDEX reports_approved_timeline")
            db.execute("DROP INDEX reports_feed_sequence")
            for table, columns in ADDED_COLUMNS.items():
                for column in columns:
                    db.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
            db.execute("DROP TABLE workspace")
            db.execute("CREATE UNIQUE INDEX reports_approved_per_day ON reports(linked_wbs,observed) WHERE status='approved'")
        migrated = Store(self.path)
        self.assertEqual(migrated.overview()["report_counts"]["approved"], 1)
        row = migrated.progress_feed(0, 1)["events"][0]
        self.assertEqual((row["progress"], row["reviewer"], row["decision_mode"]), (65, "Legacy planner", "planner"))
        self.assertEqual(row["started_time"], "")

    def test_http_agent_confirmation_feed_and_pmis_export(self):
        self.load("schedule", "primavera_sample.xer")
        with Server(0, self.store) as server:
            worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
            worker.start()
            try:
                def call(path, data=None, csv_response=False):
                    headers = {"Content-Type": "application/json", "X-SiteSync": "1"}
                    request = Request(f"http://127.0.0.1:{server.server_port}{path}",
                                      json.dumps(data).encode() if data is not None else None, headers)
                    with urlopen(request, timeout=5) as response:
                        raw = response.read()
                    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))) if csv_response else json.loads(raw)

                first = "Started erecting cooling line 24 spools at 08:15 (PIP-101)."
                messages = [first, "Piping", "Utility Block", "2026-12-10"]
                state = {}
                for message in messages:
                    state = call("/api/agent/preview", {"message": message, "draft": state.get("draft", {}), "field": state.get("field", "")})
                self.assertEqual(state["entry"]["started_time"], "08:15:00")
                self.assertEqual(call("/api/progress")["events"], [])
                confirm = {"draft": state["draft"], "transcript": "\n".join(messages), "auto_apply": True}
                self.assertEqual(call("/api/agent/log", confirm)["status"], "approved")
                self.assertTrue(call("/api/agent/log", confirm)["repeated"])
                filename = "p6-finish.txt"
                raw = b"Report date: 2026-12-10\nPiping at Utility Block finished erecting cooling line 24 spools at 15:20 (PIP-101)."
                self.assertEqual(call("/api/import", {"profile": "text", "filename": filename, "auto_apply": True,
                                                       "content": base64.b64encode(raw).decode()})["auto_applied"], 1)
                first_page = call("/api/progress?limit=1")
                self.assertTrue(first_page["has_more"])
                self.assertEqual(first_page["events"][0]["event"], "start")
                second_page = call(f'/api/progress?after={first_page["next_after"]}&limit=1')
                self.assertFalse(second_page["has_more"])
                self.assertEqual(second_page["events"][0]["event"], "finish")
                actual = call("/export/actuals.csv", csv_response=True)[0]
                self.assertEqual((actual["activity_id"], actual["external_uid"], actual["actual_finish_local"]),
                                 ("PIP-101", "501", "2026-12-10T15:20:00"))
                self.assertEqual(actual["actual_start_local"], "2026-12-10T08:15:00")
            finally:
                server.shutdown()
                worker.join(timeout=2)


class CaptureTests(unittest.TestCase):
    def test_paired_start_and_finish_in_one_line(self):
        fields = capture.extract("Civil at South Yard started backfilling the south trench on 2026-12-10 at 8:10 am and finished at 1:20 pm (CIV.140).", {})
        entry = core.report(dict(fields, reference="PAIR-1"))
        self.assertEqual((entry["started_time"], entry["finished_time"]), ("08:10:00", "13:20:00"))
        self.assertEqual(entry["event"], "finish")

    def test_timestamp_precision_and_sheet_date_compatibility(self):
        data = dict(reference="NEW", event="finish", team="HSE", zone="North Pad", activity="Safety walkdown",
                    observed="2026-12-10T16:00:00", started="2026-12-10T15:45:00", finished="2026-12-10T15:30:00")
        with self.assertRaisesRegex(core.Problem, "start must not be after"):
            core.report(data)
        row = core.report(dict(data, started="2026-12-10"))
        self.assertEqual((row["started"], row["started_time"], row["finished_time"]), ("2026-12-10", "", "15:30:00"))


if __name__ == "__main__":
    unittest.main()

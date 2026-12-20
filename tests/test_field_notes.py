from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from scripts.field_notes import evaluate
from sitesync.store import Store

SAMPLES = Path(__file__).resolve().parents[1] / "samples"


class FieldNoteTests(unittest.TestCase):
    def test_new_schedule(self):
        results = evaluate()
        self.assertEqual(results, json.loads((SAMPLES / "field_notes.json").read_text()))
        self.assertTrue(all(not r["wrong_links"] for r in results.values()))
        self.assertEqual(results["ambiguous"]["held"], 8)
        self.assertTrue(all(not r["automatic"] for r in results.values()))

    def test_contradictory_finish_is_held_on_import(self):
        for note, hold in [("Not completed", True), ("Hasn’t started", True),
                           ("काम पूरा नहीं हुआ", True), ("No issues", False)]:
            with self.subTest(note=note), TemporaryDirectory() as root:
                store = Store(Path(root) / "project.db")
                store.ingest("schedule", "tasks.csv", (SAMPLES / "baseline.csv").read_bytes())
                header = (SAMPLES / "civil_daily.csv").read_text().splitlines()[0]
                row = f"C-123,2026-12-06,CIV.110,Excavate north trench,North Pad,100,{note},2026-12-03,2026-12-06"
                store.ingest("civil", "dates.csv", (header + "\n" + row).encode(), auto_apply=True)
                record = store.review("all")["reports"][0]
                self.assertEqual(record["status"] == "pending", hold)
                if hold:
                    self.assertTrue(record["review_reason"])
                    self.assertFalse(record["linked_wbs"])
                else:
                    self.assertEqual(record["linked_wbs"], "CIV.110")
                with store.connect() as db:
                    schedule = store.schedule(db, "2026-12-06")
                    activity = next(row for row in schedule if row["wbs"] == "CIV.110")
                    self.assertEqual(bool(activity["actual_finish"]), not hold)
                    self.assertEqual(activity["progress"], 0 if hold else 100)

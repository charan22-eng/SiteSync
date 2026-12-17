import base64
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from sitesync import core, operations, pilot
from sitesync.store import ROOT, Store
from sitesync.verify import verify


class PilotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.store = Store(self.path / "pilot.db", "Synthetic P6 test")
        self.xer = (ROOT / "samples" / "primavera_sample.xer").read_bytes()
        self.store.ingest("schedule", "baseline.xer", self.xer)

    def report(self, ref, **extra):
        return dict(dict(reference=ref, team="Piping", zone="Utility Block", wbs="PIP-101",
                         activity="Erect cooling pipe line 24", observed="2026-12-10", progress=50), **extra)

    def approve(self, data, **extra):
        report_id = self.store.quick(data)
        return self.store.decide(report_id, dict(dict(action="approve", wbs="PIP-101", reviewer="Planner"), **extra))

    def p6_batch(self):
        preview = self.store.p6_preview()
        return self.store.p6_publish(dict(token=preview["token"], cutoff=preview["cutoff"], planner="Planner"))

    def start(self):
        return self.approve(self.report("START", observed="2026-12-09T08:00", event="start", progress=0))

    def test_p6_preview_publication_is_stale_safe_and_readback_reports_differences(self):
        self.start()
        old = self.store.p6_preview("2026-12-10")
        self.approve(self.report("STATUS", progress=60))
        with self.assertRaisesRegex(core.Problem, "preview changed"):
            self.store.p6_publish(dict(token=old["token"], cutoff=old["cutoff"], planner="Planner"))
        fresh = self.store.p6_preview()
        self.assertEqual(fresh["changes"][0]["after"][pilot.PERCENT], "60")
        signoff = dict(token=fresh["token"], cutoff=fresh["cutoff"], planner="Planner")
        batch = self.store.p6_publish(signoff)
        self.assertEqual(self.store.p6_publish(signoff)["id"], batch["id"])
        blob = self.store.p6_download(batch["id"])
        parsed = pilot.Xer(blob)
        self.assertEqual(parsed.tasks["PIP-101"][1][pilot.START], "2026-12-09 08:00:00")
        original = pilot.Xer(self.xer)
        self.assertEqual(parsed.tasks["PIP-102"][1], original.tasks["PIP-102"][1])
        self.assertEqual(parsed.tasks["PIP-101"][1]["target_end_date"], original.tasks["PIP-101"][1]["target_end_date"])
        wrong = self.store.p6_verify(batch["id"], self.xer, "before.xer")
        self.assertFalse(wrong["verified"])
        self.assertIn(pilot.START, {row["field"] for row in wrong["differences"]})
        self.assertTrue(self.store.p6_verify(batch["id"], blob, "readback.xer")["verified"])
        self.assertEqual(self.store.p6_preview()["batches"][0]["readback"], "matched")

    def test_offline_handoff_rejects_corruption_and_cross_project_changes(self):
        self.start()
        batch = self.p6_batch()["id"]
        blob = self.store.p6_evidence(batch)
        self.assertEqual(verify(blob, pilot.digest(blob))["batch"], batch)
        with self.assertRaisesRegex(ValueError, "Archive SHA"):
            verify(blob, "0" * 64)
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            files = {name: archive.read(name) for name in archive.namelist()}
        manifest = json.loads(files["manifest.json"])
        for name, value, message in [
            ("working-schedule.xer", b"bad", "Schedule SHA"),
            ("approved-evidence.json", b"[]", "Evidence SHA"),
            ("manifest.json", json.dumps(dict(manifest, project_key="wrong")), "Wrong project"),
            ("extra.txt", b"unexpected", "Unexpected"),
        ]:
            with self.subTest(message=message):
                buffer = io.BytesIO()
                with zipfile.ZipFile(buffer, "w") as output:
                    for path, content in {**files, name: value}.items():
                        output.writestr(path, content)
                with self.assertRaisesRegex(ValueError, message):
                    verify(buffer.getvalue())

    def test_rename_requires_revision_specific_confirmation_and_identity(self):
        self.start()
        renamed = self.xer.replace(b"Erect cooling pipe line 24", b"Install spools for line 24")
        revision = self.store.p6_source(renamed, "revision.xer", "Planner")["revision"]["id"]
        held = self.store.p6_preview()
        self.assertEqual(held["changes"], [])
        self.assertTrue(held["held"][0]["confirmable"])
        self.store.p6_confirm(dict(activity="PIP-101", revision=revision, planner="Planner", reason="Checked the stable task ID"))
        self.assertEqual(len(self.store.p6_preview()["changes"]), 1)
        with self.assertRaisesRegex(core.Problem, "earlier working copy"):
            self.store.p6_source(self.xer, "older.xer", "Planner")
        with self.assertRaisesRegex(core.Problem, "different P6 project"):
            self.store.p6_source(renamed.replace(b"P6-DEMO", b"ANOTHER"), "wrong.xer", "Planner")

    def test_offline_photo_is_idempotent_and_included_in_evidence_pack(self):
        photo = (ROOT / "samples" / "scanned_diary.png").read_bytes()
        data = self.report("PHOTO-START", observed="2026-12-09T08:00", event="start", progress=0,
                           project=self.store.project_id, photo=base64.b64encode(photo).decode())
        report = self.store.quick(data, offline=True)
        self.assertEqual(report, self.store.quick(data, offline=True))
        self.store.decide(report, {"action": "approve", "reviewer": "Planner", "wbs": "PIP-101"})
        batch = self.p6_batch()["id"]
        blob = self.store.p6_evidence(batch)
        self.assertEqual(verify(blob)["photos"], 1)
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            evidence = json.loads(archive.read("approved-evidence.json"))
            self.assertEqual(manifest["digest"], pilot.digest(archive.read("working-schedule.xer")))
            self.assertEqual(evidence[0]["photo_sha256"], pilot.digest(photo))
            self.assertEqual(archive.read(evidence[0]["photo"]), photo)

    def test_late_approval_replays_and_correction_publishes_audited_replacement(self):
        self.start()
        later = self.approve(self.report("SECOND", observed="2026-12-10T15:00", progress=65))["id"]
        self.approve(self.report("FIRST", observed="2026-12-10T09:00", progress=20), allow_late=True, note="Delayed paper report")
        self.assertEqual(self.store.overview()["tasks"][0]["progress"], 65)
        self.p6_batch()
        correction = self.store.correct(later, dict(reviewer="Planner", note="Counted duplicate output", fields={"progress": 55}))
        self.assertEqual(self.store.overview()["tasks"][0]["progress"], 55)
        evidence = self.store.progress_feed(0, 20)["events"]
        self.assertEqual(evidence[-1]["supersedes"], later)
        self.assertTrue(next(r for r in self.store.review("all")["reports"] if r["id"] == later)["superseded"])
        self.assertEqual(self.store.updates()[-1]["report_id"], correction["id"])
        batch = self.p6_batch()
        self.assertEqual(pilot.Xer(self.store.p6_download(batch["id"])).tasks["PIP-101"][1][pilot.PERCENT], "55")
        with self.assertRaisesRegex(core.Problem, "currently approved"):
            self.store.correct(later, dict(reviewer="Planner", note="Again", fields={"progress": 45}))

    def test_remembered_alias_remains_scoped_and_requires_a_planner(self):
        self.start()
        self.approve(self.report("ALIAS", wbs="", activity="Blue rack package", progress=15),
                     note="Crew's package nickname verified", save_alias=True)
        self.store.quick(self.report("ALIAS2", wbs="", activity="Blue rack package", observed="2026-12-11", progress=25))
        self.store.quick(self.report("ALIAS3", wbs="", zone="Other area", activity="Blue rack package", observed="2026-12-11", progress=25))
        queue = {row["reference"]: row for row in self.store.review()["reports"]}
        self.assertEqual(queue["ALIAS2"]["tag"], "Saved alias")
        self.assertNotEqual(queue["ALIAS3"]["tag"], "Saved alias")
        self.assertEqual(self.store.overview()["tasks"][0]["progress"], 15)

    def test_planner_can_correct_destination_without_repeating_source_fact(self):
        original = self.start()["id"]
        result = self.store.correct(original, dict(reviewer="Planner", note="Verified as the test package",
                                                    destination="PIP-102", fields={}))
        self.assertEqual(result["wbs"], "PIP-102")
        self.assertEqual([row["wbs"] for row in self.store.updates()], ["PIP-102"])
        self.assertEqual(self.store.p6_preview()["changes"][0]["activity"], "PIP-102")

    def test_asset_credit_blocker_and_cutoff(self):
        installed = self.start()["id"]
        inspected = self.approve(self.report("INSPECT", observed="2026-12-11", delay_reason="Permit held"))["id"]
        base = dict(wbs="PIP-101", reviewer="Planner")
        self.store.field_action("rules", dict(base, units=2, stages=[{"stage": "erect", "weight": 60}, {"stage": "test", "weight": 40}]))
        claim = dict(base, asset="S-24A", stage="test", report=inspected)
        with self.assertRaisesRegex(core.Problem, "earlier stages"):
            self.store.field_action("claim", claim)
        self.store.field_action("claim", dict(claim, stage="erect", report=installed))
        self.store.field_action("claim", claim)
        self.assertTrue(self.store.field_action("claim", claim)["repeated"])
        self.assertEqual(self.store.p6_preview("2026-12-10")["changes"][0]["after"][pilot.PERCENT], "30")
        self.assertEqual(self.store.p6_preview("2026-12-11")["changes"][0]["after"][pilot.PERCENT], "50")
        self.store.field_action("blocker", dict(area="Utility Block", reason="Permit held", reviewer="Planner",
                                               owner="Site lead", due="2026-12-12", status="open"))
        data = self.store.field_operations()
        self.assertEqual(data["blockers"][0]["owner"], "Site lead")
        self.assertEqual(data["blockers"][0]["evidence"][0]["id"], inspected)
        self.store.correct(installed, dict(reviewer="Planner", note="Corrected installation evidence", fields={"notes": "Superseded"}))
        self.assertEqual(self.store.field_operations()["credits"][0]["progress"], 0)

    def test_offline_retries_and_archive_comparables(self):
        r = self.report("SYNC", project=self.store.project_id)
        self.assertEqual(self.store.quick(r, offline=True), self.store.quick(r, offline=True))
        with self.assertRaisesRegex(core.Problem, "another workspace"):
            self.store.quick(dict(r, project="different"), offline=True)
        self.approve(self.report("FIN", observed="2026-12-11", started="2026-12-09", finished="2026-12-11",
                                 progress=100, crew_hours=36, work_condition="Wet access", quantity=4, unit="spools"))
        self.assertEqual(self.store.archive_history()["archived"], 1)
        future = Store(self.path / "next.db", "Next project")
        result = operations.comparable(future.execution_history(team="Piping", search="cooling")["rows"], "spools", "wet")
        self.assertEqual(result["days"], dict(count=1, median=3, low=3, high=3))
        self.assertEqual(result["crew_hours"]["median"], 36)


if __name__ == "__main__":
    unittest.main()

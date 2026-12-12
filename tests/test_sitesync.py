import base64
import csv
import datetime as dt
import importlib.util
import io
import json
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from sitesync import core
from sitesync.server import Server
from sitesync.store import Store

ROOT = Path(__file__).resolve().parents[1]


def entry(ref="Z-001", **overrides):
    item = dict(reference=ref, team="Civil", zone="North Pad", observed="2026-12-08",
                activity="Pour concrete foundations", wbs="CIV.120", progress="35", notes="Synthetic")
    return dict(item, **overrides)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.file = Path(self.temp.name)/"test.db"
        self.db = Store(self.file)

    def sample(self):
        return self.db.sample()

    def get(self, ref, state="all"):
        return next(r for r in self.db.review(state)["reports"] if r["reference"]==ref)

    def approve(self, ref, wbs, note=""):
        return self.db.decide(self.get(ref)["id"], dict(action="approve", wbs=wbs, note=note, reviewer="Test planner"))

    def activity(self, code, d=""):
        return next(x for x in self.db.overview(d)["tasks"] if x["wbs"]==code)

    def test_demo_counts_and_invalid_row(self):
        a=self.sample()
        self.assertEqual([x["accepted"] for x in a],[12,5,5,3])
        self.assertEqual(len(a[1]["errors"]),1)
        self.assertEqual(a[1]["errors"][0]["line"],7)
        self.assertEqual(self.db.overview()["report_counts"]["pending"],13)
        self.assertTrue(all(x["repeated"] for x in self.sample()))
        self.assertEqual(len(self.db.imports()),4)

    def test_pending_and_rejected_never_alter_schedule(self):
        self.sample()
        self.assertEqual(self.activity("CIV.120")["progress"],0)
        r=self.get("C-003")
        self.db.decide(r["id"],dict(action="reject",reviewer="Test planner",note="Fixture was invalid."))
        self.assertEqual(self.activity("CIV.120")["progress"],0)
        self.assertEqual(self.get("C-003")["status"],"rejected")

    def test_provenance_and_historical_snapshot(self):
        self.sample()
        self.approve("C-001","CIV.110")
        self.approve("C-002","CIV.110")
        old=self.activity("CIV.110","2026-12-06")
        t=self.activity("CIV.110","2026-12-10")
        self.assertEqual(old["progress"],65)
        self.assertEqual(t["progress"],100)
        self.assertEqual(t["actual_start"],"2026-12-03")
        self.assertEqual(t["actual_finish"],"2026-12-07")
        self.assertEqual(t["finish_slip_days"],1)
        self.assertEqual(t["observed_days"],5)
        self.assertEqual([x["reference"] for x in t["provenance"]],["C-001","C-002"])
        self.assertEqual(len(self.db.updates("2026-12-06")),1)
        self.assertEqual(self.db.audit()[0]["actor"],"Test planner")
        self.assertEqual(Store(self.file).overview()["report_counts"]["approved"],2)

    def test_conservative_complete_only_start_is_unknown(self):
        self.sample()
        self.db.quick(entry(progress="100", finished="2026-12-07"))
        self.approve("Z-001","CIV.120")
        self.assertEqual(self.activity("CIV.120")["actual_start"],"")
        self.assertEqual(self.activity("CIV.120")["actual_finish"],"2026-12-07")
        self.assertIsNone(self.activity("CIV.120")["observed_days"])

    def test_workbook_xlsx_first_sheet(self):
        if not importlib.util.find_spec("openpyxl"):
            self.skipTest("openpyxl not installed")
        data=(ROOT/"samples/mep_weekly.xlsx").read_bytes()
        b=self.db.ingest("mep","test.xlsx",data)
        self.assertEqual(b["accepted"],5)
        self.assertEqual(self.get("M-021")["progress"],45.0)
        self.assertEqual(self.get("M-021")["observed"],"2026-12-07")
        self.assertEqual(self.get("M-022")["finished"],"2026-12-09")

    def test_xlsx_blank_cells_and_formula_validation(self):
        if not importlib.util.find_spec("openpyxl"):
            self.skipTest("openpyxl not installed")
        from openpyxl import Workbook
        book=Workbook()
        book.active.append(["Entry ID","Work Date","Activity","Zone","Completion %","Remarks"])
        book.active.append(["TEST-1",dt.date(2026,12,8),"Inspect slab","North Pad",25])
        out=io.BytesIO();book.save(out)
        self.assertEqual(self.db.ingest("civil","blank.xlsx",out.getvalue())["accepted"],1)
        book.active["E2"]="=1+1"
        out=io.BytesIO();book.save(out)
        with self.assertRaisesRegex(core.Problem,"formulas"):
            self.db.ingest("civil","formula.xlsx",out.getvalue())

    def test_matching_abstains_and_explains(self):
        self.sample()
        self.assertEqual(self.get("M-021")["candidates"][0]["wbs"],"MEC.210")
        self.assertIn("pipe", " ".join(self.get("M-021")["candidates"][0]["why"]))
        self.assertEqual(self.get("E-032")["tag"],"Needs review")
        self.assertEqual(self.get("D-043")["tag"],"Unmatched")
        self.assertEqual(self.get("C-005")["tag"],"Unknown WBS")
        self.assertEqual(self.activity("MEC.210")["progress"],0)

    def test_same_location_wrong_code_is_flagged(self):
        self.sample()
        self.db.quick(entry(team="Electrical", zone="Control Building", activity="Pull control cables",wbs="ELE.310"))
        self.assertEqual(self.get("Z-001")["tag"],"WBS conflict")
        with self.assertRaisesRegex(core.Problem,"reason"):
            self.approve("Z-001","ELE.310")
        self.approve("Z-001","ELE.330","Corrected code against the fictional source.")
        self.assertEqual(self.get("Z-001")["linked_wbs"],"ELE.330")

    def test_unknown_wbs_requires_note_and_can_be_linked(self):
        self.sample()
        with self.assertRaisesRegex(core.Problem,"reason"):
            self.approve("C-005","CIV.120")
        self.approve("C-005","CIV.120","Confirmed correct ID from the test baseline.")
        self.assertEqual(self.activity("CIV.120")["progress"],85)

    def test_conflicting_and_stale_reports_fail_without_change(self):
        self.sample()
        self.db.quick(entry("Z-001", observed="2026-12-11",progress="60"))
        self.db.quick(entry("Z-002", observed="2026-12-12",progress="34"))
        self.approve("Z-001","CIV.120")
        with self.assertRaisesRegex(core.Problem,"date order"):
            self.approve("C-003","CIV.120")
        with self.assertRaisesRegex(core.Problem,"fall below"):
            self.approve("Z-002","CIV.120")
        self.assertEqual(self.activity("CIV.120")["progress"],60)

    def test_double_approval_is_transactional(self):
        self.sample()
        id_=self.get("C-001")["id"]
        body=dict(action="approve",reviewer="Test planner",wbs="CIV.110")
        def attempt():
            try:
                self.db.decide(id_,body)
                return 200
            except core.Problem as e:
                return e.status
        with ThreadPoolExecutor(2) as w:
            flags=list(w.map(lambda _:attempt(),range(2)))
        self.assertEqual(sorted(flags),[200,409])
        self.assertEqual(len(self.db.updates()),1)

    def test_same_day_cross_source_conflict(self):
        self.sample()
        self.approve("C-003","CIV.120")
        self.db.quick(entry())
        with self.assertRaisesRegex(core.Problem,"one per activity per day"):
            self.approve("Z-001","CIV.120")

    def test_import_conflicting_duplicate_does_not_overwrite(self):
        self.sample()
        raw=(ROOT/"samples/civil_daily.csv").read_text()
        b=self.db.ingest("civil","revised.csv",raw.replace("65,North trench","66,North trench").encode())
        self.assertEqual(b["skipped"],4)
        self.assertEqual(b["accepted"],0)
        self.assertEqual(len(b["errors"]),2)
        self.assertEqual(self.get("C-001")["progress"],65)

    def test_bad_headers_do_not_register_import(self):
        with self.assertRaisesRegex(core.Problem,"Missing required"):
            self.db.ingest("mep","bad.csv",b"random,column\n1,2")
        self.assertEqual(self.db.imports(),[])

    def test_baseline_is_not_silently_rewritten(self):
        self.sample()
        raw=(ROOT/"samples/baseline.csv").read_text().replace("Excavate north trench","Excavate east trench")
        b=self.db.ingest("schedule","changed.csv",raw.encode())
        self.assertEqual(b["accepted"],0)
        self.assertEqual(b["skipped"],11)
        self.assertEqual(len(b["errors"]),1)
        self.assertEqual(self.activity("CIV.110")["task"],"Excavate north trench")

    def test_repeat_manual_reference_rejected(self):
        self.db.quick(entry())
        with self.assertRaises(core.Problem) as e:
            self.db.quick(entry())
        self.assertEqual(e.exception.status,409)

    def test_validation_and_safe_export(self):
        for fields,pattern in (({"observed":"2026-02-30"},"valid YYYY-MM-DD"),
                               ({"progress":"NaN"},"0 to 100"),
                               ({"finished":"2026-12-07"},"100%"),
                               ({"started":"2026-12-09"},"after the report date")):
            with self.subTest(fields=fields),self.assertRaisesRegex(core.Problem,pattern):
                core.report(entry(**fields))
        raw=core.as_csv(["v"],[{"v":"  =SUM(1,2)"},{"v":"plain"}]).decode("utf-8-sig")
        self.assertEqual(list(csv.DictReader(io.StringIO(raw)))[0]["v"],"'  =SUM(1,2)")


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.server=Server(0,Store(Path(self.tmp.name)/"http.db"))
        self.worker=threading.Thread(target=self.server.serve_forever,kwargs={"poll_interval":.02},daemon=True)
        self.worker.start()
        self.addCleanup(self.stop)
        self.url=f"http://127.0.0.1:{self.server.server_port}"

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.worker.join(timeout=2)

    def request(self,p,data=None,headers=None):
        b=None if data is None else json.dumps(data).encode()
        h={} if b is None else {"Content-Type":"application/json","X-SiteSync":"1"}
        req=Request(self.url+p,b,h|(headers or {}))
        with urlopen(req,timeout=4) as r:
            return r.read(),r.headers

    def call(self,p,data=None,headers=None):
        return json.loads(self.request(p,data,headers)[0])

    def test_home_health_and_local_guards(self):
        content, headers=self.request("/")
        self.assertIn(b"SiteSync",content)
        self.assertIn("frame-ancestors 'none'",headers["Content-Security-Policy"])
        self.assertEqual(self.call("/api/health")["status"],"ok")
        with self.assertRaises(HTTPError) as e:
            self.call("/api/demo",{},{"Origin":"https://example.invalid"})
        self.assertEqual(e.exception.code,403)
        with self.assertRaises(HTTPError) as e:
            self.call("/api/demo",{},{"X-SiteSync":"0"})
        self.assertEqual(e.exception.code,415)

    def test_approve_export_loop(self):
        self.call("/api/demo",{})
        q=self.call("/api/reports")["reports"]
        id_=next(x["id"] for x in q if x["reference"]=="C-001")
        self.call(f"/api/reports/{id_}/decision",dict(action="approve",wbs="CIV.110",reviewer="HTTP Planner"))
        p,hdr=self.request("/export/approved.csv?as_of=2026-12-10")
        self.assertIn("attachment",hdr["Content-Disposition"])
        rows=list(csv.DictReader(io.StringIO(p.decode("utf-8-sig"))))
        self.assertEqual(rows[0]["reviewer"],"HTTP Planner")
        self.assertEqual(rows[0]["reference"],"C-001")
        self.assertEqual(rows[0]["filename"],"civil_daily.csv")

    def test_upload_and_csv_export(self):
        sample=(ROOT/"samples/baseline.csv").read_bytes()
        result=self.call("/api/import",dict(profile="schedule",filename="baseline.csv",content=base64.b64encode(sample).decode()))
        self.assertEqual(result["accepted"],12)
        p,_=self.request("/export/schedule.csv?as_of=2026-12-08")
        self.assertEqual(len(list(csv.DictReader(io.StringIO(p.decode("utf-8-sig"))))),12)

    def test_http_decision_requires_existing_report(self):
        with self.assertRaises(HTTPError) as e:
            self.call("/api/reports/429/decision",dict(action="reject",reviewer="HTTP Planner",note="Fixture"))
        self.assertEqual(e.exception.code,404)


if __name__=="__main__":
    unittest.main()

"""Optional real Chromium smoke test. See README for Playwright setup."""
from __future__ import annotations

import argparse
import base64
import csv
import io
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def main():
    from playwright.sync_api import expect, sync_playwright
    p=argparse.ArgumentParser()
    p.add_argument("--chromium",help="Optional path to a system Chromium executable.")
    p.add_argument("--screenshots",type=Path,help="Save screenshots to this folder.")
    args=p.parse_args()
    if args.screenshots:
        args.screenshots=args.screenshots.resolve()
        args.screenshots.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        cmd=[sys.executable,"run.py","--port","0","--db",str(Path(d)/"smoke.db")]
        with subprocess.Popen(cmd,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8") as proc:
            try:
                first=proc.stdout.readline().strip()
                if not first.startswith("SiteSync is running at "):
                    raise RuntimeError(first or "SiteSync did not start.")
                url=first.split()[-1]
                with sync_playwright() as pw:
                    args_pw={"executable_path":args.chromium} if args.chromium else {}
                    browser=pw.chromium.launch(**args_pw)
                    p=browser.new_page(viewport={"width":1420,"height":920},accept_downloads=True)
                    p.set_default_timeout(10_000)
                    errors=[]
                    p.on("pageerror",lambda e: errors.append(str(e)))
                    p.goto(url,wait_until="networkidle")
                    expect(p.get_by_role("heading",name="From field to schedule.")).to_be_visible()
                    expect(p.get_by_role("tabpanel",name="Capture an observation")).to_be_visible()
                    p.get_by_role("tab",name="Capture an observation").press("ArrowDown")
                    expect(p.get_by_role("tabpanel",name="Confirm the activity")).to_be_visible()
                    p.get_by_role("link",name="Verify schedule updates").click()
                    expect(p.get_by_role("tabpanel",name="Publish and verify")).to_be_visible()
                    p.get_by_role("tabpanel",name="Publish and verify").get_by_role("link",name="Open P6 handoff").click()
                    expect(p.get_by_role("heading",name="P6 handoff",exact=True)).to_be_visible()
                    expect(p).to_have_url(url+"/workspace#p6")
                    p.get_by_role("button",name="Schedule",exact=True).click()
                    expect(p.get_by_role("heading",name="Project schedule")).to_be_visible()
                    p.get_by_role("button",name="Load sample project").click()
                    expect(p.get_by_role("status")).to_contain_text("25 records")
                    expect(p.get_by_role("heading",name="Plan vs. actual")).to_be_visible()
                    p.locator('[data-team-filter="Civil"]').press("Enter")
                    expect(p.get_by_role("combobox",name="Discipline",exact=True)).to_have_value("Civil")
                    expect(p.get_by_role("row").filter(has_text="INS.420")).to_have_count(0)
                    p.get_by_role("combobox",name="Discipline",exact=True).select_option("")
                    p.get_by_label("Search activities").fill("instrument INS.420")
                    expect(p.get_by_role("row").filter(has_text="INS.420")).to_have_count(1)
                    expect(p.get_by_role("row").filter(has_text="CIV.110")).to_have_count(0)
                    p.get_by_label("Search activities").fill("")
                    for width in (320,768,1024,1440):
                        p.set_viewport_size({"width":width,"height":920})
                        assert p.evaluate("document.documentElement.scrollWidth <= window.innerWidth"),f"Schedule overflows at {width}px"
                        dock=p.locator("#workspace-nav").bounding_box()
                        assert dock and 820 < dock["y"] < 920, f"Navigation must stay at the bottom at {width}px"
                    assert p.locator(".model-stage img").evaluate("img => img.complete && img.naturalWidth > 0")
                    p.get_by_role("button",name="Open review queue").click()
                    expect(p.get_by_role("heading",name="Review queue")).to_be_visible()
                    p.go_back()
                    expect(p.get_by_role("heading",name="Project schedule")).to_be_visible()
                    p.go_forward()
                    expect(p.get_by_role("heading",name="Review queue")).to_be_visible()
                    card=p.locator("details").filter(has_text="C-001")
                    card.locator("summary").click()
                    card.get_by_role("radio",name="Choose CIV.110",exact=True).check()
                    card.get_by_label("Reviewer").fill("Demo planner")
                    card.get_by_role("button",name="Approve & apply").click()
                    expect(p.get_by_role("status")).to_contain_text("applied to CIV.110")
                    expect(card).to_have_count(0)
                    card=p.locator("details").filter(has_text="C-002")
                    card.locator("summary").click()
                    card.get_by_role("radio",name="Choose CIV.110",exact=True).check()
                    card.get_by_role("button",name="Approve & apply").click()
                    expect(p.get_by_role("status")).to_contain_text("applied to CIV.110")
                    expect(card).to_have_count(0)
                    ambiguous=p.locator("details").filter(has_text="E-032")
                    ambiguous.locator("summary").click()
                    expect(ambiguous.locator("summary")).to_contain_text("Needs review")
                    ambiguous.get_by_role("radio",name="Choose ELE.320",exact=True).check()
                    ambiguous.get_by_role("button",name="Approve & apply").click()
                    expect(ambiguous.get_by_role("alert")).to_contain_text("Add a reason")
                    if args.screenshots:
                        p.screenshot(path=str(args.screenshots/"review.png"),animations="disabled",full_page=False)
                    ambiguous.get_by_label("Decision note").fill("No floor level; requesting clarification in demo.")
                    ambiguous.get_by_role("button",name="Reject report").click()
                    expect(p.get_by_role("status")).to_contain_text("Schedule unchanged")
                    p.get_by_role("button",name="Schedule",exact=True).click()
                    row=p.get_by_role("row").filter(has_text="CIV.110")
                    expect(row).to_contain_text("Finished 1d late")
                    row.get_by_role("button",name="View (2)").click()
                    expect(p.get_by_role("dialog").filter(has_text="Approved observations")).to_contain_text("C-002")
                    p.get_by_role("button",name="Close history").click()
                    p.get_by_label("As-of date").fill("2026-12-06")
                    expect(row).to_contain_text("65%")
                    expect(row).not_to_contain_text("Finished 1d late")
                    with p.expect_download() as dl:
                        p.get_by_role("link",name="Approved updates CSV").click()
                    read=Path(dl.value.path()).read_text(encoding="utf-8-sig")
                    assert [r["reference"] for r in csv.DictReader(io.StringIO(read))]==["C-001"]
                    p.get_by_role("button",name="Latest date").click()
                    expect(row).to_contain_text("Finished 1d late")
                    if args.screenshots:
                        p.screenshot(path=str(args.screenshots/"schedule.png"),animations="disabled",full_page=False)
                    p.get_by_role("button",name="Log progress").click()
                    q=p.get_by_role("dialog").filter(has_text="Log site progress")
                    q.get_by_label("Report reference").fill("DEMO-099")
                    q.get_by_label("Observation date").fill("2026-12-10")
                    q.get_by_label("Location").fill("North Pad")
                    q.get_by_label("Activity",exact=True).fill("Poured concrete foundations")
                    q.get_by_label("Activity ID (optional)").fill("CIV.120")
                    q.get_by_label("Completion (%)").fill("30")
                    q.get_by_role("button",name="Send to review").click()
                    expect(p.get_by_role("status")).to_contain_text("waiting for review")
                    expect(p.locator("summary").filter(has_text="DEMO-099")).to_be_visible()
                    p.get_by_role("button",name="Import file",exact=True).click()
                    im=p.get_by_role("dialog").filter(has_text="Import a file")
                    im.get_by_label("Choose a file").set_input_files(ROOT/"samples"/"baseline.csv")
                    im.get_by_role("button",name="Import file",exact=True).click()
                    expect(p.get_by_role("status")).to_contain_text("already imported")
                    expect(p.get_by_role("heading",name="Imports")).to_be_visible()
                    p.locator("summary").filter(has_text="civil_daily.csv").click()
                    expect(p.get_by_text("Completion must be a number",exact=False)).to_be_visible()
                    p.get_by_role("button",name="Audit trail").click()
                    expect(p.get_by_role("table",name="Audit events")).to_contain_text("Demo planner")
                    p.get_by_role("button",name="Time agent").click()
                    agent=p.get_by_role("dialog",name="Time agent")
                    for message, answer in (
                        ("Started testing temperature instruments at 08:10 (INS.420).", "Which discipline"),
                        ("Instrumentation", "Where did the work"),
                        ("Utility Block", "What date"),
                        ("2026-12-11", "Confirm extracted details"),
                    ):
                        agent.get_by_label("Your update").fill(message)
                        agent.get_by_role("button",name="Send",exact=True).click()
                        expect(agent).to_contain_text(answer)
                    expect(agent).to_contain_text("2026-12-11 08:10")
                    if args.screenshots:
                        p.screenshot(path=str(args.screenshots/"time-agent.png"),animations="disabled")
                    agent.get_by_role("button",name="Confirm and save").click()
                    expect(p.get_by_role("status")).to_contain_text("Actuals applied to INS.420")
                    expect(p.get_by_role("row").filter(has_text="INS.420")).to_contain_text("2026-12-11 08:10")
                    p.get_by_role("button",name="Import file",exact=True).click()
                    im.get_by_label("Source format").select_option("text")
                    im.get_by_label("Choose a file").set_input_files(ROOT/"samples"/"daily_report.txt")
                    im.get_by_role("button",name="Import file",exact=True).click()
                    expect(p.get_by_role("status")).to_contain_text("2 auto-applied")
                    p.get_by_role("button",name="Execution history").click()
                    expect(p.get_by_role("row").filter(has_text="CIV.140")).to_contain_text("6.5h elapsed")
                    p.get_by_label("Search history").fill("permit")
                    p.get_by_role("button",name="Search",exact=True).click()
                    proof=p.get_by_role("table",name="Completed activities")
                    expect(proof).to_contain_text("Permit release")
                    expect(proof).not_to_contain_text("CIV.110")
                    p.get_by_role("button",name="Archive this project’s completed activities").click()
                    expect(p.get_by_role("status")).to_contain_text("Archived 2 completed activities")
                    with p.expect_download() as dl:
                        p.get_by_role("link",name="History CSV").click()
                    read=Path(dl.value.path()).read_text(encoding="utf-8-sig")
                    assert [r["wbs"] for r in csv.DictReader(io.StringIO(read))]==["CIV.140"]
                    if args.screenshots:
                        p.screenshot(path=str(args.screenshots/"execution-history.png"),animations="disabled")
                    p.reload(wait_until="networkidle")
                    expect(p.get_by_role("heading",name="Execution history")).to_be_visible()
                    p.get_by_role("button",name="Schedule",exact=True).click()
                    expect(p.get_by_role("row").filter(has_text="CIV.110")).to_contain_text("Finished 1d late")
                    raw=b"Date: 2026-12-11\nInstrumentation at Utility Block finished testing temperature instruments at 12:20 (INS.420)."
                    streamed=p.request.post(url+"/api/import",headers={"X-SiteSync":"1"},data={
                        "profile":"text", "filename":"second-shift.txt", "content":base64.b64encode(raw).decode(), "auto_apply":True})
                    assert streamed.ok and streamed.json()["auto_applied"]==1,streamed.text()
                    expect(p.get_by_role("row").filter(has_text="INS.420")).to_contain_text("2026-12-11 12:20",timeout=12_000)
                    mobile=browser.new_page(viewport={"width":390,"height":844},is_mobile=True,has_touch=True,reduced_motion="reduce")
                    mobile.goto(url,wait_until="networkidle")
                    expect(mobile.get_by_role("heading",name="From field to schedule.")).to_be_visible()
                    assert mobile.evaluate("document.documentElement.scrollWidth <= window.innerWidth"),"Homepage overflows mobile viewport"
                    mobile.set_viewport_size({"width":320,"height":820})
                    assert mobile.evaluate("""() => {
                        const actions = document.querySelector(".hero-copy .site-actions").getBoundingClientRect();
                        const sample = document.querySelector(".hero-record").getBoundingClientRect();
                        return actions.bottom < sample.top && document.documentElement.scrollWidth <= window.innerWidth;
                    }"""),"Homepage hero crowds its sample card at 320px"
                    mobile.set_viewport_size({"width":390,"height":844})
                    mobile.get_by_role("button",name="Menu",exact=True).click()
                    mobile.get_by_role("link",name="P6 pilot",exact=True).click()
                    expect(mobile.get_by_role("button",name="Menu",exact=True)).to_have_attribute("aria-expanded","false")
                    mobile.goto(url+"/workspace",wait_until="networkidle")
                    expect(mobile.get_by_role("heading",name="Project schedule")).to_be_visible()
                    expect(mobile.locator("#workspace-nav").get_by_role("button",name="Schedule")).to_be_in_viewport(ratio=1)
                    expect(mobile.get_by_role("button",name="Audit trail")).to_be_hidden()
                    mobile.get_by_role("button",name="Views").click()
                    expect(mobile.get_by_role("button",name="Execution history")).to_be_in_viewport(ratio=1)
                    expect(mobile.get_by_role("button",name="Audit trail")).to_be_in_viewport(ratio=1)
                    mobile.get_by_role("button",name="Views").press("Escape")
                    expect(mobile.get_by_role("button",name="Views")).to_have_attribute("aria-expanded","false")
                    assert mobile.evaluate("document.documentElement.scrollWidth <= window.innerWidth"),"Page overflows mobile viewport"
                    if args.screenshots:
                        mobile.screenshot(path=str(args.screenshots/"mobile.png"),animations="disabled")
                    mobile.get_by_role("button",name="Log progress").click()
                    expect(mobile.get_by_role("dialog").filter(has_text="Log site progress")).to_be_visible()
                    assert mobile.locator("#quick-dialog").evaluate("(element) => parseFloat(getComputedStyle(element).animationDuration) === 0"),"Reduced motion should suppress dialog animation"
                    mobile.get_by_role("button",name="Close field log").click()
                    mobile.get_by_role("button",name="Time agent").click()
                    expect(mobile.get_by_role("dialog",name="Time agent")).to_be_visible()
                    assert not errors, errors
                    browser.close()
                print("PASS: Chromium homepage, keyboard stages, deep links, mobile menus, intake, planner review, time agent, actuals, history, CSV, and audit.")
            finally:
                proc.terminate()
                proc.wait(timeout=10)


if __name__=="__main__":
    main()

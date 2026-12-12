"""Browser acceptance check using the files produced by the public pilot."""
from __future__ import annotations

import argparse
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from sitesync.server import Server
from sitesync.store import ROOT, Store


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pilot_directory", type=Path)
    source = parser.parse_args().pilot_directory.resolve()
    with tempfile.TemporaryDirectory() as tmp, Server(0, Store(Path(tmp) / "browser.db", "Public pilot browser test")) as server:
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .03}, daemon=True)
        worker.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                context = browser.new_context(accept_downloads=True, viewport={"width": 1366, "height": 870})
                p = context.new_page()
                p.set_default_timeout(10_000)
                errors = []
                p.on("pageerror", lambda error: errors.append(str(error)))
                p.goto(base + "/workspace")
                expect(p.get_by_role("heading", name="Project schedule")).to_be_visible()
                for profile, name in (("schedule", "public-baseline.xer"), ("civil", "parks-progress.csv"),
                                      ("text", "parks-field-note.txt"), ("diary", "parks-closeout-diary.txt")):
                    p.get_by_role("button", name="Import file", exact=True).click()
                    form = p.get_by_role("dialog").filter(has_text="Import a file")
                    form.get_by_label("Source format").select_option(profile)
                    if profile != "schedule":
                        form.get_by_label("Apply high-confidence actuals automatically").uncheck()
                    form.get_by_label("Choose a file").set_input_files(source / name)
                    form.get_by_role("button", name="Import file", exact=True).click()
                    expect(p.get_by_role("status")).to_contain_text(name)
                p.locator("nav").get_by_role("button", name="Review queue").click()
                for remaining in range(4, 0, -1):
                    cards = p.locator("[data-record]")
                    expect(cards).to_have_count(remaining)
                    card = cards.first
                    card.locator("summary").click()
                    card.get_by_role("radio").first.check()
                    card.get_by_label("Reviewer").fill("Browser pilot planner")
                    card.get_by_label("Decision note").fill("Reviewed against the public source data.")
                    card.get_by_role("button", name="Approve & apply").click()
                    expect(cards).to_have_count(remaining - 1)

                p.get_by_role("button", name="P6 handoff").click()
                expect(p.get_by_role("heading", name="Batch preview")).to_be_visible()
                expect(p.locator("summary").filter(has_text="NYC-1004")).to_be_visible()
                p.locator("summary").filter(has_text="NYC-1004").click()
                expect(p.get_by_role("table", name="Proposed activity values")).to_contain_text("2026-07-01")
                p.get_by_label("Planner approving the batch").fill("Browser pilot planner")
                p.get_by_role("button", name="Approve and publish XER").click()
                expect(p.get_by_role("status")).to_contain_text("Batch published")
                batch = p.locator("details").filter(has_text="Awaiting read-back")
                batch.locator("summary").click()
                with p.expect_download() as dl:
                    batch.get_by_role("link", name="Download batch XER").click()
                received = Path(tmp) / "readback.xer"
                dl.value.save_as(received)
                batch.get_by_label("Read-back XER").set_input_files(received)
                batch.get_by_role("button", name="Verify read-back").click()
                expect(p.get_by_role("status")).to_contain_text("matched all 3 activities")
                expect(p.get_by_text("File read-back matched", exact=True)).to_be_visible()

                field = p.get_by_role("button", name="Field controls")
                field.click()
                p.get_by_text("Set weighted stages for an activity").click()
                rules = p.locator("[data-field-action=rules]")
                rules.get_by_label("Activity").select_option("NYC-7001")
                rules.get_by_label("Planned assets").fill("2")
                rules.get_by_label("Stages and weights, in order").fill("BUILD 60\nINSPECT 40")
                rules.get_by_role("button", name="Save completion rules").click()
                expect(p.get_by_role("status")).to_contain_text("Completion rules saved")
                p.get_by_text("0% earned", exact=True).click()
                claim = p.locator("[data-field-action=claim]")
                claim.get_by_label("Asset tag").fill("WORK-01")
                claim.get_by_label("Approved evidence").select_option(index=1)
                claim.get_by_role("button", name="Credit completion stage").click()
                expect(p.get_by_text("30% earned", exact=True)).to_be_visible()

                p.wait_for_function("navigator.serviceWorker.controller !== null")
                context.set_offline(True)
                p.reload(wait_until="domcontentloaded")
                expect(p.get_by_role("button", name="Log progress", exact=True)).to_be_visible()
                p.goto(base, wait_until="domcontentloaded")
                p.get_by_role("button", name="Log progress", exact=True).click()
                quick = p.get_by_role("dialog").filter(has_text="Log site progress")
                quick.get_by_label("Report reference").fill("OFFLINE-BROWSER-01")
                quick.get_by_label("Location").fill("Queens")
                quick.get_by_label("Activity", exact=True).fill("Seawall work")
                quick.get_by_label("Completion (%)").fill("15")
                quick.get_by_label("Evidence photo", exact=False).set_input_files(ROOT / "samples" / "scanned_diary.png")
                quick.get_by_role("button", name="Send to review").click()
                expect(p.get_by_role("button", name="Saved on device (1)")).to_be_visible()
                context.set_offline(False)
                expect(p.get_by_role("button", name="Saved on device (1)")).to_be_hidden(timeout=10_000)
                p.locator("nav").get_by_role("button", name="Review queue").click()
                expect(p.locator("summary").filter(has_text="OFFLINE-BROWSER-01")).to_have_count(1)
                p.locator("summary").filter(has_text="OFFLINE-BROWSER-01").click()
                expect(p.get_by_role("link", name="Download evidence photo")).to_be_visible()
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
            worker.join(timeout=3)
    print("PASS: three public report formats, four browser planner approvals, XER download and read-back, asset credit, offline reload, homepage fallback, and sync.")


if __name__ == "__main__":
    main()

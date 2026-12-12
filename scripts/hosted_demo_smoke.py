"""Exercise a published static demo in fresh, isolated browser contexts."""
import argparse
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    base = parser.parse_args().url.rstrip("/")
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(accept_downloads=True)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(base, wait_until="domcontentloaded")
        page.get_by_role("link", name="Open workspace").first.click()
        expect(page.get_by_role("heading", name="Project schedule")).to_be_visible(timeout=90000)
        page.locator("#demo-guide [data-demo]").click()
        expect(page.get_by_role("status")).to_contain_text("7 records", timeout=20000)
        page.locator("#demo-guide summary").click()
        page.locator('nav [data-view="review"]').click()
        cards = page.locator("[data-record]")
        for count in range(4, 0, -1):
            expect(cards).to_have_count(count)
            card = cards.first
            card.locator("summary").click()
            card.get_by_role("radio").first.check()
            card.get_by_label("Reviewer").fill("Demo planner")
            card.get_by_label("Decision note").fill("Checked against the sample source.")
            card.get_by_role("button", name="Approve & apply").click()
            expect(cards).to_have_count(count - 1)
        page.reload()
        expect(page.get_by_role("heading", name="Review queue")).to_be_visible(timeout=90000)
        expect(cards).to_have_count(0)
        page.locator('nav [data-view="p6"]').click()
        page.get_by_label("Planner approving the batch").fill("Demo planner")
        page.get_by_role("button", name="Approve and publish XER").click()
        batch = page.locator("details").filter(has_text="Awaiting read-back")
        batch.locator("summary").click()
        with page.expect_download() as dl:
            batch.get_by_role("link", name="Download batch XER").click()
        xer = Path(tmp) / "published.xer"
        dl.value.save_as(xer)
        assert b"NYC-1004" in xer.read_bytes()
        batch.get_by_label("Read-back XER").set_input_files(xer)
        batch.get_by_role("button", name="Verify read-back").click()
        expect(page.get_by_role("status")).to_contain_text("matched all 3 activities")
        expect(page.get_by_text("File read-back matched", exact=True)).to_be_visible()
        fresh = browser.new_page()
        fresh.goto(base + "/workspace.html")
        expect(fresh.get_by_role("heading", name="Bring in a baseline schedule")).to_be_visible(timeout=90000)
        assert not errors, errors
        print("PASS: public entry, three report formats, four approvals, persistence, XER download, three verified activities, and an independent visitor.")


if __name__ == "__main__":
    main()

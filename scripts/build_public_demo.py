"""Build the isolated, browser-local version for static hosting."""
import hashlib
import json
import shutil
import urllib.request
import zipfile
from pathlib import Path

from sitesync.server import SAMPLES, STATIC
from sitesync.store import ROOT

BROWSER = ROOT / "deploy/browser"
DIST = ROOT / "public-demo/dist"
PILOT = ROOT / "samples/parks-pilot"
INPUTS = ("public-baseline.xer", "parks-progress.csv", "parks-field-note.txt", "parks-closeout-diary.txt")
RUNTIME = "https://cdn.jsdelivr.net/pyodide/v0.27.7/full/"
GUIDE = """<details class="panel" id="demo-guide" open>
<summary><strong>Try the NYC Parks sample workflow</strong></summary>
<p>This tab holds your own demo. Use sample data. Reloading this tab keeps your edits.</p>
<ol><li>Select <b>Load NYC Parks samples</b> to import a baseline XER, a progress spreadsheet, a field note and a closeout diary.</li>
<li>Open <a href="#review">Review queue</a>. For each of the four observations, choose the matching activity, enter a reviewer name and select <b>Approve &amp; apply</b>.</li>
<li>Open <a href="#p6">P6 handoff</a>, review the three proposed activities, enter a planner name and publish the XER. Download the batch XER, then select it as the read-back file and verify it.</li></ol>
<p>Sample inputs: {links}.</p><button class="button primary" type="button" data-demo>Load NYC Parks samples</button>
</details><p class="notice" id="demo-persistence" hidden>This tab has reached its storage limit. Keep it open and download your XER before closing.</p>"""


def runtime():
    folder = DIST / "runtime"
    folder.mkdir(exist_ok=True)
    def download(name, digest=None):
        target = folder / name
        if not target.exists():
            data = urllib.request.urlopen(RUNTIME + name, timeout=60).read()
            target.write_bytes(data)
        if digest and hashlib.sha256(target.read_bytes()).hexdigest() != digest:
            raise ValueError("Unexpected runtime package digest: " + name)
    for name in ("pyodide.js", "pyodide.asm.js", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"):
        download(name)
    packages = json.loads((folder / "pyodide-lock.json").read_bytes())["packages"]
    def wheel(name):
        info = packages[name]
        download(info["file_name"], info["sha256"])
        for dep in info["depends"]:
            wheel(dep)
    for name in ("sqlite3", "hashlib"):
        wheel(name)


def main():
    DIST.mkdir(parents=True, exist_ok=True)
    src = ROOT / "static"
    for filename, _ in STATIC.values():
        if filename not in ("home.html", "index.html", "app.js", "offline.js"):
            shutil.copy(src / filename, DIST / filename)
    for license_file in src.glob("*-OFL.txt"):
        shutil.copy(license_file, DIST)
    (DIST/"samples").mkdir(exist_ok=True)
    for name in SAMPLES:
        shutil.copy(ROOT/"samples"/name, DIST/"samples"/name)
    for name in INPUTS:
        shutil.copy(PILOT/name, DIST/"samples"/name)
    def routes(s):
        return s.replace("/workspace#", "/workspace.html#").replace('"/workspace"', '"/workspace.html"')
    (DIST/"index.html").write_text(routes((src/"home.html").read_text(encoding="utf-8")), encoding="utf-8")
    html = (src/"index.html").read_text(encoding="utf-8").replace('<script defer src="/app.js">', '<script defer src="/demo-client.js"></script>\n  <script defer src="/app.js">')
    links = ", ".join(f'<a href="/samples/{name}" download>{name}</a>' for name in INPUTS)
    html = html.replace('<div id="notice"', GUIDE.format(links=links)+'\n    <div id="notice"').replace("Loading workspace…", "Starting the demo engine in your browser…")
    (DIST/"workspace.html").write_text(routes(html), encoding="utf-8")
    app = (src/"app.js").read_text(encoding="utf-8").replace("await fetch(url,", "await window.demoFetch(url,")
    app = app.replace('navigator.serviceWorker?.register("/offline.js").catch(()=>{});','')
    app = app.replace('Load sample project','Load NYC Parks samples').replace('The deliberately invalid Civil row is listed in Imports.','Open Review queue to approve the reports.').replace('Local workspace','Demo tab')
    # The persistent guide is outside the dynamic workspace area and uses the same delegated click handler.
    app = app.replace('The sample project includes reports you can review.', 'The NYC Parks samples include four observations for planner review.')
    (DIST/"app.js").write_text(routes(app), encoding="utf-8")
    for name in ("demo-client.js", "demo-worker.js"):
        shutil.copy(BROWSER/name, DIST/name)
    with zipfile.ZipFile(DIST/"engine.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for file in sorted((ROOT/"sitesync").glob("*.py")):
            archive.write(file,"sitesync/"+file.name)
        archive.write(BROWSER/"browser_api.py", "browser_api.py")
        for name in INPUTS:
            archive.write(PILOT/name,"samples/"+name)
    runtime()


if __name__ == "__main__":
    main()

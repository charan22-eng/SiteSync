"""Use SiteSync's existing HTTP route dispatcher against this tab's SQLite files."""
import base64
import json
from pathlib import Path
from types import SimpleNamespace

from sitesync import core
from sitesync.server import Handler
from sitesync.store import ROOT, Store

FILES = (("schedule", "public-baseline.xer"), ("civil", "parks-progress.csv"),
         ("text", "parks-field-note.txt"), ("diary", "parks-closeout-diary.txt"))
database = Path("/visitor/project.db")
archive = Path("/visitor/history.db")


def restore(snapshot):
    global store
    database.parent.mkdir(exist_ok=True)
    for path, content in zip((database, archive), json.loads(snapshot)):
        if content:
            path.write_bytes(base64.b64decode(content))
    store = Store(database, "NYC Parks · Public demo", archive)


class BrowserRequest(Handler):
    def __init__(self, url, body):
        self.path = url
        self.payload = body
        self.server = SimpleNamespace(store=store, model=None)

    def host_check(self):
        # This adapter receives in-process calls from its own worker only.
        pass

    def body(self):
        return self.payload

    def send_bytes(self, body, content_type, status=200, filename=None):
        binary = filename is not None
        self.result = {"body": base64.b64encode(body).decode() if binary else body.decode(),
                       "binary": binary, "filename": filename, "type": content_type, "status": status}


def dispatch(url, payload):
    data = json.loads(payload)
    req = BrowserRequest(url, data)
    try:
        if url == "/api/demo" and data is not None:
            req.json({"batches": [store.ingest(profile, name, (ROOT/"samples"/name).read_bytes(), False)
                                  for profile, name in FILES]})
        else:
            req.route(data is not None)
    except (core.Problem, ValueError) as error:
        req.json({"error": str(error)}, getattr(error, "status", 400))
    if data is not None and req.result["status"] < 400:
        req.result["snapshot"] = [base64.b64encode(path.read_bytes()).decode() if path.exists() else ""
                                  for path in (database, archive)]
    return json.dumps(req.result)

"""Run the bundled local web app: python run.py --open."""
import argparse
import logging
import os
import threading
import webbrowser
from pathlib import Path

from sitesync.server import Server
from sitesync.store import ROOT, Store


def main():
    parser = argparse.ArgumentParser(description="Run the local SiteSync project.")
    parser.add_argument("--port",type=int,default=8765,help="Loopback port (default: 8765).")
    parser.add_argument("--db",type=Path,default=ROOT/"data/sitesync.db",help="Path to the SQLite file.")
    parser.add_argument("--project", help="Set the project name for this workspace.")
    parser.add_argument("--history-db", type=Path, help="Shared archive file (default: execution-history.sqlite3 beside the workspace database).")
    parser.add_argument("--ollama-model", default=os.environ.get("SITESYNC_OLLAMA_MODEL"),
                        help="Optional installed local Ollama model for Time agent.")
    parser.add_argument("--open",action="store_true",help="Open your default browser.")
    parser.add_argument("--verbose",action="store_true")
    opts = parser.parse_args()
    if not 0 <= opts.port <= 65535:
        parser.error("Port must be between 0 and 65535.")
    logging.basicConfig(level=logging.DEBUG if opts.verbose else logging.INFO, format="%(levelname)s %(message)s")
    try:
        with Server(opts.port, Store(opts.db, opts.project, opts.history_db), opts.ollama_model) as http:
            url = f"http://127.0.0.1:{http.server_port}"
            print(f"SiteSync is running at {url}\nDatabase: {opts.db}\nPress Ctrl+C to stop.", flush=True)
            if opts.open:
                threading.Timer(.25, lambda: webbrowser.open(url)).start()
            http.serve_forever()
    except KeyboardInterrupt:
        print("\nSiteSync stopped.")
    except OSError as e:
        parser.exit(1, f"Could not start SiteSync: {e}\nTry a different port, for example --port 8877.\n")


if __name__ == "__main__":
    main()

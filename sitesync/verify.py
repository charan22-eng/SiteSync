"""Offline integrity checks for a SiteSync P6 evidence ZIP."""
import argparse
import io
import json
from pathlib import Path
import zipfile
import zlib

from . import core, pilot

LIMIT = 128 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(blob, expected=None):
    require(len(blob) <= LIMIT, "Archive too large")
    checksum = pilot.digest(blob)
    require(expected is None or checksum == expected.lower(), "Archive SHA-256 mismatch")
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        names = archive.namelist()
        require(len(names) == len(set(names)), "Duplicate archive entry")
        require(sum(i.file_size for i in archive.infolist()) <= LIMIT, "Expanded archive too large")
        required = {"manifest.json", "working-schedule.xer", "approved-evidence.json"}
        require(required <= set(names), "Missing handoff file")
        manifest = json.loads(archive.read("manifest.json"))
        schedule = archive.read("working-schedule.xer")
        reports = archive.read("approved-evidence.json")
        require(pilot.digest(schedule) == manifest["digest"], "Schedule SHA-256 mismatch")
        require(pilot.digest(reports) == manifest.get("evidence_sha256"),
                "Evidence SHA-256 missing or mismatched")
        xer = pilot.Xer(schedule)
        changes = manifest["changes"]
        require(xer.key == manifest["project_key"], "Wrong project")
        require(isinstance(changes, list) and changes and not pilot.differences(xer, changes),
                "Schedule does not match published changes")
        ids = {item["id"] for change in changes for item in change["evidence"]}
        evidence = json.loads(reports)
        require(ids and len(ids) == len(evidence) and ids == {r["id"] for r in evidence},
                "Report references do not match")
        for report in evidence:
            if "photo" in report or "photo_sha256" in report:
                name = report["photo"]
                require(name in {f"evidence/report-{report['id']}.{ext}" for ext in ("jpg", "png")}
                        and name in names, "Missing or invalid photo")
                require(pilot.digest(archive.read(name)) == report["photo_sha256"], "Photo SHA-256 mismatch")
                required.add(name)
        require(required == set(names), "Unexpected archive entry")
        return dict(batch=manifest["id"], project=xer.key, changes=len(changes),
                    reports=len(ids), photos=len(required) - 3, sha256=checksum)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--sha256", help="Expected ZIP hash received independently")
    args = parser.parse_args()
    try:
        with args.archive.open("rb") as stream:
            result = verify(stream.read(LIMIT + 1), args.sha256)
    except (OSError, ValueError, LookupError, TypeError, AttributeError, RuntimeError,
            core.Problem, zipfile.BadZipFile, zlib.error, ArithmeticError) as exc:
        print(json.dumps(dict(valid=False, error=str(exc))))
        return 1
    print(json.dumps(dict(valid=True, **result)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

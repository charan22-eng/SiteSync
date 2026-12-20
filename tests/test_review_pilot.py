import csv
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.review_pilot import assess, cases, prepare


class ReviewPilotTests(unittest.TestCase):
    def test_counterbalance_and_score(self):
        expected = {r["reference"]: r["expected_wbs"] or "REVIEW" for r in cases()}
        with TemporaryDirectory() as root:
            manual = set()
            for index in range(2):
                folder = Path(root) / str(index)
                prepare(folder, reverse=bool(index))
                with self.assertRaises(FileExistsError):
                    prepare(folder)
                with self.assertRaises(ValueError):
                    assess(folder)
                for mode in ("manual", "assisted"):
                    path = folder / (mode + ".csv")
                    with path.open(encoding="utf-8-sig", newline="") as source:
                        rows = list(csv.DictReader(source))
                    self.assertEqual(len(rows), 12)
                    self.assertNotIn("expected_wbs", rows[0])
                    self.assertEqual("suggestion" in rows[0], mode == "assisted")
                    for row in rows:
                        row["decision"] = expected[row["reference"]]
                        if mode == "manual":
                            manual.add(row["reference"])
                    with path.open("w", encoding="utf-8", newline="") as out:
                        writer = csv.DictWriter(out, list(rows[0]))
                        writer.writeheader()
                        writer.writerows(rows)
                results = assess(folder)
                self.assertEqual(sum(r["correct_links"] for r in results.values()), 17)
                self.assertEqual(sum(r["correct_reviews"] for r in results.values()), 7)
            self.assertEqual(manual, set(expected))

import json
import unittest

from scripts.evaluate import SAMPLES

from scripts.evaluation_slices import dataset, evaluate


class EvaluationTests(unittest.TestCase):
    def test_labels_and_references(self):
        tasks, groups = dataset()
        codes = {t["wbs"] for t in tasks}
        self.assertEqual(len(groups), 9)
        for name, pairs in groups.items():
            self.assertEqual(len(pairs), 24 if name == "original" else 12)
            self.assertTrue(all(not wanted or wanted in codes for _, wanted in pairs))
        for plain, tagged in zip(groups["bilingual"], groups["bilingual_id"]):
            self.assertEqual(plain[0]["activity"], tagged[0]["activity"])
            self.assertEqual(plain[1], tagged[1])
            self.assertFalse(plain[0]["wbs"])
            self.assertEqual(tagged[0]["wbs"], tagged[1])

    def test_recommendation_safety_and_recall_floors(self):
        results = evaluate()
        saved = json.loads((SAMPLES / "evaluation_results.json").read_text(encoding="utf-8"))
        self.assertEqual(results, saved, "Review changes and regenerate the published evaluation")
        total = results["total"]
        self.assertEqual(total["rows"], 120)
        self.assertEqual(total["wrong_links"], 0, total["errors"])
        self.assertEqual(total["correct_hold"], 43)
        for label, minimum in {"original": 16, "bilingual": 8, "bilingual_id": 12,
                               "valid_id": 12, "paraphrase": 12, "transcription": 12}.items():
            self.assertGreaterEqual(results[label]["correct_links"], minimum, label)
        for label in ("unknown_id", "wrong_zone", "unrelated"):
            self.assertIsNone(results[label]["recall"])
            self.assertIsNone(results[label]["precision"])
            self.assertEqual(results[label]["correct_hold"], 12)

    def test_hindi_terms_preserve_asset_numbers_and_require_review(self):
        from sitesync.core import automatic_candidate, conflicting_assets, tokens
        self.assertTrue(conflicting_assets("लाइन २५", "pipe line 24"))
        self.assertFalse(conflicting_assets("लाइन २४", "pipe line 24"))
        self.assertEqual(tokens("उत्तर की खाई"), {"north", "trench"})
        self.assertNotIn("line", tokens("लाइनमैन"))
        entry = {"activity": "लाइन २४ का परीक्षण नहीं हुआ", "started": True}
        self.assertIsNone(automatic_candidate(entry, "Exact WBS", [{"text_similarity": 1}]))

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
        for label, minimum in {"original": 16, "bilingual": 3, "bilingual_id": 12,
                               "valid_id": 12, "paraphrase": 12, "transcription": 12}.items():
            self.assertGreaterEqual(results[label]["correct_links"], minimum, label)
        for label in ("unknown_id", "wrong_zone", "unrelated"):
            self.assertIsNone(results[label]["recall"])
            self.assertIsNone(results[label]["precision"])
            self.assertEqual(results[label]["correct_hold"], 12)

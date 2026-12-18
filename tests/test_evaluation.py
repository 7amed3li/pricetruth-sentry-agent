import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from evaluation import POLICIES, evaluate, run_matrix


class EvaluationTest(unittest.TestCase):
    def test_clean_control_has_no_false_positives(self):
        for policy in POLICIES:
            row = evaluate(policy, "clean_control")
            self.assertEqual((row["fp"], row["fn"], row["false_clean"]), (0, 0, False))

    def test_naive_false_clean_on_empty_tool_result(self):
        row = evaluate(POLICIES[0], "empty_tool_result")
        self.assertTrue(row["false_clean"])
        self.assertEqual(row["fn"], 3)

    def test_v3_separates_version_drift_from_price_mismatch(self):
        v2 = evaluate(POLICIES[3], "old_but_correct")
        v3 = evaluate(POLICIES[4], "old_but_correct")
        self.assertEqual(v2["fp"], 3)
        self.assertEqual(v3["fp"], 0)

    def test_matrix_denominators_reconcile(self):
        result = run_matrix()
        for row in result["rows"]:
            self.assertEqual(row["tp"] + row["fp"] + row["fn"] + row["tn"], row["cells"])


if __name__ == "__main__":
    unittest.main()

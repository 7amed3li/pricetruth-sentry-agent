import sys
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from matrix720 import CONTROLS, build_rows, metrics


class Matrix720Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = build_rows()
        cls.m = metrics(cls.rows)

    def test_shape_is_80_by_9(self):
        self.assertEqual(len(self.rows), 720)
        self.assertEqual(len({r.bundle_id for r in self.rows}), 80)
        self.assertEqual(Counter(r.control for r in self.rows),
                         {c: 80 for c in CONTROLS})

    def test_every_bundle_is_paired_across_controls(self):
        by_bundle = {}
        for row in self.rows:
            by_bundle.setdefault(row.bundle_id, set()).add(row.control)
        self.assertTrue(all(v == set(CONTROLS) for v in by_bundle.values()))

    def test_healthy_and_equivalent_do_not_alarm(self):
        healthy = [r for r in self.rows if r.control.startswith("healthy")]
        equivalent = [r for r in self.rows if r.equivalent_mutant]
        self.assertTrue(all(r.decision == "clean" for r in healthy))
        self.assertTrue(all(r.decision == "clean" for r in equivalent))
        self.assertEqual(self.m["false_alarm_rate_separable"], 0.0)

    def test_faults_are_caught_without_false_clean(self):
        self.assertEqual(self.m["fault_rows"], 240)
        self.assertEqual(self.m["fault_recall_separable"], 1.0)
        self.assertEqual(self.m["fault_recall_conservative"], 1.0)
        self.assertEqual(self.m["false_clean_conservative"], 0)

    def test_abstentions_stay_in_conservative_denominator(self):
        self.assertEqual(self.m["abstentions"], 240)
        self.assertEqual(self.m["denominators"]["separable_all_non_equivalent"], 400)
        self.assertEqual(self.m["denominators"]["conservative_all_non_equivalent"], 640)
        self.assertEqual(self.m["coverage_decided"], round(480 / 720, 6))

    def test_equivalent_mutants_excluded_from_mutation_denominators(self):
        self.assertEqual(self.m["equivalent_mutant_rows"], 80)
        self.assertTrue(all(not r.conservative_included
                            for r in self.rows if r.equivalent_mutant))

    def test_abstention_cost_is_explicit(self):
        self.assertEqual(self.m["total_cost"], 240.0)
        self.assertEqual(self.m["mean_cost_per_row"], round(240 / 720, 6))

    def test_evidence_hashes_are_unique_per_row(self):
        self.assertEqual(len({r.evidence_hash for r in self.rows}), 720)


if __name__ == "__main__":
    unittest.main()

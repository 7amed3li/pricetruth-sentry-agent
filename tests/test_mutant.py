import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mutant import MUTANTS, run_mutant_challenge

class MutantChallengeTest(unittest.TestCase):
    def test_twenty_mutants_no_false_clean(self):
        self.assertEqual(len(MUTANTS), 20)
        result = run_mutant_challenge()
        self.assertEqual(result["control"]["verdict"], "clean")
        self.assertFalse(result["control"]["false_alarm"])
        self.assertEqual(result["false_clean"], 0)
        self.assertGreaterEqual(result["recall"], 0.9)

    def test_every_mutant_points_at_target(self):
        result = run_mutant_challenge()
        missed = [r["id"] for r in result["results"] if not r["caught"]]
        self.assertEqual(missed, [])

if __name__ == "__main__":
    unittest.main()

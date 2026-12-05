import unittest

from criticality_objective import classify, rank_key, summarize


class CriticalityObjectiveTests(unittest.TestCase):
    def test_subcritical_feasible_candidates_approach_one(self):
        self.assertGreater(rank_key(0.9998, 1.30), rank_key(0.9990, 1.20))
        self.assertEqual(classify(0.9998, 1.30), "feasible-subcritical")

    def test_exact_critical_is_accepted_side(self):
        self.assertEqual(classify(1.0, 1.30), "feasible-critical")
        self.assertGreater(rank_key(1.0, 1.30), rank_key(0.9999, 1.20))

    def test_supercritical_does_not_beat_subcritical(self):
        self.assertEqual(classify(1.0001, 1.30), "feasible-supercritical-review")
        self.assertGreater(rank_key(0.9999, 1.30), rank_key(1.0001, 1.30))

    def test_closer_supercritical_is_better_only_within_review_group(self):
        self.assertGreater(rank_key(1.0001, 1.30), rank_key(1.0010, 1.20))

    def test_ppf_infeasible_never_beats_ppf_feasible(self):
        self.assertGreater(rank_key(0.9990, 1.3999), rank_key(1.0, 1.4000))
        self.assertEqual(classify(1.0, 1.4000), "ppf-infeasible")

    def test_infeasible_fallback_reduces_ppf_first(self):
        self.assertGreater(rank_key(0.9990, 1.41), rank_key(1.0, 1.42))

    def test_summary_excludes_infeasible_rows_from_feasible_mean(self):
        rows = [
            {"keff": 0.9990, "ppf": 1.30},
            {"keff": 0.9980, "ppf": 1.31},
            {"keff": 0.9999, "ppf": 1.40},
        ]
        s = summarize(rows)
        self.assertEqual(s["n_feasible_subcritical_or_critical"], 2)
        self.assertEqual(s["n_ppf_infeasible"], 1)
        self.assertAlmostEqual(s["mean_criticality_error_feasible"], 0.0015)

    def test_non_finite_values_rejected(self):
        with self.assertRaises(ValueError):
            rank_key(float("nan"), 1.2)


if __name__ == "__main__":
    unittest.main(verbosity=2)

import unittest

import ranking


def rows_for(base, target, values):
    return [dict(conversion=i, target=t, base_code=b, phases={
        p: {"held_lsb": v, "sense_output_in_adc_lsb": -v} for p in ranking.PHASES})
        for i, (b, t, v) in enumerate(zip(base, target, values, strict=True))]


class RankingTests(unittest.TestCase):
    def test_original_codes_and_opposite_repairs(self):
        base = [64, 0, 127, 31, 95, 64, 64, 86, 43, 0, 127, 64]
        target = [64, 0, 127, 31, 96, 63, 65, 85, 42, 1, 126, 64]
        result = ranking.analyze(reversed(rows_for(base, target, range(12))))["fixed_prefix"]
        self.assertEqual(result["min_wrong_subject_to_max1"], 3)
        self.assertEqual(result["b0_first_repair_ids"], [6, 8, 9, 10])
        self.assertEqual(result["upper_bits_prevent_exact_ids"], [4, 5, 7])
        self.assertEqual([result["required_b0_for_max1"][i] for i in (4, 5, 7)], [1, 0, 0])
        self.assertEqual([result["required_b0_for_exact"][i] for i in (6, 8, 9, 10)], [1, 0, 1, 0])

    def test_mixed_tie_baseline_not_separable_and_both_extremes(self):
        target = [0, 1] * 6
        node = ranking.analyze(rows_for(target, target, [0.0, -0.0] * 6))["rankings"]["read"]["held_lsb"]
        self.assertEqual(node["tie_groups"], [dict(value=0, ids=list(range(12)))])
        for mode in ("one_above", "one_below"):
            result = node[mode]
            self.assertFalse(result["baseline_separable"])
            self.assertEqual(result["partitions"], 2)
            self.assertEqual(result["passing_count_partitions"], 2)
            self.assertEqual(result["best_partition_count"], 2)
            self.assertEqual(result["best_projected_wrong_at_max1"], 6)

    def test_both_polarities_and_finite_bracket(self):
        base = [0] * 12
        target = [0] * 6 + [1] * 6
        result = ranking.analyze(rows_for(base, target, range(12)))["rankings"]["compare"]
        pos, neg = result["held_lsb"]["one_above"], result["sense_output_in_adc_lsb"]["one_below"]
        for direction in (pos, neg):
            self.assertTrue(direction["baseline_separable"])
            self.assertEqual(direction["best_projected_wrong_at_max1"], 0)
            self.assertEqual(direction["best_partition_count"], 1)
            self.assertEqual(direction["best_witness"]["fixed_ids"], list(range(6, 12)))
            self.assertEqual(direction["best_witness"]["regressed_ids"], [])
            self.assertEqual(direction["best_witness"]["projected_codes"], target)
        self.assertEqual(pos["best_witness"]["bracket"], dict(lower_inclusive=5, upper_exclusive=6))
        self.assertEqual(neg["best_witness"]["bracket"], dict(lower_inclusive=-6, upper_exclusive=-5))
        self.assertEqual(pos["baseline_bracket"], dict(lower_inclusive=11, upper_exclusive=None))

    def test_all_high_baseline_and_all_low_projection(self):
        node = ranking.analyze(rows_for([1]*12, [0]*12, [9]*12))["rankings"]["pre"]["held_lsb"]
        self.assertEqual(node["one_above"]["baseline_bracket"], dict(lower_inclusive=None, upper_exclusive=9))
        self.assertEqual(node["one_below"]["baseline_bracket"], dict(lower_inclusive=9, upper_exclusive=None))
        self.assertEqual(node["one_above"]["best_witness"]["fixed_ids"], list(range(12)))
        self.assertEqual(node["one_below"]["best_witness"]["projected_codes"], [0]*12)

    def test_max1_forbids_one_partition_or_all(self):
        base = [2] + [0]*11
        result = ranking.analyze(rows_for(base, [1]*12, [0]*12))["rankings"]["plus5"]["held_lsb"]["one_above"]
        self.assertEqual(result["max1_partitions"], 1)
        self.assertEqual(result["passing_count_partitions"], 0)
        self.assertEqual(result["best_projected_wrong_at_max1"], 12)
        self.assertEqual(result["best_witness"]["projected_codes"], base)
        impossible = ranking.analyze(rows_for(base, [10]+[0]*11, [0]*12))
        self.assertEqual(impossible["fixed_prefix"]["max1_impossible_ids"], [0])
        self.assertIsNone(impossible["fixed_prefix"]["min_wrong_subject_to_max1"])
        self.assertIsNone(impossible["rankings"]["pre"]["held_lsb"]["one_below"]["best_witness"])

    def test_reject_nonfinite_and_invalid_frames(self):
        with self.assertRaises(ValueError):
            ranking.analyze(rows_for([1]*12, [0]*12, [float("nan")]*12))
        with self.assertRaises(ValueError):
            ranking.analyze([])


if __name__ == "__main__":
    unittest.main()

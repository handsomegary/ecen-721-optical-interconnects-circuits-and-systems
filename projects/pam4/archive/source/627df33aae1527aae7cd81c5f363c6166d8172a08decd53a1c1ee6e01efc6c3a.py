import unittest

import compare_study as comparison
import replica_summary as summary


class ReplicaSummary(unittest.TestCase):
    def slots(self):
        result = {}
        for history in summary.design.STIMULI:
            for k in range(12):
                sign = 1 if k % 2 == 0 else -1
                bus = sign*(70 if k != 11 else 49)
                values = {}
                for mode, hold, error in (("native", 2, 4), ("SAME3", 4, 8),
                                         ("CROSS1", 1, 6), ("CROSS3", -6, 3)):
                    values[mode] = dict(master_hold_error_lsb=error, master_hold_minus_bus_lsb=error-1,
                                        handoff_low_error_lsb=error+1, handoff_main_error_lsb=error+2,
                                        hold_motion_lsb=sign*hold, bus_motion_lsb=bus)
                result[history,k] = values
        return result

    def test_larger_opposite_motion_is_not_physical_improvement(self):
        report = summary.summarize_slots(self.slots())
        self.assertEqual(report["native_large_bus_slots"], 33)
        self.assertEqual(report["arms"]["CROSS3"]["opposite_to_native_bus_slots"], 33)
        c = report["contrasts"]["CROSS3_minus_SAME3"]
        self.assertEqual(c["large_step_pairs"], 33)
        self.assertEqual(c["large_step_reduced_absolute_motion"], 0)
        self.assertEqual(c["median_paired_aligned_change_lsb"], -10)
        self.assertEqual(c["median_paired_absolute_motion_change_lsb"], 2)
        self.assertEqual(c["all_slot_absolute_errors"]["master_hold_error_lsb"]["lower_slots"], 36)
        self.assertEqual(c["all_slot_absolute_errors"]["handoff_main_error_lsb"]["median_paired_change_lsb"], -5)

    def test_missing_and_small_bus_samples_have_explicit_coverage(self):
        slots = self.slots()
        slots["alternate",0]["CROSS1"]["hold_motion_lsb"] = None
        slots["alternate",2]["CROSS1"]["bus_motion_lsb"] = 0.5
        report = summary.summarize_slots(slots)
        self.assertEqual(report["arms"]["CROSS1"]["large_step_hold_count"], 32)
        self.assertEqual(report["arms"]["CROSS1"]["large_step_ratio_count"], 31)
        self.assertEqual(report["contrasts"]["CROSS3_minus_CROSS1"]["large_step_pairs"], 32)
        del slots["alternate",0]["CROSS1"]
        with self.assertRaisesRegex(ValueError, "replica coverage"):
            summary.summarize_slots(slots)
        del slots["alternate",0]
        with self.assertRaisesRegex(ValueError, "stimulus"):
            summary.summarize_slots(slots)

    def test_measurements_remain_bound_to_each_aperture(self):
        edges = {}
        for i, edge in enumerate(comparison.EDGES):
            nodes = {n:{"trial":{"target_error_lsb":base+i*step}} for n,base,step in (
                ("bus", -1, 70), ("source", -2, 65), ("hold", -7, 3), ("handoff", -16, 1))}
            edges[edge] = dict(nodes=nodes)
        edges["main"]["nodes"]["source"]["trial"] = None
        obs = summary.observe(dict(edges=edges), "trial")
        self.assertEqual(obs["master_hold_minus_bus_lsb"], -6)
        self.assertEqual((obs["hold_motion_lsb"], obs["bus_motion_lsb"]), (3,70))
        self.assertEqual((obs["handoff_low_error_lsb"], obs["handoff_main_error_lsb"]), (-15,-14))
        self.assertIsNone(obs["source_motion_lsb"])


if __name__ == "__main__":
    unittest.main()

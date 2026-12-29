import unittest

import cancellation_summary as cs
import compare_study as compare


class Cancellation(unittest.TestCase):
    def slots(self):
        slots = {}
        for h in cs.design.STIMULI:
            for k in range(12):
                # Include both bus directions, one small trial bus and a native subthreshold step.
                bus = 80 if k % 2 == 0 else -80
                if k == 11:
                    bus = -49.99
                values = {}
                for arm, scale in (("native", 0.04), ("DIAG", 0.03), ("SAME", 0.06), ("CROSS", -0.01)):
                    values[arm] = dict(bus_motion_lsb=bus, hold_motion_lsb=bus*scale)
                if k == 0:
                    values["CROSS"]["bus_motion_lsb"] = 0.2
                if k == 1:
                    values["SAME"]["hold_motion_lsb"] = None
                slots[h, k] = values
        return slots

    def test_selected_slots_and_paired_directional_effect(self):
        result = cs.summarize_slots(self.slots())
        self.assertEqual(result["native_large_bus_slots"], 33)
        cross = result["by_arm"]["CROSS"]
        self.assertEqual((cross["aligned_slots"], cross["ratio_slots"]), (33, 30))
        self.assertAlmostEqual(cross["median_signed_hold_over_bus"], -0.01)
        change = result["large_step_contrasts"]["CROSS_minus_SAME"]
        self.assertEqual((change["measured"], change["reduced_aligned_motion_slots"]), (30, 30))
        self.assertAlmostEqual(change["median_paired_aligned_hold_change_lsb"], -5.6)
        self.assertIsNone(result["slots"][1]["differences"]["CROSS_minus_SAME"]["hold_motion_lsb"])

    def test_incomplete_mode_and_history_are_rejected(self):
        slots = self.slots()
        slots.pop(("alternate", 0))
        with self.assertRaisesRegex(ValueError, "history"):
            cs.summarize_slots(slots)
        slots = self.slots()
        slots["alternate", 2].pop("CROSS")
        with self.assertRaisesRegex(ValueError, "contrast"):
            cs.summarize_slots(slots)

    def test_acquisition_and_motion_use_matched_edges(self):
        edges = {}
        for i, edge in enumerate(compare.EDGES):
            nodes = {}
            for node, start, step in (("bus", -1, 70), ("source", -2, 65),
                                      ("hold", -7, 3), ("handoff", -16, 1)):
                nodes[node] = {"trial": {"target_error_lsb":start+i*step}}
            edges[edge] = dict(nodes=nodes)
        edges["main"]["nodes"]["source"]["trial"] = None
        obs = cs.observe(dict(edges=edges), "trial")
        self.assertEqual(obs["master_hold_minus_bus_lsb"], -6)
        self.assertEqual((obs["hold_motion_lsb"], obs["bus_motion_lsb"]), (3,70))
        self.assertEqual((obs["handoff_low_error_lsb"], obs["handoff_main_error_lsb"]), (-15,-14))
        self.assertIsNone(obs["source_motion_lsb"])


if __name__ == "__main__":
    unittest.main()

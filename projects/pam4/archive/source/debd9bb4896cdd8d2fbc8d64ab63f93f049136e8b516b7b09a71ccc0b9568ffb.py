import copy
import unittest

import compare_fanout as compare


def fixture(history="plateau"):
    factors = {k: 1 for k in compare.FACTORS}
    factors.update(stimulus=history, hardware_group="shared")
    rows = [dict(conversion=i, target_code=32+i, target_diff_V=i/128, intended_edges_s=[0,1,2],
                 **{k: {"target_error_lsb": -3.0 if k == "handoff_at_low" else 1.0} for k in compare.POINTS})
            for i in range(12)]
    old = dict(state="measured", stage="B", array_id="790972", local_index=2, case_index=110, design=factors, rows=rows)
    new = copy.deepcopy(old)
    new["design"].update(control_case_index=110, hardware_group="split", control_hardware_group="shared")
    new.update(case_index=1, control_global_index=110, control_stage="B", control_sha256="pin",
               control_local_index=2, stage_case_pass=False)
    for row in new["rows"]:
        row["handoff_at_low"]["target_error_lsb"] = -2.0
    return new, old, dict(control_global_index=110, control_sha256="pin")


class CompareTests(unittest.TestCase):
    def test_signed_differences_and_absolute_worst(self):
        cases = [compare.match(*fixture(h)) for h in sorted(compare.HISTORIES)]
        measurement = cases[0]["slots"][0]
        self.assertEqual(measurement["readings_lsb"]["handoff_at_low"]["split_minus_control"], 1)
        self.assertEqual(measurement["handoff_minus_hold_lsb"]["low"]["split"], -3)
        group = compare.summarize(cases)
        self.assertEqual(group["worst_both_apertures_lsb"]["split_minus_control"], -1)
        self.assertFalse(group["stage_group_pass"])

    def test_missing_aperture_remains_unknown(self):
        new, old, pin = fixture("plateau")
        new["rows"][3]["handoff_at_main"] = None
        cases = [compare.match(new, old, pin)] + [compare.match(*fixture(h)) for h in ("alternate", "multilevel")]
        summary = compare.summarize(cases)
        self.assertIsNone(summary["worst_both_apertures_lsb"]["split"])
        self.assertEqual(summary["worst_both_apertures_lsb"]["control"], 3)

    def test_changed_history_or_slot_rejected(self):
        for key in ("history", "slot", "identity"):
            new, old, pin = fixture()
            if key == "history":
                new["design"]["stimulus"] = "alternate"
            elif key == "slot":
                new["rows"][2]["target_code"] += 1
            else:
                pin["control_global_index"] += 1
            with self.assertRaises(ValueError):
                compare.match(new, old, pin)


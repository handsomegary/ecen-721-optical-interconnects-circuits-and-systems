import unittest

import freeze_summary as study


def make_record(history="plateau", conversion=0):
    lsb = 0.00078125
    target = 0.01
    modes = ("native", "FOLLOW", "CAPTURE", "TARGET")
    arms = {}
    for mode in modes:
        arm = {}
        for edge, time in zip(study.EDGES, (38, 55, 65)):
            hold = 2 if edge == "master" else 5
            gate = hold if edge == "master" or mode in ("native", "FOLLOW") else (2 if mode == "CAPTURE" else 0)
            out = {"native": -7, "FOLLOW": -7, "CAPTURE": -3, "TARGET": 1}[mode]
            def node(err):
                return dict(diff_V=target + lsb * err, cm_V=0.75, target_error_lsb=err)
            arm[edge] = dict(time_ps=time, hold=node(hold), cml_input=None if mode == "native" else node(gate),
                             handoff=None if edge == "master" and mode == "native" else node(out))
            if mode != "native":
                arm[edge]["gate_law"] = {"diff_V": node(gate)["diff_V"], "blend": 0 if edge == "master" else 1}
        arms[mode] = arm
    return dict(history=history, conversion=conversion, target_diff_V=target, arms=arms,
                aperture_checks={m: dict(edges_pass=True, source_target_pass=True) for m in modes[1:]})


class MatchedFreezeTests(unittest.TestCase):
    def test_signed_amplitude_and_change_in_magnitude(self):
        row = study.slot_summary(make_record())
        self.assertTrue(row["eligible"])
        self.assertEqual(row["metrics"]["FOLLOW"]["low_gate_change_since_master_lsb"], 3)
        self.assertEqual(row["metrics"]["TARGET"]["low_handoff_minus_gate_lsb"], 1)
        self.assertEqual(row["contrasts"]["TARGET_vs_CAPTURE"]["low"],
                         dict(signed_change_lsb=4, absolute_error_reduction_lsb=2))

    def test_incorrect_setpoint_and_changed_control_are_recorded(self):
        row = make_record()
        row["arms"]["CAPTURE"]["low"]["cml_input"]["diff_V"] += 0.0005
        row["arms"]["FOLLOW"]["main"]["handoff"]["target_error_lsb"] += 0.3
        got = study.slot_summary(row)
        self.assertFalse(got["eligible"])
        self.assertIn("CAPTURE_gate_differential_law", got["fixture_issues"])
        self.assertIn("FOLLOW_native_handoff_differential", got["fixture_issues"])

    def test_missing_edges_and_changed_common_mode_are_excluded_from_counts(self):
        records = {(h, k): make_record(h, k) for h in study.design.STIMULI for k in range(12)}
        row = next(iter(records.values()))
        row["arms"]["TARGET"]["main"]["time_ps"] = None
        row["arms"]["CAPTURE"]["main"]["cml_input"]["cm_V"] += 0.001
        row["arms"]["TARGET"]["main"]["handoff"] = None
        result = study.family_summary(records)
        self.assertEqual(result["eligible_slots"], 35)
        self.assertEqual(result["eligible_handoff_contrasts"]["CAPTURE_vs_FOLLOW"]["low"]["improved_at_least_1lsb"], 35)
        invalid, = (s for s in result["slots"] if not s["eligible"])
        self.assertIn("TARGET_clock_alignment", invalid["fixture_issues"])
        self.assertIn("CAPTURE_common_mode_changed_from_follow", invalid["fixture_issues"])
        self.assertIsNone(invalid["contrasts"]["TARGET_vs_CAPTURE"]["main"]["signed_change_lsb"])
        self.assertEqual(result["eligible_handoff_peaks"]["CAPTURE"]["main"]["signed_value"], -3)

    def test_incomplete_family_rejected(self):
        with self.assertRaises(ValueError):
            study.family_summary({})

    def test_master_gate_law_checks_straddling_ramp_and_measured_gate(self):
        sample = dict(time_s=0.75, trace_bracket_s=(0, 1),
                      fixture_bracket=dict(zip(study.design.CONTROL_NODES, ((0, 0.5), (0, 0)))),
                      nodes={"hold": {"bracket_voltage": {"positive_V": [0.8, 0.9], "negative_V": [0.7, 0.7]}}})
        law = study.comparison.gate_law_at_aperture(sample, "TARGET")
        self.assertAlmostEqual(law["diff_V"], 0.1)
        self.assertAlmostEqual(law["blend"], 0.375)
        row = make_record()
        row["arms"]["CAPTURE"]["master"]["cml_input"]["diff_V"] += 0.0003
        self.assertIn("CAPTURE_bracket_gate_differential_law", study.slot_summary(row)["fixture_issues"])


if __name__ == "__main__":
    unittest.main()

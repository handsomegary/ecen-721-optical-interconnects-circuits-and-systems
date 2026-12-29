"""Regression tests for matched physical-voltage contrasts and fail-closed pairing."""
from copy import deepcopy
import unittest

import compare_shunt as cmp


def point(target, error, cm_error):
    return {"diff_V": target + error * cmp.VLSB, "target_error_lsb": error, "cm_error_mV": cm_error}


def fixture(history="plateau"):
    factors = dict(stimulus=history, source_ohm=1, hold_fF=5, load_per_cell_ohm=1100,
                   parallel_cells=6, primary_tg_parallel=3, degeneration_ohm=125,
                   bypass_tau_ps=4, bypass_fF=32, hardware_group="rc4", index=8)
    rows = []
    targets = [64, 0, 127, 31, 96, 63, 65, 85, 42, 1, 126, 64]
    for i, code in enumerate(targets):
        target = (code - 63.5) * cmp.VLSB
        row = dict(conversion=i, target_code=code, target_diff_V=target,
                   intended_edges_s=[0, 1e-12, 2e-12], measured_edges_s=[0, 1e-12, 2e-12],
                   rc_transient={"strobe_s": 0.25e-12, "master_to_low": None, "low_to_main": None})
        for edge in cmp.APERTURES:
            row["handoff_at_" + edge] = point(target, -3, 0.75)
            row["primary_hold_at_" + edge] = point(target, 1, 3)
        rows.append(row)
    old = dict(case_index=8, local_index=8, stage="A", array_id="794080", state="measured",
               design=factors, rows=rows, portable_sha256="physical_pin")
    new = deepcopy(old)
    new.update(case_index=0, local_index=0, control_global_index=8, control_local_index=8, control_stage="A",
               control_sha256=old["portable_sha256"], stage_case_pass=False,
               checks={k: k != "handoff_diff_pass" for k in cmp.GATES})
    new["design"].update(index=0, hardware_group="loaded", control_case_index=8, control_hardware_group="rc4",
                         shunt_ratio=6, shunt_ohm=183.333 * 6, nominal_diff_fraction=0.75)
    for row in new["rows"]:
        for edge in cmp.APERTURES:
            row["handoff_at_" + edge] = point(row["target_diff_V"], -2, 1.25)
    return new, old, {"control_case_index": 8, "control_sha256": old["portable_sha256"]}


class MatchedComparisonTests(unittest.TestCase):
    def test_loaded_response_and_baseline_voltage_scaled_before_target_subtraction(self):
        out = cmp.compare(*fixture())
        sample = out["slots"][9]
        low = sample["apertures"]["low"]
        self.assertEqual(low["change_in_abs_handoff_error_lsb"], -1)
        self.assertEqual(low["handoff_minus_hold_lsb"]["change"], 1)
        self.assertEqual(low["handoff_cm_error_mV"]["change"], 0.5)
        predicted = 0.75 * low["handoff_diff_V"]["control"]
        self.assertEqual(low["scalar_predicted_diff_V"], predicted)
        self.assertAlmostEqual(low["observed_minus_scalar_lsb"], (low["handoff_diff_V"]["trial"] - predicted) / cmp.VLSB)
        self.assertNotEqual(low["scalar_predicted_error_lsb"], 0.75 * low["handoff_error_lsb"]["control"])

    def test_cross_history_different_targets_use_physical_voltage(self):
        result = cmp.group_summary([cmp.compare(*fixture(h)) for h in cmp.HISTORIES])
        pair = result["plateau_c11_minus_multilevel_c6"]
        self.assertEqual(pair["target_codes"], [64, 65])
        self.assertAlmostEqual(pair["apertures"]["main"]["handoff_diff_lsb"]["trial"], -1)
        self.assertEqual(result["change_in_worst_lsb"], -1)
        self.assertFalse(result["original_gate_pass"])

    def test_missing_measurement_keeps_prediction_and_nulls_observed_difference(self):
        trial, control, pin = fixture()
        trial["rows"][6]["handoff_at_main"] = None
        item = cmp.compare(trial, control, pin)
        main = item["slots"][6]["apertures"]["main"]
        self.assertIsNotNone(main["scalar_predicted_diff_V"])
        self.assertIsNone(main["observed_minus_scalar_lsb"])
        self.assertIsNone(main["change_in_abs_handoff_error_lsb"])
        other = [cmp.compare(*fixture(h)) for h in ("alternate", "multilevel")]
        group = cmp.group_summary([item] + other)
        self.assertIsNone(group["worst_both_lsb"]["trial"])
        self.assertEqual(group["worst_both_lsb"]["control"], 3)
        self.assertIsNone(group["change_in_worst_lsb"])

    def test_rejects_wrong_physical_pair_or_gate(self):
        for mutation in ("index", "control_pin", "physical_value", "history", "target", "gate", "diff_V"):
            with self.subTest(mutation=mutation):
                trial, control, pin = fixture()
                if mutation == "index":
                    trial["control_local_index"] += 1
                elif mutation == "control_pin":
                    control["portable_sha256"] = "other"
                elif mutation == "physical_value":
                    trial["design"]["shunt_ohm"] *= 2
                elif mutation == "history":
                    control["design"]["stimulus"] = "multilevel"
                elif mutation == "target":
                    trial["rows"][0]["target_code"] += 1
                elif mutation == "gate":
                    trial["stage_case_pass"] = True
                else:
                    trial["rows"][4]["handoff_at_low"]["diff_V"] += cmp.VLSB
                with self.assertRaises(ValueError):
                    cmp.compare(trial, control, pin)

    def test_interval_extrema_and_timestamps_remain_bound_to_own_arm(self):
        trial, control, pin = fixture()
        row = trial["rows"][1]
        trace = dict(start_s=1e-12, end_s=2e-12, start={"time_s": 1e-12}, end={"time_s": 2e-12},
                     sample_count=3, handoff_min_lsb=-1, handoff_max_lsb=2, handoff_peak_to_peak_lsb=3,
                     peak_abs_handoff_minus_hold_lsb=2, signed_handoff_minus_hold_at_peak_lsb=-2,
                     handoff_min_time_s=1e-12, handoff_max_time_s=2e-12, peak_abs_handoff_minus_hold_time_s=1.5e-12)
        row["rc_transient"]["low_to_main"] = trace
        result = cmp.compare(trial, control, pin)
        self.assertEqual(result["interval_counts"]["low_to_main"], {"trial": 1, "control": 0, "both": 0})
        self.assertEqual(result["interval_peaks"]["low_to_main"]["trial"]["swing_lsb"]["conversion"], 1)
        trace["handoff_min_time_s"] = 8e-12
        with self.assertRaises(ValueError):
            cmp.compare(trial, control, pin)

import copy
import unittest

from compare_control import LSB_V, aperture, compare


class ControlComparison(unittest.TestCase):
    def setUp(self):
        design = dict(source_ohm=1, hold_fF=5, load_per_cell_ohm=1100, primary_nmos_parallel=2,
                      primary_pmos_parallel=3, stimulus="plateau", parallel_cells=6, degeneration_ohm=250)
        rows = []
        for i in range(12):
            row = dict(conversion=i, target_code=i, intended_edges_s=[38e-12,55e-12,65e-12])
            for node in ("low", "main"):
                row["primary_hold_at_"+node] = dict(diff_V=i*LSB_V)
                row["handoff_at_"+node] = dict(diff_V=(2*i+3)*LSB_V, target_error_lsb=i+3)
            rows.append(row)
        self.control = dict(case_index=210, array_id="790932", design=design, rows=rows)
        self.case = copy.deepcopy(self.control)
        self.case.update(case_index=12)
        self.case["design"].update(control_case_index=210,hardware_group="test",degeneration_ohm=350)

    def test_scaled_transfer_and_comparison(self):
        self.case["rows"].reverse()
        result = compare(self.case, self.control)["apertures"]["main"]
        self.assertAlmostEqual(result["measured"]["slope"], 2.0)
        self.assertAlmostEqual(result["measured"]["peak_fit_residual_lsb"], 0)
        self.assertEqual(result["measured"]["peak_conversion"], 11)
        self.assertEqual(result["peak_error_change_lsb"], 0)

    def test_wrong_slot_or_design_rejected(self):
        for key in ("hold_fF", "primary_pmos_parallel", "control_case_index"):
            case = copy.deepcopy(self.case)
            case["design"][key] += 1
            with self.assertRaises(ValueError):
                compare(case, self.control)
        self.case["rows"][1]["target_code"] += 1
        with self.assertRaises(ValueError):
            compare(self.case, self.control)

    def test_zero_spread_cannot_give_a_gain(self):
        for row in self.case["rows"]:
            row["primary_hold_at_main"]["diff_V"] = 0
        self.assertIsNone(aperture(self.case["rows"], "main")["slope"])

    def test_missing_edge_keeps_fit_and_paired_improvement_unknown(self):
        self.case["rows"][7]["handoff_at_low"] = None
        low = compare(self.case, self.control)["apertures"]["low"]
        self.assertEqual(low["measured"]["valid_slots"], 11)
        self.assertIsNone(low["measured"]["slope"])
        self.assertIsNone(low["peak_error_change_lsb"])

import copy
from pathlib import Path
import unittest
from unittest.mock import patch

import compare_study as comparison


class ComparisonTests(unittest.TestCase):
    def test_polarity_and_interaction(self):
        errors = dict(TARGET=-10.0, EARLY=-6.0, ISO=-3.0, EARLY_ISO=2.0)
        signed, benefit = comparison.contrasts(errors)
        self.assertEqual(signed["interaction"], 1)
        self.assertEqual(signed["early_given_loaded"], 4)
        self.assertEqual(signed["isolate_given_early"], 8)
        self.assertEqual(benefit["isolate_given_early"], 4)
        self.assertEqual(benefit["joint_vs_target"], 8)
        errors["ISO"] = None
        signed, benefit = comparison.contrasts(errors)
        self.assertIsNone(signed["interaction"])
        self.assertIsNone(benefit["early_given_isolated"])
        self.assertEqual(benefit["joint_vs_target"], 8)

    def make_data(self):
        arms, gates = {}, {}
        for group in range(8):
            for h, history in enumerate(comparison.HISTORIES):
                for i in range(12):
                    for edge in comparison.EDGES:
                        slot = {}
                        for m, mode in enumerate(comparison.MODES):
                            gates[group, history, mode] = {"stage_case_pass":False}
                            slot[mode] = dict(target_code=64, target_diff_V=0.000390625, nominal_time_s=55e-12,
                                              signed_error_lsb=(h-1)*(m+1))
                        arms[group,history,i,edge] = slot
        return arms, gates

    def test_complete_factorial_and_missingness(self):
        arms, gates = self.make_data()
        arms[2,"alternate",4,"main"]["EARLY"]["signed_error_lsb"] = None
        result = comparison.join(arms, gates)
        self.assertEqual(result["four_arm_apertures"], 576)
        self.assertEqual(result["fully_comparable"], 575)
        self.assertEqual(len(result["history_triplets"]), 192)
        main = result["half_span_summary"]["main"]
        self.assertEqual(main["EARLY"]["missing"], 1)
        self.assertEqual(main["TARGET"]["median"], 1)
        self.assertEqual(main["EARLY_ISO"]["median"], 4)
        self.assertEqual(main["EARLY"]["median"], 2)

    def test_shifted_target_and_omitted_arm_rejected(self):
        arms, gates = self.make_data()
        s=arms[0,"alternate",0,"main"]
        s["ISO"]["target_code"] = 63
        with self.assertRaises(ValueError):
            comparison.join(arms, gates)
        del s["ISO"]
        with self.assertRaises(ValueError):
            comparison.join(arms, gates)

    def test_reject_input_digest_mismatch(self):
        here=Path(__file__)
        with self.assertRaisesRegex(ValueError,"digest mismatch"):
            comparison.compare(here, here, "0"*64)
        with self.assertRaisesRegex(ValueError,"digest mismatch"):
            comparison.compare(here, here, comparison.pin(here))

    def test_report_binding_to_native_receipts(self):
        paths = {"phase_receipt.json":"phase_sha256","measurements.json":"measurements_sha256",
                 "retirement_receipt.json":"retirement_sha256"}
        case={"case_index":0, **{v:"a"*64 for v in paths.values()}}
        with patch.object(comparison, "pin", return_value="b"*64), self.assertRaisesRegex(ValueError,"digest mismatch"):
            comparison.verify_case_files(Path.cwd(),case,"c"*64,"d"*64)


if __name__ == "__main__":
    unittest.main()


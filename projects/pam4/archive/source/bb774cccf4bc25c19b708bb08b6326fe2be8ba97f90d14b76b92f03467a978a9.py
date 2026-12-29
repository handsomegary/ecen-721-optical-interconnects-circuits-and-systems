"""Check signed, absolute and missing-data contrasts across matched load variants."""
from unittest import TestCase
from unittest.mock import patch
import compare_study as comparison


class LoadContrast(TestCase):
    @patch("compare_study.design.case_spec", return_value={"control_hardware_group":"RC4"})
    def test_same_target_and_extrema(self, _):
        def case(mode,error):
            node = {"handoff":{"trial":{"target_error_lsb":error}}}
            window = {"minimum":{"error_lsb":-1.},"maximum":{"error_lsb":2.*error}}
            return {"case":0,"history":"plateau","mode":mode,"slots":[{
                "conversion":1,"target_code":64,"edges":{"low":{"nodes":node},"main":{"nodes":node}},
                "drain_excursions":{"master_to_low":window,"low_to_main":None}}]}
        a,b,c = [case(mode,v) for mode,v in (("CAP",-4.),("PEAK3",1.),("PEAK6",3.))]
        result = comparison.peaking_contrasts([a,b,c])[0]["minus_cap"]["PEAK3"]
        self.assertEqual(result["low"],{"signed_delta_lsb":5.,"absolute_error_delta_lsb":-3.})
        self.assertIsNone(result["low_to_main"])
        self.assertEqual(result["master_to_low"]["maximum_delta_lsb"],10.)
        c["slots"][0]["target_code"] = 65
        with self.assertRaises(ValueError):
            comparison.peaking_contrasts([a,b,c])

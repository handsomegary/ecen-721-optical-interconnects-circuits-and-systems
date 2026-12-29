import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import gain_summary as summary


def family_fixture():
    cases, controls = [], {}
    for i, history in enumerate(summary.STIMULI):
        controls[i] = dict(design=dict(hardware_group="F",stimulus=history),
                           checks={"slice":False},stage_case_pass=False)
        for j, mode in enumerate(summary.ARMS[1:]):
            slots=[]
            for k in range(12):
                code={1:0,2:127}.get(k,64+k)
                x=(code-63.5)*0.001
                edges={}
                for ei, edge in enumerate(summary.EDGES):
                    signals={}
                    for node in ("hold","handoff"):
                        def reading(offset):
                            history_term=0.003 if i==1 else 0
                            y=2*x+0.002+history_term+offset*0.001
                            return dict(diff_V=x if node=="hold" else y, target_error_lsb=ei+offset,
                                        cm_error_mV=-offset*0.5)
                        signals[node]={"control":reading(0),"trial":reading((2,3,7)[j])}
                    edges[edge]=dict(trial_time_s=55e-12+ei*10e-12, control_time_s=55e-12+ei*10e-12,
                                     nodes=signals)
                slots.append(dict(conversion=k, target_code=code,edges=edges))
            cases.append(dict(case=3*i+j,control=i,mode=mode,history=history,checks={"slice":False},
                              stage_case_pass=False,slots=slots))
    return cases,controls


class GainSummaryTests(unittest.TestCase):
    def test_matched_signed_factorial_and_endpoint_fit(self):
        cases,controls=family_fixture()
        f=summary.family_summary("F",list(reversed(cases)),controls)
        self.assertEqual(len(f["slots"]),72)
        first=f["slots"][0]
        self.assertEqual(first["contrast"]["target_error_lsb"],{
            "RD_only_minus_native":2,"bias_only_minus_native":3,"both_minus_native":7,"interaction":2})
        self.assertEqual(first["contrast"]["cm_error_mV"]["interaction"],-1)
        self.assertEqual(f["signed_contrast_peaks"]["target_error_lsb"]["interaction"]["measured"],72)
        self.assertFalse(f["original_case_gates"]["BIAS520"]["plateau"]["stage_case_pass"])
        self.assertIsNotNone(first["arms"]["native"]["time_s"])
        fit=f["empirical_transfer"]["BIAS520"]["low"]
        self.assertAlmostEqual(fit["endpoint_span_gain_V_per_V"],2)
        self.assertAlmostEqual(fit["plateau_fit_slope_V_per_V"],2)
        self.assertAlmostEqual(fit["plateau_fit_intercept_V"],0.005)
        self.assertAlmostEqual(fit["drain_minus_plateau_fit_mV"]["plateau"]["max_abs"],0)
        self.assertAlmostEqual(fit["drain_minus_plateau_fit_mV"]["alternate"]["signed_value"],3)
        self.assertAlmostEqual(fit["drain_minus_plateau_fit_mV"]["alternate"]["rms_mV"],3)

    def test_missing_observed_aperture_preserves_gate_and_excludes_fit(self):
        cases,controls=family_fixture()
        sample=cases[0]["slots"][1]["edges"]["low"]
        sample["trial_time_s"]=None
        for node in sample["nodes"].values():
            node["trial"]=None
        f=summary.family_summary("F",cases,controls)
        fit=f["empirical_transfer"]["RD80"]["low"]
        self.assertIsNone(fit["endpoint_span_gain_V_per_V"])
        self.assertEqual(fit["plateau_fit_n"],11)
        self.assertIsNone(fit["plateau_fit_slope_V_per_V"])
        self.assertIsNone(fit["drain_minus_plateau_fit_mV"]["alternate"]["rms_mV"])
        peak=f["signed_contrast_peaks"]["cm_error_mV"]["interaction"]
        self.assertEqual((peak["expected"],peak["measured"]),(72,71))
        self.assertEqual(f["signed_contrast_peaks"]["cm_error_mV"]["bias_only_minus_native"]["measured"],72)

    def test_duplicate_history_rejected(self):
        cases,controls=family_fixture()
        with self.assertRaisesRegex(ValueError,"Repeated or unknown"):
            summary.family_summary("F",cases+[cases[0]],controls)

    def test_inconsistent_native_or_missing_arm_rejected(self):
        cases,controls=family_fixture()
        with self.assertRaisesRegex(ValueError,"Incomplete"):
            summary.family_summary("F",cases[1:],controls)
        cases[0]["slots"][0]["edges"]["low"]["nodes"]["handoff"]["control"]["diff_V"]=0.125
        with self.assertRaisesRegex(ValueError,"Native readings differ"):
            summary.family_summary("F",cases,controls)

    def test_paired_tampering_rejected_even_if_hash_claim_preserved(self):
        paired = Mock(spec=Path)
        altered = {"measured_trial_report_sha256": "a"*64, "stage_frontend_pass": 0}
        paired.read_bytes.return_value = json.dumps(altered).encode("utf-8")
        replay = dict(altered, stage_frontend_pass=False)
        with patch("compare_study.compare", return_value=replay):
            with self.assertRaisesRegex(ValueError, "differs from verified report replay"):
                summary.verified_summary(paired, Path("trial.json"), Path("control.json"), "a"*64)


if __name__=="__main__":
    unittest.main()

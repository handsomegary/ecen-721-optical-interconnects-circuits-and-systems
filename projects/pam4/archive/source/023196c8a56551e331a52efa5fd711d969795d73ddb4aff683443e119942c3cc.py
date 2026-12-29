"""Confirm the isolation boundary and unchanged timing and loading."""
import hashlib
import json
import math
import os
from pathlib import Path
import unittest

import study_design as design


class UnmaskedDesign(unittest.TestCase):
    def test_native_correspondence_and_entire_unmodified_control(self):
        authorization = json.loads((design.HERE/"AUTHORIZATION.json").read_bytes())
        native_root = design.HERE.parent / (design.TRIM_NAME + "_RESULTS") / "collect_846395"
        report = Path(os.getenv("PAM4_CONTROL_REPORT", native_root/"study_report.json"))
        retained = design.verify_evidence(report)
        prior = design.prior_input_hashes()
        self.assertEqual(len(prior), 3279)
        self.assertEqual(len(set(authorization["portable_sha256"].values())), 24)
        for i in range(24):
            with self.subTest(i=i):
                f,h = divmod(i,3)
                j = i
                old, before, pin = design._control(j)
                trial, after = design.build(i)
                spec = after["diagnostic"]["case"]
                self.assertEqual(spec["control_case_index"],j)
                self.assertEqual(spec["stimulus"], design.STIMULI[h])
                self.assertEqual(spec["scale_control_case_index"], 6*f+h)
                self.assertEqual(spec["assist_advance_ps"], 6)
                self.assertIs(spec["assist_parked"], False)
                self.assertEqual(spec["study_mode"], "UNMASK")
                self.assertEqual(spec["zero_window_ps"],[])
                self.assertEqual(spec["zero_lane"],0)
                self.assertEqual(authorization["controls"][str(i)], {
                    "control_case_index":j, "control_sha256":pin,
                    "control_phase_sha256":retained[str(j)]["phase_sha256"],
                    "control_measurements_sha256":retained[str(j)]["measurements_sha256"]})
                fingerprint = hashlib.sha256(trial).hexdigest()
                self.assertEqual(fingerprint, authorization["portable_sha256"][str(i)])
                self.assertEqual(fingerprint, after["portable_sha256"])
                self.assertNotIn(fingerprint, prior)
                self.assertEqual({k:v for k,v in before.items() if k not in ("diagnostic","portable_sha256","wave")},
                                 {k:v for k,v in after.items() if k not in ("diagnostic","portable_sha256","wave")})
                self.assertEqual({k:v for k,v in before["diagnostic"].items() if k not in ("case","study_mode","control_sha256")},
                                 {k:v for k,v in after["diagnostic"].items() if k not in ("case","study_mode","control_sha256")})
                self.assertEqual(after["wave"],before["wave"])
                self.assertIsNot(after["wave"],before["wave"])
                self.assertEqual(spec["reference_span_scale"],1.)
                self.assertAlmostEqual(spec["actual_reference_span_V"],after["wave"]["nominal_reference_span_V"])
                self.assertEqual(spec["precharge_bits"],[5,1,0])
                self.assertEqual(spec["precharge_devices"],["SX","SY"])
                self.assertEqual((spec["control_precharge_width_nm"],spec["precharge_width_nm"]),(240,240))
                for k,v in design.precharge_spec().items():
                    self.assertEqual(authorization[k], v)
                self.verify_delta(old,trial)
                self.assertNotIn(b"ti_emph",trial)
                for marker in (b"M_B1_TRIAL_",b"clk3_boost"):
                    self.assertFalse(marker in trial)

    def verify_delta(self,old,trial):
        baseline = old.splitlines(keepends=True)
        after = trial.splitlines(keepends=True)
        delta = [i for i,(a,b) in enumerate(zip(baseline,after,strict=True)) if a!=b]
        self.assertEqual(len(delta),1)
        k = delta[0]
        self.assertTrue(baseline[k].startswith(b"V_ti_zero ") and b"type=pulse" in baseline[k])
        self.assertTrue(after[k].startswith(b"V_ti_zero ") and after[k].endswith(b"type=dc dc=0\n"))
        after[k]=baseline[k]
        self.assertTrue(b"".join(after)==old)

    def test_mismatched_parent_and_repeated_unmask_rejected(self):
        raw,meta,_=design._control(0)
        for src in (raw.replace(b"XCMP5 ",b"wrong5 "),raw.replace(b"V_ti_zero ",b"wrong "),
                    raw.replace(b"CDIAG_FINE_P ",b"wrongP "),raw.replace(b"BTIZeron ",b"wrong "),
                    design.build(0)[0]):
            with self.assertRaises(ValueError):
                design.patch_unmask(src,meta["wave"])

    def test_control_shape_across_conversions(self):
        from zero_patch import zero_factor
        _,data=design.build(0)
        period=data["wave"]["period_s"]
        for i in range(12):
            for ps,want in ((0,0),(1,0),(1.5,0),(2,0),(37,0),(38,0),(38.5,0),(39,0),(40,0),(55,0),(65,0)):
                self.assertAlmostEqual(zero_factor(i*period+ps*1e-12,period),want,places=9)

    def test_original_trial_all_conversion_deadlines(self):
        for i in range(24):
            _, after = design.build(i)
            wave = after["wave"]
            for cv in wave["conversions"]:
                t = cv["trials"][5]
                offset = cv["index"]*wave["period_s"]
                self.assertEqual(t["bit"], 1)
                for field, ps in (("launch_s",440.5),("compare_s",453.5),("read_s",497.5)):
                    self.assertTrue(math.isclose(t[field],offset+ps*1e-12,rel_tol=0.,abs_tol=1e-19))

    def test_duplicate_or_missing_reset_is_rejected(self):
        orig,meta,_ = design._control(0)
        wrong = orig.replace(b"BTIZerop ",b"wrong ")
        trial,new = design.build(0)
        for payload,wave in ((trial,new["wave"]),(wrong,meta["wave"])):
            with self.assertRaises(ValueError):
                design.patch_unmask(payload,wave)

"""Confirm the isolation boundary and unchanged timing and loading."""
import hashlib
import json
import math
import os
from pathlib import Path
import unittest

import study_design as design


class NeutralHistoryDesign(unittest.TestCase):
    def test_native_correspondence_and_entire_unmodified_control(self):
        authorization = json.loads((design.HERE/"AUTHORIZATION.json").read_bytes())
        native_root = design.HERE.parent / (design.ZERO_NAME + "_RESULTS") / "collect_842588"
        report = Path(os.getenv("PAM4_CONTROL_REPORT", native_root/"study_report.json"))
        retained = design.verify_evidence(report)
        prior = design.prior_input_hashes()
        self.assertEqual(len(prior), 3135)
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
                self.assertEqual(spec["study_mode"], "REFERENCE_SPAN")
                self.assertEqual(spec["zero_window_ps"],[1,2,38,39])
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
                self.assertEqual(spec["reference_span_scale"],.96)
                self.assertEqual(spec["actual_reference_span_V"],design.REF_HI-design.REF_LO)
                self.assertAlmostEqual(spec["actual_reference_span_V"],.96*after["wave"]["nominal_reference_span_V"])
                self.assertAlmostEqual(spec["reference_hi_V"]+spec["reference_lo_V"],.90)
                changed = [(l,r) for l,r in zip(old.splitlines(),trial.splitlines(),strict=True) if l!=r]
                self.assertEqual(len(changed),2)
                rails = {b"V_RLO":design.REF_LO,b"V_RHI":design.REF_HI}
                self.assertEqual({l.split()[0] for l,r in changed},set(rails))
                for left,right in changed:
                    self.assertEqual(left.split()[:-1],right.split()[:-1])
                    self.assertEqual(float(right.split()[-1].split(b"=")[1]),rails[left.split()[0]])
                    trial=trial.replace(right,left)
                self.assertTrue(trial==old)
                self.assertNotIn(b"ti_emph",trial)
                for marker in (b"M_B1_TRIAL_",b"clk3_boost"):
                    self.assertFalse(marker in trial)

    def test_control_shape_across_conversions(self):
        from zero_patch import zero_factor
        _,data=design.build(0)
        period=data["wave"]["period_s"]
        for i in range(12):
            for ps,want in ((0,0),(1,0),(1.5,.5),(2,1),(37,1),(38,1),(38.5,.5),(39,0),(40,0),(55,0),(65,0)):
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

    def test_duplicate_or_wrong_reference_is_rejected(self):
        orig,meta,_ = design._control(0)
        wrong = orig.replace(b"V_RLO ",b"V_wrong ")
        trial,new = design.build(0)
        for payload,wave in ((trial,new["wave"]),(wrong,meta["wave"])):
            with self.assertRaises(ValueError):
                design.patch_span(payload,wave)

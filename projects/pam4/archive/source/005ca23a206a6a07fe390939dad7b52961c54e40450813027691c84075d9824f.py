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
        self.assertEqual(len(prior), 3087)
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
                self.assertEqual(spec["study_mode"], "PULSE_HISTORY")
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
                from zero_patch import ZERO_NODES
                self.assertEqual(after["wave"],dict(before["wave"],saved_signals=before["wave"]["saved_signals"]+ZERO_NODES[-1:]))
                self.assertIsNot(after["wave"],before["wave"])
                original=old.splitlines()
                lines=trial.splitlines()
                self.assertEqual(len(lines),len(original)+1)
                self.assertEqual(spec["pulse_edges_ps"], [44,45,52,53])
                self.assertEqual(spec["pulse_fraction"], .2)
                pulse, = [r for r in lines if r.startswith(b"V_ti_emph ")]
                self.assertTrue({b"delay=4.4e-11",b"width=7e-12",b"rise=1e-12",b"fall=1e-12",b"val1=0.9"} <= set(pulse.split()))
                changed=b"((v(ti_zero)-0.2*v(ti_emph))/0.9)"
                self.assertEqual(sum(changed in r for r in lines),2)
                restored=[r.replace(changed,b"(v(ti_zero)/0.9)").removesuffix(b" ti_emph")
                          for r in lines if r!=pulse]
                self.assertTrue(restored==original)
                for marker in (b"M_B1_TRIAL_",b"clk3_boost"):
                    self.assertFalse(marker in trial)

    def test_control_shape_across_conversions(self):
        from zero_patch import zero_factor, pulse_factor
        _,data=design.build(0)
        period=data["wave"]["period_s"]
        for i in range(12):
            for ps,want in ((1,0),(38,0),(43,0),(44,0),(44.5,.5),(45,1),(49,1),(52,1),(52.5,.5),(53,0),(55,0),(65,0)):
                self.assertAlmostEqual(pulse_factor(i*period+ps*1e-12,period),want,places=9)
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

    def test_duplicate_or_wrong_clock_is_rejected(self):
        orig,meta,_ = design._control(0)
        wrong = orig.replace(b"V_ti_zero ",b"V_wrong ")
        trial,new = design.build(0)
        for payload,wave in ((trial,new["wave"]),(wrong,meta["wave"])):
            with self.assertRaises(ValueError):
                design.patch_pulse(payload,wave)

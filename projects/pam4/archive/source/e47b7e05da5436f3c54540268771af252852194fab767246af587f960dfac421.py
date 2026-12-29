"""Confirm the fixed reference trial and every unchanged native electrical line."""
import hashlib
import json
import math
import os
from pathlib import Path
import unittest

import study_design as design


class RestoreDesign(unittest.TestCase):
    def test_native_correspondence_and_entire_unmodified_control(self):
        authorization = json.loads((design.HERE/"AUTHORIZATION.json").read_bytes())
        native_root = design.HERE.parent / (design.CLEAR_NAME + "_RESULTS") / "collect_847367"
        report = Path(os.getenv("PAM4_CONTROL_REPORT", native_root/"study_report.json"))
        retained = design.verify_evidence(report)
        prior = design.prior_input_hashes()
        self.assertEqual(len(prior), 3375)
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
                self.assertEqual(spec["study_mode"], "RESTORE")
                self.assertEqual(spec["neutral_edges_ps"],[])
                self.assertEqual(spec["control_neutral_edges_ps"],[])
                self.assertEqual(spec["mask_dc_V"],0.)
                self.assertEqual(authorization["controls"][str(i)], {
                    "control_case_index":j, "control_sha256":pin,
                    "control_phase_sha256":retained[str(j)]["phase_sha256"],
                    "control_measurements_sha256":retained[str(j)]["measurements_sha256"]})
                fingerprint = hashlib.sha256(trial).hexdigest()
                self.assertEqual(fingerprint, authorization["portable_sha256"][str(i)])
                self.assertEqual(fingerprint, after["portable_sha256"])
                self.assertNotIn(fingerprint, prior)
                self.assertEqual(after["wave"],before["wave"])
                self.assertIsNot(after["wave"],before["wave"])
                self.assertTrue(all(spec[k]==authorization[k]==v for k,v in design.clear_spec().items()))
                self.assertNotIn(b"M_B1_TRIAL_",trial)
                self.assertNotIn(b"clk3_boost",trial)
                self.assertFalse(b"ti_emph" in trial)
                self.assertEqual(spec["reference_span_scale"],1.02)
                self.assertEqual(spec["reference_common_V"],.45)
                self.assertEqual(spec["precharge_width_nm"],240)
                self.assertEqual(spec["control_precharge_width_nm"],240)
                self.assertEqual(spec["precharge_bits"],[5,1,0])
                self.assertEqual(spec["precharge_devices"],["SX","SY"])
                self.assertAlmostEqual(spec["reference_hi_V"],.45+.5*.06374163008917902*1.02,places=15)
                self.assertAlmostEqual(spec["reference_lo_V"],.45-.5*.06374163008917902*1.02,places=15)
                self.assertAlmostEqual(spec["actual_reference_span_V"],before["wave"]["nominal_reference_span_V"]*1.02,places=15)
                self.assertEqual(spec["trim_pq_aF"],{"b5":[6,4],"b1":[4,6],"b0":[9,1]})
                self.assertEqual(spec["control_trim_pq_aF"],{"b5":[6,4],"b1":[4,6],"b0":[9,1]})
                orig,updated=old.splitlines(keepends=True),trial.splitlines(keepends=True)
                changes=[(x,y) for x,y in zip(orig,updated,strict=True) if x!=y]
                self.assertEqual(len(changes),2)
                levels={b"V_RHI":design.REF_HI,b"V_RLO":design.REF_LO}
                self.assertEqual({x.split()[0] for x,y in changes},set(levels))
                for x,y in changes:
                    self.assertEqual(x.rsplit(b"dc=",1)[0],y.rsplit(b"dc=",1)[0])
                    self.assertEqual(float(y.rsplit(b"dc=",1)[1]),levels[x.split()[0]])
                self.assertEqual(before["diagnostic"]["case"]["reference_span_scale"],1.)
                self.assertEqual(before["wave"]["nominal_reference_span_V"],.06374163008917902)

    def test_reject_edited_or_duplicate_reference(self):
        raw,meta,_=design._control(0)
        for marker in (b"XTIClearMain ",b"XTIClearLow ",b"Vti_acq_main ",b"V_RHI ",b"V_RLO ",b"XTrackpA "):
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                design.patch_restore(raw.replace(marker,b"BadMarker "),meta["wave"])
        with self.assertRaises(ValueError):
            design.patch_restore(design.build(0)[0],meta["wave"])

    def test_pwl_and_analytic_clocks(self):
        from study_case import point_value
        wave=design.build(0)[1]["wave"]
        clocks=design.clear_points(wave)
        s=wave["vdd_V"]
        for i in range(12):
            for ps,main,assist,low,eq in ((0,1,1,1,0),(1,1,1,1,0),(1.5,.5,.5,.5,0),
                    (2,0,0,0,0),(3,0,0,0,0),(3.5,0,0,0,.5),(4,0,0,0,1),(37,0,0,0,1),
                    (37.5,0,0,0,.5),(38,0,0,0,0),(39,0,0,0,0),(39.5,.5,.5,.5,0),(40,1,1,1,0),
                    (55,1,1,.5,0),(59,1,.5,0,0),(65,.5,0,0,0),(67,0,0,0,0),
                    (568.5,0,0,0,0),(569,.5,.5,.5,0),(569.5,1,1,1,0)):
                t=i*wave["period_s"]+ps*1e-12
                if t>wave["stop_s"]:
                    continue
                expected=[v*s for level in (main,assist,low,eq) for v in (level,1-level)]
                for label,x,y in zip(design.CLEAR_NODES,expected,design.clear_levels(t,wave),strict=True):
                    self.assertAlmostEqual(x,y,delta=1e-9)
                    self.assertAlmostEqual(x,point_value(clocks[label],t),delta=1e-9)

    def test_reject_wrong_control_comparison(self):
        report_path=design.HERE.parent/(design.CLEAR_NAME+"_RESULTS")/"collect_847367"/"study_report.json"
        report=Path(os.getenv("PAM4_CONTROL_REPORT",report_path))
        with self.assertRaises(ValueError):
            design.verify_evidence(report,report)

    def test_mask_timebase(self):
        for i in range(12):
            for ps,fraction in ((0,0),(1,0),(1.5,.5),(2,1),(37,1),(38,1),(38.5,.5),(39,0),(40,0),(65,0),(568,0)):
                self.assertEqual(design.zero_factor(i/1.75e9+ps*1e-12,1/1.75e9),0.)
                self.assertEqual(design._parent()[0].zero_factor(i/1.75e9+ps*1e-12,1/1.75e9),0.)
                self.assertAlmostEqual(design._parent()[0]._parent()[0]._parent()[0].zero_factor(i/1.75e9+ps*1e-12,1/1.75e9),fraction)

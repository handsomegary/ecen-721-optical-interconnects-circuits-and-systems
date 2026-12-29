"""Confirm the unmasked differential history and every unchanged native electrical line."""
import hashlib
import json
import math
import os
from pathlib import Path
import unittest

import study_design as design


class UnmaskDesign(unittest.TestCase):
    def test_native_correspondence_and_entire_unmodified_control(self):
        authorization = json.loads((design.HERE/"AUTHORIZATION.json").read_bytes())
        native_root = design.HERE.parent / (design.TRIM_NAME + "_RESULTS") / "collect_846398"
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
                self.assertEqual(spec["study_mode"], "UNMASK")
                self.assertEqual(spec["neutral_edges_ps"],[])
                self.assertEqual(spec["control_neutral_edges_ps"],[1,2,38,39])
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
                self.assertNotIn(b"M_B1_TRIAL_",trial)
                self.assertNotIn(b"clk3_boost",trial)
                self.assertFalse(b"ti_emph" in trial)
                self.assertEqual(spec["reference_span_scale"],1.0)
                self.assertEqual(spec["reference_common_V"],.45)
                self.assertEqual(spec["precharge_width_nm"],240)
                self.assertEqual(spec["control_precharge_width_nm"],240)
                self.assertEqual(spec["precharge_bits"],[5,1,0])
                self.assertEqual(spec["precharge_devices"],["SX","SY"])
                self.assertAlmostEqual(spec["reference_hi_V"],.4818708150445895,places=15)
                self.assertAlmostEqual(spec["reference_lo_V"],.4181291849554105,places=15)
                self.assertAlmostEqual(spec["actual_reference_span_V"],before["wave"]["nominal_reference_span_V"],places=15)
                self.assertEqual(spec["trim_pq_aF"],{"b5":[6,4],"b1":[4,6],"b0":[9,1]})
                self.assertEqual(spec["control_trim_pq_aF"],{"b5":[6,4],"b1":[4,6],"b0":[9,1]})
                before_lines,after_lines=old.splitlines(keepends=True),trial.splitlines(keepends=True)
                changed=[(p,q) for p,q in zip(before_lines,after_lines,strict=True) if p!=q]
                self.assertEqual(len(changed),1)
                p,q=changed[0]
                self.assertTrue(p.startswith(b"V_ti_zero ") and b"type=pulse" in p)
                self.assertEqual(q.split()[:4],p.split()[:4])
                self.assertEqual(q.split()[4:],[b"type=dc",b"dc=0"])
                self.assertTrue(trial.replace(q,p,1)==old)

    def test_reject_edited_and_duplicate_unmask(self):
        raw,meta,_=design._control(0)
        for marker in (b"CDIAG_FINE_P ",b"CDIAG_FINE_Q ",b"XCMP5 ",b"XCMP1 ",b"XCMP0 ",b"V_ti_zero ",b"BTIZerop ",b"BTIZeron "):
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                design.patch_unmask(raw.replace(marker,b"BadMarker "),meta["wave"])
        with self.assertRaises(ValueError):
            design.patch_unmask(design.build(0)[0],meta["wave"])

    def test_reject_wrong_control_comparison(self):
        report_path=design.HERE.parent/(design.TRIM_NAME+"_RESULTS")/"collect_846398"/"study_report.json"
        report=Path(os.getenv("PAM4_CONTROL_REPORT",report_path))
        with self.assertRaises(ValueError):
            design.verify_evidence(report,report)

    def test_mask_timebase(self):
        for i in range(12):
            for ps,fraction in ((0,0),(1,0),(1.5,.5),(2,1),(37,1),(38,1),(38.5,.5),(39,0),(40,0),(65,0),(568,0)):
                self.assertEqual(design.zero_factor(i/1.75e9+ps*1e-12,1/1.75e9),0.)
                self.assertAlmostEqual(design._parent()[0].zero_factor(i/1.75e9+ps*1e-12,1/1.75e9),fraction)

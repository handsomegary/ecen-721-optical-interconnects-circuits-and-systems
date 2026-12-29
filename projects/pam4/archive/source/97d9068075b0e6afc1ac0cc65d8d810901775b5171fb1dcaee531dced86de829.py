"""Confirm the reference span change and every unchanged native electrical line."""
import hashlib
import json
import math
import os
from pathlib import Path
import unittest

import study_design as design


class ReferenceSpanDesign(unittest.TestCase):
    def test_native_correspondence_and_entire_unmodified_control(self):
        authorization = json.loads((design.HERE/"AUTHORIZATION.json").read_bytes())
        native_root = design.HERE.parent / (design.ZERO_NAME + "_RESULTS") / "collect_842600"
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
                self.assertEqual(spec["study_mode"], "REFERENCE_SPAN")
                self.assertEqual(spec["neutral_edges_ps"],[1,2,38,39])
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
                self.assertEqual(spec["reference_scale"],.96)
                self.assertEqual(spec["reference_common_V"],.45)
                self.assertAlmostEqual(spec["reference_high_V"],.48059598244280592,places=15)
                self.assertAlmostEqual(spec["reference_low_V"],.41940401755719408,places=15)
                self.assertAlmostEqual(spec["actual_reference_span_V"],.96*before["wave"]["nominal_reference_span_V"],places=15)
                changed=[(a,b) for a,b in zip(old.splitlines(keepends=True),trial.splitlines(keepends=True),strict=True) if a!=b]
                self.assertEqual(len(changed),2)
                self.assertEqual({a.split()[0] for a,b in changed},{b"V_RHI",b"V_RLO"})
                for a,b in changed:
                    self.assertEqual(a.partition(b"dc=")[0],b.partition(b"dc=")[0])
                    high=a.split()[0]==b"V_RHI"
                    self.assertAlmostEqual(float(b.partition(b"dc=")[2]),.48059598244280592 if high else .41940401755719408,places=15)
                    trial=trial.replace(b,a)
                self.assertTrue(trial==old)

    def test_double_application_and_changed_sources_rejected(self):
        raw,meta,pin=design._control(0)
        trial,new=design.build(0)
        with self.assertRaises(ValueError):
            design.patch_span(trial,new["wave"])
        for name in (b"V_RHI ",b"V_RLO "):
            with self.assertRaises(ValueError):
                design.patch_span(raw.replace(name,b"ZUnexpected "),meta["wave"])
        with self.assertRaises(ValueError):
            design.patch_span(raw,dict(meta["wave"],nominal_reference_span_V=.061))

    def test_mask_timebase(self):
        for i in range(12):
            for ps,fraction in ((0,0),(1,0),(1.5,.5),(2,1),(37,1),(38,1),(38.5,.5),(39,0),(40,0),(65,0),(568,0)):
                self.assertAlmostEqual(design.zero_factor(i/1.75e9+ps*1e-12,1/1.75e9),fraction)

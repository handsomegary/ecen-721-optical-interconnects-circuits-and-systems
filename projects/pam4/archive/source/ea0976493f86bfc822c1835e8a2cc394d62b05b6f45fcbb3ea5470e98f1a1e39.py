"""Confirm the pulse change and every unchanged native electrical line."""
import hashlib
import json
import math
import os
from pathlib import Path
import unittest

import study_design as design


class PulseHistoryDesign(unittest.TestCase):
    def test_native_correspondence_and_entire_unmodified_control(self):
        authorization = json.loads((design.HERE/"AUTHORIZATION.json").read_bytes())
        native_root = design.HERE.parent / (design.ZERO_NAME + "_RESULTS") / "collect_842600"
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
                self.assertEqual(spec["study_mode"], "PULSE_HISTORY")
                self.assertEqual(spec["neutral_edges_ps"],[1,2,38,39])
                self.assertEqual(authorization["controls"][str(i)], {
                    "control_case_index":j, "control_sha256":pin,
                    "control_phase_sha256":retained[str(j)]["phase_sha256"],
                    "control_measurements_sha256":retained[str(j)]["measurements_sha256"]})
                fingerprint = hashlib.sha256(trial).hexdigest()
                self.assertEqual(fingerprint, authorization["portable_sha256"][str(i)])
                self.assertEqual(fingerprint, after["portable_sha256"])
                self.assertNotIn(fingerprint, prior)
                self.assertEqual(after["wave"],dict(before["wave"],saved_signals=before["wave"]["saved_signals"]+["ti_emph"]))
                self.assertNotIn(b"M_B1_TRIAL_",trial)
                self.assertNotIn(b"clk3_boost",trial)
                lines=trial.splitlines(keepends=True)
                self.assertEqual(spec["emphasis_gain"],1.2)
                self.assertEqual(spec["emphasis_edges_ps"],[44,45,52,53])
                self.assertEqual(len(lines),len(old.splitlines())+1)
                recovered=[]
                pulse_lines=0
                modified=0
                for line in lines:
                    if line.startswith(b"V_ti_emph "):
                        pulse_lines+=1
                        self.assertIn(b"delay=4.4e-11 ",line)
                        self.assertIn(b"width=7e-12 ",line)
                        self.assertIn(b"rise=1e-12 ",line)
                        self.assertIn(b"fall=1e-12 ",line)
                        continue
                    if line.startswith(b"save "):
                        line=line.removesuffix(b" ti_emph\n")+b"\n"
                    if line.startswith((b"BTIZerop ",b"BTIZeron ")):
                        self.assertNotIn(b"ti_target",line)
                        self.assertIn(b"((v(ti_zero)-0.2*v(ti_emph))/0.9)",line)
                        line=line.replace(b"((v(ti_zero)-0.2*v(ti_emph))/0.9)",b"(v(ti_zero)/0.9)")
                        modified+=1
                    recovered.append(line)
                self.assertEqual((pulse_lines,modified),(1,2))
                self.assertTrue(b"".join(recovered)==old)

    def test_double_application_and_changed_sources_rejected(self):
        raw,meta,pin=design._control(0)
        trial,new=design.build(0)
        with self.assertRaises(ValueError):
            design.patch_pulse(trial,new["wave"])
        for name in (b"BTIZerop ",b"BTIZeron ",b"V_ti_zero ",b"save "):
            with self.assertRaises(ValueError):
                design.patch_pulse(raw.replace(name,b"ZUnexpected "),meta["wave"])

    def test_live_pulse(self):
        for i in range(12):
            for ps,fraction in ((0,0),(38,0),(40,0),(44,0),(44.5,.5),(45,1),(49,1),
                                (52,1),(52.5,.5),(53,0),(55,0),(65,0),(568,0)):
                self.assertAlmostEqual(design.pulse_factor(i/1.75e9+ps*1e-12,1/1.75e9),fraction)
        for t,p in ((0,52e-12),(float("nan"),1/1.75e9),(0,float("inf"))):
            with self.assertRaises(ValueError):
                design.pulse_factor(t,p)

    def test_mask_timebase(self):
        for i in range(12):
            for ps,fraction in ((0,0),(1,0),(1.5,.5),(2,1),(37,1),(38,1),(38.5,.5),(39,0),(40,0),(65,0),(568,0)):
                self.assertAlmostEqual(design.zero_factor(i/1.75e9+ps*1e-12,1/1.75e9),fraction)

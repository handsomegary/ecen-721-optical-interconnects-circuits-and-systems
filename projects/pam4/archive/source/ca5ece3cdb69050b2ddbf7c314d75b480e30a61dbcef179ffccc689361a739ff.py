"""Confirm the neutral-window change and every unchanged native electrical line."""
import hashlib
import json
import math
import os
from pathlib import Path
import unittest

import study_design as design


class ZeroHistoryDesign(unittest.TestCase):
    def test_native_correspondence_and_entire_unmodified_control(self):
        authorization = json.loads((design.HERE/"AUTHORIZATION.json").read_bytes())
        native_root = design.HERE.parent / (design.ASSIST_NAME + "_RESULTS") / "collect_834006"
        report = Path(os.getenv("PAM4_CONTROL_REPORT", native_root/"study_report.json"))
        retained = design.verify_evidence(report)
        prior = design.prior_input_hashes()
        self.assertEqual(len(prior), 3039)
        self.assertEqual(len(set(authorization["portable_sha256"].values())), 24)
        for i in range(24):
            with self.subTest(i=i):
                f,h = divmod(i,3)
                j = 6*f+3+h
                old, before, pin = design._control(j)
                trial, after = design.build(i)
                spec = after["diagnostic"]["case"]
                self.assertEqual(spec["control_case_index"],j)
                self.assertEqual(spec["stimulus"], design.STIMULI[h])
                self.assertEqual(spec["study_mode"], "ZERO_HISTORY")
                self.assertEqual(spec["neutral_edges_ps"],[1,2,38,39])
                self.assertEqual(authorization["controls"][str(i)], {
                    "control_case_index":j, "control_sha256":pin,
                    "control_phase_sha256":retained[str(j)]["phase_sha256"],
                    "control_measurements_sha256":retained[str(j)]["measurements_sha256"]})
                fingerprint = hashlib.sha256(trial).hexdigest()
                self.assertEqual(fingerprint, authorization["portable_sha256"][str(i)])
                self.assertEqual(fingerprint, after["portable_sha256"])
                self.assertNotIn(fingerprint, prior)
                self.assertEqual(after["wave"],dict(before["wave"],saved_signals=before["wave"]["saved_signals"]+design.ZERO_NODES))
                self.assertNotIn(b"M_B1_TRIAL_",trial)
                self.assertNotIn(b"clk3_boost",trial)
                lines=trial.splitlines(keepends=True)
                new_names=(b"BTIZerop",b"BTIZeron",b"V_ti_zero")
                self.assertEqual(len(lines),len(old.splitlines())+3)
                self.assertEqual({line.split()[0] for line in lines if line.split() and line.split()[0] in new_names},set(new_names))
                recovered=[]
                for line in lines:
                    if line.split() and line.split()[0] in new_names:
                        self.assertNotIn(b"ti_target",line)
                        if line.startswith(b"V_ti_zero"):
                            self.assertIn(b"delay=1e-12 ",line)
                            self.assertIn(b"width=3.6e-11 ",line)
                        continue
                    if line.startswith(b"save "):
                        line=line.removesuffix(b" ti_zero ti_history_p ti_history_n\n")+b"\n"
                    for side in (b"p",b"n"):
                        if line.startswith(b"BTITarget"+side+b" "):
                            line=line.replace(b"(ti_history_"+side,b"(in"+side,1)
                    recovered.append(line)
                self.assertTrue(b"".join(recovered)==old)

    def test_double_application_and_changed_sources_rejected(self):
        raw,meta,pin=design._control(3)
        trial,new=design.build(0)
        with self.assertRaises(ValueError):
            design.patch_zero(trial,new["wave"])
        for name in (b"BTITargetp ",b"V_trial1 ",b"save "):
            with self.assertRaises(ValueError):
                design.patch_zero(raw.replace(name,b"ZUnexpected "),meta["wave"])

    def test_mask_timebase(self):
        for i in range(12):
            for ps,fraction in ((0,0),(1,0),(1.5,.5),(2,1),(37,1),(38,1),(38.5,.5),(39,0),(40,0),(65,0),(568,0)):
                self.assertAlmostEqual(design.zero_factor(i/1.75e9+ps*1e-12,1/1.75e9),fraction)

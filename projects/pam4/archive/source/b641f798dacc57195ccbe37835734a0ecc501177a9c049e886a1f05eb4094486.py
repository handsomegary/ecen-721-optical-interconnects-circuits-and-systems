"""Confirm a single local trial change and every unchanged native electrical line."""
import hashlib
import json
import math
import os
from pathlib import Path
import unittest

import study_design as design


class BitOneTrialDesign(unittest.TestCase):
    def test_native_correspondence_and_entire_unmodified_control(self):
        authorization = json.loads((design.HERE/"AUTHORIZATION.json").read_bytes())
        native_root = design.HERE.parent / (design.ASSIST_NAME + "_RESULTS") / "collect_834006"
        report = Path(os.getenv("PAM4_CONTROL_REPORT", native_root/"study_report.json"))
        retained = design.verify_evidence(report)
        prior = design.prior_input_hashes()
        self.assertEqual(len(prior), 2991)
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
                self.assertEqual(spec["study_mode"], "B1_TRIAL_ASSIST")
                self.assertEqual(spec["b1_trial_pulldown_count"],2)
                self.assertEqual(spec["b1_compare_delay_ps"],0)
                self.assertEqual(authorization["controls"][str(i)], {
                    "control_case_index":j, "control_sha256":pin,
                    "control_phase_sha256":retained[str(j)]["phase_sha256"],
                    "control_measurements_sha256":retained[str(j)]["measurements_sha256"]})
                fingerprint = hashlib.sha256(trial).hexdigest()
                self.assertEqual(fingerprint, authorization["portable_sha256"][str(i)])
                self.assertEqual(fingerprint, after["portable_sha256"])
                self.assertNotIn(fingerprint, prior)
                self.assertEqual(before["wave"],after["wave"])
                self.assertNotIn("clk3_boost",after["wave"]["saved_signals"])
                rows=trial.splitlines(keepends=True)
                j=next(ii for ii,row in enumerate(rows) if row.startswith(b"XNDOp1 "))
                self.assertEqual(len(rows),len(old.splitlines())+2)
                for row,name,node in zip(rows[j-2:j],(b"M_B1_TRIAL_Z",b"M_B1_TRIAL_OB"),(b"c1z",b"cb1o"),strict=True):
                    self.assertEqual(row.split()[0],name)
                    self.assertEqual(row.split(b"(",1)[1].split(b")",1)[0].split(),[node,b"trial1",b"0",b"0"])
                    unit=next(line for line in rows if line.startswith(b"MN_R0 "))
                    self.assertEqual(row.split(b")",1)[1].strip(),unit.split(b")",1)[1].strip())
                self.assertTrue(b"".join(rows[:j-2]+rows[j:])==old)

    def test_double_application_and_changed_sources_rejected(self):
        raw,meta,pin=design._control(3)
        trial,new=design.build(0)
        with self.assertRaises(ValueError):
            design.patch_b1(trial,new["wave"])
        for name in (b"XNDOp1 ",b"MN_R0 "):
            with self.assertRaises(ValueError):
                design.patch_b1(raw.replace(name,b"ZUnexpected "),meta["wave"])

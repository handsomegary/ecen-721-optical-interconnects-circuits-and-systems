"""Confirm both local gate additions and every unchanged native electrical line."""
import hashlib
import json
import math
import os
from pathlib import Path
import unittest

import study_design as design


class TrialCommandDesign(unittest.TestCase):
    def test_native_correspondence_and_entire_unmodified_control(self):
        authorization = json.loads((design.HERE/"AUTHORIZATION.json").read_bytes())
        native_root = design.HERE.parent / (design.EARLY_NAME + "_RESULTS") / "collect_834577"
        report = Path(os.getenv("PAM4_CONTROL_REPORT", native_root/"study_report.json"))
        retained = design.verify_evidence(report)
        prior = design.prior_input_hashes()
        self.assertEqual(len(prior), 2991)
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
                self.assertEqual(spec["study_mode"], "B1_TRIAL_ASSIST")
                self.assertEqual(spec["b1_trial_assist_nodes"],["c1z","cb1o"])
                self.assertEqual(spec["b1_assist_enable"],"trial1")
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
                self.assertEqual(after["wave"], before["wave"])
                self.assertIsNot(after["wave"],before["wave"])
                original=old.splitlines()
                lines=trial.splitlines()
                anchor=next(i for i,r in enumerate(original) if r.startswith(b"XNDOp1 "))
                self.assertTrue(lines[:anchor]==original[:anchor] and lines[anchor+2:]==original[anchor:])
                for j,(name,node) in enumerate(((b"M_B1_TRIAL_Z",b"c1z"),(b"M_B1_TRIAL_OB",b"cb1o"))):
                    line=lines[anchor+j]
                    self.assertEqual(line.split()[0],name)
                    self.assertEqual(line.split(b"(",1)[1].split(b")",1)[0].split(),[node,b"trial1",b"0",b"0"])
                    start=next(i for i,r in enumerate(original) if r.startswith(b"subckt SAR_NDINV2 "))
                    template=next(r for r in original[start:] if r.startswith(b"MN_R0 "))
                    self.assertTrue(template.split(b")",1)[1]==line.split(b")",1)[1])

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
        wrong = orig.replace(b"V_trial1 ",b"V_wrong ")
        trial,new = design.build(0)
        for payload,wave in ((trial,new["wave"]),(wrong,meta["wave"])):
            with self.assertRaises(ValueError):
                design.patch_b1(payload,wave)

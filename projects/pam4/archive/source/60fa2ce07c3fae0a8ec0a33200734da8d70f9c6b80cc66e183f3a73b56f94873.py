"""Confirm both local gate additions and every unchanged native electrical line."""
import hashlib
import json
import math
import os
from pathlib import Path
import unittest

import study_design as design


class BitTwoSwitchDesign(unittest.TestCase):
    def test_native_correspondence_and_entire_unmodified_control(self):
        authorization = json.loads((design.HERE/"AUTHORIZATION.json").read_bytes())
        native_root = design.HERE.parent / (design.EARLY_NAME + "_RESULTS") / "collect_834577"
        report = Path(os.getenv("PAM4_CONTROL_REPORT", native_root/"study_report.json"))
        retained = design.verify_evidence(report)
        prior = design.prior_input_hashes()
        self.assertEqual(len(prior), 2919)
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
                self.assertEqual(spec["study_mode"], "SCALE_B2_Z_SWITCH2")
                self.assertEqual((spec["b2_z_switch_parallel"],spec["b2_o_switch_parallel"]), (2,1))
                self.assertEqual(spec["b1_compare_delay_ps"],0)
                self.assertEqual(authorization["controls"][str(i)], {
                    "control_case_index":j, "control_sha256":pin,
                    "control_phase_sha256":retained[str(j)]["phase_sha256"],
                    "control_measurements_sha256":retained[str(j)]["measurements_sha256"]})
                fingerprint = hashlib.sha256(trial).hexdigest()
                self.assertEqual(fingerprint, authorization["portable_sha256"][str(i)])
                self.assertEqual(fingerprint, after["portable_sha256"])
                self.assertNotIn(fingerprint, prior)
                self.assertEqual({k:v for k,v in before.items() if k not in ("diagnostic","portable_sha256")},
                                 {k:v for k,v in after.items() if k not in ("diagnostic","portable_sha256")})
                self.assertEqual({k:v for k,v in before["diagnostic"].items() if k not in ("case","study_mode","control_sha256")},
                                 {k:v for k,v in after["diagnostic"].items() if k not in ("case","study_mode","control_sha256")})
                old_lines = set(old.splitlines(keepends=True))
                trial_lines = trial.splitlines(keepends=True)
                added = [line for line in trial_lines if line not in old_lines]
                self.assertEqual(len(added),2)
                self.assertEqual(b"".join(line for line in trial_lines if line not in added),old)
                old_names = {line.split()[0] for line in old_lines if line.strip()}
                added_names, added_ends = set(), set()
                for line in added:
                    name, cell = line.rstrip().split(b" ",1)
                    self.assertNotIn(name,old_names)
                    added_names.add(name)
                    matches = [x for x in old_lines if x.rstrip().endswith(b" "+cell)]
                    self.assertEqual(len(matches),1)
                    self.assertEqual(trial_lines[trial_lines.index(matches[0])+1],line)
                    pins,tg = cell.strip().split(b") ")
                    plate,rail,ng,pg,supply = pins[1:].split()
                    self.assertEqual((ng,pg,supply,tg),(b"c2z",b"cb2z",b"vdd",b"SAR_TG"))
                    added_ends.add((plate,rail))
                self.assertEqual(len(added_names),2)
                self.assertEqual(added_ends,{(b"b2p",b"rhi"),(b"b2n",b"rlo")})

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

    def test_duplicate_or_crosswired_gate_is_rejected(self):
        native,_,_ = design._control(3)
        new,_ = design.build(0)
        with self.assertRaises(ValueError):
            design.parallel_z_pair(new)
        # Swap only the selected reference for a Z gate or its O complement.
        for name in (b"XRef2pZ", b"XRef2nO"):
            line = next(x for x in native.splitlines(keepends=True) if x.startswith(name+b" "))
            changed = line.replace(b" rhi ", b" rlo ")
            self.assertNotEqual(changed,line)
            with self.assertRaises(ValueError):
                design.parallel_z_pair(native.replace(line,changed))

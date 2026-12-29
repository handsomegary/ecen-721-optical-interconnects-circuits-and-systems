"""Confirm both local gate additions and every unchanged native electrical line."""
import hashlib
import json
import math
import os
from pathlib import Path
import unittest

import study_design as design


class B3TailDesign(unittest.TestCase):
    def test_native_correspondence_and_entire_unmodified_control(self):
        authorization = json.loads((design.HERE/"AUTHORIZATION.json").read_bytes())
        native_root = design.HERE.parent / (design.EARLY_NAME + "_RESULTS") / "collect_834577"
        report = Path(os.getenv("PAM4_CONTROL_REPORT", native_root/"study_report.json"))
        retained = design.verify_evidence(report)
        prior = design.prior_input_hashes()
        self.assertEqual(len(prior), 2943)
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
                self.assertEqual(spec["study_mode"], "B3_TAIL_ASSIST10")
                self.assertEqual((spec["b3_assist_delay_ps"],spec["b3_tail_copies"]), (10,2))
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
                self.assertEqual(after["wave"],dict(before["wave"],saved_signals=before["wave"]["saved_signals"]+["clk3_boost","XCMP3.tail"]))
                old_lines, lines = old.splitlines(), trial.splitlines()
                def find(rows,prefix):
                    out = [r for r in rows if r.startswith(prefix)]
                    self.assertEqual(len(out),1)
                    return out[0]
                original = old_lines[old_lines.index(find(old_lines,b"subckt SAR_CMP "))+1:old_lines.index(b"ends SAR_CMP")]
                pos = lines.index(find(lines,b"subckt SAR_CMP_B3_TAILASSIST "))
                end = lines.index(b"ends SAR_CMP_B3_TAILASSIST")
                clone = lines[pos+1:end]
                assist = find(clone,b"M7_ASSIST ")
                self.assertTrue(assist.replace(b"M7_ASSIST ",b"M7 ").replace(b"clk_boost",b"clk")==find(original,b"M7 "))
                clone.remove(assist)
                self.assertTrue(clone==original)
                del lines[pos:end+1]
                pulse = find(lines,b"V_clk3_boost ")
                self.assertTrue(pulse.replace(b"clk3_boost",b"clk3").replace(b"3.34e-10",b"3.24e-10").replace(b"2.325e-10",b"2.425e-10")==find(old_lines,b"V_clk3 "))
                lines.remove(pulse)
                for prefix in (b"XCMP3 ",b"save "):
                    lines[lines.index(find(lines,prefix))] = find(old_lines,prefix)
                self.assertTrue(lines==old_lines)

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
        wrong = orig.replace(b"V_clk3 ",b"V_wrong ")
        trial,new = design.build(0)
        for payload,wave in ((trial,new["wave"]),(wrong,meta["wave"])):
            with self.assertRaises(ValueError):
                design.patch_b3(payload,wave)

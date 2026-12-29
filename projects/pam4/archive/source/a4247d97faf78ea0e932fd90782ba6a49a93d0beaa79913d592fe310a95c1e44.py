"""Confirm a single delayed local assist and every unchanged native electrical line."""
import hashlib
import json
import math
import os
from pathlib import Path
import unittest

import study_design as design


class BitThreeRegenDesign(unittest.TestCase):
    def test_native_correspondence_and_entire_unmodified_control(self):
        authorization = json.loads((design.HERE/"AUTHORIZATION.json").read_bytes())
        native_root = design.HERE.parent / (design.ASSIST_NAME + "_RESULTS") / "collect_834006"
        report = Path(os.getenv("PAM4_CONTROL_REPORT", native_root/"study_report.json"))
        retained = design.verify_evidence(report)
        prior = design.prior_input_hashes()
        self.assertEqual(len(prior), 2943)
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
                self.assertEqual(spec["study_mode"], "B3_TAIL_ASSIST10")
                self.assertEqual((spec["b3_tail_delay_ps"],spec["b3_added_tail_count"]), (10,1))
                self.assertEqual(spec["b1_compare_delay_ps"],0)
                self.assertEqual(authorization["controls"][str(i)], {
                    "control_case_index":j, "control_sha256":pin,
                    "control_phase_sha256":retained[str(j)]["phase_sha256"],
                    "control_measurements_sha256":retained[str(j)]["measurements_sha256"]})
                fingerprint = hashlib.sha256(trial).hexdigest()
                self.assertEqual(fingerprint, authorization["portable_sha256"][str(i)])
                self.assertEqual(fingerprint, after["portable_sha256"])
                self.assertNotIn(fingerprint, prior)
                w=before["wave"]
                self.assertEqual(after["wave"],dict(w,saved_signals=w["saved_signals"]+["clk3_boost","XCMP3.tail"]))
                self.assertEqual([t["bit"] for t in w["conversions"][0]["trials"]],list(range(6,-1,-1)))
                for cv in w["conversions"]:
                    base=cv["index"]*w["period_s"]
                    for bit,at in ((3,324.5),(2,396.),(1,453.5)):
                        self.assertAlmostEqual((cv["trials"][6-bit]["compare_s"]-base)*1e12,at)
                lines=trial.splitlines()
                start=next(n for n,x in enumerate(lines) if x.startswith(b"subckt SAR_CMP_B3_TAILASSIST "))
                end=lines.index(b"ends SAR_CMP_B3_TAILASSIST")
                source=lines.index(b"ends SAR_CMP")
                original=lines[next(n for n,x in enumerate(lines) if x.startswith(b"subckt SAR_CMP "))+1:source]
                added=[x for x in lines[start+1:end] if x.startswith(b"M7_ASSIST ")]
                self.assertEqual(len(added),1)
                self.assertEqual(added[0].replace(b"M7_ASSIST ",b"M7 ").replace(b"clk_boost ",b"clk "),
                                 next(x for x in original if x.startswith(b"M7 ")))
                self.assertEqual([x for x in lines[start+1:end] if x not in added],original)
                del lines[start:end+1]
                boost=[x for x in lines if x.startswith(b"V_clk3_boost ")]
                self.assertEqual(len(boost),1)
                self.assertIn(b"delay=3.34e-10 ",boost[0])
                self.assertIn(b"width=2.325e-10 ",boost[0])
                lines.remove(boost[0])
                rebuilt=b"\n".join(lines)+b"\n"
                rebuilt=rebuilt.replace(b"clk3 clk3_boost q3p",b"clk3 q3p").replace(b"SAR_CMP_B3_TAILASSIST",b"SAR_CMP")
                rebuilt=rebuilt.replace(b" clk3_boost XCMP3.tail\n",b"\n")
                self.assertTrue(rebuilt==old)

    def test_double_application_and_changed_sources_rejected(self):
        raw,meta,pin=design._control(3)
        trial,new=design.build(0)
        with self.assertRaises(ValueError):
            design.patch_b3(trial,new["wave"])
        for bad in (raw.replace(b"XCMP3 ",b"XCMP3_extra "),raw.replace(b"V_clk3 ",b"V_clk3_extra "),raw.replace(b"M7 ",b"XX ")):
            with self.assertRaises(ValueError):
                design.patch_b3(bad,meta["wave"])

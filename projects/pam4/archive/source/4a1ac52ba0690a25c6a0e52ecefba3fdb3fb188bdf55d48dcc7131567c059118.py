"""Confirm the precharge resizing and every unchanged native electrical line."""
import hashlib
import json
import math
import os
from pathlib import Path
import unittest

import study_design as design


class PrechargeDesign(unittest.TestCase):
    def test_native_correspondence_and_entire_unmodified_control(self):
        authorization = json.loads((design.HERE/"AUTHORIZATION.json").read_bytes())
        native_root = design.HERE.parent / (design.ZERO_NAME + "_RESULTS") / "collect_842600"
        report = Path(os.getenv("PAM4_CONTROL_REPORT", native_root/"study_report.json"))
        retained = design.verify_evidence(report)
        prior = design.prior_input_hashes()
        self.assertEqual(len(prior), 3183)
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
                self.assertEqual(spec["study_mode"], "PRECHARGE")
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
                self.assertEqual(spec["reference_span_scale"],1.0)
                self.assertEqual(spec["reference_common_V"],.45)
                self.assertEqual(spec["precharge_width_nm"],240)
                self.assertEqual(spec["control_precharge_width_nm"],500)
                self.assertEqual(spec["precharge_bits"],[5,1,0])
                self.assertEqual(spec["precharge_devices"],["SX","SY"])
                self.assertAlmostEqual(spec["reference_hi_V"],.4818708150445895,places=15)
                self.assertAlmostEqual(spec["reference_lo_V"],.4181291849554105,places=15)
                self.assertAlmostEqual(spec["actual_reference_span_V"],before["wave"]["nominal_reference_span_V"],places=15)
                self.check_six_changes(old,trial)

    def check_six_changes(self,old,trial):
        # Reverse the clone and exactly six device geometry edits, then compare every byte.
        source=old.decode("ascii").splitlines(keepends=True)
        result=trial.decode("ascii").splitlines(keepends=True)
        def cell(lines,name):
            starts=[i for i,s in enumerate(lines) if s.startswith("subckt "+name+" ")]
            self.assertEqual(len(starts),1)
            return slice(starts[0],lines.index("ends "+name+"\n")+1)
        def undo(new,original):
            donor=next(row.split() for row in original if row.startswith("MEQXY "))
            changed=[]
            for j,(a,b) in enumerate(zip(original,new,strict=True)):
                if a==b:
                    continue
                tok=a.split()
                name=tok[0]
                self.assertIn(name,["SX","SY"])
                edited=b.split()
                diff=[n for n,(x,y) in enumerate(zip(tok,edited,strict=True)) if x!=y]
                self.assertEqual(len(diff),7)
                self.assertEqual({tok[n].split("=")[0] for n in diff},{"w","ad","as","pd","ps","nrd","nrs"})
                self.assertTrue(all(edited[n]==donor[n] for n in diff))
                self.assertTrue("w=500n" in tok and "w=240.0n" in edited)
                changed.append(name)
                new[j]=a
            self.assertEqual(sorted(changed),["SX","SY"])
            self.assertTrue(new==original)
        base="SAR_CMP"
        clone=base+"_B5_PRECHARGE"
        where=cell(result,clone)
        self.assertEqual(where.start,cell(result,base).stop)
        undo([row.replace(clone,base) for row in result[where]],source[cell(source,base)])
        del result[where]
        for name in (base+"_B1_TAILASSIST",base+"_B0_DRAIN_TRIM"):
            loc=cell(result,name)
            edited=result[loc]
            undo(edited,source[cell(source,name)])
            result[loc]=edited
        self.assertEqual(sum(clone in row for row in result),1)
        j=next(i for i,row in enumerate(result) if row.startswith("XCMP5 "))
        self.assertTrue(result[j].strip().endswith(" "+clone))
        result[j]=result[j].replace(clone,base)
        self.assertTrue("".join(result).encode("ascii")==old)

    def test_reject_duplicate_and_disconnected_precharge(self):
        raw,meta,pin=design._control(0)
        trial,new=design.build(0)
        for name in (b"SX ",b"SY ",b"MEQXY ",b"XCMP5 "):
            with self.subTest(name=name),self.assertRaises(ValueError):
                design.patch_precharge(raw.replace(name,b"ZUnexpected "),meta["wave"])
        with self.assertRaises(ValueError):
            design.patch_precharge(trial,new["wave"])

    def test_mask_timebase(self):
        for i in range(12):
            for ps,fraction in ((0,0),(1,0),(1.5,.5),(2,1),(37,1),(38,1),(38.5,.5),(39,0),(40,0),(65,0),(568,0)):
                self.assertAlmostEqual(design.zero_factor(i/1.75e9+ps*1e-12,1/1.75e9),fraction)

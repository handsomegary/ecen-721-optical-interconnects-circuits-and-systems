"""Confirm the isolation boundary and unchanged timing and loading."""
import hashlib
import json
import math
import os
from pathlib import Path
import unittest

import study_design as design
from zero_patch import clear_points, clear_levels, CLEAR_NODES


class ReleaseDesign(unittest.TestCase):
    def test_native_correspondence_and_entire_unmodified_control(self):
        authorization = json.loads((design.HERE/"AUTHORIZATION.json").read_bytes())
        native_root = design.HERE.parent / (design.MIDPOINT_NAME + "_RESULTS") / "collect_848355"
        report = Path(os.getenv("PAM4_CONTROL_REPORT", native_root/"study_report.json"))
        retained = design.verify_evidence(report)
        prior = design.prior_input_hashes()
        self.assertEqual(len(prior), 3471)
        self.assertEqual(len(set(authorization["portable_sha256"].values())), 24)
        for i in range(24):
            with self.subTest(i=i):
                j = i%12
                f,h = divmod(j,3)
                old, before, pin = design._control(j)
                trial, after = design.build(i)
                spec = after["diagnostic"]["case"]
                self.assertEqual(spec["control_case_index"],j)
                self.assertEqual(spec["stimulus"], design.STIMULI[h])
                self.assertEqual(spec["scale_control_case_index"], 6*f+h)
                self.assertEqual(spec["assist_advance_ps"], 6)
                self.assertIs(spec["assist_parked"], False)
                self.assertEqual(spec["study_mode"], ("FOLLOW","CAPTURE")[i//12])
                self.assertEqual(spec["zero_window_ps"],[])
                self.assertEqual(spec["zero_lane"],0)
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
                self.assertEqual(after["wave"],before["wave"])
                self.assertEqual(spec["clear_nodes"],CLEAR_NODES)
                self.assertEqual(spec["isolation_edges_ps"],[1,2,39,40])
                self.assertEqual(spec["clear_edges_ps"],[3,4,37,38])
                self.assertEqual(spec["clear_close_ps"],[65,59,55])
                self.assertIsNot(after["wave"],before["wave"])
                self.assertEqual(spec["reference_span_scale"],1.02)
                self.assertAlmostEqual(spec["actual_reference_span_V"],1.02*after["wave"]["nominal_reference_span_V"])
                self.assertEqual(spec["precharge_bits"],[5,1,0])
                self.assertEqual(spec["precharge_devices"],["SX","SY"])
                self.assertEqual((spec["control_precharge_width_nm"],spec["precharge_width_nm"]),(240,240))
                for k,v in design.precharge_spec().items():
                    self.assertEqual(authorization[k], v)
                self.verify_delta(i,old,trial,retained[str(j)])
                self.assertNotIn(b"ti_emph",trial)
                for marker in (b"M_B1_TRIAL_",b"clk3_boost"):
                    self.assertFalse(marker in trial)

    def verify_delta(self,i,old,trial,entry):
        changed = []
        for before, after in zip(old.splitlines(),trial.splitlines(),strict=True):
            if before != after:
                changed.append(after.split()[0])
                self.assertEqual(before.split(b"[")[0],after.split(b"[")[0])
                prev, now = [[float(v) for v in l.split(b"[")[1][:-1].split()] for l in (before,after)]
                self.assertEqual(prev[::2],now[::2])
                if i < 12:
                    self.assertEqual(set(now[1::2]),{0.})
                else:
                    self.assertEqual(now[1::2],[v for v in entry["master_diff_V"] for _ in range(2)])
                    self.assertNotEqual(now[1::2],[v["capture_diff_V"] for v in entry["slots"] for _ in range(2)])
        self.assertCountEqual(changed,[b"VTIfreezeCommand"]+([b"VTIfreezeBlend"] if i<12 else []))

    def test_rejects_mixed_pair_and_repeated_patch(self):
        for i in (0,12):
            raw,_,_=design._control(i%12)
            s=design.case_spec(i)
            for data in (raw+b" ",design._control(1)[0],design.build(i)[0]):
                with self.assertRaises(ValueError):
                    design.release(data,s)
            with self.assertRaises(ValueError):
                design.release(raw,dict(s,study_mode="MIDPOINT"))
        with self.assertRaises(ValueError):
            design.command_points(design.evidence()["0"]["slots"][::-1],"CAPTURE")
        for i in (True,-1,24):
            with self.assertRaises(ValueError):
                design.build(i)
        with self.assertRaises(ValueError):
            design._control(12)

    def test_deadlines_and_actual_capture(self):
        from study_case import point_value
        for i in range(24):
            entry=design.evidence()[str(i%12)]
            a,c=design.command_points(entry["slots"],design.MODES[i//12])
            for s,m in zip(entry["slots"],entry["master_diff_V"],strict=True):
                for ps,value in ((0,0),(.5,.5),(1,1),(17,1),(27,1),(32,1),(33,0)):
                    t=s["master_s"]+ps*1e-12
                    self.assertAlmostEqual(point_value(a,t),value if i>=12 else 0,places=7)
                    self.assertAlmostEqual(point_value(c,t),m if i>=12 else 0,places=12)

    def test_clear_clocks_across_all_conversions(self):
        _,data=design.build(0)
        wave=data["wave"]
        from study_case import point_value
        points=clear_points(wave)
        self.assertEqual(len(points),8)
        for n in range(12):
            for ps,want in ((0,[1,1,1,0]),(1.5,[.5,.5,.5,0]),(2,[0]*4),(3,[0]*4),
                            (3.5,[0,0,0,.5]),(4,[0,0,0,1]),(37.5,[0,0,0,.5]),(38,[0]*4),
                            (39,[0]*4),(39.5,[.5,.5,.5,0]),(40,[1,1,1,0]),(55,[1,1,.5,0]),
                            (59,[1,.5,0,0]),(65,[.5,0,0,0]),(565,[0]*4),(569,[.5,.5,.5,0])):
                t=n*wave["period_s"]+ps*1e-12
                if t>wave["stop_s"]:
                    continue
                ideal=[.9*v for a in want for v in (a,1-a)]
                for tag,v,x in zip(CLEAR_NODES,clear_levels(t,wave),ideal,strict=True):
                    self.assertAlmostEqual(v,x,places=8)
                    self.assertAlmostEqual(point_value(points[tag],t),x,places=8)

    def test_control_shape_across_conversions(self):
        from zero_patch import zero_factor
        _,data=design.build(0)
        period=data["wave"]["period_s"]
        for i in range(12):
            for ps,want in ((0,0),(1,0),(1.5,0),(2,0),(37,0),(38,0),(38.5,0),(39,0),(40,0),(55,0),(65,0)):
                self.assertAlmostEqual(zero_factor(i*period+ps*1e-12,period),want,places=9)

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


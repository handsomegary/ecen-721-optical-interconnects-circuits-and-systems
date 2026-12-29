"""Confirm the isolation boundary and unchanged timing and loading."""
import hashlib
import json
import math
import os
from pathlib import Path
import unittest

import study_design as design
from zero_patch import clear_points, clear_levels, CLEAR_NODES


class ConductDesign(unittest.TestCase):
    def test_native_correspondence_and_entire_unmodified_control(self):
        authorization = json.loads((design.HERE/"AUTHORIZATION.json").read_bytes())
        native_root = design.HERE.parent / (design.RELEASE_NAME + "_RESULTS") / "collect_848970"
        report = Path(os.getenv("PAM4_CONTROL_REPORT", native_root/"study_report.json"))
        retained = design.verify_evidence(report)
        prior = design.prior_input_hashes()
        self.assertEqual(len(prior), 3495)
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
                self.assertEqual(spec["study_mode"], ("BOOST","CROSS")[i//12])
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
        import re
        additions = (b"BTItrackG", b"MTIreplica")
        keep = b"".join(x for x in trial.splitlines(keepends=True) if not x.startswith(additions))
        self.assertTrue(keep==old,"Changed native circuit or timing")
        def items(data,prefix):
            return {x.split()[0]:x.split(b" ",1)[1] for x in data.splitlines() if x.startswith(prefix)}
        devices = items(old,b"MTI1")
        copies = items(trial,b"MTIreplica")
        helpers = items(trial,b"BTItrackG")
        self.assertEqual((len(helpers),len(copies)), (16,0 if i<12 else 96))
        self.assertEqual(sum(x.startswith(additions) for x in trial.splitlines()),16+len(copies))
        for bank in range(8):
            for side,other in (("p","n"),("n","p")):
                hold = f"ti_h1{side}{bank}"
                bus = f"ti_bus{side}"
                label = f"BTItrackG{bank}{side}".encode()
                text = helpers[label].decode()
                prefix = f"({hold} {bus}) bsource i="
                self.assertTrue(text.startswith(prefix))
                u = f"(v(ti_phi1_{bank})/0.9)"
                self.assertTrue(text[len(prefix):]==f"(v({hold},{bus})*{u}*{u}*(3.0-2.0*{u})/10.0)")
                if i<12: continue
                for kind,off in (("P","vdd"),("N","0")):
                    for unit in (1,2,3):
                        copy = copies[f"MTIreplica{kind}{bank}{side}_{unit}".encode()]
                        src = devices[(f"MTI1{kind}{bank}{side}"+("" if unit==1 else f"_hold{unit}")).encode()]
                        self.assertTrue(copy==f"({hold} {off} ti_bus{other} {off}) ".encode()+src.split(b") ",1)[1])
        mode=design.MODES[i//12]
        for seq in design.command_points(entry["slots"],mode):
            self.assertTrue(all(value==0. for _,value in seq))

    def test_rejects_mixed_pair_and_repeated_patch(self):
        for i in (0,12):
            raw,_,_=design._control(i%12)
            spec=design.case_spec(i)
            for data in (raw+b" ",design._control(1)[0],design.build(i)[0]):
                with self.assertRaises(ValueError):
                    design.conduct(data,spec)
            for key,bad in (("study_mode","CAPTURE"),("track_assist_ohm",0.1),("cross_replica_units",9)):
                with self.assertRaises(ValueError):
                    design.conduct(raw,dict(spec,**{key:bad}))
        with self.assertRaises(ValueError):
            design.command_points(design.evidence()["0"]["slots"][::-1],"BOOST")
        for i in (True,-1,24):
            with self.assertRaises(ValueError):
                design.build(i)
        with self.assertRaises(ValueError):
            design._control(12)

    def test_no_extra_connections_without_exact_sampler(self):
        data,_,_=design._control(0)
        for token in (b"MTI1N0p ",b"MTI1P7n_hold3 ",b"RTIload0p "):
            self.assertEqual(data.count(token),1)
            with self.assertRaises(ValueError):
                design.add_off_replicas(data.replace(token,b"wrong "),"CROSS3")
        with self.assertRaises(ValueError):
            design.add_off_replicas(data,"SAME3")

    def test_each_pair_differs_only_by_off_devices(self):
        for i in range(12):
            a,_=design.build(i)
            b,_=design.build(i+12)
            self.assertTrue(a==b"".join(x for x in b.splitlines(keepends=True) if not x.startswith(b"MTIreplica")))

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


import unittest
import hashlib
import study_case as sc
import study_design as design
import study_run as runner
import submit_study as queue
import release_witness


class RealTests(unittest.TestCase):
    def test_matched_physical_baseline(self):
        auth=sc.read(sc.AUTH)
        self.assertEqual((queue.CASES,queue.MAX_LANES),(6,6))
        self.assertEqual((design.MODES[0],design.CONTROL_ARRAY),
                         {"first":("RSHUNT","850851"),"second":("RTRACK","850853")}[queue.ACCOUNT])
        self.assertEqual(design.CONTROL_IDS,tuple(range(6)))
        self.assertEqual(len(design.prior_input_hashes()),3567)
        for i in range(6):
            old,meta,pin=design._control(i)
            raw,trial=sc.bound_input(i,auth["portable_sha256"][str(i)])
            self.assertNotIn(hashlib.sha256(raw).hexdigest(),design.prior_input_hashes())
            self.assertEqual(meta["wave"],trial["wave"])
            self.assertEqual(meta["diagnostic"]["case"]["study_mode"],design.PARENT_MODE)
            self.assertEqual(meta["diagnostic"]["study_account"],queue.ACCOUNT)
            self.assertEqual(trial["diagnostic"]["study_account"],queue.ACCOUNT)
            self.assertEqual(trial["diagnostic"]["control_sha256"],pin)
            self.assertLessEqual(set(release_witness.REQUIRED_NODES),sc.admitted_probes(trial["diagnostic"]))
            release_witness._times(dict(conversion=0,target_code=64,target_diff_V=.1/256),meta["wave"],trial["diagnostic"])
            self.assertEqual(trial["diagnostic"]["case"]["delayed_bank"],4)
            self.assertEqual(trial["diagnostic"]["case"]["open_delay_ps"],1.5)
            spec=trial["diagnostic"]["case"]
            baseline=design.common_input(old,spec)
            self.assertEqual(hashlib.sha256(baseline).hexdigest(),auth["reference_pins"][str(i)])
            self.assertEqual(spec["reference_array"],"850853")
            self.assertEqual(spec["active_bank_replica_units"],0)
            self.assertEqual(spec["active_bank_parked_tg_units"],0)
            self.assertEqual(raw.count(b"\nBTItrackG"),16)
            self.assertEqual(raw.count(b"\nMTIreplica"),84)
            self.assertEqual(baseline==old,queue.ACCOUNT=="second")
            self.assertEqual([l for l in raw.splitlines() if l.startswith(b"Vti_phi")],
                             [l for l in old.splitlines() if l.startswith(b"Vti_phi")])
            self.assertEqual(spec["qin_pmos_nm"],500)
            self.assertEqual(spec["trim_pq_aF"]["b0"],[7.5,2.5])
            self.assertEqual(spec["control_trim_pq_aF"],meta["diagnostic"]["case"]["trim_pq_aF"])
            original=baseline.splitlines()
            actual=raw.splitlines()
            if queue.ACCOUNT=="first":
                self.assertEqual((spec["track_assist_ohm"],spec["buffer_differential_gain"],spec["shunt_ohm"]),(10.,1.,1770.))
                self.assertNotIn(b"ti_scale_adj_",raw)
                self.assertEqual([l for l in actual if l.startswith(b"RTIScale")],
                                 [b"RTIScaleShunt (ti_xfer_p0 ti_xfer_n0) resistor r=1770"])
                self.assertEqual(sum(l.startswith(b"ETIXfer0") for l in actual),2)
                restored=[l for l in actual if not l.startswith(b"RTIScale")]
                expected=[l.replace(b" ti_scale_adj_n ",b" 0 ").replace(b" ti_scale_adj_p ",b" 0 ")
                          for l in original if not l.startswith(b"ETIScale")]
                self.assertEqual(restored,expected)
            else:
                self.assertEqual((spec["track_assist_ohm"],spec["buffer_differential_gain"],spec["shunt_ohm"]),(100.,.7893458881845794,None))
                delta=[(a,b) for a,b in zip(original,actual,strict=True) if a!=b]
                self.assertEqual(len(delta),2)
                self.assertEqual({a.split()[0] for a,b in delta},{b"BTItrackG0p",b"BTItrackG0n"})
                for a,b in delta:
                    self.assertTrue(a.endswith(b"/10.0)"))
                    self.assertEqual(a.replace(b"/10.0)",b"/100.0)"),b)

    def test_reference_digest_enforced(self):
        from unittest.mock import patch
        old,meta,pin=design._control(1)
        with patch.dict(design.REFERENCE_PINS,{"1":"0"*64}):
            with self.assertRaises(ValueError):
                design.common_input(old,design.case_spec(1))

    def test_wrong_intervention_and_unsealed_input(self):
        data,base,_=design._control(0)
        spec=design.case_spec(0)
        for k,v in (("shunt_ohm",1771.),("buffer_differential_gain",.9),("qin_pmos_nm",300),("trim_pq_aF",{}),("reference_sha256","none"),("open_delay_ps",1.25),("delayed_bank",3),("unilateral_bank",1),("unilateral_gain",.95),("input_unilateral",False),
                    ("intervention_bank",1),("active_bank_clocked_tg_units",1),("control_case_index",1),
                    ("study_account","other"),("track_assist_ohm",9.),("study_mode","CROSS")):
            with self.assertRaises(ValueError):
                design.intervene(data,dict(spec,**{k:v}))
        for other in (data+b" ",design._control(1)[0]):
            with self.assertRaises(ValueError):
                design.intervene(other,spec)
        for bad in (-1,6,True,12,17):
            with self.assertRaises(ValueError):
                design.case_spec(bad)

    def test_group_coverage_and_approval(self):
        self.assertEqual(runner.verify(deep=False),sc.read(sc.AUTH)["portable_sha256"])
        groups=sc.grid.groups({i:design.case_spec(i) for i in range(6)},dict.fromkeys(range(6),True))
        self.assertEqual(sum(g["stage_group_pass"] for g in groups),2)
        for i in range(6):
            spec=design.case_spec(i)
            self.assertEqual(spec["stimulus"],("plateau","alternate","multilevel")[i%3])
            self.assertEqual(spec["hold_fF"],(2.5,5.)[i//3])
            self.assertEqual(spec["parallel_cells"],4)
            self.assertEqual(spec["control_case_index"],i)
            self.assertEqual(spec["reference_span_scale"],1.02)
            self.assertEqual(spec["reference_common_V"],.45)
            self.assertEqual(spec["mask_dc_V"],0.0)
            self.assertTrue(all(v==0 for seq in design.command_points(design.evidence()[str(i)]["slots"],spec["study_mode"]) for _,v in seq))
    def test_gap_measurement(self):
        _,meta=design.build(0)
        settings,wave=meta['diagnostic'],meta['wave']
        times=[settings['aperture_s'][0]+k*settings['bank_period_s']+o*1e-12 for k in range(96) for o in (1.4,1.6)]
        vals={'time':times,'ti_phi1_4':[.36,.54]*96}
        rows=sc.gap_evidence(vals,wave,settings)
        self.assertEqual(len(rows),96)
        for idx in (0,47,95):
            changed=[r[:] for r in rows]
            changed[idx][0]-=1.5e-12
            changed[idx][1]-=1.5e-12
            with self.assertRaises(ValueError):
                sc.verify_gap(changed,wave,settings)
        with self.assertRaises(ValueError):
            sc.verify_gap(rows[:-1],wave,settings)

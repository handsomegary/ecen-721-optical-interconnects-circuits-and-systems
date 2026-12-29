import unittest
import hashlib
import study_case as sc
import study_design as design
import study_run as runner
import submit_study as queue
import release_witness


class HoldTests(unittest.TestCase):
    def test_matched_physical_baseline(self):
        auth=sc.read(sc.AUTH)
        self.assertEqual((queue.CASES,queue.MAX_LANES),(6,6))
        self.assertEqual((design.MODES[0],design.CONTROL_ARRAY),
                         {"first":("HDLOW","852232"),"second":("HDCLK","852260")}[queue.ACCOUNT])
        self.assertEqual(design.CONTROL_IDS,tuple(range(6)))
        self.assertEqual(len(design.prior_input_hashes()),3621)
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
            self.assertEqual(spec["reference_array"],design.CONTROL_ARRAY)
            cross=int(queue.ACCOUNT=="second")
            self.assertEqual(baseline,old)
            self.assertEqual((spec["active_bank_clocked_tg_units"],spec["active_bank_parked_tg_units"],
                              spec["active_bank_replica_units"]),(0,0,0))
            self.assertEqual((spec["active_bank_clocked_pmos_units"],spec["active_bank_pmos_replica_units"]),(1,1))
            self.assertEqual(spec["qin_pmos_nm"],500)
            self.assertEqual(spec["trim_pq_aF"]["b0"],[7.5,2.5])
            self.assertEqual(spec["control_trim_pq_aF"],meta["diagnostic"]["case"]["trim_pq_aF"])
            self.assertEqual((spec["track_assist_ohm"],spec["buffer_differential_gain"],spec["shunt_ohm"]),(None,.7893458881845794,None))
            self.assertEqual(raw.count(b"\nBTItrackG"),14)
            self.assertNotIn(b"\nBTItrackG0",raw)
            self.assertEqual(raw.count(b"\nMTIreplica"),86)
            self.assertEqual(spec["active_bank_parked_nmos_units"],0)
            self.assertEqual(auth["active_bank_parked_nmos_units"],0)
            for cfg in (spec,auth):
                self.assertEqual((cfg["hold_dummy_nmos_width_nm"],cfg["hold_dummy_nmos_units"],cfg["hold_dummy_nmos_gate"]),
                                 (1500,1,"low" if queue.ACCOUNT=="first" else "clock"))
            # Remove only the two local devices and compare every remaining byte with PCROSS.
            active=[l for l in raw.splitlines(keepends=True) if l.startswith(b"MTIhdN0")]
            self.assertEqual(len(active),2)
            without=b"".join(l for l in raw.splitlines(keepends=True) if l not in active)
            self.assertEqual(hashlib.sha256(without).hexdigest(),design.ABSENT_PINS[str(i)])
            for side in (b"p",b"n"):
                unit,=[l for l in active if l.startswith(b"MTIhdN0"+side+b" ")]
                src,=[l for l in old.splitlines(keepends=True) if l.startswith(b"MTI1N0"+side+b" ")]
                gate=b"0" if queue.ACCOUNT=="first" else b"ti_phi1_0"
                h=b"ti_h1"+side+b"0"
                self.assertTrue(unit.split(b")",1)[0].split(b"(",1)[1].split()==[h,gate,h,b"0"])
                a,b=[l.split(b") ",1)[1].split() for l in (unit,src)]
                self.assertTrue(len(a)==len(b) and a[0]==b[0])
                geom={b"w":b"1.5u",b"ad":b"1.125e-13",b"as":b"1.125e-13",b"pd":b"3.15u",
                      b"ps":b"3.15u",b"nrd":b"0.192993",b"nrs":b"0.192993"}
                self.assertTrue(a==[t.split(b"=")[0]+b"="+geom[t.split(b"=")[0]] if t.split(b"=")[0] in geom else t for t in b])
            self.assertEqual(design.QUIET_PINS,auth["quiet_pins"])
            self.assertEqual(design.ABSENT_PINS,auth["absent_pins"])
            self.assertEqual(design.DRIVEN_PINS,auth["driven_pins"])
            for pins in (design.ABSENT_PINS,design.DRIVEN_PINS,design.QUIET_PINS):
                self.assertIn(pins[str(i)],design.prior_input_hashes())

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
                    ("intervention_bank",1),("active_bank_clocked_tg_units",1),("active_bank_clocked_pmos_units",0),("active_bank_parked_nmos_units",1),("hold_dummy_nmos_gate","unknown"),("hold_dummy_nmos_width_nm",750),("hold_dummy_nmos_units",2),("active_bank_pmos_replica_units",2),("active_bank_replica_units",3),("control_case_index",1),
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

    def test_three_matched_input_pins_enforced(self):
        from unittest.mock import patch
        raw,_,_=design._control(1)
        for pins in (design.ABSENT_PINS,design.DRIVEN_PINS,design.QUIET_PINS):
            with patch.dict(pins,{"1":"0"*64}):
                with self.assertRaisesRegex(ValueError,"matched physical"):
                    design.intervene(raw,design.case_spec(1))

    def test_gate_only_pair(self):
        low={'0': '62f653e499ca2e84fb2f6a31592b6b756caa7b0d04d3c02eac36653c9b9fad9d', '1': '23322560cb345734e0072a280ed0e976093acbd3bdc3a19509e8e324a1097b9e', '2': '373c33a41307a441312ca0b4827f8eb61647bbdbed51c181ae114a737a615048', '3': '68892fdb325c62fcd3634c84863d3e6576562c9caf68ba15769840a47f72a28b', '4': '95c1b201b87ec802a2518c6eab39f0c382169f8cdb6d076fdc7ba520b5b385ec', '5': 'bcfaf8c8a7ef1823dabddf51cd56f9d323fbc61b2746351617cc9e92113aba6d'}
        clock={'0': 'b80b14a78f58af46acc0ac47d456d2506bbc5b3011096fc8b72dd89304b76e10', '1': '11e185497f59d3a57d79a3cf04e0fd6b277d6e4643f87be299b7e8eca534a023', '2': '4611b234c9046c98e8337147be49922987254c943c326dd2c300503774aef618', '3': '5b447b25b73c7a960bdb8c57d73617798fe1a95f5529ad0978ab3839fdced18a', '4': 'e1a202436cd1c85de229f6f3309facf841ad35055cce779ea1dab98cb585cf40', '5': '3b49a84c9b0dc9709ea79f1a9094929d4421bb1bb57ab634c1de3ed4403e9ecd'}
        for i in range(6):
            raw=design.build(i)[0]
            lines=raw.splitlines(keepends=True)
            ids=[j for j,l in enumerate(lines) if l.startswith(b'MTIhdN0')]
            self.assertEqual(len(ids),2)
            for level,pins in ((b'0',low),(b'ti_phi1_0',clock)):
                copy=lines[:]
                for j in ids:
                    fields=copy[j].split(b' ')
                    fields[2]=level
                    copy[j]=b' '.join(fields)
                self.assertEqual(hashlib.sha256(b''.join(copy)).hexdigest(),pins[str(i)])

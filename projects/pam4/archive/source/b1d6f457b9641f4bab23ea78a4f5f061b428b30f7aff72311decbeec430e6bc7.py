import unittest
import hashlib
import study_case as sc
import study_design as design
import study_run as runner
import submit_study as queue
import release_witness


class TGPCtests(unittest.TestCase):
    def test_matched_physical_baseline(self):
        auth=sc.read(sc.AUTH)
        self.assertEqual((queue.CASES,queue.MAX_LANES),(6,6))
        self.assertEqual((design.MODES[0],design.CONTROL_ARRAY),
                         ("TGPC","852260"))
        self.assertEqual(design.CONTROL_IDS,tuple(range(6)))
        self.assertEqual(len(design.prior_input_hashes()),3603)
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
                              spec["active_bank_replica_units"]),(1,0,0))
            self.assertEqual((spec["active_bank_clocked_pmos_units"],spec["active_bank_pmos_replica_units"]),(0,cross))
            self.assertEqual(spec["qin_pmos_nm"],500)
            self.assertEqual(spec["trim_pq_aF"]["b0"],[7.5,2.5])
            self.assertEqual(spec["control_trim_pq_aF"],meta["diagnostic"]["case"]["trim_pq_aF"])
            self.assertEqual((spec["track_assist_ohm"],spec["buffer_differential_gain"],spec["shunt_ohm"]),(None,.7893458881845794,None))
            self.assertEqual(raw.count(b"\nBTItrackG"),14)
            self.assertNotIn(b"\nBTItrackG0",raw)
            self.assertEqual(raw.count(b"\nMTIreplica"),84+2*cross)
            original=baseline.splitlines()
            # Verify every new device against the adjacent sealed unit. Keep all other lines byte-exact.
            actual=raw.splitlines()
            rest=list(original)
            for side,opposite in [(b"p",b"n"),(b"n",b"p")]:
                for pol,clock,well in [(b"N",b"ti_phi1_0",b"0"),(b"P",b"ti_phi1b_0",b"vdd")]:
                    for replica in range(cross+1):
                        lead=b"MTIreplica" if replica else b"MTI1"
                        key=lead+pol+b"0"+side+(b"_1" if replica else b"")
                        donor=lead+pol+b"1"+side+(b"_1" if replica else b"")
                        cell=next(l for l in original if l.startswith(donor+b" "))
                        terms=[b"ti_h1"+side+b"0",well if replica else clock,b"ti_bus"+(opposite if replica else side),well]
                        expected=key+b" ("+b" ".join(terms)+b") "+cell.split(b") ",1)[1]
                        self.assertEqual(original.count(expected),1)
                        self.assertEqual(actual.count(expected),int(pol==b"P" or not replica))
                        if pol==b"N" and replica:
                            rest.remove(expected)
            self.assertTrue(rest==actual)

    def test_exact_two_replica_deletions_and_independent_pcrossover(self):
        auth=sc.read(sc.AUTH)
        self.assertEqual(queue.ACCOUNT,"second")
        self.assertEqual(auth["pcross_array"],"854329")
        for i in range(6):
            old,meta,pin=design._control(i)
            trial,info=design.build(i)
            diag=info["diagnostic"]
            self.assertEqual(diag["freeze_slots"],design.evidence()[str(i)]["slots"])
            self.assertEqual(len(diag["freeze_slots"]),12)
            self.assertEqual(diag["study_mode"],"TGPC")
            self.assertEqual(diag["case"]["hardware_group"],f"TGCROSS_{i//3}_TGPC")
            self.assertEqual(diag["case"]["unchanged_banks"],list(range(1,8)))
            def strip(data,names):
                rows=data.splitlines(keepends=True)
                self.assertEqual(sum(r.startswith(names) for r in rows),2)
                return b"".join(r for r in rows if not r.startswith(names))
            self.assertTrue(strip(old,(b"MTIreplicaN0p_1 ",b"MTIreplicaN0n_1 "))==trial)
            reduced=strip(trial,(b"MTI1N0p ",b"MTI1N0n "))
            self.assertEqual(hashlib.sha256(reduced).hexdigest(),auth["pcross_pins"][str(i)])

    def test_changed_pcrossover_fails(self):
        from unittest.mock import patch
        old,_,_=design._control(0)
        with patch.dict(design.PCROSS_PINS,{"0":design.PCROSS_PINS["1"]}):
            with self.assertRaisesRegex(ValueError,"PCROSS 854329"):
                design.intervene(old,design.case_spec(0))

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
                    ("intervention_bank",1),("active_bank_clocked_tg_units",0),("active_bank_clocked_pmos_units",1),("active_bank_pmos_replica_units",2),("active_bank_replica_units",3),("control_case_index",1),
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

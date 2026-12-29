import unittest
import hashlib
import study_case as sc
import study_design as design
import study_run as runner
import submit_study as queue
import release_witness


class IsolationTests(unittest.TestCase):
    def test_exact_two_rail_delta(self):
        auth=sc.read(sc.AUTH)
        self.assertEqual((queue.CASES,queue.MAX_LANES),(6,6))
        self.assertEqual((design.MODES[0],design.CONTROL_ARRAY),
                         {"first":("UPARK","850216"),"second":("UBARE","850223")}[queue.ACCOUNT])
        self.assertEqual(design.CONTROL_IDS,tuple(range(6)))
        self.assertEqual(len(design.prior_input_hashes()),3531)
        for i in range(6):
            old,meta,pin=design._control(i)
            raw,trial=sc.bound_input(i,auth["portable_sha256"][str(i)])
            self.assertNotIn(hashlib.sha256(raw).hexdigest(),design.prior_input_hashes())
            self.assertEqual(meta["wave"],trial["wave"])
            self.assertEqual(meta["diagnostic"]["case"]["study_mode"],design.MODES[0][1:])
            self.assertEqual(meta["diagnostic"]["study_account"],queue.ACCOUNT)
            self.assertEqual(trial["diagnostic"]["study_account"],queue.ACCOUNT)
            self.assertEqual(trial["diagnostic"]["control_sha256"],pin)
            self.assertLessEqual(set(release_witness.REQUIRED_NODES),sc.admitted_probes(trial["diagnostic"]))
            release_witness._times(dict(conversion=0,target_code=64,target_diff_V=.1/256),meta["wave"],trial["diagnostic"])
            seen=[]
            for a,b in zip(old.splitlines(keepends=True),raw.splitlines(keepends=True),strict=True):
                if a==b:
                    continue
                name=a.split()[0]
                side=name[-1:]
                self.assertIn(side,(b"p",b"n"))
                seen.append(side)
                symbol=b"BTIfreeze"+side
                gate=b"ti_freeze_g"+side
                hold=b"ti_h1"+side+b"0"
                self.assertTrue(a.startswith(symbol+b" ("+gate+b" "+hold+b") bsource v="))
                self.assertEqual(b,symbol+b" ("+gate+b" 0) bsource v=v("+hold+b")\n")
                self.assertEqual(raw.count(b"("+gate+b" 0)"),1)
                self.assertNotIn(b"("+gate+b" "+hold+b")",raw)
            self.assertEqual(sorted(seen),[b"n",b"p"])
            self.assertEqual(raw.count(b"\nBTItrackG"),16)
            self.assertEqual(raw.count(b"\nMTIreplica"),96 if queue.ACCOUNT=="first" else 84)

    def test_wrong_intervention_and_unsealed_input(self):
        data,base,_=design._control(0)
        spec=design.case_spec(0)
        for k,v in (("unilateral_bank",1),("unilateral_gain",.95),("input_unilateral",False),
                    ("intervention_bank",1),("active_bank_clocked_tg_units",1),("control_case_index",1),
                    ("study_account","other"),("track_assist_ohm",9.),("study_mode","CROSS")):
            with self.assertRaises(ValueError):
                design.isolate(data,dict(spec,**{k:v}))
        for other in (data+b" ",design._control(1)[0]):
            with self.assertRaises(ValueError):
                design.isolate(other,spec)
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

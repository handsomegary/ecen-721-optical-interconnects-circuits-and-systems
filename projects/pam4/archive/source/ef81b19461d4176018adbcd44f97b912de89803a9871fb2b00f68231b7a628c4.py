import re
import unittest
import hashlib
import study_case as sc
import study_design as design
import study_run as runner
import submit_study as queue


class IsolationTests(unittest.TestCase):
    def test_exact_difference_every_history(self):
        auth=sc.read(sc.AUTH)
        modes={"first":"PARK","second":"BARE"}
        self.assertEqual(design.MODES,(modes[queue.ACCOUNT],))
        self.assertEqual(queue.CASES,queue.MAX_LANES)
        self.assertEqual(queue.CASES,6)
        self.assertEqual(design.CONTROL_IDS,tuple(range(12,18)))
        self.assertEqual(len(design.prior_input_hashes()),3519)
        self.assertEqual(len({design.case_spec(i)["hardware_group"] for i in range(6)}),2)
        for i in range(6):
            raw,meta,pin=design._control(12+i)
            change,updated=sc.bound_input(i,auth["portable_sha256"][str(i)])
            self.assertNotIn(hashlib.sha256(change).hexdigest(),design.prior_input_hashes())
            self.assertEqual(meta["wave"],updated["wave"])
            self.assertEqual(meta["diagnostic"]["case"]["study_mode"],"CROSS")
            self.assertEqual(updated["diagnostic"]["study_account"],queue.ACCOUNT)
            self.assertEqual(meta["diagnostic"]["study_account"],"first")
            original=raw.splitlines(keepends=True)
            result=iter(change.splitlines(keepends=True))
            native=replicas=0
            for line in original:
                if re.match(rb"^MTI1[NP]0[pn](?:_hold[23])? ",line):
                    native+=1
                    if queue.ACCOUNT=="first":
                        expected=line.replace(b" ti_phi1_0 ",b" 0 ").replace(b" ti_phi1b_0 ",b" vdd ")
                        self.assertNotEqual(expected,line)
                        self.assertEqual(next(result),expected)
                elif re.match(rb"^MTIreplica[NP]0[pn]_[123] ",line):
                    replicas+=1
                    if queue.ACCOUNT=="first":
                        self.assertEqual(next(result),line)
                else:
                    self.assertEqual(next(result),line)
            self.assertEqual((native,replicas),(12,12))
            self.assertIsNone(next(result,None))
            self.assertEqual(change.count(b"\nBTItrackG"),16)
            self.assertEqual(updated["diagnostic"]["control_sha256"],pin)

    def test_wrong_intervention_and_unsealed_input(self):
        data,base,_=design._control(12)
        spec=design.case_spec(0)
        for k,v in (("intervention_bank",1),("active_bank_clocked_tg_units",1),("control_case_index",13),
                    ("study_account","other"),("track_assist_ohm",9.),("study_mode","CROSS")):
            with self.assertRaises(ValueError):
                design.switch_delta(data,dict(spec,**{k:v}))
        for other in (data+b" ",design._control(13)[0]):
            with self.assertRaises(ValueError):
                design.switch_delta(other,spec)
        for bad in (-1,6,True,12,17):
            with self.assertRaises(ValueError):
                design.case_spec(bad)

    def test_group_coverage_and_approval(self):
        self.assertEqual(runner.verify(deep=False),sc.read(sc.AUTH)["portable_sha256"])
        groups=sc.grid.groups({i:design.case_spec(i) for i in range(6)},dict.fromkeys(range(6),True))
        self.assertEqual(sum(g["stage_group_pass"] for g in groups),2)
        self.assertEqual((sc.HERE/"DESIGN_zh_TW.md").read_bytes()[:1],b"#")
        for i in range(6):
            spec=design.case_spec(i)
            self.assertEqual(spec["stimulus"],("plateau","alternate","multilevel")[i%3])
            self.assertEqual(spec["hold_fF"],(2.5,5.)[i//3])
            self.assertEqual(spec["parallel_cells"],4)
            self.assertEqual(spec["control_case_index"],12+i)
            self.assertEqual(spec["reference_span_scale"],1.02)
            self.assertEqual(spec["reference_common_V"],.45)
            self.assertEqual(spec["mask_dc_V"],0.0)
            self.assertTrue(all(v==0 for seq in design.command_points(design.evidence()[str(i+12)]["slots"],spec["study_mode"]) for _,v in seq))

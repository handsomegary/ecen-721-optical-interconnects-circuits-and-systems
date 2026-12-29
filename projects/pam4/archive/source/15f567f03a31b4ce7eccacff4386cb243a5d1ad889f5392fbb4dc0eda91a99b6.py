from collections import Counter
from hashlib import sha256
from itertools import product
import re
import unittest

import dummy_design as design


DUMMY = re.compile(rb"^MTIdmy([0-7])([pn])_([1-9][0-9]*) \(([^()]+)\) ([^\n]+)\n", re.M)
PRIMARY = re.compile(rb"^MTI1P([0-7])([pn]) \([^()]+\) ([^\n]+)$", re.M)


class DummyDesignTests(unittest.TestCase):
    def test_full_factorial_pairing_and_control_binding(self):
        self.assertEqual(design.case_ids(), tuple(range(72)))
        configs, controls = set(), Counter()
        for i in design.case_ids():
            c = design.case_spec(i)
            c2 = design.case_spec(c["paired_case_index"])
            key = ("parallel_cells","primary_pmos_parallel","dummy_count","stimulus","control_case_index")
            self.assertTrue(all(c[k] == c2[k] for k in key))
            self.assertNotEqual(c["dummy_mode"],c2["dummy_mode"])
            self.assertEqual(c2["paired_case_index"], i)
            self.assertEqual(c["control_stage"],"A")
            self.assertEqual(c["control_local_index"],c["control_case_index"])
            self.assertEqual(c["control_global_index"],c["control_case_index"])
            self.assertEqual((c["hold_fF"],c["load_per_cell_ohm"],c["degeneration_ohm"],
                              c["primary_nmos_parallel"],c["source_ohm"]), (5,1100,300,2,1))
            controls[c["control_case_index"]] += 1
            configs.add(tuple(c[k] for k in ("parallel_cells","primary_pmos_parallel","dummy_count","dummy_mode","stimulus")))
        self.assertEqual(configs, {(x,p,p//d,mode,h) for x,p,d,mode,h in product(
            (6,8,10),(4,8),(4,2),("static","clocked"),design.STIMULI)})
        self.assertEqual(controls, {i:4 for start in (9,21,33,45,57,69) for i in range(start,start+3)})
        for invalid in (-1,72,False,"2",1.0):
            with self.assertRaises(ValueError):
                design.case_spec(invalid)

    def test_topology_and_restoration_for_all_inputs(self):
        seen = set()
        prior = design.prior_input_hashes()
        self.assertEqual(len(prior),807)
        parent, control_pins = design._parent()
        for i in design.case_ids():
            data,meta = design.build(i)
            s = design.case_spec(i)
            j = s["control_case_index"]
            old,old_meta,old_pin = design._control(j)
            self.assertEqual(DUMMY.sub(b"",data),old)
            self.assertEqual(sha256(old).hexdigest(),control_pins[str(j)])
            self.assertEqual(meta["diagnostic"]["control_sha256"],old_pin)
            self.assertEqual(meta["diagnostic"]["case"],s)
            self.assertEqual(meta["wave"],old_meta["wave"])
            self.assertEqual(meta["diagnostic"]["cml"],old_meta["diagnostic"]["cml"])
            self.assertEqual(s["control_hardware_group"],parent.case_spec(j)["hardware_group"])
            templates = {(int(b),a.decode("ascii")):spec for b,a,spec in PRIMARY.findall(old)}
            units = {}
            for b,side,u,ports,body in DUMMY.findall(data):
                bank,a,unit=int(b),side.decode("ascii"),int(u)
                self.assertNotIn((bank,a,unit),units)
                hold = b"ti_h1"+side+b
                gate = b"ti_phi1_"+b if s["dummy_mode"] == "clocked" else b"vdd"
                self.assertEqual(ports.split(),[hold,gate,hold,b"vdd"])
                self.assertTrue(templates[bank,a] == body, "Dummy primitive or geometry differs from main unit")
                units[bank,a,unit] = True
            self.assertEqual(set(units),set(product(range(8),"pn",range(1,s["dummy_count"]+1))))
            pin = sha256(data).hexdigest()
            self.assertEqual(pin,meta["portable_sha256"])
            self.assertNotIn(pin,prior)
            self.assertNotIn(pin,seen)
            seen.add(pin)
            if s["dummy_mode"]=="clocked":
                other,_ = design.build(s["paired_case_index"])
                def tie_off(match):
                    return match[0].replace(b" ti_phi1_"+match[1]+b" ", b" vdd ", 1)
                self.assertEqual(DUMMY.sub(tie_off,data),other)
        self.assertEqual(len(seen),72)

    def test_incomplete_ambiguous_or_colliding_input_rejected(self):
        case = design.case_spec(0)
        base = design._control(case["control_case_index"])[0]
        for data in (base.replace(b"MTI1P0p (",b"otherP0p (",1),base+b"\nMTIdmy7p_1 ",
                     base.replace(b"MTI1P0p (ti_h1p0 ",b"MTI1P0p (wrong ",1)):
            with self.assertRaises(ValueError):
                design._insert_dummies(data,case)
        for key,value in (("dummy_count",3),("dummy_mode","wrong")):
            with self.assertRaises(ValueError):
                design._insert_dummies(base,dict(case,**{key:value}))


if __name__=="__main__":
    unittest.main()

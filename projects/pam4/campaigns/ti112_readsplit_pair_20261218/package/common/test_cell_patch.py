"""Cell multiplicity, identity of both measured controls and integrity failures."""
from hashlib import sha256
import unittest

import cell_patch as sp
import ff_input as ff
import study_design as design


class CellPatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mode = "RETX2"
        cls.actual, _ = design.build(0)
        cls.actual = design.bridge_patch.restore(design.step.restore(design.fan.restore(cls.actual,design.MODES[0]),'TAPSHIFT'),"CROSS44")
        cls.base = sp.restore(cls.actual, cls.mode)
        cls.trials = {m: sp.apply(cls.base,m) for m in ("CAPX2","RETX2")}

    def test_unique_input_pins(self):
        self.assertEqual(design.COARSE_BASE_PINS, dict(zip(map(str,range(6)),sp.COARSE_PINS)))
        self.assertEqual(sha256(self.base).hexdigest(),sp.COARSE_PINS[0])
        self.assertTrue(self.actual == self.trials[self.mode])
        pins=set(sp.COARSE_PINS)
        for group in (sp.SINGLE_PINS,sp.OUTPUT_PINS):
            self.assertEqual(set(group),set(self.trials))
            for ids in group.values():
                self.assertEqual(len(ids),6)
                pins.update(ids)
        self.assertEqual(len(pins),30)

    def test_reconstruct_single_and_coarse(self):
        for mode,data in self.trials.items():
            prior=sp.single(data,mode)
            self.assertEqual(sha256(data).hexdigest(),sp.OUTPUT_PINS[mode][0])
            self.assertEqual(sha256(prior).hexdigest(),sp.SINGLE_PINS[mode][0])
            self.assertTrue(prior == sp.single(self.base,mode))
            self.assertTrue(sp.restore(data,mode) == self.base)

    def test_exact_six_clones_and_no_other_edits(self):
        for mode,data in self.trials.items():
            lines=data.splitlines(keepends=True)
            extra=[r for r in lines if r.startswith(b"MTIcell2")]
            self.assertEqual(len(extra),6)
            self.assertTrue(b"".join(r for r in lines if r not in extra) == sp.single(self.base,mode))
            for side in (b"p",b"n"):
                for unit in (b"1P0"+side,b"replicaP0"+side+b"_1",b"hdN0"+side):
                    r,=[x for x in lines if x.startswith(b"MTI"+unit+b" ")]
                    clone,=[x for x in extra if x.startswith(b"MTIcell2"+unit+b" ")]
                    self.assertTrue(r.split(maxsplit=1)[1] == clone.split(maxsplit=1)[1])

    def test_only_parallel_hold_capacitors_added(self):
        a = sp.single(self.base,"CAPX2")
        for side in (b"p",b"n"):
            prefix = b"CTICapLoad0"+side+b" "
            line, = [s for s in a.splitlines(keepends=True) if s.startswith(prefix)]
            self.assertTrue(line == prefix+b"(ti_h1"+side+b"0 0) capacitor c=7.7e-15\n")
            a = a.replace(line,b"",1)
        self.assertTrue(a == self.base)

    def test_both_keep_original_controls(self):
        for data in self.trials.values():
            lines = data.splitlines(keepends=True)
            for key,count in ((b"VTIfreezeBlend",49),(b"VTIfreezeCommand",24)):
                self.assertEqual(ff.read_wave(lines,key)[3], [0.]*count)

    def test_return_changes_only_two_gate_paths(self):
        original=self.base.splitlines()
        ret=sp.single(self.base,"RETX2").splitlines()
        diffs=[(u,v) for u,v in zip(original,ret,strict=True) if u!=v]
        self.assertEqual(len(diffs),2)
        for side in (b"p",b"n"):
            name=b"BTIfreeze"+side
            u,v=next((x,y) for x,y in diffs if x.startswith(name+b" "))
            self.assertTrue(v.startswith(name+b" (ti_freeze_g"+side+b" ti_h1"+side+b"0) "))

    def test_reject_missing_or_modified_clone(self):
        for mode,raw in self.trials.items():
            extra=next(r for r in raw.splitlines(keepends=True) if r.startswith(b"MTIcell2"))
            for alt in (b"",extra+extra,extra.replace(b"cell2",b"cell3"),extra.rstrip()+b" \n"):
                bad=raw.replace(extra,alt,1)
                with self.assertRaises(ValueError):
                    sp._units(bad,True)
                with self.assertRaises(ValueError):
                    sp.single(bad,mode)

    def test_reject_cross_arm_and_nested_application(self):
        for mode,raw in self.trials.items():
            other="RETX2" if mode=="CAPX2" else "CAPX2"
            for fn in (sp.restore,sp.single):
                with self.assertRaises(ValueError):
                    fn(raw,other)
            for bad in (sp.single(raw,mode),raw,self.base[:-1],self.base+b" ",None):
                with self.assertRaises(ValueError):
                    sp.apply(bad,mode)
            with self.assertRaises(ValueError):
                sp.restore(self.base,mode)

    def test_reject_unknown_mode(self):
        for mode in ("COARSE","RETURN","CAPLOAD","retx2",None,[],b"CAPX2"):
            for fn in (sp.apply,sp.single,sp.restore):
                with self.assertRaises(ValueError):
                    fn(self.base,mode)

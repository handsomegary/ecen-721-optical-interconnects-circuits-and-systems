"""Verify one native rebuild and both isolated interventions, without solving."""
from bisect import bisect_left
from hashlib import sha256
import unittest

import split_patch as sp
import ff_input as ff
import study_design as design


def interp(t,x,a):
    j = bisect_left(t,a)
    if j == 0 or j == len(t):
        return x[0] if j == 0 else x[-1]
    return (x[j-1]*(t[j]-a) + x[j]*(a-t[j-1]))/(t[j]-t[j-1])


class SplitPatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mode = design.MODES[0]
        cls.actual, _ = design.build(0)
        cls.base = sp.restore(cls.actual, cls.mode)
        cls.trials = {m: sp.apply(cls.base, m) for m in ("CAPLOAD", "REGALLOC")}

    def test_coarse_and_target_pins(self):
        self.assertEqual(design.COARSE_BASE_PINS, dict(zip(map(str,range(6)),sp.COARSE_PINS)))
        self.assertEqual(sha256(self.base).hexdigest(),sp.COARSE_PINS[0])
        self.assertTrue(self.actual == self.trials[self.mode])
        self.assertEqual(len(set(sp.COARSE_PINS + sp.OUTPUT_PINS["CAPLOAD"] +
                                 sp.OUTPUT_PINS["REGALLOC"])),18)
        for mode,data in self.trials.items():
            self.assertEqual(sha256(data).hexdigest(),sp.OUTPUT_PINS[mode][0])
            self.assertTrue(sp.restore(data,mode) == self.base)

    def test_only_parallel_hold_capacitors_added(self):
        a = self.trials["CAPLOAD"]
        for side in (b"p",b"n"):
            prefix = b"CTICapLoad0"+side+b" "
            line, = [s for s in a.splitlines(keepends=True) if s.startswith(prefix)]
            self.assertTrue(line == prefix+b"(ti_h1"+side+b"0 0) capacitor c=7.7e-15\n")
            a = a.replace(line,b"",1)
        self.assertTrue(a == self.base)

    def test_both_keep_original_controls_and_gates(self):
        for data in self.trials.values():
            lines = data.splitlines(keepends=True)
            for key,count in ((b"VTIfreezeBlend",49),(b"VTIfreezeCommand",24)):
                self.assertEqual(ff.read_wave(lines,key)[3], [0.]*count)
            for side in (b"p",b"n"):
                self.assertTrue(data.count(b"BTIfreeze"+side+b" (ti_freeze_g"+side+
                                           b" 0) bsource v=v(ti_h1"+side+b"0)\n")==1)

    def test_only_two_scale_coefficients_change_besides_fir(self):
        a = ff.restore(self.base).splitlines(keepends=True)
        b = ff.restore(self.trials["REGALLOC"]).splitlines(keepends=True)
        changed = [(u,v) for u,v in zip(a,b,strict=True) if u != v]
        self.assertEqual(len(changed),2)
        for s,o in ((b"p",b"n"),(b"n",b"p")):
            prefix = b"ETIScale"+s.upper()+b" (ti_scale_adj_"+s+b" 0 ti_xfer_"+o+b"0 ti_xfer_"+s+b"0) "
            u,v = next((u,v) for u,v in changed if u.startswith(prefix))
            self.assertTrue(u.endswith(b" gain=0.1053270559077103\n"))
            self.assertTrue(v == u.replace(b"0.1053270559077103",b"0.039548231892328645"))

    def test_differential_redistribution_keeps_common_mode(self):
        lines = self.trials["REGALLOC"].splitlines()
        p,n = [float(next(row for row in lines if row.startswith(b"ETIScale"+s+b" ")).split(b"gain=")[1])
               for s in (b"P",b"N")]
        for a,b in ((.61,.78),(.71,.71),(.79,.70)):
            u,v = a+p*(b-a),b+n*(a-b)
            self.assertAlmostEqual(u+v,a+b)
            self.assertAlmostEqual((u-v)*(6/7),.7893458881845794*(a-b))

    def test_regalloc_is_bounded_for_all_normalized_histories(self):
        taps = tuple(t*(6/7) for t in ff.TAPS["FIR4"])
        self.assertEqual(sp.K,6/7)
        self.assertEqual(ff.TAPS["REGALLOC"],taps)
        self.assertLess(.050*sum(map(abs,taps)),.050)
        self.assertAlmostEqual(sp.REGALLOC_GAIN * sp.K,.7893458881845794)

    def test_regalloc_pwl_before_series_resistor(self):
        lines = self.base.splitlines(keepends=True)
        new = self.trials["REGALLOC"].splitlines(keepends=True)
        _,_,t,p = ff.read_wave(lines,b"V_srcp")
        n = ff.read_wave(lines,b"V_srcn")[3]
        x = [a-b for a,b in zip(p,n,strict=True)]
        _,_,g,d = ff.read_wave(lines,b"VTIffp")
        _,_,k,v = ff.read_wave(new,b"VTIffp")
        _,_,kn,vn = ff.read_wave(new,b"VTIffn")
        self.assertTrue(k == kn == g and all(a == -b for a,b in zip(v,vn,strict=True)))
        pts = sorted(set(t+g))
        for a in pts + [(a+b)/2 for a,b in zip(pts,pts[1:])]:
            src = interp(t,x,a)
            want = (6/7)*(src+2*interp(g,d,a))
            got = src+2*interp(k,v,a)
            self.assertAlmostEqual(got,want,delta=1.e-12)
            self.assertLessEqual(abs(got), .050)

    def test_reject_unsealed_or_previously_applied(self):
        for raw in (self.base[:-1],self.base+b"\n",bytearray(self.base),*self.trials.values()):
            with self.assertRaises(ValueError):
                sp.apply(raw,self.mode)

    def test_reject_unknown_mode(self):
        for mode in ("COARSE","RETURN","LIMIT","regalloc",b"CAPLOAD",None,[]):
            with self.assertRaises(ValueError):
                sp.apply(self.base,mode)
            with self.assertRaises(ValueError):
                sp.restore(self.actual,mode)

    def test_reject_corrupted_or_cross_arm_output(self):
        for mode,raw in self.trials.items():
            for bad in (self.base,raw+b"\n",raw[:-1],bytearray(raw)):
                with self.assertRaises(ValueError):
                    sp.restore(bad,mode)
            with self.assertRaises(ValueError):
                sp.restore(raw,"REGALLOC" if mode == "CAPLOAD" else "CAPLOAD")

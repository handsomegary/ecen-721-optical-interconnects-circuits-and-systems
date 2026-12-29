"""Boundary regressions on one restored COARSE case plus synthetic trajectories."""
from bisect import bisect_left
from hashlib import sha256
import unittest

import bound_patch as bp
import ff_input as ff
import study_design as design


def interp(t,x,a):
    j = bisect_left(t,a)
    if j == 0 or j == len(t):
        return x[0] if j == 0 else x[-1]
    return (x[j-1]*(t[j]-a) + x[j]*(a-t[j-1]))/(t[j]-t[j-1])


class BoundPatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mode = design.MODES[0]
        cls.actual, _ = design.build(0)
        cls.base = bp.restore(cls.actual, cls.mode)
        cls.trials = {m: bp.apply(cls.base, m) for m in ("RETURN", "LIMIT")}

    def test_coarse_and_target_pins(self):
        self.assertEqual(design.COARSE_BASE_PINS, dict(zip(map(str,range(6)),bp.COARSE_PINS)))
        self.assertEqual(sha256(self.base).hexdigest(),bp.COARSE_PINS[0])
        self.assertTrue(self.actual == self.trials[self.mode])
        for mode,data in self.trials.items():
            self.assertEqual(sha256(data).hexdigest(),bp.OUTPUT_PINS[mode][0])
            self.assertTrue(bp.restore(data,mode) == self.base)

    def test_only_two_return_elements_change(self):
        a = self.base.splitlines(keepends=True)
        b = self.trials["RETURN"].splitlines(keepends=True)
        changed = [v for u,v in zip(a,b,strict=True) if u != v]
        # Exact positive and negative branch fingerprints from native BARE.
        self.assertEqual([sha256(l).hexdigest() for l in changed],[
            "3c2bfda55deb48ee9e74c23928ce8a44e9d61a4916323bdad5e2ec0bd51360e6",
            "cc63a6f490ba4d946d4998b7e2d21b215ff289fcb634680d3825249cea313bac"])

    def test_return_controls_stay_zero(self):
        lines = self.trials["RETURN"].splitlines(keepends=True)
        for key,count in ((b"VTIfreezeBlend",49),(b"VTIfreezeCommand",24)):
            self.assertEqual(ff.read_wave(lines,key)[3], [0.]*count)

    def test_limit_keeps_source_and_common_mode(self):
        limited = self.trials["LIMIT"]
        self.assertTrue(ff.restore(limited) == ff.restore(self.base))
        a = limited.splitlines(keepends=True)
        _,_,t,p = ff.read_wave(a,b"VTIffp")
        _,_,u,n = ff.read_wave(a,b"VTIffn")
        self.assertEqual(t,u)
        self.assertEqual(len(t),99)
        self.assertTrue(all(x == -y for x,y in zip(p,n)))
        self.assertTrue(all(x+1.e-15 < y for x,y in zip(t,t[1:])))

    def test_limit_knots_and_intervals(self):
        lines = self.base.splitlines(keepends=True)
        _,_,t,p = ff.read_wave(lines,b"V_srcp")
        n = ff.read_wave(lines,b"V_srcn")[3]
        x = [a-b for a,b in zip(p,n)]
        _,_,g,d = ff.read_wave(lines,b"VTIffp")
        _,_,k,v = ff.read_wave(self.trials["LIMIT"].splitlines(keepends=True),b"VTIffp")
        pts = sorted(set(t+g+k))
        self.assertEqual(len(set(k)-set(g)),6)
        for a in pts + [(a+b)/2 for a,b in zip(pts,pts[1:])]:
            src = interp(t,x,a)
            want = max(-.05,min(.05,src+2*interp(g,d,a)))
            got = src+2*interp(k,v,a)
            self.assertAlmostEqual(got,want,delta=1.e-12)
            self.assertLessEqual(abs(got), .05+1.e-14)

    def test_both_crossings_in_either_order(self):
        t = [0.,8.e-12,16.e-12]
        x = [-.04,.04,-.04]
        k,d = bp._limit(t,x,t,[-.04,.04,-.04])
        self.assertEqual(len(k),7)
        for a,b,v,y in zip(k,[0,1.5,6.5,8,9.5,14.5,16],d,
                           [-.05,-.05,.05,.05,.05,-.05,-.05],strict=True):
            self.assertAlmostEqual(a,b*1.e-12,delta=1.e-25)
            self.assertAlmostEqual(interp(t,x,a)+v,y,delta=1.e-14)

    def test_touch_limit_without_duplicate(self):
        t = [0.,1.e-12,2.e-12,3.e-12]
        x = [0.,.05,.05,-.05]
        d = [0.]*4
        self.assertEqual(bp._limit(t,x,t,d),(t,d))
        with self.assertRaises(ValueError):
            bp._limit(t,x,[0.,1.e-12,1.e-12,3.e-12],d)

    def test_reject_unsealed_or_previously_applied(self):
        for raw in (self.base[:-1],self.base+b"\n",bytearray(self.base),*self.trials.values()):
            with self.assertRaises(ValueError):
                bp.apply(raw,self.mode)

    def test_reject_unknown_mode(self):
        for mode in ("COARSE","return","limit",b"LIMIT",None,[]):
            with self.assertRaises(ValueError):
                bp.apply(self.base,mode)
            with self.assertRaises(ValueError):
                bp.restore(self.actual,mode)

    def test_reject_corrupted_or_cross_arm_output(self):
        for mode,raw in self.trials.items():
            for bad in (self.base,raw+b"\n",raw[:-1],bytearray(raw)):
                with self.assertRaises(ValueError):
                    bp.restore(bad,mode)
            with self.assertRaises(ValueError):
                bp.restore(raw,"LIMIT" if mode == "RETURN" else "RETURN")

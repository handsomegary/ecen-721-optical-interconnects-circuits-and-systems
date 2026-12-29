import unittest
from bisect import bisect_left
from math import fsum
from hashlib import sha256
import ff_input as ff
import study_design as design
from unittest.mock import patch

class CausalTests(unittest.TestCase):
    def test_matched_dc_and_short_history(self):
        a,b=ff.TAPS['FIR2'],ff.TAPS['FIR4']
        self.assertEqual(a[0],b[0])
        self.assertEqual(fsum(a),fsum(b))
        t=[0.,ff.UI,2*ff.UI]
        for h in (a,b):
            g,d=ff.correction(t,[.01]*3,h)
            for value in d:
                self.assertAlmostEqual(value,.01*(fsum(h)-1),14)
            x=ff.correction(t,[.01,.02,-.04],h)[1]
            y=ff.correction(t,[.01,.02,.03],h)[1]
            self.assertEqual(x[:2],y[:2])
            self.assertAlmostEqual(x[1],.01*fsum(h)+.01*h[0]-.02,14)
        with self.assertRaises(ValueError):
            ff.correction(t,[0.]*3,(1.,0.))

    def test_immutable_hdclk(self):
        old,meta,_=design._control(0)
        with patch.dict(design.FIR_BASE_PINS,{'0':'0'*64}):
            with self.assertRaisesRegex(ValueError,'HDCLK'):
                design.intervene(old,design.case_spec(0))

    def test_real_waveform_every_knot(self):
        def value(ts,x,a):
            j=bisect_left(ts,a)
            if j==0:return x[0]
            if j==len(ts):return x[-1]
            return ((a-ts[j-1])*x[j]+(ts[j]-a)*x[j-1])/(ts[j]-ts[j-1])
        for idx in range(6):
            raw=design.build(idx)[0]
            lines=raw.splitlines(keepends=True)
            before=design.split_patch.restore(raw,design.MODES[0]).splitlines(keepends=True)
            _,_,g0,r0=ff.read_wave(before,b'VTIffp')
            _,_,f0,s0=ff.read_wave(before,b'VTIffn')
            self.assertEqual(g0,f0)
            self.assertEqual(r0,[-v for v in s0])
            raw=design.bit_patch.restore(design.center_patch.restore(design.split_patch.restore(raw,design.MODES[0]),"COARSE"),"BIT20")
            ref=ff.restore(raw)
            self.assertEqual(sha256(ref).hexdigest(),design.FIR_BASE_PINS[str(idx)])
            with self.assertRaises(ValueError):
                ff.apply_fir(raw,design.FIR_TAPS)
            _,_,t,p=ff.read_wave(lines,b'V_srcp')
            _,_,u,n=ff.read_wave(lines,b'V_srcn')
            _,_,g,r=ff.read_wave(lines,b'VTIffp')
            _,_,f,s=ff.read_wave(lines,b'VTIffn')
            self.assertEqual(t,u)
            self.assertEqual(g,f)
            self.assertEqual(r,[-v for v in s])
            self.assertIn(b'VTIffp (ti_ffp srcp)',raw)
            self.assertIn(b'VTIffn (ti_ffn srcn)',raw)
            self.assertTrue(all(0<min(a,b)<max(a,b)<1.0 or a==b for a,b in zip(p,n)))
            x=[a-b for a,b in zip(p,n)]
            self.assertEqual(ff.correction(t,x,ff.TAPS['FIR2'])[0],ff.correction(t,x,ff.TAPS['FIR4'])[0])
            points=sorted(set(g+g0+[k+j/112e9 for j in range(4) for k in t]))
            for a in points+[(a+b)/2 for a,b in zip(points,points[1:])]:
                calc=value(t,x,a)+2*value(g,r,a)
                expect=fsum(h*value(t,x,a-j/112e9) for j,h in enumerate(design.FIR_TAPS))
                self.assertAlmostEqual(value(t,x,a)+2*value(g0,r0,a),expect/design.FIR_SCALE,delta=1e-10)
                self.assertAlmostEqual(calc,expect,delta=1e-10)
                if design.MODES==("REGALLOC",):
                    self.assertLessEqual(abs(calc),.05)

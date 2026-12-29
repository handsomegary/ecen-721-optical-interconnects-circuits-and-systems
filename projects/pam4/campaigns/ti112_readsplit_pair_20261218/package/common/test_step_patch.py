from hashlib import sha256
import math
import unittest
import study_design as design
import step_patch as s

class StepTest(unittest.TestCase):
    def test_dc_and_step(self):
        a,b=s.taps('DCMATCH'),s.taps('TAPSHIFT')
        self.assertEqual(math.fsum(a),math.fsum(b))
        self.assertEqual(a[2:],b[2:])
        self.assertAlmostEqual(b[0]-a[0],-6/448,15)
        self.assertAlmostEqual(b[1]-a[1],6/448,15)
        self.assertEqual(design.FIR_TAPS,s.taps('TAPSHIFT'))
        self.assertEqual(design.GAIN,.7893458881845794/(6/7))
        for h in (a,b):
            self.assertLess(sum(map(abs,h)),1)
            self.assertAlmostEqual(sum(h)*design.GAIN,sum(s.ff.TAPS['FIR4'])*.7893458881845794,14)

    def test_only_correction_changes_between_arms(self):
        for j in (1,5):
            raw=design.build(j)[0]
            raw=design.fan.restore(raw,design.MODES[0])
            mode='TAPSHIFT'
            pre=s.restore(raw,mode)
            self.assertEqual(sha256(pre).hexdigest(),s.bridge.OUTPUT_PINS['CROSS44'][j])
            a,b=[s.apply(pre,m) for m in ('DCMATCH','TAPSHIFT')]
            self.assertTrue(s.ff.restore(a)==s.ff.restore(b))
            self.assertTrue(a!=b)
            self.assertTrue(raw==(a if mode=='DCMATCH' else b))
            with self.assertRaises(ValueError):
                s.restore(b,'DCMATCH')
            with self.assertRaises(ValueError):
                s.apply(pre+b'\n',mode)
            with self.assertRaises(ValueError):
                s.restore(a.replace(b'4.4e-15',b'4.3e-15'),'DCMATCH')

    def test_previous_sample_only(self):
        t=[0.,s.ff.UI,2*s.ff.UI,3*s.ff.UI]
        x=[.044,-.039,.012,-.024]
        (g,a),(f,b)=[s.ff.correction(t,x,s.taps(m)) for m in ('DCMATCH','TAPSHIFT')]
        self.assertEqual(g,f)
        for j in range(4):
            self.assertAlmostEqual(b[j]-a[j],(6/448)*(x[max(0,j-1)]-x[j]),14)
        for m in s.MOVES:
            h=s.taps(m)
            self.assertEqual(s.ff.correction(t,x,h)[1][:3],s.ff.correction(t,x[:3]+[.04],h)[1][:3])

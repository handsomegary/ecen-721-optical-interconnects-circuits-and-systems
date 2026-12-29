import unittest
from hashlib import sha256
import latchfan_patch as f
import study_design as d

class TestLatchfan(unittest.TestCase):
    def test_sealed_roundtrip_and_exact_diffs(self):
        for i in range(6):
            mode=d.MODES[0]
            actual,meta=d.build(i)
            base=f.restore(actual,mode)
            self.assertEqual(sha256(base).hexdigest(),f.PINS[str(i)])
            self.assertEqual(d.FIR_TAPS,d.step.taps('TAPSHIFT'))
            self.assertEqual(d.FIR_TAPS,d.fir.TAPS[mode])
            self.assertEqual(d.case_spec(i)['b4_nor_source'],f.spec(mode)['b4_nor_source'])
            a,b=[f.apply(base,m) for m in f.ARMS]
            self.assertTrue(actual==[a,b][f.ARMS.index(mode)])
            self.assertEqual(len(a.splitlines()),len(base.splitlines())+2)
            extra=[s for s in a.splitlines() if s.startswith((b'M5F ',b'M6F '))]
            self.assertEqual(len(extra),2)
            self.assertTrue(all(s[:2]+s[3:] in base.splitlines() for s in extra))
            self.assertTrue([s for s in a.splitlines() if s not in extra]==base.splitlines())
            edits=[(u,v) for u,v in zip(a.splitlines(),b.splitlines(),strict=True) if u!=v]
            self.assertEqual(len(edits),2)
            self.assertTrue(all(u.replace(b' q4',b' qdecode4')==v for u,v in edits))
            self.assertTrue(all(a.count(k)==b.count(k) for k in (b'SAR_NOR',b'XCMP4 ',b'XCMP0 ',b'CDIAG_FINE_')))
            for v,m in ((a,f.ARMS[1]),(b,f.ARMS[0]),(b.replace(b'M6F ',b'M7F '),f.ARMS[1]),(a+b'\n',f.ARMS[0])):
                with self.assertRaises(ValueError):f.restore(v,m)
            with self.assertRaises(ValueError):f.apply(a,mode)
            with self.assertRaises(ValueError):f.apply(base,'TAPSHIFT')

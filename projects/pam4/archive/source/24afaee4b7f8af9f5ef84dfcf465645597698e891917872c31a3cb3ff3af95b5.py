import unittest
from hashlib import sha256
import resetlink_patch as f
import study_design as d

class TestResetLink(unittest.TestCase):
    def test_sealed_roundtrip_and_exact_diffs(self):
        for i in range(6):
            mode=d.MODES[0]
            actual,_=d.build(i)
            base=f.restore(actual,mode)
            self.assertEqual(sha256(base).hexdigest(),f.PINS[str(i)])
            self.assertEqual(d.FIR_TAPS,d.step.taps('TAPSHIFT'))
            self.assertEqual(d.FIR_TAPS,d.fir.TAPS[mode])
            for key,value in f.spec(mode).items(): self.assertEqual(d.case_spec(i)[key],value)
            a,b=[f.apply(base,m) for m in f.ARMS]
            self.assertTrue(actual==[a,b][f.ARMS.index(mode)])
            edits=[(u,v) for u,v in zip(base.splitlines(),a.splitlines(),strict=True) if u!=v]
            self.assertEqual(len(edits),2)
            self.assertTrue(all(u.replace(b' q4',b' qdecode4')==v for u,v in edits))
            rows=a.splitlines()
            start,end=f._block(rows,f._B0)
            k=start+1+f._one(rows[start+1:end],b'MEQXY ')
            self.assertEqual(sha256(rows.pop(k)).hexdigest(),f.EQ_SHA)
            self.assertTrue(rows==b.splitlines())
            for m,trial in zip(f.ARMS,[a,b]):
                self.assertTrue(f.restore(trial,m)==base)
                for bad in (trial+b'\n',trial.replace(b'XBitb4 ',b'XOther4 '),trial.replace(b'SY ',b'SZ '),base):
                    with self.assertRaises(ValueError):f.restore(bad,m)
                with self.assertRaises(ValueError):f.apply(trial,m)
            for v,m in ((a,f.ARMS[1]),(b,f.ARMS[0])):
                with self.assertRaises(ValueError):f.restore(v,m)
            with self.assertRaises(ValueError):f.apply(base,'TAPSHIFT')

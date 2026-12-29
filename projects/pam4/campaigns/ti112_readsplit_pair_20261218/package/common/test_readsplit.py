import unittest
from hashlib import sha256
import readsplit_patch as f
import study_design as d

class TestReadSplit(unittest.TestCase):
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
            old=f.local(base)
            self.assertEqual(sha256(old).hexdigest(),f.LOCAL[str(i)])
            edits=[(u,v) for u,v in zip(old.splitlines(),a.splitlines(),strict=True) if u!=v]
            self.assertEqual(sorted(u.split()[0] for u,v in edits),[b'BPbx',b'BPby'])
            for u,v in edits:
                self.assertEqual(u.split(b') ')[0],v.split(b') ')[0])
                self.assertEqual(u.split(b') ')[1].split()[0],v.split(b') ')[1].split()[0])
                self.assertIn(b'w=500n',u.split())
                for flag in (b'w=240.0n',b'l=30n',b'ad=1.8e-14',b'as=1.8e-14',b'pd=630.0n',b'ps=630.0n'):
                    self.assertIn(flag,v.split())
            edits=[(u,v) for u,v in zip(a.splitlines(),b.splitlines(),strict=True) if u!=v]
            self.assertEqual(len(edits),2)
            self.assertTrue(all(u.replace(b' q0',b' qdecode0')==v for u,v in edits))
            for m,x in zip(f.ARMS,[a,b]):
                self.assertTrue(f.readout(x,m,True)==old)
                with self.assertRaises(ValueError): f.restore(old,m)
                with self.assertRaises(ValueError): f.restore(x.replace(b'BPbx ',b'BAD '),m)
            for m,trial in zip(f.ARMS,[a,b]):
                self.assertTrue(f.restore(trial,m)==base)
                for bad in (trial+b'\n',trial.replace(b'XBitb4 ',b'XOther4 '),trial.replace(b'SY ',b'SZ '),base):
                    with self.assertRaises(ValueError):f.restore(bad,m)
                with self.assertRaises(ValueError):f.apply(trial,m)
            for v,m in ((a,f.ARMS[1]),(b,f.ARMS[0])):
                with self.assertRaises(ValueError):f.restore(v,m)
            with self.assertRaises(ValueError):f.apply(base,'TAPSHIFT')

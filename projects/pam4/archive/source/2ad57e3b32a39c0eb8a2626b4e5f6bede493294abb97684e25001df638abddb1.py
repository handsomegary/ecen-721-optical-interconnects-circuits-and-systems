import unittest
from hashlib import sha256
import loadreturn_patch as f
import study_design as d
import study_case as c

class LoadTest(unittest.TestCase):
    def test_transfer(self):
        self.assertEqual(d.GAIN,1.)
        self.assertEqual(d.SHUNT_OHM,6400.)
        self.assertLess(abs(6400/6950-d.step.OUT)*63.5,.003)
        self.assertTrue(c.buffer_matches([.75,.71],[.75,.71],1.))
        self.assertFalse(c.buffer_matches([.75,.71],[.75,.71],d.step.OUT))
        for i in range(6):
            mode=d.MODES[0]
            raw,meta=d.build(i)
            case=meta['diagnostic']['case']
            self.assertIs(case['output_isolated'],mode=='PADISO')
            for k,v in f.spec(mode).items():
                self.assertEqual(case[k],v)
            self.assertEqual(case['shunt_ohm'],f.SHUNT)
            self.assertEqual(case['buffer_differential_gain'],case['differential_scale'])
            self.assertEqual(case['b0_nor_source'],'decode')
            self.assertFalse(any('scale_adj' in x for x in meta['wave']['saved_signals']))
            base=f.restore(raw,mode)
            ref=f.bitfork(raw,mode)
            self.assertEqual(f.digest(ref),f.BITFORK[str(i)])
            self.assertEqual(f.digest(base),f.PINS[str(i)])
            self.assertTrue(f.prev.apply(base,'BITFORK')==ref)
            a,b=[f.apply(base,m) for m in f.ARMS]
            self.assertTrue(raw==(a if mode=='PADISO' else b))
            diff=lambda x,y:[(s,t) for s,t in zip(x.splitlines(),y.splitlines(),strict=True) if s!=t]
            self.assertEqual(len(diff(ref,a)),6)
            self.assertEqual(len(diff(a,b)),2)
            for m,data in zip(f.ARMS,(a,b)):
                self.assertTrue(f.restore(data,m)==base)
                self.assertEqual(data.count(b'RTIpad0 (ti_xfer_p0 ti_xfer_n0) resistor r=6400\n'),1)
                for side,opp in [('p','n'),('n','p')]:
                    pins=[f'RTIload0{opp} (vdd ti_xfer_{side}0) resistor r=275',
                          f'VTIpad{side} (ti_history_{side} ti_xfer_{side}0) vsource type=dc dc=0',
                          f'ETIunit{side} (in{side} 0 ti_history_{side} 0) vcvs gain=1' if m=='PADISO'
                          else f'VTIlink{side} (in{side} ti_history_{side}) vsource type=dc dc=0']
                    for line in pins:
                        self.assertEqual(data.splitlines().count(line.encode()),1)
                    for lane in range(8,64,8):
                        self.assertEqual(data.count(f'XTIproxy{lane}{side} (in{side} '.encode()),1)
                for bad in (data+b'\n',data.replace(b'r=6400',b'r=6401'),data.replace(b'XBitb0 ',b'Zbad '),ref,base):
                    with self.assertRaises(ValueError):f.restore(bad,m)
                with self.assertRaises(ValueError):f.apply(data,m)
                with self.assertRaises(ValueError):f.restore(data,'PADWIRE' if m=='PADISO' else 'PADISO')
            for key,v in (('output_isolated',not case['output_isolated']),('bitfork_base_array','858001'),
                          ('shunt_ohm',None),('shunt_location','other'),('buffer_differential_gain',d.step.OUT)):
                with self.assertRaises(ValueError):c.control_pin(dict(case,**{key:v}))

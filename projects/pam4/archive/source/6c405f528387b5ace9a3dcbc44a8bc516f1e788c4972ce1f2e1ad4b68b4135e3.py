"""Synthetic checks. Optional --local OUTPUTS tests all 840 decisions with synthetic internal samples."""
import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import regenpath as rp


def sample(bit, ps, q, weak=False):
    p, n = {0:(.01,.89),1:(.89,.01),None:(.4,.5)}[q]
    x,y = (.5,.4) if weak else ((.89,.01) if q!=1 else (.01,.89))
    v = {f'XCMP{bit}.x':x, f'XCMP{bit}.y':y, f'q{bit}p':p, f'q{bit}n':n,
         f'clk{bit}':.9, 'mp':.51, 'mn':.49, 'lp':.5, 'ln':.49, 'sensep':.451, 'sensen':.45}
    for stem in ('b','qmid','qdecode'):
        v[f'{stem}{bit}p'],v[f'{stem}{bit}n'] = .6,.4
    t = ps*1e-12
    return dict(time_s=t, trace_bracket_s=[t-1e-13,t+1e-13],bracket_voltage_V={k:[a,a] for k,a in v.items()},
                voltage_V=v, x_minus_y_V=x-y, rawp_minus_rawn_V=p-n, sensep_minus_sensen_V=.001,
                bottomp_minus_bottomn_V=.2, mp_minus_mn_V=.02, lp_minus_ln_V=.01)


def make(case=3, reg=126, kind='first', internal=0):
    q = 0 if kind=='resolved' else None
    return dict(case=case, job=rp.JOBS[1], conversion=2, target=127, bit=0, q=q, register=reg,
                register_bit=None if reg is None else reg&1, kind=kind, prefix=[1]*6, load_fF=5,
                absXY_mV=880 if internal is not None else 100, mX_mV=170 if internal is not None else -320,
                mQ_mV=170 if q is not None else -220, internal=internal, samples_mV={'plus5':{'sense':.5}})


class Tests(unittest.TestCase):
    def setUp(self):
        self.refs = [make(4,kind='resolved'),make(5,kind='resolved')]

    def test_polarity(self):
        z = rp.extract_point(sample(0,552,1),0,0,552)
        self.assertEqual(rp.margin(z['y'],z['x']), (1,170))
        self.assertEqual(rp.margin(z['qp'],z['qn']), (1,170))
        self.assertEqual(rp.margin(180,720),(0,0))
        self.assertIsNone(rp.margin(181,720)[0])

    def test_bad_time(self):
        with self.assertRaises(ValueError):
            rp.extract_point(sample(0,552,1),0,0,504)

    def test_bad_interpolation(self):
        w = sample(4,298,0)
        w['bracket_voltage_V']['XCMP4.x'][1] = .8
        with self.assertRaises(ValueError):
            rp.extract_point(w,4,0,298)

    def test_nonfinite(self):
        w = sample(0,552,0)
        w['voltage_V']['q0n'] = float('nan')
        with self.assertRaises(ValueError):
            rp.extract_point(w,0,0,552)

    def test_ready(self):
        self.assertEqual(rp.evaluate(make(),self.refs)['evidence'],'internal_ready_q_missing')

    def test_inversion_or_no_late_read(self):
        for bad in [make(internal=1),make(reg=None),make(reg=124)]:
            self.assertEqual(rp.evaluate(bad,self.refs)['evidence'],'indeterminate')

    def test_weak(self):
        self.assertEqual(rp.evaluate(make(internal=None),self.refs)['evidence'],'weak_internal')

    def test_floor_equality(self):
        self.refs[0]['absXY_mV']=100
        self.assertEqual(rp.evaluate(make(internal=None),self.refs)['evidence'],'indeterminate')

    def test_exclude(self):
        for k,v in [('prefix',[None]*6),('bit',1),('conversion',3),('target',31),('load_fF',2.5),
                    ('register',None),('register_bit',1),('q',None)]:
            refs = copy.deepcopy(self.refs)
            refs[0][k] = v
            self.assertEqual(rp.evaluate(make(),refs)['reference_count'],1)
            self.assertEqual(rp.evaluate(make(),refs)['evidence'],'indeterminate')

    def test_downstream(self):
        with self.assertRaises(ValueError):
            rp.evaluate(make(kind='downstream'),self.refs)

    def test_deny_blocked_case(self):
        self.assertNotIn(2,rp.CASES)
        for cfg in rp.CFG.values():
            self.assertEqual(list(cfg['native']),['0','1','3','4','5'])

    def test_digest(self):
        with self.assertRaises(ValueError):
            rp.sealed(rp.HERE/'anchors.json','0'*64)


def simulate(outputs):
    rows=[]
    for job,cfg in rp.CFG.items():
        base = outputs/(cfg['package']+'_RESULTS')
        ref = json.loads(rp.sealed(base/('witness_'+job)/'completed.json',cfg['completed']))
        cases = []
        for c in ref['cases']:
            i = c['index']
            rows_in, decisions, codes = [], [], []
            for s in c['slots']:
                bits = s['bits_msb_to_lsb']
                j = s['conversion']
                obs = {}
                for bit,q in zip(rp.BITS,bits,strict=True):
                    ps0 = rp.CMP[bit]
                    current = {}
                    for k,ps in zip(rp.POINTS,(ps0-.5,ps0,ps0+5,rp.READ[bit]),strict=True):
                        probe = sample(bit,ps,q,weak=bit==4)
                        probe['time_s'] += j/1.75e9
                        probe['trace_bracket_s'] = [t+j/1.75e9 for t in probe['trace_bracket_s']]
                        if bit==0:
                            v = probe['voltage_V']
                            if k=='read':
                                v['q0p'],v['q0n'] = [s['values']['b0_'+h+'_mV']/1000 for h in ('qp','qn')]
                                probe['rawp_minus_rawn_V'] = v['q0p']-v['q0n']
                            if k in ('compare','plus5'):
                                probe['sensep_minus_sensen_V'] = s['values']['b0_sense_'+k+'_mV']/1000
                                v['sensep'] = v['sensen'] + probe['sensep_minus_sensen_V']
                            probe['bracket_voltage_V'] = {n:[z,z] for n,z in v.items()}
                        current[k] = probe
                    obs[f'b{bit}'] = current
                rows_in.append(dict(conversion=j,target_code=s['target'],decision_witness=obs))
                decisions.append(dict(conversion=j,bits_msb_to_lsb=bits))
                codes.append(dict(conversion=j,expected_code=s['target'],registered_565_code=s['register']))
            m = dict(case=c,rows=rows_in)
            phase = dict(array_id=job,scoring=dict(raw_decisions=decisions,codes=codes))
            cases.append(rp.extract_case(job,i,m,phase))
        out = dict(rp.state(job),cases=cases)
        rows.extend(rp.check(out,job,ref))
        for defect in ('array','bits','b0','case_order','digest'):
            bad=copy.deepcopy(out)
            slot=bad['cases'][0]['slots'][0]
            if defect=='array': bad['array']='x'
            if defect=='bits': slot['bits'][0]=None
            if defect=='b0': slot['points_mV'][-1]['compare']['sense']+=.001
            if defect=='case_order': bad['cases'].reverse()
            if defect=='digest': bad['cases'][1]['native_sha256']={}
            try:
                rp.check(bad,job,ref)
            except ValueError:
                continue
            raise AssertionError(defect)
    result=rp.analyze(rows)
    rp.need(result['resolved_by_arm']=={'857234':413,'857240':416},'Read counts')
    print('Synthetic internal samples only. Verified real slot keys, b0 anchors, 840 bit labels, 8 first, 3 downstream, 10 corruption checks.')


if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--local':
        simulate(Path(sys.argv[2]).resolve(strict=True))
    else:
        unittest.main()

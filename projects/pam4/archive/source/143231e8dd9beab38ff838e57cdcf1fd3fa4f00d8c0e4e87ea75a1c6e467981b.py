"""Read-only reporting. Partial evidence is diagnostic and never becomes a complete family."""
from pathlib import Path
import sys,json,hashlib,math
HERE=Path(__file__).resolve().parent
MODES=('LOOPPAIR','NORFORK')
FOCI=((1,3,0),(3,2,0),(5,8,4))
CMP=(504,453.5,396,324.5,258,188.5,108)
READ=(552,497.5,440,364.5,298,232.5,143)
TARGET=(64,0,127,31,96,63,65,85,42,1,126,64)
EPS=.01*.78125  # mV. Descriptive only.
PINS={'LOOPPAIR': {'0': '2519bc620a87ebcf40f42331f5321852466614ba2c36d1fb451c68c4c5cc392b', '1': '4aa260cfe3d9c20240175c9a4aa07a1d5c96d94948e32af4429c0aa7ca49a476', '2': 'b5ca296101f5566de5d2471c82e6aa2ea5f9d65b1fe9763b904d53db8b2b84a5', '3': '4f31fd5e340170d93e7432b3083e5f51b620b28067a4e9a9fa05f73ff24376a3', '4': '0b45697ea52cda66b3f120352c795c8c914b3669f07b300a2434d7ae4b1a8ce5', '5': 'a509ec0cf93d58cca0ca7f2ee4843ea1451cb254bdb9675e026737f5911c56c2'}, 'NORFORK': {'0': 'dcd6410eb267635ea2a2519454a772e5b1d5f62edcf4a77c905f0be44296e30c', '1': '9d595bbf7d5976ca770f5532712f4adce3aeae26e5cc8d203e411f080072d34b', '2': '9b6745a33ee45aab43387d98da60e0c1343249d84affb175ae195650e44f726d', '3': '3ffaa6f3486c343f5ee6de658e74b5a8c817d89cbed05bb2f0cb06c3021d5fd0', '4': '26dd80164d46bd16202154076d937e0cd92caa93c0d12bb5468f63b9262c806d', '5': '2bb7e33fc299c4d6bc42a224027b56244a059d83c0b43a641f23c89ff08edfdd'}}
BASE={'1': {'prefix': [0, 0, 1, 1, 1, 1], 'register': 30, 'bit': 0, 'q': None, 'internal': None, 'mX_mV': -205.41280540242042, 'mQ_mV': -267.864537784792, 'absXY_mV': 130.73282220719955, 'samples_mV': {'compare': {'bottom': 67.29547251663155, 'clk': 450.0000000003242, 'decode': -0.0895620631207894, 'low': -38.98671431498667, 'main': 1.104377932652028, 'mid': -0.19988364542462023, 'qn': -2.6375234272235137, 'qp': -2.0295092901539626, 'sense': 0.37809127106265805, 'x': 963.4188322508118, 'y': 963.5231619708125}, 'plus5': {'bottom': 75.32259766810597, 'clk': 900.0, 'decode': 0.053923775500837046, 'low': -38.20836792438536, 'main': 1.0576063457046985, 'mid': 0.0003605433705615724, 'qn': -1.0806644915904204, 'qp': -2.4358695668588894, 'sense': 0.5527990183488782, 'x': 996.0886615846609, 'y': 996.3775570222257}, 'pre': {'bottom': 66.52886667102109, 'clk': 27.55102036049192, 'decode': -0.10147395152342042, 'low': -39.064953822993175, 'main': 1.1069262821754364, 'mid': -0.20628947725890612, 'qn': -8.482141806747746, 'qp': -7.376103246174071, 'sense': 0.36726541033522153, 'x': 903.6153404548892, 'y': 903.7168083276}, 'read': {'bottom': -64.96026124373634, 'clk': 900.0, 'decode': 3.118650338379459, 'low': -50.13154323566937, 'main': 0.46419648244580003, 'mid': 52.75457650422834, 'qn': 452.135462215208, 'qp': 346.4556712867791, 'sense': -0.18123572273532318, 'x': 514.5871945975796, 'y': 383.85437239038004}}}, '3': {'prefix': [1, 1, 1, 1, 1, 1], 'register': 126, 'bit': 0, 'q': None, 'internal': None, 'mX_mV': -107.63594658487818, 'mQ_mV': -178.28950306292825, 'absXY_mV': 329.82143030399436, 'samples_mV': {'compare': {'bottom': 67.29911834401491, 'clk': 450.000000000404, 'decode': -0.08948148394487276, 'low': 13.117606459367494, 'main': 1.016146587637877, 'mid': -0.1996567953383419, 'qn': -2.662812078224407, 'qp': -2.0534400444349177, 'sense': 0.3141621940536652, 'x': 963.3908811368186, 'y': 963.4957114794646}, 'plus5': {'bottom': 75.33544709617905, 'clk': 900.0, 'decode': 0.05390169191133509, 'low': 13.947134099112873, 'main': 1.0698217841144242, 'mid': 0.0003019126702383801, 'qn': -1.0813346341046552, 'qp': -2.4361504771428497, 'sense': 0.5417764504418301, 'x': 996.076926331356, 'y': 996.3637109390303}, 'pre': {'bottom': 66.53276894599384, 'clk': 55.1020407916812, 'decode': -0.10139963257743645, 'low': 13.038505661250952, 'main': 1.016397554057221, 'mid': -0.20567275118412454, 'qn': -8.298965466849367, 'qp': -7.190842668420521, 'sense': 0.3139410915243843, 'x': 906.971272250906, 'y': 907.0718137647126}, 'read': {'bottom': -64.95930431210024, 'clk': 900.0, 'decode': 8.37196010284806, 'low': 1.972163692608774, 'main': 0.38850756582939994, 'mid': 146.58564085994317, 'qn': 541.7104969370718, 'qp': 268.4346952606966, 'sense': -0.7389994627095575, 'x': 617.4573768888725, 'y': 287.6359465848782}}}, '5': {'prefix': [0, 1], 'register': 43, 'bit': 4, 'q': None, 'internal': 0, 'mX_mV': 36.66009825841883, 'mQ_mV': -10.194287936101318, 'absXY_mV': 656.612586393185, 'samples_mV': {'compare': {'bottom': -20.439154205103534, 'clk': 449.9999999997658, 'decode': -0.03210608249043112, 'low': 32.107293983715635, 'main': -1.3289920109585864, 'mid': 0.005907212009333307, 'qn': 5.255732013240073, 'qp': 5.1982476149329235, 'sense': 1.4406465433669382, 'x': 965.4052284886259, 'y': 965.4031793392113}, 'plus5': {'bottom': -45.80979513376769, 'clk': 900.0, 'decode': 0.00023945397191182938, 'low': 31.988229736325252, 'main': -3.081767715143883, 'mid': 0.002427228909141377, 'qn': 1.4007513322332983, 'qp': 1.3870332599262252, 'sense': -0.6810455144797061, 'x': 1024.4000666999352, 'y': 1024.4005857994357}, 'pre': {'bottom': -16.774568043064562, 'clk': 45.91836755562267, 'decode': -0.036670472820247824, 'low': 32.13701780835038, 'main': -1.0159657720776067, 'mid': 0.006459181695845473, 'qn': 0.1453885112348976, 'qp': 0.08338552222783446, 'sense': 1.723802773917555, 'x': 903.7409118525716, 'y': 903.7390890611038}, 'read': {'bottom': -64.98026657095534, 'clk': 900.0, 'decode': 12.760393763601174, 'low': 32.078586018929286, 'main': -2.8985578789186093, 'mid': 305.67210746835815, 'qn': 709.8057120638987, 'qp': 89.44809738433618, 'sense': -1.873045034150664, 'x': 799.9524881347662, 'y': 143.33990174158117}}}}
sha=lambda b:hashlib.sha256(b).hexdigest()

def need(ok,message):
    if not ok: raise ValueError(message)

def margin(p, n):
    # mV. For internal evidence use (y,x), reversing the buffer inversion.
    m0, m1 = min(180-p, n-720), min(p-720, 180-n)
    return (0 if m0 >= 0 else 1 if m1 >= 0 else None), max(m0, m1)


def extract_point(w, bit, conv, ps):
    t = w['time_s']
    lo, hi = w['trace_bracket_s']
    need(abs(t - conv/1.75e9 - ps*1e-12) <= 1e-18 and lo <= t <= hi and
         hi-lo <= 1.01*2.5e-13, 'Decision time or bracket')
    fraction = 0.0 if lo == hi else (t-lo)/(hi-lo)

    def v(node):
        a, b = w['bracket_voltage_V'][node]
        x = w['voltage_V'][node]
        need(all(math.isfinite(z) for z in (a,b,x)) and (lo != hi or a == b)
             and abs(x-(a+fraction*(b-a))) < 1e-10, 'Decision endpoint')
        return x * 1e3

    z = dict(x=v(f'XCMP{bit}.x'), y=v(f'XCMP{bit}.y'), qp=v(f'q{bit}p'), qn=v(f'q{bit}n'),
             sense=v('sensep')-v('sensen'), bottom=v(f'b{bit}p')-v(f'b{bit}n'),
             main=v('mp')-v('mn'), low=v('lp')-v('ln'), clk=v(f'clk{bit}'),
             mid=v(f'qmid{bit}p')-v(f'qmid{bit}n'), decode=v(f'qdecode{bit}p')-v(f'qdecode{bit}n'))
    for k, value in [('x_minus_y_V',z['x']-z['y']), ('rawp_minus_rawn_V',z['qp']-z['qn']),
                     ('sensep_minus_sensen_V',z['sense']), ('bottomp_minus_bottomn_V',z['bottom']),
                     ('mp_minus_mn_V',z['main']), ('lp_minus_ln_V',z['low'])]:
        need(abs(w[k]*1e3-value) < 1e-7, 'Stored differential')
    return z




def observation(prefix,reg,bit,points):
    p=points['read']
    x,mx=margin(p['y'],p['x'])
    q,mq=margin(p['qp'],p['qn'])
    return dict(prefix=prefix,register=reg,bit=bit,q=q,internal=x,mX_mV=mx,mQ_mV=mq,
                absXY_mV=abs(p['x']-p['y']),samples_mV=points)

def collect(root,job):
    import study_run as core, bridge_direct as bridge
    need(root.resolve(strict=True)==root and job.isdecimal(),'Invalid location or ID')
    report=core.report(root)
    mode=core.design.MODES[0]
    need(report['accepted_arrays']=={'A':job} and report['diagnostic_only'] and
         report['stage_frontend_pass'] is report['full_112gs_adc_pass'] is None and
         not report['passing_hardware_groups'],'Receipt or status')
    cases={}
    for i,c in enumerate(report['cases']):
        if c['state']!='measured': continue
        need(c['array_id']==job and c['case_index']==i and c['design']==core.design.case_spec(i)
             and c['portable_sha256']==PINS[mode][str(i)],'Wrong trial')
        slots=[bridge.slot(c['rows'][j],c['raw_decisions'][j],c['codes'][j],j) for j in range(12)]
        result=dict(budget=bridge.budget(c,slots),sha256={k:c[k] for k in
                    ('phase_sha256','retirement_sha256','measurements_sha256','portable_sha256')}, slots=[])
        for j,s in enumerate(slots):
            bits=s['bits']
            checks=[]
            for h,b in enumerate(range(6,-1,-1)):
                w=c['rows'][j]['decision_witness']['b'+str(b)]
                pts={k:extract_point(w[k],b,j,ps) for k,ps in zip(('pre','compare','plus5','read'),
                     (CMP[b]-.5,CMP[b],CMP[b]+5,READ[b]),strict=True)}
                obs=observation(bits[:h],s['registered_565_code'],b,pts)
                need(obs['q']==bits[h],'Read polarity')
                if b in (4,0) or bits[h] is None: checks.append(obs)
            result['slots'].append(dict(conversion=j,target=TARGET[j],bits=bits,register=s['registered_565_code'],
                handoff_lsb=[s['values']['handoff'+p+'_lsb'] for p in ('55','65')],checks=checks))
        cases[str(i)]=result
    need(0<len(cases)==report['completed_cases']<=6,'No verified measurements')
    return dict(mode=mode,job=job,cases=cases,missing=[i for i in range(6) if str(i) not in cases],
                source={k:report[k] for k in ('submission_sha256','manifest_sha256','authorization_sha256','approval_sha256')},
                diagnostic_only=True,stage_frontend_pass=None,full_112gs_adc_pass=None)

def registered(r):
    reg=r['register']
    return reg is not None and all(bit==((reg>>(6-h))&1) for h,bit in enumerate(r['prefix']+[r['q']]))

def verdict(old,new,b):
    need(old['bit']==new['bit']==b,'Wrong bit')
    delta={k:new['samples_mV'][k]['sense']-old['samples_mV'][k]['sense'] for k in ('compare','plus5')}
    d=dict(sense_delta_mV=delta,delta_mX_mV=new['mX_mV']-old['mX_mV'],delta_mQ_mV=new['mQ_mV']-old['mQ_mV'])
    if None in old['prefix'] or old['prefix']!=new['prefix'] or max(map(abs,delta.values()))>EPS:
        label='confounded'
    elif old['q'] is not None or (b==4 and not (old['internal']==0 and old['register'] is not None and
             all(bit==((old['register']>>(6-h))&1) for h,bit in enumerate(old['prefix']+[0])))):
        label='no_reference_miss'
    elif new['q'] is not None:
        label='restored' if new['q']==new['internal'] and registered(new) and (b==0 or new['q']==0) else 'changed_or_inconsistent'
    elif new['mX_mV']<0:
        label='internal_still_weak' if b==0 else 'internal_lost'
    elif b==4 and new['internal']!=0:
        label='changed_or_inconsistent'
    else:
        label='q_still_missing'
    return dict(d,verdict=label,reference=old,trial=new)

def joined(a,b):
    for trial,mode in zip((a,b),MODES,strict=True):
        need(trial['mode']==mode and trial['diagnostic_only'] is True and
             trial['stage_frontend_pass'] is trial['full_112gs_adc_pass'] is None and
             trial['job'].isdecimal() and trial['job'] not in ('857234','857240'),'Wrong arm')
        need(trial['cases'] and set(trial['cases'])=={str(i) for i in range(6) if i not in trial['missing']},'Inventory')
        for i,c in trial['cases'].items():
            need(c['sha256']['portable_sha256']==PINS[mode][i] and len(c['slots'])==12,'Wrong input')
            for j,s in enumerate(c['slots']):
                need(s['conversion']==j and s['target']==TARGET[j] and len(s['bits'])==7,'Slot key')
                need([r['bit'] for r in s['checks']]==[6-h for h,x in enumerate(s['bits']) if x is None or 6-h in (4,0)],'Coverage')
                for r in s['checks']:
                    h=6-r['bit']
                    need(r==observation(s['bits'][:h],s['register'],r['bit'],r['samples_mV']) and r['q']==s['bits'][h],'Inconsistent bit')
    need(a['job']!=b['job'],'Repeated job')
    results=[]
    for i,j,k in FOCI:
        def find(group):
            if str(i) not in group['cases']:return None
            return next(r for r in group['cases'][str(i)]['slots'][j]['checks'] if r['bit']==k)
        ref=BASE[str(i)] if k==0 else find(a)
        new=find(a if k==0 else b)
        v=verdict(ref,new,k) if ref and new else {'verdict':'unavailable'}
        results.append(dict(case=i,conversion=j,bit=k,**v))
    return dict(focal=results,missing={r['mode']:r['missing'] for r in (a,b)},
                diagnostic_only=True,stage_frontend_pass=None,full_112gs_adc_pass=None)

def load(path,h):
    p=Path(path)
    need(p.is_file() and not p.is_symlink(),'File required')
    data=p.read_bytes()
    need(sha(data)==h.lower(),'Fingerprint mismatch')
    return json.loads(data)

if __name__=='__main__':
    cmd,*args=sys.argv[1:]
    if cmd=='collect' and len(args)==2:
        result=collect(Path(args[0]),args[1])
    elif cmd=='join' and len(args)==4:
        result=joined(load(*args[:2]),load(*args[2:]))
        result['inputs_sha256']=args[1::2]
    else:
        sys.exit('collect ROOT ARRAY_ID | join FIRST_FILE FIRST_SHA SECOND_FILE SECOND_SHA')
    print(json.dumps(result,indent=1,sort_keys=True,allow_nan=False))

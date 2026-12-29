"""Read only verified slots. A missing case can never receive a score."""
"""Read-only reporting. Partial evidence is diagnostic and never becomes a complete family."""
from pathlib import Path
import sys,json,hashlib,math
HERE=Path(__file__).resolve().parent
MODES=('PADISO','PADWIRE')
CMP=(504,453.5,396,324.5,258,188.5,108)
READ=(552,497.5,440,364.5,298,232.5,143)
TARGET=(64,0,127,31,96,63,65,85,42,1,126,64)
EPS=.01*.78125  # mV. Descriptive only.

PINS={'PADISO': {'0': '27575e8d00cd19ba9806ebcb337d5055a0dbc69d23447ca7bbcfc3983b038bb6', '1': '630e8dcff6ed3a575d01787211cfc168b77be4ee8783d6d144547feba8248952', '2': '559c2a994156f9c90ad8bf230b5befcd3c29358e628880522b2386d05edb8ae3', '3': '406831f9fc0708d1ded0511de1463658fd1e11df28b7be7f7bbb8bf15f4668c9', '4': '10258805b573f865610ea77e0a11b83fa23df78c7a10523416ebc560decbdc4f', '5': '51a0bc0c8feda60c1b82205d8bc83da7733f3b32ccde3e12836f2d707575e76d'}, 'PADWIRE': {'0': '05b5fff95eb47616134f65b0333852a5368beed16a9cd1b34c58870fc916ced6', '1': '2929d38d29dd1379ff74da8820eb1e262b72056cba56797f4a23e580f0bdc94f', '2': '7c73798f357d22d1e1676bea189f23f9eb0c6785bb6e755e182d4758a4b88989', '3': '8fdc3b0edec75d0b5593a7a295d7776a957f28d78643ac2b20d4d6c7d45e9f68', '4': 'e267531666192084031c0fbe32ac7450b628c8974048159b728a6f3463255bd1', '5': 'e95fa475ed5315c4c64a02cba1d462a1fe437b8d66eef95e6f41dcd5453150ae'}}
BASE={'0': {'wrong': 5, 'handoff': [[0.0005341564489640127, -0.0006599344559106435], [0.3275317361947483, 0.48459588638528395], [-0.3709278593753762, -0.5293335919439013], [0.08179024704048743, 0.16170847224998397], [-0.06010874072188699, -0.1393518977789654], [0.02242982852808953, 0.02433259091648668], [0.0006398453488143385, -0.002956109585966482], [-0.006278972987785458, -0.05788851772913883], [0.02258421877237904, 0.07470662262869521], [0.29646612925006366, 0.4505503182906523], [-0.3547177600076168, -0.5105436220362947], [0.04393014245178503, 0.044101345412997234]], 'register': [64, 0, 126, 31, 96, 64, 64, 86, 42, 0, 126, 64]}, '1': {'wrong': 5, 'handoff': [[0.5531515498325915, 0.4606034511672589], [-0.9117906368981554, -0.48272339697157385], [0.9121475225526243, 0.48305761244543], [-0.9224647300843003, -0.6587569506199031], [0.9218744169709225, 0.658184536127493], [-0.6010959063038682, -0.5091180063656678], [0.6130573524473559, 0.5156941559352501], [-0.353090481209164, -0.3800428879025608], [0.3531727092413339, 0.38014385759561176], [-0.9204814361818592, -0.49669253620663767], [0.920996988577798, 0.4972482924040378], [-0.5890147545847242, -0.5024259797123705]], 'register': [64, 0, 127, 30, 96, 64, 64, 86, 42, 0, 126, 64]}, '3': {'wrong': 5, 'handoff': [[0.0014707847652743744, 0.0004930865899836767], [0.20780069502470688, 0.33562545142522104], [-0.25307234426839464, -0.38226913497743986], [0.020488812571244353, 0.08635035644260824], [0.0021224934425845277, -0.06304541356513482], [0.022419838230149508, 0.024127028062139316], [0.003540767308066739, 0.000592684752319661], [0.03556895727277354, -0.006741578705997675], [-0.018618134199983594, 0.024213440627618432], [0.17773954878791187, 0.30302058289549905], [-0.23846895190501982, -0.36556541322738667], [0.046727548014160875, 0.047152998836679644]], 'register': [64, 0, 126, 31, 96, 64, 64, 86, 42, 0, 126, 64]}, '4': {'wrong': 5, 'handoff': [[-0.2811209981530567, -0.35544804989260115], [0.41554396107421177, 0.7776301797188179], [-0.4151845650019137, -0.7772858675703898], [0.16652817589744018, 0.3864955656290192], [-0.16711083674209704, -0.38706274809854335], [0.22777601362338376, 0.30150569461358145], [-0.22404729081623054, -0.3023764110823779], [0.29516733496910863, 0.2676762402236088], [-0.29508850700926903, -0.2675780332709232], [0.39962504929235365, 0.7570203226008232], [-0.39912798870545885, -0.756504391590056], [0.23160194220932337, 0.30073417596864255]], 'register': [64, 0, 126, 31, 96, 64, 64, 86, 42, 0, 126, 64]}, '5': {'wrong': 6, 'handoff': [[-0.10633289489280176, -0.06964849152484479], [-0.10392843890110193, 0.15325561786446507], [-0.18520113446732545, -0.4470393907437309], [-0.2843729807688078, -0.17899348810445304], [0.04257004343727999, -0.10972898790228669], [-0.20968136953993619, -0.28353867133515104], [-0.01687926078710711, -0.03711612318520019], [-0.12039652158216452, -0.3062691550460661], [0.13705269947217769, 0.3269872450575795], [0.17135928620874097, 0.46955886025685345], [0.11917308510916769, -0.09326383504770774], [0.07186044281905876, 0.07622554911361587]], 'register': [64, 0, 126, 30, 96, 64, 64, 86, 42, 0, 126, 64]}}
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
                read_diff_q_mV=p['qp']-p['qn'],absXY_mV=abs(p['x']-p['y']),samples_mV=points)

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
                if b in (4,3,0) or bits[h] is None: checks.append(obs)
            result['slots'].append(dict(conversion=j,target=TARGET[j],bits=bits,register=s['registered_565_code'],
                handoff_lsb=[s['values']['handoff'+p+'_lsb'] for p in ('55','65')],checks=checks,path={k:v for k,v in s['values'].items() if k.startswith(('hold','cml_output','handoff','bus'))}))
        cases[str(i)]=result
    need(0<len(cases)==report['completed_cases']<=6,'No verified measurements')
    return dict(mode=mode,job=job,cases=cases,missing=[i for i in range(6) if str(i) not in cases],
                source={k:report[k] for k in ('submission_sha256','manifest_sha256','authorization_sha256','approval_sha256')},
                diagnostic_only=True,stage_frontend_pass=None,full_112gs_adc_pass=None)


LSB=.1/128
TIMES=('38','38p75','41','55','65')
AP=('55','65')
NODES=('hold','bus','cml_output')
HIST=('plateau','alternate','multilevel')
def finite(x):
    return type(x) in (float,int) and math.isfinite(x)
def audit(t):
    for rec in [t['source']]+[c['sha256'] for c in t['cases'].values()]:
        need(len(rec)==4 and all(len(h)==64 and set(h)<=set('0123456789abcdef') for h in rec.values()),'Receipt hashes')
    need(set(t['source'])=={'submission_sha256','manifest_sha256','authorization_sha256','approval_sha256'},'Provenance')
    for i,c in t['cases'].items():
        need(set(c['sha256'])=={'phase_sha256','retirement_sha256','measurements_sha256','portable_sha256'},'Evidence')
        diff_ok=cm_ok=True
        scores=[]
        regs=[]
        misses=agreements=0
        for j,s in enumerate(c['slots']):
            p=s['path']
            need(all(finite(v) for v in p.values()),'Path data')
            for tm in TIMES:
                for node in NODES:
                    for unit in ('_lsb','_cm_mV'):
                        need(node+tm+unit in p,'Incomplete paths')
            need(s['handoff_lsb']==[p['handoff'+tm+'_lsb'] for tm in AP],'Handoff summary')
            for tm in ('38','41',*AP):
                for unit,eps in (('_lsb',2e-6/LSB),('_cm_mV',.001)):
                    need(abs(p['cml_output'+tm+unit]-p['handoff'+tm+unit])<=eps+1e-8,'Unity transfer')
            diff_ok &= all(abs(v)<=1 for v in s['handoff_lsb'])
            cm_ok &= all(abs(p['handoff'+tm+'_cm_mV'])<=10 for tm in AP)
            bits=s['bits']
            r=s['register']
            need(all(v is None or (type(v) is int and v in (0,1)) for v in bits),'Nonbinary trial')
            need(r is None or (type(r) is int and 0<=r<128),'Register')
            misses+=bits.count(None)
            if None not in bits:
                code=sum(v<<(6-h) for h,v in enumerate(bits))
                scores.append(code-s['target'])
                agreements+=int(code==r)
            if r is not None:regs.append(r-s['target'])
        z=c['budget']
        gate=z['original_checks']
        checks=z['original_slice_checks']
        need(set(gate)=={'handoff_diff_pass','handoff_cm_pass','edges_pass','source_target_pass','primary_clock_train','original_slice_code_gates'} and
             len(checks)==6 and all(type(v) is bool for v in [*gate.values(),*checks.values()]),'Gate inventory')
        need(z['resolved_raw_trials']==84-misses and z['available_comparator_codes']==len(scores) and
             z['available_registered_codes']==len(regs) and z['comparator_registered_agreements']==agreements and
             z['wrong_comparator_codes']==sum(v!=0 for v in scores) and z['wrong_registered_codes']==sum(v!=0 for v in regs)
             and z['maximum_abs_comparator_code_error']==max(map(abs,scores),default=None)
             and z['maximum_abs_registered_code_error']==max(map(abs,regs),default=None),'Counts')
        need(checks['all_original_raw_bits_resolved'] is (misses==0) and
             checks['all_comparator_registered_codes_agree'] is (agreements==12) and
             checks['maximum_abs_code_error_at_most_1'] is (len(scores)==12 and max(map(abs,scores))<=1) and
             checks['wrong_code_limit'] is (len(scores)==12 and z['wrong_comparator_codes']<=6),'Original gates')
        need(gate['handoff_diff_pass'] is diff_ok and gate['handoff_cm_pass'] is cm_ok and
             gate['original_slice_code_gates'] is all(checks.values()) and
             z['stage_case_pass'] is all(gate.values()),'Grade')
def classify(d0,d,h0,h):
    if abs(d0)<=.1 and abs(h0)<=.1 and abs(d-d0)>=2*max(abs(d0),.1):
        return 'late_hold_changed' if abs(h-h0)>.1 else 'late_hold_stable'
    if abs(d0)>.1 and d0*d>0 and 2*abs(d0)>=abs(d):
        return 'present_at_master'
    return 'mixed'
def family(cases,start):
    vals=[cases.get(str(i),{}).get('budget',{}).get('stage_case_pass') for i in range(start,start+3)]
    return ('fail' if False in vals else 'incomplete' if None in vals else 'diagnostic_pass')
def brief(s):
    return dict(register=s['register'],bits=s['bits'],first_missing_bit=(6-s['bits'].index(None) if None in s['bits'] else None))
def observation_summary(a,b):
    out=dict(diagnostic_only=True,stage_frontend_pass=None,full_112gs_adc_pass=None,passing_hardware_groups=[],
             base_job='858007',base_observations_sha256='fb3ef5d45aa2bc5a4f2f33807efca07624a188b30d6242b36090b934540d867b',
             arms={},rows=[],primary_new_breaches={})
    reasons=[]
    for t in (a,b):
        audit(t)
        x=t['cases']
        cases={}
        for i,c in x.items():
            diffs=[s['handoff_lsb'] for s in c['slots']]
            delta=([[v-w for v,w in zip(row,base,strict=True)] for row,base in zip(diffs,BASE[i]['handoff'],strict=True)] if i in BASE else None)
            cases[i]=dict(budget=c['budget'],history=HIST[int(i)%3],hold_fF=2.5 if int(i)<3 else 5.,
                          peak_lsb=max(abs(v) for z in diffs for v in z),handoff_lsb=diffs,minus_858007_lsb=delta,
                          odd_registers=sum(s['register']%2 for s in c['slots'] if s['register'] is not None),
                          readings=[brief(s) for s in c['slots']],reference=BASE.get(i))
        out['arms'][t['mode']]=dict(job=t['job'],missing=t['missing'],source=t['source'],cases=cases,
                                     primary_5fF=family(x,3),secondary_2p5fF=family(x,0))
    for i in sorted(a['cases'].keys() & b['cases'].keys()):
        ca,cb=[t['cases'][i] for t in (a,b)]
        for j,(x,y) in enumerate(zip(ca['slots'],cb['slots'],strict=True)):
            xp,yp=x['path'],y['path']
            def diff(node,tm,unit='_lsb'):
                key=node+tm+unit
                return yp[key]-xp[key]
            path={node+tm+u:diff(node,tm,u) for node in NODES for tm in TIMES for u in ('_lsb','_cm_mV')}
            changes=[]
            for k,tm in enumerate(AP):
                e,f=x['handoff_lsb'][k],y['handoff_lsb'][k]
                reason=None
                if abs(e)<=1 and abs(f)>1:
                    reason=classify(path['cml_output38_lsb'],path['cml_output'+tm+'_lsb'],path['hold38_lsb'],path['hold'+tm+'_lsb'])
                    if int(i)>=3:reasons.append(reason)
                changes.append(dict(ps=int(tm),isolated_lsb=e,wired_lsb=f,wired_minus_isolated_lsb=f-e,
                                    recovered=abs(e)>1 and abs(f)<=1,new_breach=reason))
            out['rows'].append(dict(case=int(i),conversion=j,target=TARGET[j],delta=path,apertures=changes,
                                     abs_error_change_55_to_65_lsb=[abs(s['handoff_lsb'][1])-abs(s['handoff_lsb'][0]) for s in (x,y)]))
    full=all(all(i in t['cases'] for i in '345') for t in (a,b))
    out['primary_new_breaches']=dict(complete=full,count=len(reasons),
            counts={key:reasons.count(key) for key in sorted(set(reasons))},
            uniformly_late_with_stable_hold=all(r=='late_hold_stable' for r in reasons) if full and reasons else None)
    return out


def joined(a,b):
    for trial,mode in zip((a,b),MODES,strict=True):
        need(trial['mode']==mode and trial['diagnostic_only'] is True and
             trial['stage_frontend_pass'] is trial['full_112gs_adc_pass'] is None and
             trial['job'].isdecimal() and trial['job'] not in ('857234','857240','857403','857409','857597','857603','858001','858007','852232','852260'),'Wrong arm')
        need(trial['cases'] and set(trial['cases'])=={str(i) for i in range(6) if i not in trial['missing']},'Inventory')
        need(trial['missing']==[i for i in range(6) if str(i) not in trial['cases']],'Invalid missing list')
        for i,c in trial['cases'].items():
            need(c['sha256']['portable_sha256']==PINS[mode][i] and len(c['slots'])==12,'Wrong input')
            for j,s in enumerate(c['slots']):
                need(s['conversion']==j and s['target']==TARGET[j] and len(s['bits'])==7,'Slot key')
                need([r['bit'] for r in s['checks']]==[6-h for h,x in enumerate(s['bits']) if x is None or 6-h in (4,3,0)],'Coverage')
                for r in s['checks']:
                    h=6-r['bit']
                    need(set(r['samples_mV'])=={'pre','compare','plus5','read'} and
                         all(set(p)=={'x','y','qp','qn','sense','bottom','main','low','clk','mid','decode'} and
                         all(type(v) in (int,float) and math.isfinite(v) for v in p.values()) for p in r['samples_mV'].values()),'Bad observation')
                    need(r==observation(s['bits'][:h],s['register'],r['bit'],r['samples_mV']) and r['q']==s['bits'][h],'Inconsistent bit')
    need(a['job']!=b['job'],'Repeated job')
    return observation_summary(a,b)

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


"""Read sealed decision samples only. No job submission or waveform access."""
import hashlib
import json
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PINS = '8366af6602c4d687e69c6cf243cc0de57f646515335f9a709bc38af752a2efb9'
JOBS = ('857234', '857240')
CASES = (0, 1, 3, 4, 5)
TARGET = (64, 0, 127, 31, 96, 63, 65, 85, 42, 1, 126, 64)
HISTORY = ('plateau', 'alternate', 'multilevel')
CMP = (504, 453.5, 396, 324.5, 258, 188.5, 108)
READ = (552, 497.5, 440, 364.5, 298, 232.5, 143)
BITS = tuple(range(6, -1, -1))
POINTS = ('pre', 'compare', 'plus5', 'read')
FIRST = {JOBS[0]: [(1,4,1),(1,8,4),(3,2,0),(5,8,1),(5,10,0)],
         JOBS[1]: [(1,3,0),(3,2,0),(5,8,4)]}
FOLLOW = {JOBS[0]: [(1,4,0),(1,8,2)], JOBS[1]: [(5,8,0)]}


def need(ok, why):
    if not ok:
        raise ValueError(why)


def sha(buf):
    return hashlib.sha256(buf).hexdigest()


def sealed(f, expected):
    need(f.is_file() and not f.is_symlink() and f.resolve(strict=True) == f, 'Redirected file')
    buf = f.read_bytes()
    need(sha(buf) == expected, 'Changed input: ' + f.name)
    return buf


CFG = json.loads(sealed(HERE / 'anchors.json', PINS))


def state(job):
    return dict(array=job, arm=CFG[job]['mode'], completed_sha256=CFG[job]['completed'],
                original_status='blocked', diagnostic_only=True, official_recovery=False,
                stage_frontend_pass=None, full_112gs_adc_pass=None)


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


def extract_case(job, i, m, phase):
    cfg = CFG[job]
    spec, score = m['case'], phase['scoring']
    need(str(phase['array_id']) == job and i in CASES and spec['index'] == i and
         spec['stimulus'] == HISTORY[i%3] and spec['hold_fF'] == (2.5 if i<3 else 5) and
         len(m['rows']) == len(score['raw_decisions']) == len(score['codes']) == 12, 'Case binding')
    slots = []
    for j,(r,raw,code) in enumerate(zip(m['rows'],score['raw_decisions'],score['codes'],strict=True)):
        need(j == r['conversion'] == raw['conversion'] == code['conversion'] and
             TARGET[j] == r['target_code'] == code['expected_code'], 'Slot identity')
        probes = []
        for bit in BITS:
            w = r['decision_witness'][f'b{bit}']
            ps = CMP[bit]
            probes.append({k: extract_point(w[k], bit, j, t)
                           for k,t in zip(POINTS,(ps-.5,ps,ps+5,READ[bit]),strict=True)})
        slots.append(dict(conversion=j, target=TARGET[j], bits=raw['bits_msb_to_lsb'],
                          register=code['registered_565_code'], points_mV=probes))
    return dict(index=i, native_sha256=cfg['native'][str(i)], slots=slots)


def collect(job, root):
    cfg = CFG[job]
    pkg = Path.cwd()
    need(pkg.name == cfg['package'] and root.resolve(strict=True) == root and
         all(not x.is_relative_to(y) for x,y in [(HERE,pkg),(pkg,HERE),(HERE,root),(root,HERE)]),
         'Use separate original and audit directories')
    sealed(pkg/'SHA256SUMS.txt', cfg['manifest'])
    for name, pin in cfg['receipts'].items():
        data = json.loads(sealed(root/name,pin))
        if name == 'submission.json':
            need(data['job_id'] == job and data['root'] == str(root) and data['state'] == 'accepted'
                 and data['approval_sha256'] == cfg['receipts']['approval.json'], 'Submission')
    cases = []
    for i in CASES:
        lock = root/f'cml-stepmemory-analyzing-{i}'
        need(not lock.is_symlink() and not lock.exists(), 'Analysis in progress')
        folder = root/f'case-{i}'
        native = {name: sealed(folder/name,pin) for name,pin in cfg['native'][str(i)].items()}
        cases.append(extract_case(job,i,json.loads(native['measurements.json']),
                                  json.loads(native['phase_receipt.json'])))
    out = dict(state(job), cases=cases)
    check(out, job)
    return out


def check(out, job, original=None):
    need({k:v for k,v in out.items() if k != 'cases'} == state(job)
         and [c['index'] for c in out['cases']] == list(CASES), 'Wrong arm or missing case')
    if original is not None:
        need(original['array']==job and original['original_status']=='blocked'
             and original['operation']=='completed' and original['arm']==CFG[job]['mode']
             and [c['index'] for c in original['cases']]==list(CASES), 'Wrong completed file')
    first, follow, records = [], [], []
    for u,c in enumerate(out['cases']):
        i = c['index']
        need(c['native_sha256']==CFG[job]['native'][str(i)] and len(c['slots'])==12, 'Native evidence')
        for j,s in enumerate(c['slots']):
            bits, reg = s['bits'], s['register']
            need(s['conversion']==j and s['target']==TARGET[j] and len(bits)==len(s['points_mV'])==7
                 and (reg is None or type(reg) is int and 0<=reg<=127), 'Readback order')
            if original is not None:
                ref = original['cases'][u]['slots'][j]
                need((ref['conversion'],ref['target'],ref['bits_msb_to_lsb'],ref['register'])
                     ==(j,TARGET[j],bits,reg), 'Completed mismatch')
                w = s['points_mV'][-1]
                for k,v in [('qp',w['read']['qp']),('qn',w['read']['qn']),
                            ('sense_compare',w['compare']['sense']),('sense_plus5',w['plus5']['sense'])]:
                    need(abs(ref['values']['b0_'+k+'_mV']-v)<1e-7, 'b0 witness mismatch')
            for h, bit in enumerate(BITS):
                obs = s['points_mV'][h]
                need(set(obs)==set(POINTS) and all(
                    set(z)=={'x','y','qp','qn','sense','bottom','main','low','clk','mid','decode'}
                    and all(math.isfinite(v) for v in z.values()) for z in obs.values()), 'Samples')
                z = obs['read']
                q, mq = margin(z['qp'], z['qn'])
                xi, mx = margin(z['y'], z['x'])
                need(q == bits[h], 'Read polarity or missing bit')
                prefix = bits[:h]
                kind = 'resolved'
                if q is None:
                    kind = 'downstream' if None in prefix else 'first'
                    (follow if kind=='downstream' else first).append((i,j,bit))
                records.append(dict(job=job,case=i,conversion=j,target=TARGET[j],bit=bit,
                    load_fF=2.5 if i<3 else 5, prefix=prefix, kind=kind, q=q, internal=xi,
                    register=reg, register_bit=None if reg is None else (reg>>bit)&1,
                    mX_mV=mx, mQ_mV=mq, absXY_mV=abs(z['x']-z['y']), samples_mV=obs))
    need(first==FIRST[job] and follow==FOLLOW[job] and len(records)==420, 'Unexpected unresolved inventory')
    return records


def registered_prefix(r):
    return r['register'] is not None and all(
        v == (r['register'] >> (6-j)) & 1 for j,v in enumerate(r['prefix']))


def evaluate(r, rows):
    need(r['kind']=='first' and None not in r['prefix'] and r['mQ_mV'] < 0, 'First miss required')
    refs = [z for z in rows if all(z[k]==r[k] for k in ('load_fF','conversion','target','bit','prefix'))
            and z['q'] is not None and registered_prefix(z) and z['register_bit']==z['q']]
    detail = [dict(job=z['job'],case=z['case'],q=z['q'],internal=z['internal'],
                   absXY_mV=z['absXY_mV'],mX_mV=z['mX_mV'],mQ_mV=z['mQ_mV'],
                   sense5_mV=z['samples_mV']['plus5']['sense']) for z in refs]
    label = 'indeterminate'
    floor = min((z['absXY_mV'] for z in refs), default=None)
    if len(refs)>=2:
        if r['mX_mV'] < 0 and r['absXY_mV'] < floor:
            label = 'weak_internal'
        elif (r['internal'] is not None and registered_prefix(r) and r['internal']==r['register_bit']
              and any(z['internal']==z['q']==r['internal'] for z in refs)):
            label = 'internal_ready_q_missing'
    return dict(r, reference_count=len(refs), references=detail, min_absXY_mV=floor,
                internal_minus_floor_mV=None if not refs else r['absXY_mV']-floor, evidence=label)


def ranges(rows, bit, point):
    active = [r for r in rows if r['bit']==bit and None not in r['prefix']]
    out = {}
    for q,key in ((0,'zero'),(1,'one'),(None,'first_missing')):
        vals = [r['samples_mV'][point]['sense'] for r in active if r['q']==q]
        out[key] = dict(n=len(vals), min_mV=min(vals,default=None), max_mV=max(vals,default=None))
    a, u, b = out['zero'], out['first_missing'], out['one']
    out['ordered_gap'] = (a['max_mV'] < u['min_mV'] and u['max_mV'] < b['min_mV']
                          if all(k['n'] for k in (a,u,b)) else None)
    return out


def analyze(rows):
    first = [evaluate(r,rows) for r in rows if r['kind']=='first']
    later = [r for r in rows if r['kind']=='downstream']
    need(len(rows)==840 and len(first)==8 and len(later)==3 and
         [r['reference_count'] for r in first]==[3,3,4,4,5,3,4,5], 'Matched controls')
    core = [r for r in first if r['job']==JOBS[1]]
    need([(r['case'],r['target'],r['bit']) for r in core]==[(1,31,0),(3,127,0),(5,42,4)], 'Focal set')
    labels = [r['evidence'] for r in core]
    verdict = 'indeterminate'
    if 'weak_internal' in labels and 'internal_ready_q_missing' in labels:
        verdict = 'mixed'
    elif len(set(labels))==1:
        verdict = labels[0]
    limits = {str(b):{t:ranges(rows,b,t) for t in ('compare','plus5')} for b in (4,1,0)}
    need(limits['0']['plus5']['ordered_gap'] and not limits['0']['compare']['ordered_gap']
         and [limits['0']['plus5'][k]['n'] for k in ('zero','first_missing','one')]==[97,4,15],
         'Known b0 observations did not reproduce')
    return dict(first=first, downstream=later, focal_evidence=labels, focal_pattern=verdict,
                sense_ranges=limits,
                n_trials=len(rows),resolved_by_arm={j:sum(r['job']==j and r['q'] is not None
                    for r in rows) for j in JOBS}, diagnostic_only=True, original_status='blocked',
                stage_frontend_pass=None, full_112gs_adc_pass=None)


def join(outputs):
    rows, hashes = [], {}
    for job in JOBS:
        cfg = CFG[job]
        base = outputs/(cfg['package']+'_RESULTS')
        w = base/('witness_'+job)/'completed.json'
        ref = json.loads(sealed(w,cfg['completed']))
        path = base/('regenpath_'+job)/'decisions.json'
        side = path.with_name(path.name+'.sha256')
        need(side.is_file() and side.resolve(strict=True)==side, 'Missing sidecar')
        digest, name = side.read_text('ascii').strip().split()
        need(name==path.name, 'Wrong sidecar')
        out = json.loads(sealed(path,digest))
        rows.extend(check(out,job,ref))
        hashes[job] = dict(completed=cfg['completed'], decisions=digest)
    return dict(analyze(rows), inputs_sha256=hashes)


if __name__=='__main__':
    args = sys.argv[1:]
    if len(args)==3 and args[0]=='collect' and args[1] in JOBS:
        result = collect(args[1],Path(args[2]))
    elif len(args)==2 and args[0]=='join':
        result = join(Path(args[1]).resolve(strict=True))
    else:
        sys.exit('collect ARRAY ROOT | join OUTPUTS')
    print(json.dumps(result,sort_keys=True,allow_nan=False,indent=2))

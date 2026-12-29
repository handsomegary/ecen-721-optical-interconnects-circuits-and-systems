"""Compare measured trial slots to sealed, plateau-subtracted hold trajectories."""
import hashlib
import math
import json
from pathlib import Path

PIN = '61862a65cc188931874de278495a4806a1fef1376465a117f9d8364dc2f38f95'
POINTS = ('38','38p75','41','55','65')


def diff(a,b):
    return [x-y for x,y in zip(a,b,strict=True)]


def peak(row):
    if len(row)!=12 or not all(math.isfinite(x) for x in row):
        raise ValueError("Missing or invalid history sample")
    k=max(range(12),key=lambda k:abs(row[k]))
    return dict(slot=k,signed_lsb=row[k],max_abs_lsb=abs(row[k]))


def evaluate(trial,ref):
    # Each time has its own signed vector. Subtract before taking absolute values.
    out={}
    for t in POINTS[1:]:
        def error(h):
            return diff(diff(h[t],h['38']),diff(ref['CAPX2'][t],ref['CAPX2']['38']))
        e=error(trial)
        n=error(ref['NEUTX2'])
        r=error(ref['RETX2'])
        m=peak(e)['max_abs_lsb']
        out[t]=dict(signed_E_lsb=e,M_lsb=m,peak=peak(e),H_lsb=trial[t],H_peak=peak(trial[t]),
                    M_RETX2_lsb=peak(r)['max_abs_lsb'],M_NEUTX2_lsb=peak(n)['max_abs_lsb'],
                    below_RETX2=m<peak(r)['max_abs_lsb'],below_NEUTX2=m<peak(n)['max_abs_lsb'],
                    H_NEUTX2_peak=peak(ref['NEUTX2'][t]),H_gap_vs_CAPX2=peak(diff(trial[t],ref['CAPX2'][t])),
                    signed_projection_onto_RETX2=math.fsum(x*y for x,y in zip(r,e,strict=True))/math.fsum(x*x for x in r))
    for t in ('55','65'):
        out[t]['post41_E_peak']=peak(diff(out[t]['signed_E_lsb'],out['41']['signed_E_lsb']))
    return dict(H38_lsb=trial['38'],H38_gap_vs_CAPX2=peak(diff(trial['38'],ref['CAPX2']['38'])),points=out)


def summarize(cases,targets):
    path=Path(__file__).with_name('history_vectors.json')
    payload=path.read_bytes()
    if path.is_symlink() or hashlib.sha256(payload).hexdigest()!=PIN:
        raise ValueError('Unexpected history inputs')
    record=json.loads(payload)
    if list(targets)!=record['targets'] or len(cases)!=6:
        raise ValueError('Unexpected stimulus')
    result={}
    for i in (1,2,4,5):
        b=i-i%3
        def vector(j,t,who):
            c=cases[j]
            if (c['case_index']!=j or c['hold_fF']!=cases[b]['hold_fF'] or
                [(s['conversion'],s['target_code']) for s in c['slots']]!=list(enumerate(targets))):
                raise ValueError('Slot mismatch')
            return [s[who]['values']['hold'+t+'_lsb'] for s in c['slots']]
        ref=record['cases'][str(i)]
        def aligned(who,t):
            return diff(vector(i,t,who),vector(b,t,who))
        for t in POINTS:
            if peak(diff(aligned('retx2',t),ref['RETX2'][t]))['max_abs_lsb']>1.e-8:
                raise ValueError('Mismatched independent RETX2 trajectory')
        result[str(i)]=dict(plateau_case=b,**evaluate({t:aligned('trial',t) for t in POINTS},ref))
    return dict(cases=result,pins=record['reports'],inputs_sha256=PIN,
                convention='H is same-slot hold minus same-load plateau. E is the change from 38 ps minus the corresponding CAPX2 change. Compare M at 55 and 65 across arms using unrounded values. Descriptive only.')

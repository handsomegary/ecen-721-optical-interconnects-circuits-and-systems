"""Local only. Use verified exports and checksums, with no decision feedback to the simulator."""
from pathlib import Path
import hashlib, math, json, sys
from statistics import fmean
TARGET=[64,0,127,31,96,63,65,85,42,1,126,64]
PREVIOUS=[TARGET,[0,127]*6,[91,31,83,23,75,15,67,7,123,63,115,55]]
MODES=('DCMATCH','TAPSHIFT')

def need(x):
    if not x: raise ValueError('Inconsistent paired result')

def read(path,digest):
    raw=Path(path).read_bytes()
    need(hashlib.sha256(raw).hexdigest()==digest)
    return json.loads(raw)

def peak(v):
    need(len(v)==12 and all(math.isfinite(x) for x in v))
    return max(map(abs,v))

def rms(v):return math.sqrt(fmean(x*x for x in v))

def compare(a,b):
    need(a['trial_array']!=b['trial_array'])
    for obj,mode in zip((a,b),MODES,strict=True):
        need(obj['mode']==mode and obj['bridge_connection']=='cross' and obj['bridge_fF']==4.4 and
             obj['matched_slots_per_reference']==72 and obj['matched_apertures']==144 and
             obj['stage_frontend_pass'] is None and obj['full_112gs_adc_pass'] is None and
             len(obj['cases'])==6 and len(obj['original_case_pass'])==6 and
             all(type(x) is bool for x in obj['original_case_pass']))
        for i,c in enumerate(obj['cases']):
            need(c['case_index']==i and c['hold_fF']==(2.5 if i<3 else 5.) and c['stimulus']==('plateau','alternate','multilevel')[i%3])
            need([(s['conversion'],s['target_code']) for s in c['slots']]==list(enumerate(TARGET)))
    rows=[]
    def values(ob,i,field):
        v=[s['trial']['values'][field+'_lsb'] for s in ob['cases'][i]['slots']]
        peak(v)
        return v
    def sub(x,y):return [u-v for u,v in zip(x,y,strict=True)]
    for i in range(6):
        q=[(u-v)/64 for u,v in zip(PREVIOUS[i%3],TARGET,strict=True)]
        for ps in (55,65):
            field='handoff'+str(ps)
            x,y=values(a,i,field),values(b,i,field)
            diff=sub(y,x)
            def h(ob,t):return sub(values(ob,i,'hold'+t),values(ob,i-i%3,'hold'+t))
            dh38=sub(h(b,'38'),h(a,'38'))
            dht=sub(h(b,str(ps)),h(a,str(ps)))
            drift=sub(dht,dh38)
            rows.append(dict(case=i,ps=ps,peak_A=peak(x),peak_B=peak(y),rms_A=rms(x),rms_B=rms(y),
                over_A=sum(abs(z)>1 for z in x),over_B=sum(abs(z)>1 for z in y),
                delta_peak=peak(diff),prediction=q,delta=diff,
                normalized_error=rms(sub(diff,q))/rms(q) if i%3 else None,
                change_H38=dh38,change_hold_drift=drift,peak_hold_drift_change=peak(drift)))
    dyn=[z for z in rows if z['case']%3]
    controls=[z for z in rows if not z['case']%3]
    by_load={}
    for load,group in [('2.5',(1,2)),('5',(4,5))]:
        subset=[z for z in dyn if z['case'] in group]
        by_load[load]={m:rms([z['rms_'+m] for z in subset]) for m in 'AB'}
    return dict(arrays=[a['trial_array'],b['trial_array']],diagnostic_only=True,stage_frontend_pass=None,
        full_112gs_adc_pass=None,original_case_pass=[a['original_case_pass'],b['original_case_pass']],
        stable_plateau=all(z['delta_peak']<=.1 for z in controls),
        matched_response_count=sum(z['normalized_error']<=.35 for z in dyn),
        dynamic_rms_by_load=by_load,rows=rows)

if __name__=='__main__':
    pa,ha,pb,hb=sys.argv[1:]
    print(json.dumps(compare(read(pa,ha),read(pb,hb)),sort_keys=True,indent=2,allow_nan=False))

"""Local-only diagnostics. The ten completed cases can stand alone."""
from pathlib import Path
from hashlib import sha256
import importlib.util
import json
import math
import sys

HERE=Path(__file__).resolve().parent
PINS=json.loads((HERE/"pins.json").read_bytes())
JOBS=("857234","857240")
GOOD=(0,1,3,4,5)
JOIN="2b5678a2f3b09412fb26d8cf784bd85de86763e7dfd86c78161c4c3808be4d64"

def need(condition):
    if not condition:
        raise ValueError("Mismatched diagnostic input")

def formulas(out):
    for cfg in PINS.values():
        path=out/cfg["package"]/"join_steps.py"
        need(not path.is_symlink() and sha256(path.read_bytes()).hexdigest()==JOIN)
    spec=importlib.util.spec_from_file_location("original_steps",path)
    js=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(js)
    return js

def load(folder, job, op):
    cfg=PINS[job]
    path=folder/(op+".json")
    side=folder/(op+".json.sha256")
    need(not path.is_symlink() and not side.is_symlink())
    buf=path.read_bytes()
    digest=sha256(buf).hexdigest()
    need(side.read_text("ascii").splitlines()==[digest+"  "+path.name])
    d=json.loads(buf)
    need(d["array"]==job and d["arm"]==cfg["mode"] and d["receipts"]==cfg["receipts"]
         and d["manifest_sha256"]==cfg["manifest"] and d["operation"]==op
         and d["original_status"]=="blocked" and d["official_recovery"] is False
         and d["diagnostic_only"] is True and d["stage_frontend_pass"] is d["full_112gs_adc_pass"] is None)
    return d,digest

def read_arm(out,job,extra,js):
    cfg=PINS[job]
    folder=out/(cfg["package"]+"_RESULTS")/("witness_"+job)
    hashes={}
    d,hashes["completed"]=load(folder,job,"completed")
    need([c["index"] for c in d["cases"]]==list(GOOD))
    cases={c["index"]:c for c in d["cases"]}
    events=[]
    if extra:
        e,hashes["events"]=load(folder,job,"events")
        p,hashes["provisional"]=load(folder,job,"provisional")
        cases[2]=p.pop("provisional_only")
        a=e["audit"]
        events=a["release_events"]
        need(p==dict(e,operation="provisional") and e["case_index"]==2
             and e["portable_sha256"]==cfg["portable"]["2"] and a["per_slot_replay"] is True
             and a["original_rejection"]=="Release witness: multiple off-grid events"
             and a["axis_samples"]==27404 and a["release_points"]==108
             and 2<=len(events)==a["unique_release_indices"]==len({r["grid_index"] for r in events})
             ==len({r["conversion"] for r in events})<=12)
        need([(r["conversion"],r["target"],r["grid_index"]) for r in events]==
             [(r["conversion"],r["target"],r["grid_index"]) for r in cases[2]["exceptions"]])
        for r in events:
            j=r["grid_index"]
            need(0<j<27403 and r["target"]==js.TARGET[r["conversion"]]
                 and r["nominal_s"]==j*2.5e-13 and r["offset_as"]==(r["actual_s"]-r["nominal_s"])*1e18
                 and 1<=abs(r["offset_as"])<=6.8 and len(r["neighbors_s"])==2
                 and all(abs(t-k*2.5e-13)<1e-18 for k,t in zip((j-1,j+1),r["neighbors_s"])))
    for i,c in cases.items():
        need(c["index"]==i and c["hold_fF"]==(2.5 if i<3 else 5)
             and c["stimulus"]==("plateau","alternate","multilevel")[i%3]
             and c["provisional_only"] is (i==2) and c["bank4_rise"]==96
             and [(s["conversion"],s["target"]) for s in c["slots"]]==list(enumerate(js.TARGET)))
        if i==2:
            need(c["original_case_pass"] is None)
        else:
            need(c["portable_sha256"]==cfg["portable"][str(i)] and len(c["exceptions"])<=1
                 and type(c["original_case_pass"]) is bool)
        for s in c["slots"]:
            bits=s["bits_msb_to_lsb"]
            need(len(bits)==7 and all(b in (None,0,1) for b in bits)
                 and s["first_unresolved"]==(None if None not in bits else 6-bits.index(None))
                 and all(math.isfinite(v) for v in s["values"].values()))
    return cases,hashes,events

def diff(a,b):
    return [x-y for x,y in zip(a,b,strict=True)]

def compare(js,a,b,indices):
    rows=[]
    for i in indices:
        q=[(x-y)/64 for x,y in zip(js.PREVIOUS[i%3],js.TARGET,strict=True)]
        def val(d,k,j=i):
            return [s["values"][k] for s in d[j]["slots"]]
        def dh(t):
            key=f"hold{t}_lsb"
            def h(d):
                return diff(val(d,key),val(d,key,i-i%3))
            return diff(h(b),h(a))
        for ps in (55,65):
            key=f"handoff{ps}_lsb"
            x,y=val(a,key),val(b,key)
            delta=diff(y,x)
            drift=diff(dh(ps),dh(38))
            drain=diff(val(b,f"cml_output{ps}_lsb"),val(a,f"cml_output{ps}_lsb"))
            row=dict(case=i,ps=ps,peak_A=js.peak(x),peak_B=js.peak(y),rms_A=js.rms(x),rms_B=js.rms(y),
                     over_A=sum(abs(z)>1 for z in x),over_B=sum(abs(z)>1 for z in y),
                     delta_peak=js.peak(delta),prediction=q,delta=delta,
                     normalized_error=js.rms(diff(delta,q))/js.rms(q) if i%3 else None,
                     change_H38=dh(38),change_hold_drift=drift,peak_hold_drift_change=js.peak(drift),
                     delta_drain=drain,delta_handoff_minus_drain=diff(delta,drain))
            for label,d in zip("AB",(a,b)):
                row["cm_peak_mV_"+label]=js.peak(val(d,f"handoff{ps}_cm_mV"))
            rows.append(row)
    return rows

def pooled(js,rows,group):
    z=[r for r in rows if r["case"] in group]
    need(len(z)==4)
    return {m:js.rms([r["rms_"+m] for r in z]) for m in "AB"}

def run(out,extra):
    js=formulas(out)
    (a,ha,ea),(b,hb,eb)=[read_arm(out,j,extra,js) for j in JOBS]
    rows=compare(js,a,b,GOOD)
    dyn=[r for r in rows if r["case"]%3]
    ctl=[r for r in rows if not r["case"]%3]
    def briefs(d):
        return {str(i):dict(original_case_pass=d[i]["original_case_pass"],counts=d[i]["counts"],
                first_unresolved=[[s["conversion"],s["target"],s["first_unresolved"]]
                for s in d[i]["slots"] if s["first_unresolved"] is not None]) for i in sorted(d)}
    result=dict(diagnostic_only=True,original_status="blocked",stage_frontend_pass=None,
                full_112gs_adc_pass=None,arrays=JOBS,inputs_sha256=[ha,hb],
                completed_only=dict(rows=rows,slots=60,apertures=120,stable_plateau=all(r["delta_peak"]<=.1 for r in ctl),
                    matched_of_six=sum(r["normalized_error"]<=.35 for r in dyn),
                    dynamic_rms_5fF=pooled(js,rows,(4,5)),dynamic_rms_2p5fF=None,
                    case_checks=[briefs({i:d[i] for i in GOOD}) for d in (a,b)]))
    if extra:
        temp=compare(js,a,b,(2,))
        def positions(x):
            return [(r["conversion"],r["grid_index"]) for r in x]
        result["provisional_only"]=dict(rows=temp,slots=12,apertures=24,
            matched_of_two=sum(r["normalized_error"]<=.35 for r in temp),dynamic_rms_2p5fF=pooled(js,rows+temp,(1,2)),
            event_locations=[positions(ea),positions(eb)],same_event_locations=positions(ea)==positions(eb),
            case_checks=[briefs({2:d[2]}) for d in (a,b)])
    return result

if __name__=="__main__":
    out,mode=sys.argv[1:]
    need(mode in ("completed","provisional"))
    print(json.dumps(run(Path(out).resolve(strict=True),mode=="provisional"),indent=2,sort_keys=True,allow_nan=False))

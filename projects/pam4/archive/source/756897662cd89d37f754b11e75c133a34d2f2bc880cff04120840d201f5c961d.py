"""Run locally only. Compare the two exported summaries without crossing execution environments."""
from hashlib import sha256
import json
import math
from pathlib import Path
import sys

GROUND = "a5b3f71b952a163ee78961677f6b759217366ddafa940666756060fbe5153182"
REFERENCE = "61862a65cc188931874de278495a4806a1fef1376465a117f9d8364dc2f38f95"
TRIAL = "273d6f64e363e82244c9f0218e5cddeaf86185cad29bcded545942b0aa73660b"


def check(ok):
    if not ok:
        raise ValueError("Inconsistent evidence, stop comparison")


def read(path, pin=None):
    blob = path.read_bytes()
    check(not path.is_symlink() and (pin is None or sha256(blob).hexdigest()==pin))
    return json.loads(blob)


def delta(a,b):
    return [x-y for x,y in zip(a,b,strict=True)]


def peak(v):
    check(len(v)==12 and all(math.isfinite(x) for x in v))
    return max(map(abs,v))


def compare(d,g,ref):
    hm = d["history_metrics"]
    check(hm["inputs_sha256"]==g["history_metrics"]["inputs_sha256"]==REFERENCE and
          list(d["targets"])==ref["targets"] and len(d["cases"])==6)
    output = []
    for i in (1,2,4,5):
        b = i-i%3
        k = str(i)
        hist = hm["cases"][k]
        base = ref["cases"][k]
        def h(t):
            def hold(j):
                c = d["cases"][j]
                check(c["case_index"]==j and c["from_retained_trace"]==(j==2))
                return [s["hold"+t+"_lsb"] for s in c["by_slot"]]
            return delta(hold(i),hold(b))
        h38 = h("38")
        check(h38==hist["H38_lsb"] and hist["plateau_case"]==b)
        for t in ("38p75","41","55","65"):
            p = hist["points"][t]
            q = g["history_metrics"]["cases"][k]["points"][t]
            ht = h(t)
            cap = base["CAPX2"]
            def e(x):
                return delta(delta(x[t],x["38"]),delta(cap[t],cap["38"]))
            err = e({t:ht,"38":h38})
            m = peak(err)
            mr, mn = peak(e(base["RETX2"])),peak(e(base["NEUTX2"]))
            check(ht==p["H_lsb"] and err==p["signed_E_lsb"] and m==p["M_lsb"] and
                  mr==p["M_RETX2_lsb"]==q["M_RETX2_lsb"] and mn==p["M_NEUTX2_lsb"]==q["M_NEUTX2_lsb"])
            a = delta(h38,cap["38"])
            gnd = q["M_lsb"]
            check(gnd>0)
            opposing = [j for j in range(12) if a[j]*err[j]<0]
            output.append(dict(case=i,ps=t,includes_case2=(i==2),M=m,M_ground=gnd,ratio=m/gnd,
                below_half=m<gnd/2,meets_M=(m<gnd/2 and m<mr and m<mn),
                H_peak=peak(ht),H_below_neut=peak(ht)<peak(base["NEUTX2"][t]),
                projection=p["signed_projection_onto_RETX2"],opposite_sign_slots=opposing))
    late = [x for x in output if x["ps"] in ("55","65")]
    check(len(late)==8)
    totals = []
    for c in d["cases"]:
        totals.append(dict(case=c["case_index"],readable=c["readable"],wrong=c["wrong"],
            max_error=c["max_abs_code_error"],unresolved=c["unresolved_bits"],
            handoff={t:dict(over=sum(abs(v["handoff"+t+"_lsb"])>1 for v in c["by_slot"]),
                peak=peak([v["handoff"+t+"_lsb"] for v in c["by_slot"]])) for t in ("55","65")}))
    return dict(status="blocked",diagnostic_only=True,formal_candidate=None,stage_frontend_pass=None,
                full_112gs_adc_pass=None,comparisons=output,observations=totals,
                M_meeting_all_three_of_8=sum(x["meets_M"] for x in late),
                M_meeting_without_case2_of_6=sum(x["meets_M"] for x in late if not x["includes_case2"]),
                H_lower_of_8=sum(x["H_below_neut"] for x in late))


if __name__=="__main__":
    outputs,events,contrast=map(Path,sys.argv[1:])
    orig=outputs/"PAM4_TI112_CML_CROSS44_ACCT2_TT_20261217"
    g=read(outputs/"PAM4_TI112_CML_GROUND44_ACCT1_TT_20261217_RESULTS/collect_857037/bridge_contrasts.json",GROUND)
    ref=read(orig/"history_vectors.json",REFERENCE)
    e,c=read(events),read(contrast)
    p=c.pop("provisional_only")
    check(c==dict(e,mode="contrast") and e["mode"]=="events" and e["array"]=="857044" and
          e["case_index"]==2 and e["portable_sha256"]==TRIAL and e["original_status"]=="blocked" and
          e["official_recovery"] is False and e["audit"]["unique_release_indices"]>=2)
    check([(r["conversion"],r["grid_index"]) for r in p["cases"][2]["exceptions"]]==
          [(r["conversion"],r["grid_index"]) for r in e["audit"]["release_events"]])
    print(json.dumps(compare(p,g,ref),sort_keys=True,allow_nan=False,indent=2))

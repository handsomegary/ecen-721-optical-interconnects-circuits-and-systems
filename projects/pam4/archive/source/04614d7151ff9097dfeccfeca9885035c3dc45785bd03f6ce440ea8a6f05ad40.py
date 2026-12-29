"""Compare three measured physical arms against each other and their existing matched RC8 controls."""
import argparse
from pathlib import Path
from hashlib import sha256
import json
import study_design as design
from pair_gate import CHECKS, canonical, need

def value(node,key):
    return None if node is None else node[key]

def compare(trial,controls,pin):
    raw=trial.read_bytes()
    need(sha256(raw).hexdigest()==pin,"Wrong physical trial")
    r=json.loads(raw)
    src=controls.read_bytes()
    need(sha256(src).hexdigest()==design.CONTROL_REPORT and r["control_report_sha256"]==design.CONTROL_REPORT,"Wrong RC8 data")
    ctrl=json.loads(src);cas={c["case_index"]:c for c in ctrl["cases"]}
    auth=json.loads((Path(__file__).parent/"AUTHORIZATION.json").read_bytes())
    gate=r["predecessor_gate"]
    need(r["schema"]==Path(__file__).parent.name.lower() and r["status"] in ("complete","skipped")
         and r["study_stage"]=="B" and r["execution_account"]=="second" and r["diagnostic_only"] is False
         and r["full_112gs_adc_pass"] is None and r["parent_array_id"]=="828138" and len(r["cases"])==72
         and r["completed_cases"]+r["skipped_cases"]==72 and r["completed_cases"]==9*len(gate["families"])
         and r["manifest_sha256"]==sha256((Path(__file__).parent/"SHA256SUMS.txt").read_bytes()).hexdigest()
         and r["authorization_sha256"]==sha256((Path(__file__).parent/"AUTHORIZATION.json").read_bytes()).hexdigest()
         and ctrl["status"]=="complete" and ctrl["accepted_arrays"]=={"A":"794080"},"Incomplete or different experiment")
    need(gate["action"]==("RUN" if gate["families"] else "SKIP") and
         len(set(gate["families"]))==len(gate["families"]) and
         (r["status"]=="skipped")==(r["completed_cases"]==0) and
         gate["array_id"]==r["accepted_arrays"]["A"] and gate["parent_array_id"]==r["parent_array_id"] and
         gate["submission_sha256"]==r["submission_sha256"] and gate["approval_sha256"]==r["approval_sha256"] and
         sha256(canonical({k:v for k,v in gate.items() if k!="content_sha256"})).hexdigest()==gate["content_sha256"] and
         sha256(canonical(gate)+b"\n").hexdigest()==r["gate_receipt_sha256"],"Unbound predecessor release")
    groups={}; slots={}; stable={}
    for i,c in enumerate(r["cases"]):
        s=design.case_spec(i); fam=s["control_hardware_group"]; mode=s["study_mode"]; h=s["stimulus"]
        need(c["case_index"]==i and c["design"]==s and c["array_id"]==r["accepted_arrays"]["A"],"Mismatched case identity")
        if fam not in gate["families"]:
            need(c["state"]=="skipped" and c["gate_receipt_sha256"]==r["gate_receipt_sha256"], "Ungated skip")
            continue
        base=cas[s["control_case_index"]]
        need(c["state"]=="measured" and c["portable_sha256"]==auth["portable_sha256"][str(i)] and
             all(c["control_"+name]==base[name if name!="sha256" else "portable_sha256"] for name in ("sha256","phase_sha256","measurements_sha256"))
             and set(c["checks"])==CHECKS and all(type(v) is bool for v in c["checks"].values())
             and c["checks"]["original_slice_code_gates"] is c["slice_gate"]["passed"]
             and c["stage_case_pass"] is all(c["checks"].values()),"Unverified physical case or code gates")
        groups.setdefault(s["hardware_group"],{})[h]=c["stage_case_pass"]
        for j,(row,baseline,code,bcode,bits,cm) in enumerate(zip(c["rows"],base["rows"],c["codes"],base["codes"],c["bits"],c["common_modes"],strict=True)):
            need(j<12 and row["conversion"]==baseline["conversion"]==code["conversion"]==bits["conversion"]==cm["conversion"]==j
                 and row["intended_edges_s"]==baseline["intended_edges_s"] and
                 row["target_code"]==baseline["target_code"]==code["expected_code"]==bcode["expected_code"],"Different slot")
            key=(fam,h,j)
            base_data=dict(registered_error=bcode["registered_error"],checks=base["checks"],
                           low=value(baseline["handoff_at_low"],"target_error_lsb"),main=value(baseline["handoff_at_main"],"target_error_lsb"))
            arm=dict(case=i, target=row["target_code"], checks=c["checks"], slice_gate=c["slice_gate"], code=code,
                     bits=bits["bits_msb_to_lsb"], common_mode=cm, sampled_dac=row["sampled_dac"],
                     low=value(row["handoff_at_low"],"target_error_lsb"),main=value(row["handoff_at_main"],"target_error_lsb"),
                     low_plate=row["sample_path"]["low"]["nodes"]["secondary_low"],
                     main_plate=row["sample_path"]["main"]["nodes"]["secondary_main"])
            modes=slots.setdefault(key,{})
            need(mode not in modes and stable.setdefault(key,base_data)==base_data,"Repeated mode or changing control")
            modes[mode]=arm
    need(len(slots)==36*len(gate["families"]) and all(set(a)==set(design.MODES) for a in slots.values()),"Missing physical control arm")
    win=sorted(g for g,hs in groups.items() if set(hs)==set(design.STIMULI) and all(hs.values()))
    need(win==sorted(r["passing_hardware_groups"]) and r["stage_frontend_pass"] is (bool(win) if groups else None),
         "Wrong selected-family result")
    aligned=[dict(family=k[0],history=k[1],conversion=k[2],native=stable[k],arms=v) for k,v in sorted(slots.items())]
    return dict(array_id=r["accepted_arrays"]["A"],report_sha256=pin,control_report_sha256=design.CONTROL_REPORT,
                parent_array_id="828138",parent_gate=gate,completed_cases=r["completed_cases"],skipped_cases=r["skipped_cases"],
                matched_conversions=len(slots),slots=aligned,original_gates_by_group=groups,passing_hardware_groups=win,
                stage_frontend_pass=r["stage_frontend_pass"],full_112gs_adc_pass=None)

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trial",required=True,type=Path)
    parser.add_argument("--controls",required=True,type=Path)
    parser.add_argument("--trial-sha256",required=True)
    args=parser.parse_args()
    print(json.dumps(compare(args.trial,args.controls,args.trial_sha256),separators=(",",":"),allow_nan=False))

"""Re-admit the original gain/neutralization experiment after a never-started, terminal 810137."""
import argparse
import getpass
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import native_repair as nr
from native_repair import need, pin, read, packed, sha, publish


ROOT = nr.RUNS/"pam4_ti112_gain_neut_child_replacement_20261203"
GAIN_REPORT = "9d62c4abb54f66845092c490c1c1f244453ee614491063e31ac6a00139add3cf"
JOB_NAME = "pam4-ti112-gain-neut-recovery"
SCHEMA = "ti112_real_parent_replacement_v1"


def never_started(text, owner):
    seen = set()
    for line in text.splitlines():
        task,state,elapsed,nodes,user,name = [s.strip() for s in line.split("|")]
        if task == nr.CHILD:
            continue
        need(user == owner and name == "pam4-ti112-gain-neut-acct1", "Wrong cancelled job owner or name")
        need(state.split()[0] == "CANCELLED" and elapsed == "0" and nodes == "0",
             "Original element may have started or is still active")
        match = re.fullmatch(r"810137_(\d+|\[[\d,%-]+\])",task)
        need(match is not None, "Unexpected cancelled array accounting")
        indices = match[1].strip("[]").split("%")[0].split(",")
        for segment in indices:
            lo,sep,hi = segment.partition("-")
            low, high = int(lo), int(hi) if sep else int(lo)
            need(0 <= low <= high < 72 and not seen.intersection(range(low,high+1)), "Duplicate or invalid element")
            seen.update(range(low,high+1))
    need(seen == set(range(72)), "All 72 cancelled, unallocated original elements are required")


def child_context():
    root,pkg,ticket = nr.original(nr.CHILD)
    sys.path.insert(0,str(pkg))
    import study_run as api
    need(api.HERE == pkg, "Child study imported from wrong directory")
    approval = api.verify_approval(root)
    need(api.queue.checked_receipt(root) == ticket, "Original child account registry differs")
    return root,api,approval


def verify_recovery_package():
    seal = pin(nr.HERE/"SHA256SUMS.txt")
    nr.check_manifest(nr.HERE,seal)
    return seal


def record(path):
    return json.loads(path.read_bytes())


def check_no_conflict(root):
    need(not any(root.glob("case-[0-9]*")) and not any(root.glob("gate-skip-*.json"))
         and not (root/"pair_gate.json").exists(), "Original child already produced work")
    owner = getpass.getuser()
    job_reply = nr.call(["sacct","--local","--noheader","--parsable2","--allocations","--jobs="+nr.CHILD,
                         "--format=JobID%100,State%40,ElapsedRaw,AllocNodes,User%60,JobName%80"])
    never_started(job_reply["stdout"],owner)
    queue = nr.call(["squeue","--local","--noheader","--user="+owner,"--format=%A|%j|%T"])
    for line in queue["stdout"].splitlines():
        job, name, state = line.strip().split("|")
        need(job != nr.CHILD and not any(s in name.lower() for s in ("pam4","ti112","sar7")),
             "Another active PAM4 job conflicts with replacement")
    return job_reply


def source_reports(api):
    g = api.pair_gate
    gain = Path(os.environ["PAM4_PAIR_VARIABLE_ROOT"])/"study_report.json"
    need(pin(gain) == GAIN_REPORT, "Wrong complete 809483 gain report")
    control = Path(os.environ["PAM4_CONTROL_REPORT"])
    need(pin(control) == g.CONTROL, "Wrong measured control")
    states = nr.accounting(nr.NEUT)
    extra = None
    if nr.parent_terminal(states,False):
        raw = g.collect("fixed", ROOT)
    else:
        need(nr.parent_terminal(states,True), "Incomplete original parent evidence")
        # Separate interpreter so the neutral collector imports its own study modules.
        subprocess.run([sys.executable,"-B",str(nr.HERE/"native_repair.py"),"merge"],check=True,stdout=subprocess.PIPE)
        extra = nr.read(nr.RETRY/"merged_neutral_receipt.json")
        raw = nr.raw(nr.RETRY/"merged_neutral_report.json")
        need(sha(raw) == extra["native_report_sha256"] and extra["original_failed_index"] == 3,
             "Merged report differs from verified native repair")
    return gain.read_bytes(),raw,control.read_bytes(),extra


def replay(g, variable, fixed, native, extra):
    if extra is None:
        return g.evaluate(variable,fixed,native)
    # Merge was regenerated from original 71 plus an authenticated real retry. Preserve both IDs.
    vi,vwins = g.inspect_report(variable,"variable")
    job = extra["repair_array"]
    need(fixed["accepted_arrays"] == {"A":nr.NEUT,"repair_3":job} and fixed["completed_cases"] == 72
         and fixed["approval_sha256"] == nr.NATIVE[nr.NEUT][1] and fixed["submission_sha256"] == nr.NATIVE[nr.NEUT][2]
         and fixed["control_report_sha256"] == g.CONTROL and fixed["status"]=="complete", "Incomplete hybrid source")
    fi = {}
    winners = {}
    for c in fixed["cases"]:
        s = c["design"]
        need(c["state"] == "measured" and c["array_id"] == (job if c["case_index"]==3 else nr.NEUT),
             "Neutral case has wrong allocation ID")
        if c["case_index"] == 3:
            need(c["phase_sha256"] == extra["phase_sha256"] and c["repair_submission_sha256"]==extra["repair_submission_sha256"]
                 and c["repair_approval_sha256"]==extra["repair_approval_sha256"], "Invalid repair evidence")
        fi[s["control_hardware_group"],s["stimulus"],s["study_mode"]] = c
        winners.setdefault(s["hardware_group"],{})[s["stimulus"]] = c["stage_case_pass"]
    need(len(fi)==72 and len(winners)==24 and all(set(h)==set(g.FULL) for h in winners.values()),"Missing factor cases")
    fwin = sorted(k for k,v in winners.items() if all(v.values()))
    need(fwin==sorted(fixed["passing_hardware_groups"]) and bool(fwin) is fixed["stage_frontend_pass"],"Wrong factor outcome")
    answer=dict(groups={},supporting_families=[],passing_hardware_groups=sorted(set(fwin+vwins)))
    if fwin or vwins:
        return dict(answer, action="SKIP",reason="existing_physical_winner")
    baseline = {r["case_index"]:r for r in native["cases"]}
    unknown,positive=set(),set()
    for family in sorted({k[0] for k in vi}):
        arms=answer["groups"][family]={}
        for mode in g.MODES:
            points=[]
            for hist in g.FULL:
                v,f=vi[family,hist,mode], fi[family,hist,g.FIXED]
                n=baseline[v["control_case_index"]]
                need(f["control_case_index"]==n["case_index"] and n["design"]["hardware_group"]==family
                     and n["design"]["stimulus"]==hist and all(c["control_sha256"]==n["portable_sha256"]
                     and c["control_phase_sha256"]==n["phase_sha256"] and c["control_measurements_sha256"]==n["measurements_sha256"]
                     for c in (v,f)), "Wrong paired baseline")
                need(all(len(c["rows"])==12 for c in (n,v,f)),"Missing conversions")
                for k,rows in enumerate(zip(n["rows"],v["rows"],f["rows"])):
                    need(rows[0]["conversion"]==k and all(all(row[key]==rows[0][key] for key in
                         ("conversion","target_code","target_diff_V","intended_edges_s")) for row in rows),"Different slot")
                    for edge in ("low","main"):
                        points.append(((hist,k,edge),[g.value(row,edge) for row in rows]))
            item=arms[mode]=g.compare_peaks(points)
            if item["supports"]:
                positive.add(family)
            if not item["known"]:
                unknown.add(family)
    go=len(positive)>=2
    need(len(answer["groups"])==8 and (go or len(positive|unknown)<2),"Missing evidence could change physical gate")
    return dict(answer,supporting_families=sorted(positive),action="RUN" if go else "SKIP",
                reason="reciprocal_improvement_in_multiple_families" if go else "insufficient_reciprocal_improvement")


def prepare():
    old,api,approval=child_context()
    seal=verify_recovery_package()
    cancellation=check_no_conflict(old)
    raw_gain,raw_fixed,raw_control,extra=source_reports(api)
    verdict=replay(api.pair_gate,json.loads(raw_gain),json.loads(raw_fixed),json.loads(raw_control),extra)
    nr.opdir(nr.RUNS,ROOT.name)
    for name,raw in (("pair_variable_report.json",raw_gain),("pair_fixed_report.json",raw_fixed)):
        api.pair_gate.publish_bytes(ROOT/name,raw)
    gate=dict(verdict,schema=SCHEMA,original_array=nr.CHILD,original_approval_sha256=nr.NATIVE[nr.CHILD][1],
              original_submission_sha256=nr.NATIVE[nr.CHILD][2],recovery_manifest_sha256=seal,
              native_report_sha256=sha(raw_control),factor_reports_sha256=dict(variable=sha(raw_gain),fixed=sha(raw_fixed)),
              parent_reconciliation=extra,source_parent_arrays=json.loads(raw_fixed)["accepted_arrays"],
              eligible_original_accounting=cancellation)
    publish(ROOT/"pair_gate.json",gate)
    if gate["action"]=="RUN":
        template=dict(approval,root=str(ROOT),approved=False,replacement_schema=SCHEMA,original_array=nr.CHILD,
                      gate_sha256=pin(ROOT/"pair_gate.json"),recovery_manifest_sha256=seal)
        path=ROOT/"approval.json"
        if path.exists():
            need(read(path) in (template,dict(template,approved=True)),"Conflicting prior approval")
        else:
            publish(path,template)
    return dict(root=str(ROOT),action=gate["action"],reason=gate["reason"],supporting_families=gate["supporting_families"])


def approval_and_gate():
    old,api,original=child_context()
    gate=read(ROOT/"pair_gate.json")
    need(gate["schema"]==SCHEMA and gate["original_submission_sha256"]==nr.NATIVE[nr.CHILD][2]
         and gate["action"]=="RUN" and gate["recovery_manifest_sha256"]==verify_recovery_package(),"Invalid release")
    a=read(ROOT/"approval.json")
    need(a==dict(original,root=str(ROOT),approved=True,replacement_schema=SCHEMA,original_array=nr.CHILD,
         gate_sha256=pin(ROOT/"pair_gate.json"),recovery_manifest_sha256=gate["recovery_manifest_sha256"]),"Wrong replacement approval")
    return old,api,a,gate


def argv():
    return ["sbatch","--parsable","--array=0-71%6","--nodes=1","--ntasks=1","--cpus-per-task=1","--mem=8G",
            "--time=02:00:00","--partition=adademic","--qos=olympus-academic","--account=all","--no-requeue",
            "--export=ALL","--job-name="+JOB_NAME,"--comment=ti112-child-recovery:"+pin(ROOT/"approval.json"),
            "--output="+str(ROOT/"gain-neut-%A_%a.out"),"--error="+str(ROOT/"gain-neut-%A_%a.err"),str(nr.HERE/"child.sbatch")]


def receipt(response):
    match=re.fullmatch(r"([1-9][0-9]*)(?:;[\w.-]+)?",response["stdout"].strip())
    need(response["argv"]==argv() and response["returncode"]==0 and match and match[1] not in (nr.CHILD,nr.NEUT),
         "Ambiguous recovery acceptance; inspect original submission intent")
    return dict(schema=SCHEMA,state="accepted",root=str(ROOT),job_id=match[1],approval_sha256=pin(ROOT/"approval.json"),
                gate_sha256=pin(ROOT/"pair_gate.json"),array="0-71%6",original_array=nr.CHILD,dependency=None,response=response)


def submit():
    old,api,approval,gate=approval_and_gate()
    path=ROOT/"scheduler-response.json"
    if not path.exists():
        guard=Path.home()/"ECEN721"/api.queue.provider.GUARD
        with api.queue.provider.publication_lock(guard):
            check_no_conflict(old)
            expected=prepare()
            need(expected["action"]=="RUN","Gate no longer supports release")
            os.environ["PAM4_NATIVE_REPAIR_PACKAGE"]=str(nr.HERE)
            args=argv()
            publish(ROOT/"submission-intent.json",dict(argv=args,approval_sha256=pin(ROOT/"approval.json")),exclusive=True)
            publish(path,nr.call(args,check=False))
    answer=receipt(read(path))
    publish(ROOT/"submission.json",answer)
    return dict(job_id=answer["job_id"],array=answer["array"],dependency=None)


def run_case(index,recover):
    need(type(index) is int and 0<=index<72,"Invalid replacement index")
    old,api,approval,gate=approval_and_gate()
    if not recover:
        for step in range(90):
            if (ROOT/"submission.json").is_file():
                break
            time.sleep(1)
    ticket=receipt(read(ROOT/"scheduler-response.json"))
    need(ticket==read(ROOT/"submission.json"),"Wrong fresh array receipt")
    if not recover:
        job=api.lane_job(ticket,index)
        need(os.environ["SLURM_JOB_NAME"]==JOB_NAME,"Wrong compute allocation")
    with nr.recovery_lock(api,ROOT,index):
        path=ROOT/f"case-{index}"
        if not path.exists():
            need(not recover, "Cannot recover a never-started index")
            api.case.execute(ROOT,index,job,ticket,approval)
        path,facts,status=api.case.evidence(ROOT,index,ticket,approval)
        if not (path/"raw_cleanup_complete.json").exists():
            if not (path/"phase_receipt.json").exists():
                api.case.analyze(path,facts,status)
            api.case.verify_sample_path(read(path/"measurements.json")["rows"],facts)
            api.grid.case.retire(path,facts,status)
        phase,measure=api.grid.case.checked(path,facts,status)
        api.case.verify_sample_path(measure["rows"],facts)
    return dict(array_id=ticket["job_id"],case_index=index,job_id=phase["job_id"],stage_case_pass=phase["stage_case_pass"])


def collect():
    _,api,approval,gate=approval_and_gate()
    import pair_summary as summary
    import compare_study as compare
    ticket=receipt(read(ROOT/"scheduler-response.json"))
    need(ticket==read(ROOT/"submission.json") and nr.parent_terminal(nr.accounting(ticket["job_id"]),False),
         "Fresh array needs 72 real terminal successes")
    native=read(Path(os.environ["PAM4_CONTROL_REPORT"]))
    need(pin(Path(os.environ["PAM4_CONTROL_REPORT"]))==gate["native_report_sha256"],"Changed baseline")
    factors={}
    for kind in ("variable","fixed"):
        p=ROOT/("pair_"+kind+"_report.json")
        need(pin(p)==gate["factor_reports_sha256"][kind],"Changed factor")
        factors[kind]={(c["control_case_index"],c["design"]["study_mode"]):c for c in read(p)["cases"]}
    controls=summary.index(native["cases"],"case_index",72)
    auth=read(api.case.AUTH)
    fresh,groups,comparisons={}, {}, []
    for i in range(72):
        path,facts,status=api.case.evidence(ROOT,i,ticket,approval)
        phase,m=api.grid.case.checked(path,facts,status)
        api.case.verify_sample_path(m["rows"],facts)
        spec=api.design.case_spec(i)
        binding=auth["controls"][str(i)]
        fresh[i]=dict(case_index=i,array_id=ticket["job_id"],job_id=phase["job_id"],design=spec,rows=m["rows"],
                      stage_case_pass=phase["stage_case_pass"],checks=m["checks"],codes=phase["scoring"]["codes"],
                      slice_gate=phase["scoring"]["gate"],phase_sha256=pin(path/"phase_receipt.json"),
                      measurements_sha256=phase["measurements_sha256"],retirement_sha256=pin(path/"retirement_receipt.json"),**binding)
        b=fresh[i]
        base=controls[b["control_case_index"]]
        slots=[]
        for r,n in zip(b["rows"],base["rows"],strict=True):
            v=compare.match_rows(r,n,spec)
            v["transient_windows"]=dict(trial=compare.transient_evidence(r),control=compare.transient_evidence(n))
            slots.append(v)
        pair=dict(case=i,control=b["control_case_index"],mode=spec["study_mode"],history=spec["stimulus"],
                  hardware_group=spec["hardware_group"],phase_sha256=b["phase_sha256"],measurements_sha256=b["measurements_sha256"])
        comparisons.append(dict(pair,slots=slots))
        groups.setdefault(spec["hardware_group"],[]).append(pair)
    need(len(groups)==24 and len({b["job_id"] for b in fresh.values()})==72,"Incomplete or duplicate allocations")
    results={k:summary.group_summary(v,controls,fresh,factors["variable"],factors["fixed"],"NEUT") for k,v in groups.items()}
    winning=[k for k,v in results.items() if v["all_three_histories_pass"]["both"]]
    metadata=dict(schema=SCHEMA,original_array=nr.CHILD,accepted_replacement_array=ticket["job_id"],
                  parent_arrays=gate["source_parent_arrays"],gate_sha256=pin(ROOT/"pair_gate.json"),
                  approval_sha256=pin(ROOT/"approval.json"),submission_sha256=pin(ROOT/"submission.json"),
                  factor_reports_sha256=gate["factor_reports_sha256"],control_report_sha256=gate["native_report_sha256"],
                  passing_hardware_groups=sorted(winning),stage_frontend_pass=bool(winning),full_112gs_adc_pass=None)
    publish(ROOT/"replacement_report.json",dict(metadata,completed_cases=72,cases=list(fresh.values())))
    publish(ROOT/"replacement_comparison.json",dict(metadata,trial_to_control_slots=864,cases=comparisons))
    publish(ROOT/"replacement_summary.json",dict(metadata,mode_specific_four_arm_apertures=1728,groups=results))
    return metadata


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("operation",choices=("prepare","submit","run","recover","collect"))
    cli.add_argument("--index",type=int,choices=range(72))
    opt=cli.parse_args()
    if opt.operation in ("run","recover"):
        result=run_case(opt.index,opt.operation=="recover")
    else:
        result={"prepare":prepare,"submit":submit,"collect":collect}[opt.operation]()
    print(json.dumps(result,sort_keys=True))

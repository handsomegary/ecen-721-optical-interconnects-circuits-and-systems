"""Analysis and replay only for LIMIT 856177_3. No solver or scheduler entry point."""
from pathlib import Path
from hashlib import sha256
import argparse
import json
import sys
import os
import re
import release_limit as rev

HERE=Path(__file__).resolve().parent
SIDE=HERE.parent/"limit_witness_receipts_856177"
ORIGINAL="PAM4_TI112_CML_LIMIT_ACCT2_TT_20261217"
ROOT="pam4_ti112_cml_limit_acct2_tt_20261217.from852260"
LOCKED={'SHA256SUMS.txt': 'bbb3b29032cf9861778df291d95fd676a8f14ee639a0947063b0b70ab2701cd1', 'AUTHORIZATION.json': '90f284395a41177226d82d4b551d95ad843972b489477e13ae94113275a54778', 'release_witness.py': '04971f52264c91ebac27d861aba732320c7f96ab9758d5bf90ee27c3ad970201'}
NATIVE={'approval.json': 'df751871a5713c591ce1755d736ea6e6a8fa93c47a0ba1d6ac4eb5fa79ecebd1', 'submission.json': '3450994a11dd9057e2fa4d9e129930e4ed05d831753d355041bb147ea0c7ca4e'}
PIN="0286cc8b24aeeb0dab8c6b26fe6af307022a1b865422d6684dcb9f0c27733452"
ERROR=b"ValueError: Release witness: invalid saved bracket at 41"
JOB="856177"
INDEX=3
def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def sha(p):
    need(p.resolve(strict=True)==p and p.is_file(), "Not a regular, local file: "+p.name)
    with p.open("rb") as f:
        h=sha256()
        for block in iter(lambda:f.read(1<<20), b""):
            h.update(block)
        return h.hexdigest()


def read(p):
    need(p.resolve(strict=True)==p and p.is_file(), "Unexpected input: "+p.name)
    return json.loads(p.read_bytes())


def save(p, data):
    need(p.resolve()==p, "Redirected result")
    if p.exists():
        need(p.is_file() and p.read_bytes()==data,"Conflicting output: "+p.name)
    else:
        with p.open("xb") as f:
            f.write(data)


def encode(d, compact=False):
    opts=dict(separators=(",",":")) if compact else dict(indent=2)
    return (json.dumps(d,allow_nan=False,**opts)+"\n").encode("utf-8")


def manifest(d):
    seen=set()
    for line in (d/"SHA256SUMS.txt").read_text("ascii").splitlines():
        digest,name=line.split("  ",1)
        need(name==Path(name).name and name not in seen and sha(d/name)==digest,"Bad entry: "+name)
        seen.add(name)
    need(seen=={p.name for p in d.iterdir() if p.is_file() and p.name!="SHA256SUMS.txt"},"File set changed")


def modules():
    src=Path(os.environ.get("PAM4_BOUND_PACKAGE",HERE.parent/ORIGINAL)).absolute()
    need(src.name==ORIGINAL and src.resolve(strict=True)==src,"Unexpected original package")
    need(HERE.name=="PAM4_TI112_LIMIT_WITNESS_R1_20261217","Unexpected recovery package")
    manifest(HERE)
    need(Path(rev.__file__).resolve()==HERE/"release_limit.py","Wrong recovery analyzer")
    for name,digest in LOCKED.items():
        need(sha(src/name)==digest,"Changed original "+name)
    manifest(src)
    sys.path.insert(0,str(src))
    import compare_study as comparison
    import bound_direct
    import study_run as run
    import release_witness as original
    for module in (run,run.case,run.queue,run.design,comparison,original,bound_direct):
        need(Path(module.__file__).resolve()==src/(module.__name__+".py"),"Mixed study imports")
    need(run.case.release_witness is comparison.release_witness is original and
         run.design is comparison.design and run.design.MODES==("LIMIT",)
         and run.queue.ROOT_NAME==ROOT,"Wrong baseline")
    return src,run,comparison,original


def require_approval(actual,template):
    need(json.dumps(actual,sort_keys=True)==json.dumps(dict(template,approved=True),sort_keys=True),
         "Expected separate approved analysis receipt")



def template():
    return dict(job_id=JOB,index=INDEX,approved=False,allow_solver=False,analysis_only=True,
                original_slurm_state="FAILED",original_solver_exit=0)


def authorization():
    return dict(job_id=JOB,index=INDEX,account="second",mode="LIMIT",array="0-5%6",allowed_solver_runs=0,
                request="20261217T1030_ti112_bound_pair_results_856171_856177.md",request_sha256="878eb8db80a367e77032f8d0e126bd9dfa10a408e2daaffb66d0687cd5b14a33",
                receipt="20261217T0915_ti112_bound_pair_accepted_856171_856177.md",receipt_sha256="c64edaa35a6119191f090fdaafa1a09a822053fd6f57ddd91e769fe4214c12bd",
                original=LOCKED,native=NATIVE,control="852260",matched="856102",
                input_sha256=PIN,analyzer_sha256=sha(HERE/"release_limit.py"),only_on=ERROR.decode(),
                trace_binding="native case inventory and independent per-job preflight",samples=27404,
                conversion=9,target=1,grid_index=20736,key="41",side="right",
                shift_as=[rev.MIN_AS,rev.MAX_AS],affected_endpoints=1)


def verify(src,run):
    import bound_direct
    need(encode(read(HERE/"AUTHORIZATION.json"))==encode(authorization())
         and encode(read(HERE/"APPROVAL_TEMPLATE.json"))==encode(template()),"Changed scope")
    need(run.verify()["3"]==PIN and run.design.ACCOUNT=="second"
         and run.design.CONTROL_ARRAY=="852260" and run.case.STAGE=="A"
         and run.design.case_spec(INDEX)["decision_base_array"]=="855954"
         and run.design.case_spec(INDEX)["coarse_base_array"]=="856102"
         and bound_direct.reference()[0]["pins"]=={"COARSE": ["856102","9ee699d10eec83610370fa00f8af08a5a632491c7fa255487ab5ef68c4fc2117"]}, "Wrong native trial")
    return dict(verified=True,manifest=sha(HERE/"SHA256SUMS.txt"),original_manifest=LOCKED["SHA256SUMS.txt"],
                job_id=JOB,index=INDEX,solver_runs=0)


def bind(run,comparison,original,approval):
    dispatch=rev.Dispatch(original,run.design,approval)
    run.case.release_witness=comparison.release_witness=dispatch


def failure(root):
    # Keep both the original scheduler failure and the successful solver receipt.
    p=root/"cml_limit-856177_3.err"
    h=sha(p)
    lines=[line.strip() for line in p.read_bytes().splitlines()]
    need(lines.count(ERROR)==1 and any(b"release_witness.py" in l for l in lines)
         and any(b"study_case.py" in l for l in lines),"Wrong analysis failure")
    return {p.name:h}


def check_paths(src,root):
    need(root.is_absolute() and root.name==ROOT and root.resolve(strict=True)==root
         and src==root.parent/"pam4_ti112_bound_pkg_20261217.from852260"/ORIGINAL
         and HERE==root.parent/"incoming_limit_witness_r1_20261217"/"PAM4_TI112_LIMIT_WITNESS_R1_20261217"
         and SIDE.resolve()==SIDE,"Wrong original or recovery path")
    for name,digest in NATIVE.items():
        need(sha(root/name)==digest,"Original receipt changed")


def base_inputs(run,root):
    ticket=run.queue.checked_receipt(root,wait_seconds=0)
    need(ticket["job_id"]==JOB and ticket["array"]=="0-5%6" and ticket["dependency"] is None
         and ticket["execution_account"]=="second" and ticket["approval_sha256"]==NATIVE["approval.json"],
         "Wrong job identity")
    d,facts,status=run.case.evidence(root,INDEX,ticket,run.verify_approval(root))
    parent=run.case.parent
    review=parent.stack()[3].base.review
    trace,=[x for x in status["raw_inventory"] if x["path"] in ("raw/tranResponse.tran",review.RAW_NAME)]
    log=status["spectre_log_sha256"]
    receipt=sha(d/"run_status.json")
    need(status["status"]=="spectre_completed" and status["exit_code"]==status["solver_completion_errors"]==0
         and facts["case_index"]==INDEX and facts["array_id"]==JOB and facts["portable_sha256"]==PIN
         and type(trace["bytes"]) is int and 0<trace["bytes"]<=parent.MAX_FILE
         and sum(x["bytes"] for x in status["raw_inventory"])<=parent.MAX_TOTAL
         and all(re.fullmatch("[0-9a-f]{64}",h) for h in (trace["sha256"],log,receipt))
         and log==sha(d/"spectre.log") and status["case_sha256"]==sha(d/"case.json"),
         "Wrong original case evidence")
    base=dict(template(),manifest_sha256=sha(HERE/"SHA256SUMS.txt"),
              authorization_sha256=sha(HERE/"AUTHORIZATION.json"),native=NATIVE,input_sha256=PIN,
              case_sha256=sha(d/"case.json"),run_status_sha256=receipt,log_sha256=log,
              failure_sha256=failure(root),trace={k:trace[k] for k in ("path","bytes","sha256")})
    return d,facts,status,base


def preflight(run,d,facts,status,base,survey_only=False):
    parent = run.case.parent
    review = parent.stack()[3].base.review
    trace = base["trace"]
    p = d/trace["path"]
    need(sha(p) == trace["sha256"] and p.stat().st_size == trace["bytes"], "Retained RAW differs")
    selected = {"time",*rev.REQUIRED_NODES}
    parsed = review.safe_raw(d,status,trace["path"].removeprefix("raw/"),
                             parser=lambda path: review.parse_selected(path,required=selected,max_bytes=parent.MAX_FILE),
                             max_bytes=parent.MAX_FILE)
    need(parsed.sha256 == trace["sha256"] and parsed.sweep_names == ["time"]
         and all(parsed.unit(k) == ("s" if k == "time" else "V") for k in selected),
         "Unexpected saved units")
    wave,settings = facts["wave"],facts["settings"]
    times = parsed.values["time"]
    need(len(times) == 27404 and abs(times[0]) < 1e-18 and abs(times[-1]-wave["stop_s"]) < 1e-18
         and all(.99*rev.DT <= b-a <= 1.01*rev.DT for a,b in zip(times,times[1:])), "Wrong saved axis")
    info=rev.survey(times,wave,settings,run.design,base["index"])
    if survey_only:
        return dict(base,**info,solver_runs=0,read_only=True)
    observed=rev.scan(parsed.values,wave,settings,run.design,base["index"])
    checked_axis=rev.axis(times)
    rev.validate_evidence(checked_axis,observed)
    hit,=info["affected_endpoints"]
    need(info["axis"]==checked_axis and hit["grid_index"]==20736 and hit["key"]=="41"
         and hit["endpoint"]=="right" and hit["neighbors_s"]==checked_axis["adjacent_s"] and hit["actual_s"]==observed["original_sample_s"]
         and hit["conversion"]==9 and hit["target"]==1,"Preflight differs from survey")
    return dict(base,exception=observed,samples=len(times),axis=checked_axis)


def proof(run,d,facts,status,approval):
    phase,m = run.grid.case.checked_output(d,facts,status)
    run.verify_measurements(m,facts,phase)
    i = facts["case_index"]
    observed = rev.saved_audit(m["rows"],facts["wave"],facts["settings"],run.design,i)
    need(phase["transient_sha256"] == approval["trace"]["sha256"] and phase["array_id"] == "856177"
         and m["assist_clock_train"]["samples"] == approval["samples"] == 27404
         and observed == approval["exception"] and i==INDEX and approval["axis"]["samples"]==27404, "Archived measurements disagree")
    return dict(job_id="856177",index=i,solver_runs=0,original_slurm_result="FAILED",
                original_solver_exit=0,recovered="analysis only",original_receipts=NATIVE,
                analysis_manifest_sha256=approval["manifest_sha256"],
                analysis_approval_sha256=sha(SIDE/"approval_limit.json"),raw_sha256=phase["transient_sha256"],
                measurements_sha256=sha(d/"measurements.json"),phase_sha256=sha(d/"phase_receipt.json"),
                exception=observed,stage_case_pass=phase["stage_case_pass"],
                stage_frontend_pass=None,full_112gs_adc_pass=None)


def retirement(d,side,suffix,proof):
    w = side/("witness_"+suffix+".json")
    r = side/("recovery_"+suffix+".json")
    result = read(r)
    need(read(w) == proof and result["evidence_sha256"] == sha(w)
         and result["array_id"] == "856177" and result["case_index"] == proof["index"]
         and result["case_index"]==INDEX and result["execution_account"]=="second"
         and result["stage_case_pass"] is proof["stage_case_pass"]
         and result["phase_sha256"] == proof["phase_sha256"]
         and result["raw_cleanup_sha256"] == sha(d/"raw_cleanup_complete.json")
         and result["retirement_sha256"] == sha(d/"retirement_receipt.json")
         and result["state"] == "measured" and result["solver_runs"] == 0
         and result["analysis_only"] is True and result["slurm_result"] == "FAILED"
         and result["stage_frontend_pass"] is result["full_112gs_adc_pass"] is None,
         "Unverified recovery "+suffix)
    return {kind:sha(side/(kind+"_"+suffix+".json")) for kind in ("approval","witness","recovery")}


def approved(base):
    current=read(SIDE/"approval_limit.json")
    require_approval(current,dict(base,samples=27404,axis=current["axis"],exception=current["exception"]))
    rev.validate_evidence(current["axis"],current["exception"])
    return current


def recover(run,comparison,original,root,template_only=False):
    w,r=SIDE/"witness_limit.json",SIDE/"recovery_limit.json"
    receipt=SIDE/"approval_limit.json"
    with run.case_lock(root,INDEX):
        d,facts,status,base=base_inputs(run,root)
        phase,measure=d/"phase_receipt.json",d/"measurements.json"
        cleanup,retire=d/"raw_cleanup_complete.json",d/"retirement_receipt.json"
        need(not any(p.is_symlink() for p in (phase,measure,cleanup,retire,w,r,receipt))
             and phase.exists()==measure.exists() and cleanup.exists()==retire.exists()
             and (not cleanup.exists() or w.is_file()) and (not w.exists() or phase.is_file())
             and (not r.exists() or cleanup.is_file()),"Partial output: preserve and report")
        if template_only:
            need(not phase.exists(),"Already measured")
            expected=preflight(run,d,facts,status,base)
            SIDE.mkdir(mode=0o700,exist_ok=True)
            if receipt.exists() and read(receipt).get("approved") is True:
                require_approval(read(receipt),expected)
            else:
                save(receipt,encode(expected))
            return read(receipt)
        approval=approved(base)
        if not cleanup.exists():
            require_approval(approval,preflight(run,d,facts,status,base))
        bind(run,comparison,original,approval)
        if not phase.exists():
            run.case.analyze(d,facts,status)
        witness=proof(run,d,facts,status,approval)
        save(w,encode(witness))
        need(read(w)==witness and phase.is_file() and measure.is_file(),"Missing proof")
        if not cleanup.exists():
            # Same native retirement as study_run.run(recover=True), after all readbacks.
            run.grid.case.retire(d,facts,status)
        run.grid.case.checked(d,facts,status)
        need(proof(run,d,facts,status,approval)==witness,"Changed after retirement")
        record=dict(array_id=JOB,case_index=INDEX,state="measured",execution_account="second",
                    diagnostic_only=True,study_stage="A",slurm_result="FAILED",analysis_only=True,
                    solver_runs=0,stage_case_pass=witness["stage_case_pass"],stage_frontend_pass=None,
                    full_112gs_adc_pass=None,phase_sha256=sha(phase),evidence_sha256=sha(w),
                    raw_cleanup_sha256=sha(cleanup),retirement_sha256=sha(retire))
        save(r,encode(record))
        retirement(d,SIDE,"limit",witness)
        return record


def direct_bytes(report,trial_hash):
    import bound_direct
    base,h=bound_direct.reference()
    result=bound_direct.compare(report,base)
    need(result["mode"]=="LIMIT" and result["trial_array"]==JOB
         and result["matched_slots_per_reference"]==72 and result["matched_apertures"]==144 and result["reference_pins"]==base["pins"]
         and result["stage_frontend_pass"] is result["full_112gs_adc_pass"] is None,
         "Wrong matched comparison")
    result.update(trial_sha256=trial_hash,reference_sha256=h)
    return bound_direct.pack(result)


def collect(run,comparison,original,root,replay=False):
    d,facts,status,base=base_inputs(run,root)
    approval=approved(base)
    bind(run,comparison,original,approval)
    run.grid.case.checked(d,facts,status)
    witness=proof(run,d,facts,status,approval)
    receipts=retirement(d,SIDE,"limit",witness)
    report=run.report(root)
    need(report["status"]=="complete" and report["accepted_arrays"]=={"A":JOB} and
         report["completed_cases"]==report["planned_cases"]==6 and report["passing_hardware_groups"]==[] and
         report["stage_frontend_pass"] is report["full_112gs_adc_pass"] is None and
         report["cases"][INDEX]["stage_case_pass"] is witness["stage_case_pass"],"Incomplete study")
    rp,cp,fp=[root/n for n in ("study_report.json","paired_comparison.json","bound_contrasts.json")]
    digest_path=root/"study_report.sha256"
    collection=SIDE/"collection_limit.json"
    if replay:
        need(all(p.is_file() for p in (rp,cp,fp,digest_path,collection)),"Missing original comparison")
    data=encode(report)
    matched=direct_bytes(report,sha256(data).hexdigest())
    save(rp,data)
    pair=comparison.compare(rp,sha(rp),run.control_report_path())
    need(pair["trial_array"]==JOB and pair["control_array"]=="852260" and
         pair["matched_conversions"]==72 and pair["matched_apertures"]==144 and
         pair["stage_frontend_pass"] is pair["full_112gs_adc_pass"] is None and
         pair["fully_comparable_apertures"]+len(pair["missing_apertures"])==144,"Wrong paired report")
    out=encode(pair,True)
    save(cp,out)
    save(fp,matched)
    save(digest_path,(sha(rp)+"  study_report.json\n").encode())
    result=dict(study_report_sha256=sha(rp),paired_comparison_sha256=sha(cp),bound_contrasts_sha256=sha(fp),
                recovered_sha256=receipts,case_index=INDEX,solver_runs=0,original_slurm_state="FAILED",
                matched_conversions=72,matched_apertures=144,stage_frontend_pass=None,full_112gs_adc_pass=None,
                fully_comparable=pair["fully_comparable_apertures"],missing=len(pair["missing_apertures"]))
    if replay:
        need(read(collection)==result,"Collection receipts changed")
        for p,payload in ((rp,data),(cp,out),(fp,matched)):
            save(root/(p.stem+".replay_limit.json"),payload)
        result=dict(result,replay_identical=True,collection_sha256=sha(collection))
        save(SIDE/"replay_limit.json",encode(result))
    else:
        save(collection,encode(result))
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command",choices=("verify","inspect","approval-template","recover","collect","replay"))
    p.add_argument("--root",type=Path)
    p.add_argument("--index",type=int,choices=(INDEX,))
    args = p.parse_args()
    per_case = args.command in ("inspect","approval-template","recover")
    need(per_case == (args.index is not None) and (args.command == "verify") == (args.root is None),
         "Inspect, approval-template and recover require --index 3. All except verify require --root.")
    if not __debug__:
        raise RuntimeError("Checks required")
    src,run,comparison,original = modules()
    check = verify(src,run)
    if args.command == "verify":
        return check
    check_paths(src,args.root)
    if args.command=="inspect":
        return preflight(run,*base_inputs(run,args.root),survey_only=True)
    if per_case:
        return recover(run,comparison,original,args.root,args.command=="approval-template")
    return collect(run,comparison,original,args.root,args.command=="replay")


if __name__=="__main__":
    print(encode(main()).decode().rstrip())

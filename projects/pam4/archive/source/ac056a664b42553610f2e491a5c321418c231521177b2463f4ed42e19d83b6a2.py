"""No-solver recovery and combined replay for first-account 854307 only."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
SIDE = HERE.parent/"ponly_r2_receipts_854307"
R1_NAME = "PAM4_TI112_PONLY_WITNESS_R1_20261216"
R1_PIN = "c419fc2b4137ffe08f6988a4f042ac5a43a915a744eec756aa6cafc68f966bc2"
LEGACY = Path(os.environ.get("PAM4_PONLY_R1_PACKAGE",HERE.parent/R1_NAME)).absolute()
CANDIDATES = (2,4,5)
ERROR = b"ValueError: Release witness: invalid saved bracket at 38.25"


def bootstrap():
    manifest = LEGACY/"SHA256SUMS.txt"
    if (LEGACY.name != R1_NAME or manifest.resolve(strict=True) != manifest
            or sha256(manifest.read_bytes()).hexdigest() != R1_PIN):
        raise ValueError("Wrong R1 manifest")
    for line in manifest.read_text("ascii").splitlines():
        pin,name = line.split("  ",1)
        path = LEGACY/name
        if (Path(name).name != name or path.resolve(strict=True) != path or
                sha256(path.read_bytes()).hexdigest() != pin):
            raise ValueError("Wrong R1 member")
    sys.path.insert(0,str(LEGACY))


bootstrap()
import recover as prior
import release_r2 as rev
from recover import need, sha, read, save, encode, require_approval


def modules():
    need(prior.HERE == LEGACY and Path(rev.__file__).resolve() == HERE/"release_r2.py",
         "Mixed recovery packages")
    prior.manifest(HERE)
    return prior.modules()


def verify(src,run):
    prior.verify(src,run)
    auth = read(HERE/"AUTHORIZATION.json")
    template = read(HERE/"APPROVAL_TEMPLATE.json")
    actual = read(src/"AUTHORIZATION.json")["portable_sha256"]
    need(auth == dict(job_id="854307",account="first",array="0-5%2",
                      allowed_solver_runs=0,control="852232",r1_manifest=R1_PIN,
                      original=prior.LOCKED,native=prior.NATIVE,
                      portable_sha256={str(i):actual[str(i)] for i in CANDIDATES},
                      analyzer_sha256=sha(HERE/"release_r2.py"),
                      candidates=list(CANDIDATES),only_on=ERROR.decode())
         and template == dict(job_id="854307",approved=False,allow_solver=False,analysis_only=True,
                              original_slurm_state="FAILED",original_solver_exit=0)
         and template["approved"] is template["allow_solver"] is False
         and rev.CANDIDATES == CANDIDATES, "Wrong R2 authorization")
    return dict(verified=True,manifest=sha(HERE/"SHA256SUMS.txt"),r1_manifest=R1_PIN,
                original_manifest=prior.LOCKED["SHA256SUMS.txt"],job_id="854307",solver_runs=0)


def retirement(d,side,suffix,proof):
    w = side/("witness_"+suffix+".json")
    r = side/("recovery_"+suffix+".json")
    result = read(r)
    need(read(w) == proof and result["evidence_sha256"] == sha(w)
         and result["array_id"] == "854307" and result["case_index"] == proof["index"]
         and result["stage_case_pass"] is proof["stage_case_pass"]
         and result["phase_sha256"] == proof["phase_sha256"]
         and result["raw_cleanup_sha256"] == sha(d/"raw_cleanup_complete.json")
         and result["retirement_sha256"] == sha(d/"retirement_receipt.json")
         and result["state"] == "measured" and result["solver_runs"] == 0
         and result["analysis_only"] is True and result["slurm_result"] == "FAILED"
         and result["stage_frontend_pass"] is result["full_112gs_adc_pass"] is None,
         "Unverified recovery "+suffix)
    return {kind:sha(side/(kind+"_"+suffix+".json")) for kind in ("approval","witness","recovery")}


def bind(run,comparison,original,observed):
    dispatch = rev.Dispatch(original,prior.r1,run.design,observed)
    run.case.release_witness = comparison.release_witness = dispatch


def r1_receipts(src,run,root):
    need(root is not None and LEGACY == root.parent/"incoming_ponly_r1_tgpc_20261216"/R1_NAME
         and HERE == root.parent/"incoming_ponly_r2_20261216"/"PAM4_TI112_PONLY_WITNESS_R2_20261216"
         and SIDE.resolve() == SIDE, "Use the fixed original and sidecar paths")
    d,facts,status,approval = prior.inputs(src,run,root)
    require_approval(read(prior.SIDE/"approval_r1.json"),approval)
    run.grid.case.checked(d,facts,status)
    evidence = prior.proof(run,d,facts,status,approval)
    need(evidence["stage_case_pass"] is False, "Unexpected R1 result")
    return retirement(d,prior.SIDE,"r1",evidence)


def failure(root,i):
    """Require the native analysis error. Scheduler termination is independently checked by operator."""
    for ext in ("err","out"):
        p = root/f"cml_ponly-854307_{i}.{ext}"
        if p.exists():
            pin = sha(p)
            if any(line.strip() == ERROR for line in p.read_bytes().splitlines()):
                return {p.name:pin}
    raise ValueError("No matching native 38.25 failure; do not touch this case")


def base_inputs(run,root,i,pins):
    need(type(i) is int and i in CANDIDATES, "Out of scope")
    ticket = run.queue.checked_receipt(root,wait_seconds=0)
    d,facts,status = run.case.evidence(root,i,ticket,run.verify_approval(root))
    parent = run.case.parent
    review = parent.stack()[3].base.review
    traces = [x for x in status["raw_inventory"] if x["path"] in ("raw/tranResponse.tran",review.RAW_NAME)]
    auth = read(HERE/"AUTHORIZATION.json")
    need(len(traces) == 1 and 0 < traces[0]["bytes"] <= parent.MAX_FILE
         and sum(item["bytes"] for item in status["raw_inventory"]) <= parent.MAX_TOTAL
         and re.fullmatch("[a-f0-9]{64}",traces[0]["sha256"])
         and status["status"] == "spectre_completed" and status["solver_completion_errors"] == status["exit_code"] == 0
         and facts["portable_sha256"] == auth["portable_sha256"][str(i)]
         and facts["array_id"] == "854307" and facts["case_index"] == i,
         "Wrong original solver evidence")
    if i == 2:
        need(status["input_deck_sha256_after"].startswith("fce48dba")
             and status["spectre_log_sha256"].startswith("1d64b87e"), "Case 2 evidence mismatch")
    base = dict(read(HERE/"APPROVAL_TEMPLATE.json"),index=i,manifest_sha256=sha(HERE/"SHA256SUMS.txt"),
                authorization_sha256=sha(HERE/"AUTHORIZATION.json"),native=prior.NATIVE,r1_sha256=pins,
                input_sha256=facts["portable_sha256"],case_sha256=sha(d/"case.json"),
                run_status_sha256=sha(d/"run_status.json"),failure_sha256=failure(root,i),
                trace={k:traces[0][k] for k in ("path","bytes","sha256")})
    return d,facts,status,base


def preflight(run,d,facts,status,base):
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
    observed = rev.scan(parsed.values,wave,settings,run.design,base["index"])
    return dict(base,exception=observed,samples=len(times))


def side_dir(i):
    side = SIDE/f"case-{i}"
    need(side.resolve() == side,"Redirected sidecar")
    return side


def proof(run,d,facts,status,approval):
    phase,m = run.grid.case.checked_output(d,facts,status)
    run.verify_measurements(m,facts,phase)
    i = facts["case_index"]
    observed = rev.saved_audit(m["rows"],facts["wave"],facts["settings"],run.design,i)
    need(phase["transient_sha256"] == approval["trace"]["sha256"] and phase["array_id"] == "854307"
         and m["assist_clock_train"]["samples"] == approval["samples"] == 27404
         and observed == approval["exception"], "Archived measurements disagree")
    return dict(job_id="854307",index=i,solver_runs=0,original_slurm_result="FAILED",
                original_solver_exit=0,recovered="analysis only",original_receipts=prior.NATIVE,
                analysis_manifest_sha256=approval["manifest_sha256"],
                analysis_approval_sha256=sha(side_dir(i)/"approval_r2.json"),raw_sha256=phase["transient_sha256"],
                measurements_sha256=sha(d/"measurements.json"),phase_sha256=sha(d/"phase_receipt.json"),
                exception=observed,stage_case_pass=phase["stage_case_pass"],
                stage_frontend_pass=None,full_112gs_adc_pass=None)


def approved(side,base):
    actual = read(side/"approval_r2.json")
    require_approval(actual,dict(base,samples=27404,exception=actual["exception"]))
    need(actual["exception"]["index"] == base["index"], "Wrong case binding")
    return actual


def recover(run,comparison,original,root,i,pins,template_only):
    side = side_dir(i)
    w,r = side/"witness_r2.json",side/"recovery_r2.json"
    receipt = side/"approval_r2.json"
    with run.case_lock(root,i):
        d,facts,status,base = base_inputs(run,root,i,pins)
        phase,measure = d/"phase_receipt.json",d/"measurements.json"
        retiring = any((d/n).exists() for n in ("retirement_receipt.json","raw_cleanup_complete.json"))
        need(phase.exists() == measure.exists() and (not retiring or w.is_file())
             and (not w.exists() or phase.is_file()) and (not r.exists() or retiring),
             "Partial or conflicting recovery; preserve and report")
        if template_only:
            need(not phase.exists() and not retiring,"Analysis already exists")
            expected = preflight(run,d,facts,status,base)
            side.mkdir(mode=0o700,parents=True,exist_ok=True)
            if receipt.exists() and read(receipt).get("approved") is True:
                require_approval(read(receipt),expected)
            else:
                save(receipt,encode(expected))
            return read(receipt)
        approval = approved(side,base)
        if not retiring:
            require_approval(approval,preflight(run,d,facts,status,base))
        bind(run,comparison,original,{i:approval["exception"]})
        if not phase.exists():
            run.case.analyze(d,facts,status)
        witness = proof(run,d,facts,status,approval)
        save(w,encode(witness))
        if r.exists():
            run.grid.case.checked(d,facts,status)
            retirement(d,side,"r2",witness)
            return read(r)
    # Only the sealed recovery branch with a checked existing phase is reachable.
    need(phase.is_file() and measure.is_file() and read(w) == witness,"Missing proof")
    measured = run.run(root,i,recover=True)
    need(measured["array_id"] == "854307" and measured["case_index"] == i and measured["state"] == "measured"
         and proof(run,d,facts,status,approval) == witness,"Post-retirement mismatch")
    record = dict(measured,slurm_result="FAILED",analysis_only=True,solver_runs=0,
                  evidence_sha256=sha(w),raw_cleanup_sha256=sha(d/"raw_cleanup_complete.json"),
                  retirement_sha256=sha(d/"retirement_receipt.json"))
    save(r,encode(record))
    retirement(d,side,"r2",witness)
    return record


def collect(run,comparison,original,root,pins,replay=False):
    observed = {}
    receipts = {"1":pins}
    need(SIDE.resolve(strict=True) == SIDE and side_dir(2).is_dir(), "Case 2 not recovered")
    need(all(x.name in {"case-2","case-4","case-5","collection_r2.json","replay_r2.json"}
             for x in SIDE.iterdir()), "Unexpected sidecar; keep exports separate")
    for i in CANDIDATES:
        side = side_dir(i)
        if not side.exists():
            continue
        d,facts,status,base = base_inputs(run,root,i,pins)
        approval = approved(side,base)
        observed[i] = approval["exception"]
        bind(run,comparison,original,observed)
        run.grid.case.checked(d,facts,status)
        witness = proof(run,d,facts,status,approval)
        receipts[str(i)] = retirement(d,side,"r2",witness)
    need(2 in observed,"Missing recovered case 2")
    report=run.report(root)
    need(report["status"]=="complete" and report["accepted_arrays"]=={"A":"854307"} and
         report["completed_cases"]==report["planned_cases"]==6 and
         report["stage_frontend_pass"] is report["full_112gs_adc_pass"] is None,"Incomplete study")
    rp,cp=root/"study_report.json",root/"paired_comparison.json"
    if replay:
        need(rp.is_file() and cp.is_file(),"No original pair for replay")
    data=encode(report)
    save(rp,data)
    pair=comparison.compare(rp,sha(rp),run.control_report_path())
    need(pair["trial_array"]=="854307" and pair["control_array"]=="852232" and
         pair["matched_conversions"]==72 and pair["matched_apertures"]==144 and
         pair["stage_frontend_pass"] is pair["full_112gs_adc_pass"] is None,"Wrong paired report")
    out=encode(pair,True)
    save(cp,out)
    save(root/"study_report.sha256",(sha(rp)+"  study_report.json\n").encode())
    if replay:
        save(root/"study_report.replay_r2.json",data)
        save(root/"paired_comparison.replay_r2.json",out)
    need(pair["fully_comparable_apertures"] + len(pair["missing_apertures"]) == 144,
         "Inconsistent aperture counts")
    result = dict(study_report_sha256=sha(rp),paired_comparison_sha256=sha(cp),
                  recovered_sha256=receipts,r2_cases=sorted(observed),r1_cases=[1],solver_runs=0,
                  matched_conversions=72,matched_apertures=144,stage_frontend_pass=None,full_112gs_adc_pass=None,
                  fully_comparable=pair["fully_comparable_apertures"],missing=len(pair["missing_apertures"]))
    collection = SIDE/"collection_r2.json"
    if replay:
        need(read(collection) == result,"Collection receipts changed")
        result = dict(result,replay_identical=True,collection_sha256=sha(collection))
        save(SIDE/"replay_r2.json",encode(result))
    else:
        save(collection,encode(result))
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command",choices=("verify","approval-template","recover","collect","replay"))
    p.add_argument("--root",type=Path)
    p.add_argument("--index",type=int,choices=CANDIDATES)
    args = p.parse_args()
    per_case = args.command in ("approval-template","recover")
    need(per_case == (args.index is not None) and (args.command == "verify") == (args.root is None),
         "Only approval-template and recover need --index; all except verify need --root")
    src,run,comparison,original = modules()
    check = verify(src,run)
    if args.command == "verify":
        return check
    bind(run,comparison,original,{})
    pins = r1_receipts(src,run,args.root)
    if per_case:
        return recover(run,comparison,original,args.root,args.index,pins,args.command=="approval-template")
    return collect(run,comparison,original,args.root,pins,args.command=="replay")


if __name__ == "__main__":
    print(encode(main()).decode().rstrip())

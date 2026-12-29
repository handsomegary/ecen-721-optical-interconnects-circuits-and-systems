"""Analysis-only recovery of 854307_1. Never submit or start a simulator."""
from pathlib import Path
from hashlib import sha256
import argparse
import json
import sys
import os
import re
import release_r1 as r1

HERE=Path(__file__).resolve().parent
SIDE=HERE.parent/"ponly_r1_receipts_854307"
ORIGINAL="PAM4_TI112_CML_PONLY_ACCT1_TT_20261216"
ROOT="pam4_ti112_cml_ponly_acct1_tt_20261216.from852232"
RAW="raw/tranResponse.tran.tran"
LOCKED={
    "SHA256SUMS.txt":"8441b818f3bff398c1b46d375033303db1a2a407a12405e49d476c85ed7ead88",
    "AUTHORIZATION.json":"447d77f34d88d1f234d0e6eab4b78f2ab8b85153c8de8609e668321c7c66ab68",
    "release_witness.py":"766fe1e948ae916d6546a7a6bff4a708ebcd1f5d86b05891d8266b6238a14bb1"}
NATIVE={"approval.json":"1bdf4cec3da0400738f2ddeb7effd41ccfb6fddbaaf3430f82a86f1124a3107e",
        "submission.json":"e4b97e98af8f55900cf4c0e97f41142a854551473eec8b31fab452dda1d41832"}
PIN="f9854289243b0c99306f23c13dce76d1730c062aab578358403913f4092bf6fb"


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
    src=Path(os.environ.get("PAM4_PONLY_PACKAGE",HERE.parent/ORIGINAL)).absolute()
    need(src.name==ORIGINAL and src.resolve(strict=True)==src,"Unexpected original package")
    manifest(HERE)
    need(Path(r1.__file__).resolve()==HERE/"release_r1.py","Wrong recovery analyzer")
    for name,digest in LOCKED.items():
        need(sha(src/name)==digest,"Changed original "+name)
    manifest(src)
    sys.path.insert(0,str(src))
    import compare_study as comparison
    import study_run as run
    import release_witness as original
    for module in (run,run.case,run.queue,run.design,comparison,original):
        need(Path(module.__file__).resolve()==src/(module.__name__+".py"),"Mixed study imports")
    need(run.case.release_witness is comparison.release_witness is original and
         run.design is comparison.design and run.design.MODES==("PONLY",)
         and run.queue.ROOT_NAME==ROOT,"Wrong baseline")
    return src,run,comparison,original


def verify(src,run):
    auth=read(HERE/"AUTHORIZATION.json")
    need(auth["original"]==LOCKED and auth["native"]==NATIVE and auth["job_id"]=="854307"
         and auth["index"]==1 and auth["allowed_solver_runs"]==0 and auth["input_sha256"]==PIN
         and auth["analyzer_sha256"]==sha(HERE/"release_r1.py") and auth["trace_bytes"]==152384600,
         "Wrong recovery scope")
    need(run.verify()["1"]==PIN and sha(src/"SHA256SUMS.txt")==LOCKED["SHA256SUMS.txt"],"Unbound study input")
    return dict(verified=True,original_manifest=LOCKED["SHA256SUMS.txt"],manifest=sha(HERE/"SHA256SUMS.txt"),
                job_id="854307",index=1,solver_runs=0)


def trace(status):
    rows=[x for x in status["raw_inventory"] if x["path"]==RAW]
    need(status["status"]=="spectre_completed" and status["exit_code"]==status["solver_completion_errors"]==0
         and len(rows)==1 and rows[0]["bytes"]==152384600 and re.fullmatch("[0-9a-f]{64}",rows[0]["sha256"]),
         "Not the reported successful transient")
    return rows[0]


def inputs(src,run,root):
    need(root.is_absolute() and root.name==ROOT and root.resolve(strict=True)==root and
         src==root.parent/"pam4_ti112_pm_pkg_20261216.from852232"/ORIGINAL,"Wrong root or source")
    for n,h in NATIVE.items():
        need(sha(root/n)==h,"Original receipt changed: "+n)
    original=run.verify_approval(root)
    ticket=run.queue.checked_receipt(root,wait_seconds=0)
    need(ticket["job_id"]=="854307" and ticket["array"]=="0-5%2" and ticket["dependency"] is None
         and ticket["execution_account"]=="first" and ticket["approval_sha256"]==NATIVE["approval.json"],
         "Wrong array receipt")
    d,facts,status=run.case.evidence(root,1,ticket,original)
    tr=trace(status)
    need(facts["portable_sha256"]==PIN and facts["array_id"]=="854307","Unexpected run")
    approval=dict(read(HERE/"APPROVAL_TEMPLATE.json"),manifest_sha256=sha(HERE/"SHA256SUMS.txt"),
                  authorization_sha256=sha(HERE/"AUTHORIZATION.json"),case_sha256=sha(d/"case.json"),
                  run_status_sha256=sha(d/"run_status.json"),trace_sha256=tr["sha256"])
    need(approval["approved"] is False and approval["job_id"]=="854307" and approval["index"]==1
         and approval["allow_solver"] is False,"Invalid analysis template")
    return d,facts,status,approval


def require_approval(actual,template):
    need(json.dumps(actual,sort_keys=True)==json.dumps(dict(template,approved=True),sort_keys=True),
         "Expected separate approved analysis receipt")


def exception_record(rows):
    need(len(rows)==12 and [r["conversion"] for r in rows]==list(range(12)),"Missing slots")
    found=[]
    for row in rows:
        pts=row["release_witness"]["points"]
        need(set(pts)==set(map(str,r1.OFFSETS_PS)),"Incomplete release points")
        for k in map(str,r1.OFFSETS_PS):
            pair=pts[k]["trace_bracket_s"]
            for j,t in enumerate(pair):
                if abs(t-round(t/2.5e-13)*2.5e-13)>=1e-18:
                    need(r1._saved_grid(k,pair,2.5e-13,True),"Additional timing exception")
                    found.append((row["conversion"],k,j,t))
    need([item[:3] for item in found]==[(2,"38.25",1),(2,"38.5",0)]
         and found[0][3]==found[1][3],"Expected exactly one shared off-grid reading")
    t=found[0][3]
    points=rows[2]["release_witness"]["points"]
    return dict(conversion=2,original_sample_s=t,nominal_s=r1.NOMINAL,offset_s=t-r1.NOMINAL,
                trace_brackets_s={k:points[k]["trace_bracket_s"] for k in r1.BRACKETS},
                observed_points=108,affected_brackets=2,off_grid_samples=1,
                untouched_scores=True,interpolation="actual recorded endpoints")


def proof(run,d,facts,status,approval):
    phase,m=run.grid.case.checked_output(d,facts,status)
    run.verify_measurements(m,facts,phase)
    need(phase["transient_sha256"]==approval["trace_sha256"] and phase["array_id"]=="854307",
         "Unbound transient")
    need(m["assist_clock_train"]["samples"]==27404,"Unexpected saved trace length")
    return dict(job_id="854307",index=1,solver_runs=0,original_slurm_result="FAILED",
                original_solver_exit=0,recovered="analysis only",original_receipts=NATIVE,
                analysis_manifest_sha256=approval["manifest_sha256"],
                analysis_approval_sha256=sha(SIDE/"approval_r1.json"),raw_sha256=phase["transient_sha256"],
                measurements_sha256=sha(d/"measurements.json"),phase_sha256=sha(d/"phase_receipt.json"),
                exception=exception_record(m["rows"]),stage_case_pass=phase["stage_case_pass"],
                stage_frontend_pass=None,full_112gs_adc_pass=None)


def recover(run,root,d,facts,status,approval):
    # Verify all readings and persist the additional evidence before normal retirement.
    with run.case_lock(root,1):
        if not (d/"raw_cleanup_complete.json").exists():
            if not (d/"retirement_receipt.json").exists():
                need(sha(d/RAW)==approval["trace_sha256"],"Retained input changed")
            else:
                need((SIDE/"witness_r1.json").is_file(),"Unverified prior retirement")
            if not (d/"phase_receipt.json").exists():
                need(not (d/"measurements.json").exists() and not (d/"retirement_receipt.json").exists(),
                     "Partial measurements present, preserve and report")
                run.case.analyze(d,facts,status)
        evidence=proof(run,d,facts,status,approval)
        save(SIDE/"witness_r1.json",encode(evidence))
    # Always enter the sealed recovery branch with existing validated phase and measurements.
    need((d/"phase_receipt.json").is_file(),"Missing analyzed phase")
    measured=run.run(root,1,recover=True)
    need(measured["array_id"]=="854307" and measured["case_index"]==1 and measured["state"]=="measured"
         and proof(run,d,facts,status,approval)==evidence,"Recovery did not verify")
    record=dict(measured,slurm_result="FAILED",analysis_only=True,solver_runs=0,
                evidence_sha256=sha(SIDE/"witness_r1.json"),
                raw_cleanup_sha256=sha(d/"raw_cleanup_complete.json"),retirement_sha256=sha(d/"retirement_receipt.json"))
    save(SIDE/"recovery_r1.json",encode(record))
    return record


def collect(run,comparison,root,d,facts,status,approval,replay=False):
    need(read(SIDE/"witness_r1.json")==proof(run,d,facts,status,approval)
         and read(SIDE/"recovery_r1.json")["evidence_sha256"]==sha(SIDE/"witness_r1.json"),
         "Missing analysis evidence")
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
        save(root/"study_report.replay_r1.json",data)
        save(root/"paired_comparison.replay_r1.json",out)
    result=dict(study_report_sha256=sha(rp),paired_comparison_sha256=sha(cp),replay_identical=replay,
                fully_comparable=pair["fully_comparable_apertures"],missing=len(pair["missing_apertures"]),
                witness_sha256=sha(SIDE/"witness_r1.json"),recovery_sha256=sha(SIDE/"recovery_r1.json"))
    save(SIDE/("replay_r1.json" if replay else "collection_r1.json"),encode(result))
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=("verify","approval-template","recover","collect","replay"))
    parser.add_argument("--root",type=Path)
    args=parser.parse_args()
    src,run,comparison,_=modules()
    check=verify(src,run)
    if args.command=="verify":
        return check
    root=args.root
    need(root is not None,"Missing original run root")
    d,facts,status,approval=inputs(src,run,root)
    need(SIDE.resolve()==SIDE and SIDE.parent==HERE.parent,"Redirected analysis receipts")
    receipt=SIDE/"approval_r1.json"
    if args.command=="approval-template":
        SIDE.mkdir(exist_ok=True,mode=0o700)
        if receipt.exists():
            if read(receipt)!=approval:
                require_approval(read(receipt),approval)
        else:
            need(sha(d/RAW)==approval["trace_sha256"],"Original raw changed")
            save(receipt,encode(approval))
        return read(receipt)
    require_approval(read(receipt),approval)
    # Process-local analysis version for attach, report and both sides of comparison.
    # All other cases and all control data retain the original time-grid check.
    run.case.release_witness=comparison.release_witness=r1
    if args.command=="recover":
        return recover(run,root,d,facts,status,approval)
    return collect(run,comparison,root,d,facts,status,approval,replay=args.command=="replay")


if __name__=="__main__":
    print(encode(main()).decode().rstrip())

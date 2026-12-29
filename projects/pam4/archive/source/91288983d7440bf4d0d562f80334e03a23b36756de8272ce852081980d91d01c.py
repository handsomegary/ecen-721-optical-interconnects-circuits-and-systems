"""Repair only the identified native array elements, preserving solver receipts and allocation IDs."""
import argparse
from contextlib import contextmanager, ExitStack
import errno
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
RUNS = Path.home().resolve() / "ecen720_28nm/runs"
RETRY = RUNS / "pam4_ti112_neutral3_repair_20261203"
NEUT = "809675"
SWITCH = "810139"
CHILD = "810137"
# run directory, approval, submission, package manifest, permitted outcomes/indices
NATIVE = {
    NEUT: ("pam4_ti112_neutralization_acct1_tt_20261202.FaBcb2",
           "a2f931a329bf1eaf6c4e4e44ecf6c0cd98ed741ac58208e6b049079685ccfff7",
           "8cd17889a61558ed63506c230ec22d06c76460145d19ed5ef9c5389496ceb860",
           "2e678aa2389b77c9ef4e97fd628a8c9f49ee9ec7d856900550b8c7fda4ec7f96"),
    SWITCH: ("pam4_ti112_switch_timing_acct2_tt_20261203.hzAw6x",
             "e65f009bfedd26e1c79f708c524be2411f6adb5e4e9d2d1f58d57a0ab114652f",
             "1cdc84abf89f909d55efea8e73864afc3d6f1ef82c29fabc5d9eb3a0706c5dc8",
             "99f031a1025ec2cb4389b34d382ea4f8a0f0c133ea62e04137f611b1fd88e451"),
    CHILD: ("pam4_ti112_gain_neut_acct1_tt_20261203.vYEA9F",
            "bbd02c38fa472d869024bb05d9aa927f9f535faefc5d374d4482a03c4cbd4fa8",
            "26be0e9b5ebed7931a3b4e8c011b88d6fc76dfeaacf38174f9c25d97db831e86",
            "97c25aaea36ab138ea81f892d934581633bd821300650fdf43de3535a7a15600"),
}
RETRY_NAME = "pam4-ti112-neutral-case3-repair"


def need(value, reason):
    if not value:
        raise ValueError(reason)


def raw(path):
    need(path.resolve(strict=True) == path, "Unexpected redirected path")
    return path.read_bytes()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pin(path):
    return sha(raw(path))


def read(path):
    return json.loads(raw(path))


def packed(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def call(args, check=True):
    p = subprocess.run(args, capture_output=True, text=True, check=False)
    result = dict(argv=args, returncode=p.returncode, stdout=p.stdout, stderr=p.stderr)
    if check:
        need(p.returncode == 0, "Scheduler command failed: " + str(result))
    return result


def publish(path, value, exclusive=False):
    need(path.resolve() == path, "Redirected recovery receipt")
    blob = packed(value)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        handle.write(blob)
        handle.flush()
        os.fsync(handle.fileno())
        tmp = Path(handle.name)
    try:
        try:
            os.link(tmp, path)
        except FileExistsError:
            need(not exclusive and raw(path) == blob, "Existing recovery receipt or unresolved intent: " + path.name)
    finally:
        tmp.unlink()


def opdir(parent, name):
    result = parent/name
    result.mkdir(mode=0o777 if os.name == "nt" else 0o700, exist_ok=True)
    need(result.resolve(strict=True) == result, "Redirected operation directory")
    return result


def check_manifest(pkg, seal):
    manifest = raw(pkg/"SHA256SUMS.txt")
    need(sha(manifest) == seal, "Original package manifest digest differs")
    for line in manifest.decode("ascii").splitlines():
        expected, member = line.split("  ", 1)
        need(Path(member).name == member and pin(pkg/member) == expected, "Original package member differs")


def original(job):
    name, a, s, m = NATIVE[job]
    root = RUNS/name
    need(pin(root/"approval.json") == a and pin(root/"submission.json") == s, "Wrong native run receipts")
    ticket = read(root/"submission.json")
    pkg = Path(ticket["argv"][-1]).parent
    need(pkg.is_relative_to(RUNS) and ticket["root"] == str(root) and ticket["state"] == "accepted"
         and ticket["job_id"] == job and ticket["approval_sha256"] == a, "Wrong account or submission")
    check_manifest(pkg, m)
    return root, pkg, ticket


def name_of(ticket):
    return next(s.partition("=")[2] for s in ticket["argv"] if s.startswith("--job-name="))


def control(job, index, ticket):
    selector = job if index is None else f"{job}_{index}"
    result = call(["scontrol", "--oneliner", "show", "job", selector], check=False)
    if result["returncode"]:
        stdout = result["stdout"].strip()
        stderr = result["stderr"].strip()
        missing_element = result["returncode"] == 1 and stdout == f"Job {selector} not found" and not stderr
        legacy_missing = result["returncode"] > 0 and not stdout and re.fullmatch(
            r"(?:scontrol: (?:error: )?)?(?:slurm_load_jobs error: )?Invalid job id(?: specified)?", stderr, re.I)
        need(missing_element or legacy_missing, "Controller lookup failure: " + str(result))
        return [], result
    rows = [dict(token.split("=", 1) for token in line.split() if "=" in token)
            for line in result["stdout"].splitlines() if line.strip()]
    need(rows and all(row.get("ArrayJobId", row.get("JobId")) == job and row.get("JobName") == name_of(ticket)
                      and row["UserId"].split("(")[0] == getpass.getuser() for row in rows), "Controller identity mismatch")
    if index is not None:
        need(len(rows) == 1 and rows[0]["ArrayTaskId"] == str(index), "Controller element mismatch")
    return rows, result


def accounting(job):
    command = call(["sacct", "--local", "--noheader", "--parsable2", "--allocations", "--jobs="+job,
                    "--format=JobID%50,State%32,ExitCode"])
    states = {}
    for line in command["stdout"].splitlines():
        entry, state, exitcode = [field.strip() for field in line.split("|")]
        if entry == job:
            continue
        match = re.fullmatch(re.escape(job)+r"_(\d+)", entry)
        # sacct can compress outstanding elements, which cannot certify any terminal element.
        if re.fullmatch(re.escape(job)+r"_\[[0-9,%:-]+\]", entry):
            continue
        need(match and int(match[1]) not in states, "Unknown/duplicate accounting record")
        states[int(match[1])] = (state.split()[0], exitcode)
    return states


def gate_receipt(root, job):
    name, expected = ("neutral_gate.json", "RUN") if job == NEUT else ("pair_gate.json", "SKIP")
    path = root/name
    gate = read(path)
    content = dict(gate)
    content_hash = content.pop("content_sha256")
    need(sha(packed(content).rstrip(b"\n")) == content_hash and gate["array_id"] == job
         and gate["approval_sha256"] == NATIVE[job][1] and gate["submission_sha256"] == NATIVE[job][2]
         and gate["root"] == str(root) and gate["action"] == expected, "Unbound gate or unexpected verdict")
    if job == SWITCH:
        need(pin(path) == "3b5adceec65af8acd296c0e6d36bc23b23532d5016257d5f7f67c786d118ea92",
             "Wrong original SKIP record")
    return path


def check_failure(root, ticket, idx):
    job = ticket["job_id"]
    need((job == NEUT and idx == 3) or (job == SWITCH and idx in range(5)), "Unapproved index")
    need(not (root/f"case-{idx}").exists() and not (root/f"gate-skip-{idx}.json").exists(),
         "Index already has evidence; inspect original report")
    pattern = next(s.partition("=")[2] for s in ticket["argv"] if s.startswith("--error="))
    log = Path(pattern.replace("%A", job).replace("%a", str(idx)))
    need(log.parent == root, "Unexpected log location")
    evidence = raw(log)
    script = b"neutral_gate.py" if job == NEUT else b"pair_gate.py"
    need(script in evidence and b"fcntl.flock" in evidence and b"[Errno 37] No locks available" in evidence,
         "Expected pre-solver ENOLCK traceback missing")
    return evidence


def requeue(job):
    root, _, ticket = original(job)
    gate_receipt(root, job)
    directory = opdir(root, "native_recovery_20261203")
    if job == NEUT:
        need(not (RETRY/"submission-intent.json").exists(), "Separate case-3 repair already reserved")
    for index in ([3] if job == NEUT else range(5)):
        receipt = directory/f"requeue-{index}.json"
        if receipt.exists():
            print(receipt.name, read(receipt)["response"]["returncode"])
            continue
        states = accounting(job)
        if states.get(index) == ("COMPLETED", "0:0"):
            print(f"{job}_{index} already completed")
            continue
        need(states.get(index) == ("FAILED", "1:0"), "Element is active, missing or differently failed")
        evidence = check_failure(root, ticket, index)
        rows, lookup = control(job, index, ticket)
        if rows:
            need(rows[0]["JobState"] == "FAILED", "Only a controller-confirmed failed element may be requeued")
        # Keep original traceback before Slurm may reopen/truncate per-task stderr.
        publish(directory/f"failure-{index}.json", dict(selector=f"{job}_{index}", log_sha256=sha(evidence),
                trace=evidence.decode("utf8", "replace"), accounting=list(states[index])))
        if not rows:
            publish(receipt, dict(response=dict(returncode=None, reason="controller_record_expired"), lookup=lookup))
            continue
        argv = ["scontrol", "requeue", f"{job}_{index}"]
        publish(directory/f"intent-{index}.json", dict(argv=argv), exclusive=True)
        response = call(argv, check=False)
        publish(receipt, dict(response=response))
        print(json.dumps(response))


def parent_terminal(states, mixed):
    return set(states) == set(range(72)) and all(
        state == (("FAILED","1:0") if mixed and i == 3 else ("COMPLETED","0:0")) for i,state in states.items())


def neutral_api():
    root,pkg,ticket = original(NEUT)
    sys.path.insert(0, str(pkg))
    import study_run as api
    need(api.HERE == pkg, "Study import path mismatch")
    approval = api.verify_approval(root)
    need(api.queue.checked_receipt(root) == ticket, "Original account registry differs")
    gate_receipt(root, NEUT)
    return root,ticket,approval,api


def rearm():
    root,pkg,child = original(CHILD)
    need(parent_terminal(accounting(NEUT), False), "Restore and verify all 72 original element successes first")
    parent,_,_,api = neutral_api()
    report = api.report(parent)
    need(report["status"] == "complete" and report["completed_cases"] == 72, "Native scientific report incomplete")
    rows, _ = control(CHILD, None, child)
    if not rows or any(r["JobState"] != "PENDING" for r in rows):
        print("No pending invalid dependency to re-arm; inspect child status before considering fresh admission.")
        return
    if not any(r.get("Reason") == "DependencyNeverSatisfied" for r in rows):
        print("Pending child already has a valid scheduler path; no change.")
        return
    need(all(r.get("Dependency","").split("(")[0] == "afterok:"+NEUT for r in rows),
         "Unexpected child dependency; original path no longer applicable")
    directory=opdir(root,"native_recovery_20261203")
    cmd=["scontrol","update","JobId="+CHILD,"Dependency=afterok:"+NEUT]
    if (directory/"rearm-response.json").exists():
        print(read(directory/"rearm-response.json"))
        return
    publish(directory/"rearm-intent.json",dict(argv=cmd),exclusive=True)
    result=call(cmd,check=False)
    publish(directory/"rearm-response.json",result)
    print(result)


def fallback_approval(approved, ctx):
    root,ticket,original_approval,api = ctx
    return dict(schema="ti112_neutral_case3_repair_v1",approved=approved,root=str(RETRY),
                original_root=str(root),original_array=NEUT,original_index=3,execution_account="first",
                original_approval_sha256=NATIVE[NEUT][1],original_submission_sha256=NATIVE[NEUT][2],
                gate_sha256=pin(gate_receipt(root,NEUT)),manifest_sha256=pin(HERE/"SHA256SUMS.txt"),
                original_package_manifest_sha256=NATIVE[NEUT][3],portable_sha256={"3":original_approval["portable_sha256"]["3"]},
                corner="tt",max_concurrent_cpus=1,solver_timeout_seconds=3600)


def eligible_fallback(ctx):
    root,ticket,_,_ = ctx
    need(parent_terminal(accounting(NEUT), True), "The 71 original successes and one original pre-solver failure must be terminal")
    gate_receipt(root,NEUT)
    rows, _ = control(NEUT,3,ticket)
    need(not rows or rows[0]["JobState"] == "FAILED","Original case 3 is active")
    attempt=root/"native_recovery_20261203/requeue-3.json"
    if rows:
        need(attempt.is_file(), "Try the addressable same-ID element first")
        result=read(attempt)["response"]["returncode"]
        need(result not in (None,0) or (result==0 and int(rows[0].get("Restarts",0))>0
             and rows[0].get("ExitCode")=="1:0"), "Same-ID attempt may be in flight")
    check_failure(root,ticket,3)
    queue=call(["squeue","--noheader","--user="+getpass.getuser(),"--format=%F|%j|%T"])
    for line in queue["stdout"].splitlines():
        jid,name,state=line.strip().split("|")
        need(not name.startswith("pam4-") or (jid==CHILD and state=="PENDING"),"Other PAM4 work could duplicate repair or exceed CPU cap")


def fallback_cmd(approval_pin):
    return ["sbatch","--parsable","--array=3%1","--nodes=1","--ntasks=1","--cpus-per-task=1",
            "--mem=8G","--time=02:00:00","--partition=adademic","--qos=olympus-academic","--account=all",
            "--no-requeue","--export=ALL","--job-name="+RETRY_NAME,"--comment=neutral-repair:"+approval_pin,
            "--output="+str(RETRY/"repair-%A_%a.out"),"--error="+str(RETRY/"repair-%A_%a.err"),str(HERE/"neutral3.sbatch")]


def ticket_for(response, approval_sha):
    cmd=fallback_cmd(approval_sha)
    m=re.fullmatch(r"([1-9][0-9]*)(?:;[\w.-]+)?",response.get("stdout","").strip())
    need(response.get("argv")==cmd and response["returncode"]==0 and m,"Ambiguous submission; inspect stored response and scheduler before additional action")
    return dict(state="accepted",root=str(RETRY),job_id=m[1],approval_sha256=approval_sha,
                original_array=NEUT,array="3%1",argv=cmd,response=response)


def submit():
    ctx=neutral_api()
    approval=read(RETRY/"approval.json")
    need(approval==fallback_approval(True,ctx),"Approve the bound one-case template first")
    pin_a=pin(RETRY/"approval.json")
    response_file=RETRY/"scheduler-response.json"
    if response_file.is_file():
        ticket=ticket_for(read(response_file),pin_a)
    else:
        eligible_fallback(ctx)
        args=fallback_cmd(pin_a)
        os.environ["PAM4_NATIVE_REPAIR_PACKAGE"] = str(HERE)
        publish(RETRY/"submission-intent.json",dict(argv=args,approval_sha256=pin_a),exclusive=True)
        result=call(args,check=False)
        publish(response_file,result)
        ticket=ticket_for(result,pin_a)
    publish(RETRY/"submission.json",ticket)
    print(json.dumps(ticket))


def repair_inputs(wait=False):
    ctx=neutral_api()
    approval=read(RETRY/"approval.json")
    need(approval==fallback_approval(True,ctx),"Mismatched repair approval")
    if wait:
        for _ in range(90):
            if (RETRY/"submission.json").is_file():
                break
            time.sleep(1)
    ticket=ticket_for(read(RETRY/"scheduler-response.json"),pin(RETRY/"approval.json"))
    need(ticket==read(RETRY/"submission.json") and ticket["job_id"]!=NEUT,"Mismatched repair submission")
    return ctx, approval,ticket


def finish_measurement(api,ticket,approval):
    directory,facts,status=api.case.evidence(RETRY,3,ticket,approval)
    if not (directory/"raw_cleanup_complete.json").is_file():
        if not (directory/"phase_receipt.json").is_file():
            api.case.analyze(directory,facts,status)
        api.case.verify_sample_path(api.read(directory/"measurements.json")["rows"],facts)
        api.grid.case.retire(directory,facts,status)
    phase,measures=api.grid.case.checked(directory,facts,status)
    api.case.verify_sample_path(measures["rows"],facts)
    return directory,phase,measures


@contextmanager
def recovery_lock(api,root,index):
    # Retry only acquisition: the simulator and measurement code run exactly once.
    with ExitStack() as stack:
        for attempt in range(5):
            try:
                stack.enter_context(api.parent.case_lock(root,index))
                break
            except OSError as exc:
                if exc.errno != errno.ENOLCK or attempt == 4:
                    raise
                time.sleep(2**attempt)
        yield


def run_case(recover):
    (original_root,_,_,api), approval,ticket=repair_inputs(wait=not recover)
    need(not (original_root/"case-3").exists(),"Original case already started; do not duplicate")
    if not recover:
        job=api.lane_job(ticket,3)
        need(os.environ["SLURM_JOB_NAME"]==RETRY_NAME,"Unexpected allocation job name")
    with recovery_lock(api,RETRY,3):
        if not (RETRY/"case-3").exists():
            need(not recover,"No existing measurement for recovery")
            api.case.execute(RETRY,3,job,ticket,approval)
        finish_measurement(api,ticket,approval)


def merge():
    (root,old_ticket,_,api), approval,ticket=repair_inputs()
    need(parent_terminal(accounting(NEUT),True) and accounting(ticket["job_id"])=={3:("COMPLETED","0:0")},
         "Mixed recovery lacks both original and replacement accounting")
    report=api.report(root)
    need(report["status"]=="in_progress" and report["completed_cases"]==71 and report["skipped_cases"]==0
         and report["cases"][3]["state"]=="not_run" and all(c["state"]=="measured" for c in report["cases"] if c["case_index"]!=3),
         "Original 71-case report not intact")
    source_hash=sha(packed(report))
    directory,phase,measures=finish_measurement(api,ticket,approval)
    rows=[api.with_handoff_residual(row) for row in measures["rows"]]
    case=report["cases"][3]
    case.update(state="measured",array_id=phase["array_id"],job_id=phase["job_id"],
                portable_sha256=phase["portable_sha256"],stage_case_pass=phase["stage_case_pass"],checks=measures["checks"],
                clock_train=measures["clock_train"],rows=rows,worst_by_node=api.worst_by_node(rows),
                slice_counts=phase["scoring"]["counts"],slice_gate=phase["scoring"]["gate"],codes=phase["scoring"]["codes"],
                phase_sha256=pin(directory/"phase_receipt.json"),measurements_sha256=phase["measurements_sha256"],
                retirement_sha256=pin(directory/"retirement_receipt.json"),repair_approval_sha256=pin(RETRY/"approval.json"),
                repair_submission_sha256=pin(RETRY/"submission.json"))
    planned={c["case_index"]:c["design"] for c in report["cases"]}
    passed={c["case_index"]:c["stage_case_pass"] for c in report["cases"]}
    groups=[dict(g,diagnostic_only=False,study_stage="B") for g in api.grid.groups(planned,passed)]
    winners=[g["hardware_group"] for g in groups if g["stage_group_pass"]]
    report.update(status="complete",completed_cases=72,hardware_groups=groups,passing_hardware_groups=winners,
                  stage_frontend_pass=bool(winners),accepted_arrays={"A":NEUT,"repair_3":ticket["job_id"]})
    publish(RETRY/"merged_neutral_report.json",report)
    evidence=dict(schema="ti112_neutral_71_plus_1_v1",original_array=NEUT,repair_array=ticket["job_id"],
                  original_completed_cases=71,original_failed_index=3,original_report_canonical_sha256=source_hash,
                  native_report_sha256=pin(RETRY/"merged_neutral_report.json"),repair_approval_sha256=pin(RETRY/"approval.json"),
                  repair_submission_sha256=pin(RETRY/"submission.json"),phase_sha256=case["phase_sha256"])
    publish(RETRY/"merged_neutral_receipt.json",evidence)
    print(json.dumps(evidence))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("command",choices=("requeue-neutral","requeue-switch","rearm","fallback-approve",
                                     "fallback-submit","fallback-run","fallback-recover","merge"))
    cmd=p.parse_args().command
    if cmd.startswith("requeue-"):
        requeue(NEUT if cmd=="requeue-neutral" else SWITCH)
    elif cmd=="rearm":
        rearm()
    elif cmd=="fallback-approve":
        ctx=neutral_api()
        eligible_fallback(ctx)
        opdir(RUNS,RETRY.name)
        expected=fallback_approval(False,ctx)
        if (RETRY/"approval.json").is_file():
            need(read(RETRY/"approval.json") in (expected,dict(expected,approved=True)), "Conflicting repair approval")
        else:
            publish(RETRY/"approval.json",expected)
        print(RETRY/"approval.json")
    elif cmd=="fallback-submit":
        submit()
    elif cmd=="merge":
        merge()
    else:
        run_case(recover=cmd=="fallback-recover")


if __name__=="__main__":
    main()

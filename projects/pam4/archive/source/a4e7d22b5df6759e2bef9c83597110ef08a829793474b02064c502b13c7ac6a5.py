"""Verify, execute and collect a 72-case matched TT study on its approved account."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import subprocess

import pair_gate
import study_case as case
import submit_study as queue
from study_case import design, digest, need, parent, read, grid


HERE = Path(__file__).resolve().parent
FILES = {"AUTHORIZATION.json","DEPENDENCIES.md","HANDOFF_zh_TW.md","study.sbatch","study_design.py",
         "study_case.py","study_run.py","submit_study.py","compare_study.py","test_study_design.py",
         "test_submit_study.py","prior_pins.json","pair_gate.py","test_pair_gate.py"}


def verify(deep=True):
    seen = set()
    for line in case.MANIFEST.read_text(encoding="ascii").splitlines():
        expected, name = line.split("  ", 1)
        need(name in FILES and name not in seen and digest(HERE / name) == expected, "Changed package: " + name)
        seen.add(name)
    need(seen == FILES, "Incomplete TT study manifest")
    auth = read(case.AUTH)
    for key, value in dict(schema=case.SCHEMA, execution_account=queue.ACCOUNT, stage=queue.STAGE, corner="tt",
                           diagnostic_only=(case.STAGE == "A"), full_secondary_loading=True, maximum_solver_runs=72,
                           prior_input_count=2535, control_array="794080",
                           predecessor_manifest_sha256=queue.PARENT_SEAL,
                           maximum_concurrent_cpus=6, cpus_per_task=1, gib_per_task=8, minutes_per_task=120,
                           solver_timeout_seconds=3600, qos="olympus-academic",
                           parent_rc_manifest_sha256=case.RC_MANIFEST,
                           parent_rc_authorization_sha256=case.RC_AUTH).items():
        need(type(auth.get(key)) is type(value) and auth[key] == value, "Wrong authorization field: " + key)
    pins = auth["portable_sha256"]
    need(set(pins) == {str(i) for i in range(72)} and len(set(pins.values())) == 72
         and all(re.fullmatch(r"[0-9a-f]{64}", pin) for pin in pins.values()), "Invalid 72-case inventory")
    controls = auth["controls"]
    need(queue.ACCOUNT == case.ACCOUNT and queue.STAGE == case.STAGE and set(controls) == set(pins)
         and re.fullmatch(r"[0-9a-f]{64}", auth["control_report_sha256"]), "Wrong native control inventory")
    if deep:
        ctrl = Path(os.environ.get("PAM4_CONTROL_REPORT", HERE.parent/(design.RC_NAME+"_RESULTS")/"rc_report.json"))
        need(digest(ctrl) == auth["control_report_sha256"] == design.CONTROL_REPORT, "Changed RC8 measurements")
        measured = read(ctrl)
        need(measured["status"] == "complete" and measured["accepted_arrays"] == {"A":"794080"}, "Wrong control")
        native = {c["case_index"]:c for c in measured["cases"]}
        prior = design.prior_input_hashes()
        need(len(prior) == auth["prior_input_count"] and not prior.intersection(pins.values()),
             "Missing previous inputs or duplicate diagnostic deck")
        parent.historical_winner(parent.HERE)
        for i in range(72):
            spec = design.case_spec(i)
            control = controls[str(i)]
            need(type(control["control_case_index"]) is int and control["control_case_index"] == spec["control_case_index"]
                 and control["control_sha256"] == case.control_pin(spec)
                 and all(re.fullmatch(r"[0-9a-f]{64}", control[k])
                         for k in ("control_phase_sha256", "control_measurements_sha256")),
                 "Invalid measured control mapping")
            source = native[control["control_case_index"]]
            need(source["portable_sha256"] == control["control_sha256"] and
                 source["phase_sha256"] == control["control_phase_sha256"] and
                 source["measurements_sha256"] == control["control_measurements_sha256"], "Measured RC8 evidence differs")
            case.bound_input(i, pins[str(i)])
    return pins


def approval_record(root, approved, deep=True):
    owner, home = queue.io.local_identity()
    need(root == queue.validate_root(root, home), "Wrong TT study run directory")
    identity = queue.account_fields(owner, home)
    return dict(schema=case.SCHEMA, approved=approved, root=str(root), cases=72,
                stage=queue.STAGE, **identity,
                source_phase_sha256=parent.PHASE_SHA, source_slice_sha256=parent.SLICE_SHA,
                max_concurrent_cpus=6, manifest_sha256=digest(case.MANIFEST),
                authorization_sha256=digest(case.AUTH), portable_sha256=verify(deep=deep))


def verify_approval(root, deep=False):
    expected = approval_record(root, True, deep)
    need(read(root/"approval.json") == expected, "Approval differs from this stage, account, run or its inputs")
    return expected


def lane_job(ticket, index):
    job = os.environ.get("SLURM_JOB_ID", "")
    need(job.isdecimal() and ticket["state"] == "accepted"
         and os.environ.get("SLURM_ARRAY_JOB_ID") == ticket["job_id"]
         and os.environ.get("SLURM_ARRAY_TASK_ID") == str(index)
         and os.environ.get("SLURM_CPUS_PER_TASK") == "1", "Wrong array, task or CPU allocation")
    return job


def read_recovery(record,ticket,index):
    element=f"{ticket['job_id']}_{index}"
    argv=["sacct","--local","-X","-n","-P","-j",element,"--format=JobID,State,ExitCode"]
    lines=record["stdout"].strip().splitlines()
    if record["argv"]!=argv or record["returncode"]!=0 or record["stderr"].strip() or len(lines)!=1:
        return False
    row=lines[0].split("|")
    return len(row)==3 and row[0]==element and row[1] in {"FAILED","NODE_FAIL","TIMEOUT","COMPLETED","OUT_OF_MEMORY"} and bool(re.fullmatch(r"[0-9]+:[0-9]+",row[2]))


def skipped(root,index,ticket,decision,job=None,recover=False):
    need(not pair_gate.eligible(decision,index) and not (root/f"case-{index}").exists(), "Conflicting case or gate")
    path = root/f"gate-skip-{index}.json"
    binding = dict(state="skipped",case_index=index,array_id=ticket["job_id"],gate_receipt_sha256=digest(root/pair_gate.RECEIPT),
                   approval_sha256=ticket["approval_sha256"],submission_sha256=digest(root/"submission.json"))
    if job is not None:
        pair_gate.publish(path,dict(binding,job_id=job))
    elif recover and not path.exists():
        element=f"{ticket['job_id']}_{index}"
        argv=["sacct","--local","-X","-n","-P","-j",element,"--format=JobID,State,ExitCode"]
        reply=subprocess.run(argv,text=True,capture_output=True,check=False)
        proof=dict(argv=argv,stdout=reply.stdout,stderr=reply.stderr,returncode=reply.returncode)
        need(read_recovery(proof,ticket,index),"Cannot confirm the original terminal array element")
        pair_gate.publish(path,dict(binding,job_id=None,sacct=proof))
    need(path.resolve(strict=True)==path, "Redirected skip evidence")
    value = read(path)
    need(all(value[k]==v for k,v in binding.items()),"Unbound skipped slot")
    if value["job_id"] is None:
        need(read_recovery(value["sacct"],ticket,index),"Invalid skip recovery")
    else:
        need(isinstance(value["job_id"],str) and value["job_id"].isdecimal(),"Unbound skip job")
    return dict(value,skip_receipt_sha256=digest(path))


def run(root, index, recover=False):
    case.check_index(index)
    approval = verify_approval(root)
    ticket = queue.checked_receipt(root, wait_seconds=0 if recover else 90)
    need(ticket["approval_sha256"] == digest(root/"approval.json"), "Wrong accepted authorization")
    job = None if recover else lane_job(ticket, index)
    decision = pair_gate.decision(root, ticket)
    need(decision["action"] in ("RUN", "SKIP"), "Unrecognized predecessor verdict")
    directory = root / f"case-{index}"
    if not pair_gate.eligible(decision,index):
        return skipped(root, index, ticket, decision, job, recover=recover)
    with pair_gate.lane_lock(root,index):
        need(not (root/f"gate-skip-{index}.json").exists(), "Conflicting skip receipt")
        if not directory.exists():
            need(not recover, "No existing solver results to recover")
            case.execute(root, index, job, ticket, approval)
        directory, facts, status = case.evidence(root, index, ticket, approval)
        if not (directory/"raw_cleanup_complete.json").is_file():
            if not (directory/"phase_receipt.json").is_file():
                case.analyze(directory, facts, status)
            case.verify_sample_path(read(directory/"measurements.json")["rows"], facts)
            grid.case.retire(directory, facts, status)
        phase, measured = grid.case.checked(directory, facts, status)
        case.verify_sample_path(measured["rows"], facts)
    return dict(case_index=index, array_id=phase["array_id"], state="measured", study_stage=case.STAGE,
                execution_account=case.ACCOUNT, diagnostic_only=(case.STAGE == "A"),
                stage_case_pass=phase["stage_case_pass"], phase_sha256=digest(directory/"phase_receipt.json"),
                stage_frontend_pass=None, full_112gs_adc_pass=None)


POINTS = ("source_at_master", "bus_at_master", "primary_hold_at_master",
          "source_at_low", "bus_at_low", "primary_hold_at_low", "handoff_at_low",
          "source_at_main", "bus_at_main", "primary_hold_at_main", "handoff_at_main")
ERRORS = ("target_error_lsb", "cm_error_mV")


def observation(row, point, field):
    value = row[point]
    if value is None:
        return None
    error = value[field]
    need(type(error) in (float, int) and math.isfinite(error), "Invalid voltage measurement")
    return error


def worst_by_node(rows):
    peaks = {}
    for point in POINTS:
        peaks[point] = {}
        for field in ERRORS:
            valid = [(row["conversion"], value) for row in rows
                     if (value := observation(row, point, field)) is not None]
            if not valid:
                peaks[point][field] = dict(measured_slots=0, conversion=None, signed_error=None)
            else:
                slot, worst = max(valid, key=lambda item: abs(item[1]))
                peaks[point][field] = dict(measured_slots=len(valid), conversion=slot, signed_error=worst)
    return peaks


def with_handoff_residual(row):
    residual = {}
    for edge in ("low", "main"):
        handoff = observation(row, "handoff_at_" + edge, "target_error_lsb")
        hold = observation(row, "primary_hold_at_" + edge, "target_error_lsb")
        residual[edge] = None if handoff is None or hold is None else handoff - hold
    return dict(row, handoff_minus_primary_hold_lsb=residual)


def report(root):
    approval = verify_approval(root)
    ticket = None
    mirror = root / "submission.json"
    if mirror.is_file():
        ticket = queue.checked_receipt(root)
        need(ticket["approval_sha256"] == digest(root/"approval.json"), "Unbound TT study receipt")
    decision = pair_gate.decision(root, ticket, readonly=True) if ticket else None
    skip_count = 0
    auth = read(case.AUTH)
    diagnostic = case.STAGE == "A"
    cases, passed, planned = [], {}, {}
    for i in range(72):
        spec = design.case_spec(i)
        planned[i] = spec
        entry = dict(stage="A", local_index=i, case_index=i, design=spec, diagnostic_only=diagnostic,
                     study_stage=case.STAGE, execution_account=case.ACCOUNT,
                     control_stage=spec["control_stage"], control_local_index=spec["control_local_index"],
                     control_global_index=spec["control_case_index"], **auth["controls"][str(i)])
        directory = root / f"case-{i}"
        if (root/f"gate-skip-{i}.json").is_file():
            need(ticket is not None and decision is not None, "Skipped case without accepted gate")
            entry.update(skipped(root, i, ticket, decision))
            skip_count += 1
        elif (directory/"raw_cleanup_complete.json").is_file():
            need(ticket is not None, "Completed diagnostic case without accepted submission")
            need(decision is not None and pair_gate.eligible(decision,i), "Completed case without valid physical gate")
            directory, facts, status = case.evidence(root, i, ticket, approval)
            phase, measures = grid.case.checked(directory, facts, status)
            case.verify_sample_path(measures["rows"], facts)
            passed[i] = phase["stage_case_pass"]
            rows = [with_handoff_residual(row) for row in measures["rows"]]
            entry.update(state="measured", array_id=phase["array_id"], job_id=phase["job_id"],
                         portable_sha256=phase["portable_sha256"],
                         stage_case_pass=passed[i], checks=measures["checks"], clock_train=measures["clock_train"],
                         rows=rows, worst_by_node=worst_by_node(rows), slice_counts=phase["scoring"]["counts"],
                         slice_gate=phase["scoring"]["gate"], codes=phase["scoring"]["codes"],
                         bits=phase["scoring"]["raw_decisions"], common_modes=phase["scoring"]["common_mode_records"],
                         phase_sha256=digest(directory/"phase_receipt.json"), measurements_sha256=phase["measurements_sha256"],
                         retirement_sha256=digest(directory/"retirement_receipt.json"))
        else:
            if directory.exists():
                need(decision is not None and pair_gate.eligible(decision,i), "Unbound case directory")
            entry["state"] = "incomplete" if directory.exists() else "not_run"
        cases.append(entry)
    groups = [dict(group, diagnostic_only=diagnostic, study_stage=case.STAGE)
              for group in grid.groups(planned, passed)]
    matches = [g["hardware_group"] for g in groups if g["stage_group_pass"]]
    complete = len(passed) + skip_count == 72
    winners = [] if diagnostic else matches
    frontend = None if diagnostic or skip_count == 72 else (True if winners else (False if complete else None))
    return dict(schema=case.SCHEMA, stage="A", study_stage=case.STAGE, execution_account=case.ACCOUNT,
                diagnostic_only=diagnostic, status="skipped" if skip_count == 72 else ("complete" if complete else "in_progress"),
                skipped_cases=skip_count, predecessor_gate=decision,
                gate_receipt_sha256=digest(root/pair_gate.RECEIPT) if decision is not None else None,
                accepted_arrays={"A": ticket["job_id"]} if ticket else {}, planned_cases=72,
                completed_cases=len(passed), hardware_groups=groups, control_array=auth["control_array"],
                control_report_sha256=auth["control_report_sha256"],
                submission_sha256=digest(mirror) if ticket else None,
                parent_array_id=ticket.get("parent_array_id") if ticket else None,
                dependency=ticket.get("dependency") if ticket else None,
                parent_manifest_sha256=ticket.get("parent_manifest_sha256") if ticket else None,
                predecessor_root=ticket.get("predecessor_root") if ticket else None,
                completed_predecessor=bool(ticket and ticket.get("terminal_command")),
                terminal_command_sha256=(queue.sha256(ticket["terminal_command"]["stdout"].encode()).hexdigest()
                                         if ticket and ticket.get("terminal_command") else None),
                diagnostic_groups_meeting_original_gates=matches if diagnostic else [], passing_hardware_groups=winners,
                stage_frontend_pass=frontend, full_112gs_adc_pass=None,
                approval_sha256=digest(root/"approval.json"), manifest_sha256=approval["manifest_sha256"],
                authorization_sha256=approval["authorization_sha256"], cases=cases)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    sub.add_parser("verify")
    for name in ("approval-template", "run", "recover", "report", "gate"):
        parser = sub.add_parser(name)
        parser.add_argument("--root", type=Path, required=True)
        if name in ("run", "recover"):
            parser.add_argument("--index", type=int, choices=range(72), required=True)
    args = cli.parse_args()
    if args.command == "verify":
        value = verify()
    else:
        root = args.root.absolute()
        if args.command == "approval-template":
            value = approval_record(root, False)
            parent.stack()[2].write_record(root/"approval.json", value)
        elif args.command == "gate":
            verify_approval(root)
            value = pair_gate.decision(root, queue.checked_receipt(root))
        elif args.command == "report":
            value = report(root)
        else:
            value = run(root, args.index, recover=args.command == "recover")
    print(json.dumps(value, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()

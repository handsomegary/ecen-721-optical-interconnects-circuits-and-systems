"""Verify, approve, execute and report the two full-load TT arrays."""
import argparse
import json
import os
from pathlib import Path
import re

import grid_case as case
import grid_design
import grid_submit
from grid_case import digest, need, parent, read


HERE = Path(__file__).resolve().parent
FILES = {"AUTHORIZATION.json", "DEPENDENCIES.md", "HANDOFF_zh_TW.md", "grid.sbatch",
         "grid_case.py", "grid_run.py", "grid_design.py", "grid_submit.py",
         "test_grid_run.py", "test_grid_design.py", "test_grid_submit.py"}
STAGES = ("A", "B")
CASES_PER_STAGE = 108
HISTORIES = ("plateau", "alternate", "multilevel")


def verify(deep=True):
    manifest = {}
    for line in case.MANIFEST.read_text(encoding="ascii").splitlines():
        pin, name = line.split("  ", 1)
        need(name in FILES and name not in manifest and digest(HERE/name) == pin, "Changed grid file: "+name)
        manifest[name] = pin
    need(manifest.keys() == FILES, "Incomplete grid package")
    auth = read(case.AUTH)
    need(auth["schema"] == case.SCHEMA and auth["execution_account"] == "first" and auth["corner"] == "tt"
         and auth["maximum_solver_runs"] == 216 and auth["maximum_concurrent_cpus"] == 6
         and auth["cpus_per_task"] == 1 and auth["minutes_per_task"] == 120 and auth["solver_timeout_seconds"] == 3600
         and auth["qos"] == "olympus-academic", "Grid authorization limits differ")
    pins = auth["portable_sha256"]
    need(set(pins) == {str(i) for i in range(216)} and len(set(pins.values())) == 216
         and all(re.fullmatch(r"[0-9a-f]{64}", pin) for pin in pins.values()), "Invalid or repeated grid input pins")
    if deep:
        parent.historical_winner(parent.HERE)
        for i in range(216):
            case.bound_input(i, pins[str(i)])
    return pins


def approval_record(root, approved, deep=True):
    owner, home = grid_submit.io.local_identity()
    need(root == root.resolve(strict=True) and root.is_dir() and root.name.startswith(grid_submit.PREFIX)
         and root.parent == home/"ecen720_28nm"/"runs", "Use an independent first-account long-grid run root")
    return dict(schema=case.SCHEMA, approved=approved, root=str(root),
                first_account_fingerprint=parent.first_account(owner, home), stages={"A":108, "B":108},
                first_account_admission_sha256=parent.FIRST_ADMISSION, source_phase_sha256=parent.PHASE_SHA,
                source_slice_sha256=parent.SLICE_SHA, max_concurrent_cpus=6, manifest_sha256=digest(case.MANIFEST),
                authorization_sha256=digest(case.AUTH), portable_sha256=verify(deep=deep))


def verify_approval(root, deep=False):
    expected = approval_record(root, True, deep)
    need(read(root/"approval.json") == expected, "Grid approval differs from first account or authorized inputs")
    return expected


def lane_job(stage, local, ticket):
    job = os.environ.get("SLURM_JOB_ID", "")
    need(job.isdecimal() and ticket["state"] == "accepted" and ticket["stage"] == stage
         and os.environ.get("SLURM_ARRAY_JOB_ID") == ticket["job_id"]
         and os.environ.get("SLURM_ARRAY_TASK_ID") == str(local) and os.environ.get("SLURM_CPUS_PER_TASK") == "1",
         "Wrong grid array, lane or CPU allocation")
    return job


def run(root, stage, local, recover=False):
    index = case.global_index(stage, local)
    approval = verify_approval(root)
    ticket = grid_submit.checked_receipt(root, stage, wait_seconds=0 if recover else 90)
    need(ticket["approval_sha256"] == digest(root/"approval.json"), "Wrong admission approval")
    job = None if recover else lane_job(stage, local, ticket)
    directory = root/f"case-{index}"
    with parent.case_lock(root, index):
        if not directory.exists():
            need(not recover, "No existing solver results to recover")
            case.execute(root, stage, local, job, ticket, approval)
        directory, facts, status = case.evidence(root, stage, local, ticket, approval)
        if not (directory/"raw_cleanup_complete.json").is_file():
            if not (directory/"phase_receipt.json").is_file():
                case.analyze(directory, facts, status)
            case.retire(directory, facts, status)
        phase, _ = case.checked(directory, facts, status)
    return dict(stage=stage, local_index=local, case_index=index, array_id=phase["array_id"], state="measured",
                stage_case_pass=phase["stage_case_pass"], phase_sha256=digest(directory/"phase_receipt.json"),
                full_112gs_adc_pass=None)


def groups(planned, completed):
    result = []
    names = set()
    keys = sorted(planned)
    for offset in range(0, len(keys), 3):
        triple = keys[offset:offset+3]
        need(len(triple) == 3 and triple == list(range(triple[0], triple[0]+3)) and triple[0] % 3 == 0,
             "Incomplete planned history triple")
        specs = [planned[i] for i in triple]
        label = specs[0]["hardware_group"]
        need(label not in names and all(s["hardware_group"] == label for s in specs)
             and tuple(s["stimulus"] for s in specs) == HISTORIES, "Inconsistent hardware or history labels")
        names.add(label)
        complete = all(i in completed for i in triple)
        result.append(dict(stage=specs[0]["stage"], hardware_group=label, histories=dict(zip(HISTORIES,triple)),
                           complete=complete, stage_group_pass=all(completed[i] for i in triple) if complete else None))
    return result


def report(root, stage=None):
    need(stage is None or stage in STAGES, "Unknown report stage")
    approval = verify_approval(root)
    output, passed, planned, job_ids = [], {}, {}, {}
    for current in (STAGES if stage is None else [stage]):
        ticket = None
        receipt_path = root/f"submission-{current}.json"
        if receipt_path.exists() and read(receipt_path)["state"] == "accepted":
            ticket = grid_submit.checked_receipt(root, current)
            need(ticket["approval_sha256"] == digest(root/"approval.json"), "Unbound accepted grid receipt")
            job_ids[current] = ticket["job_id"]
        for local in range(CASES_PER_STAGE):
            i = case.global_index(current, local)
            spec = grid_design.case_spec(i)
            planned[i] = spec
            directory = root/f"case-{i}"
            row = dict(stage=current, local_index=local, case_index=i, design=spec)
            if (directory/"raw_cleanup_complete.json").is_file():
                need(ticket is not None, "Completed physical case without accepted array")
                directory, facts, status = case.evidence(root, current, local, ticket, approval)
                phase, measured = case.checked(directory, facts, status)
                passed[i] = phase["stage_case_pass"]
                row.update(state="measured", job_id=phase["job_id"], array_id=phase["array_id"], stage_case_pass=passed[i],
                           checks=measured["checks"], rows=measured["rows"], clock_train=measured["clock_train"],
                           slice_counts=phase["scoring"]["counts"], slice_gate=phase["scoring"]["gate"],
                           codes=phase["scoring"]["codes"], phase_sha256=digest(directory/"phase_receipt.json"),
                           measurements_sha256=phase["measurements_sha256"],
                           retirement_sha256=digest(directory/"retirement_receipt.json"))
            else:
                row["state"] = "incomplete" if directory.exists() else "not_run"
            output.append(row)
    hardware = groups(planned, passed)
    winners = [g["hardware_group"] for g in hardware if g["stage_group_pass"]]
    complete = len(passed) == len(planned)
    return dict(schema=case.SCHEMA, stage=stage or "both", status="complete" if complete else "in_progress",
                accepted_arrays=job_ids, planned_cases=len(planned), completed_cases=len(passed),
                hardware_groups=hardware, passing_hardware_groups=winners,
                stage_frontend_pass=True if winners else (False if complete else None), full_112gs_adc_pass=None,
                approval_sha256=digest(root/"approval.json"), authorization_sha256=approval["authorization_sha256"],
                manifest_sha256=approval["manifest_sha256"], cases=output)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cmds = cli.add_subparsers(dest="command", required=True)
    cmds.add_parser("verify")
    for name in ("approval-template", "run", "recover", "report"):
        sub = cmds.add_parser(name)
        sub.add_argument("--root", type=Path, required=True)
        if name in ("run", "recover", "report"):
            sub.add_argument("--stage", choices=STAGES, required=name != "report")
        if name in ("run", "recover"):
            sub.add_argument("--index", type=int, choices=range(CASES_PER_STAGE), required=True)
    args = cli.parse_args()
    if args.command == "verify":
        value = verify()
    else:
        root = args.root.resolve(strict=True)
        if args.command == "approval-template":
            value = approval_record(root, False)
            parent.stack()[2].write_record(root/"approval.json", value)
        elif args.command == "report":
            value = report(root, args.stage)
        else:
            value = run(root, args.stage, args.index, recover=args.command == "recover")
    print(json.dumps(value, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()


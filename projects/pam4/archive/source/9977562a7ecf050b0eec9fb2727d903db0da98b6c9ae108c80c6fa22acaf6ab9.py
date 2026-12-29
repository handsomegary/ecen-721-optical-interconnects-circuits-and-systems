"""Verify, approve, run, recover and report the second-account full-load TT study."""
import argparse
import json
from pathlib import Path
import re

import acquisition_case as case
import acquisition_submit as queue
from acquisition_case import design, drive, digest, need, parent, read, sampler


HERE = Path(__file__).resolve().parent
FILES = {"AUTHORIZATION.json", "DEPENDENCIES.md", "HANDOFF_zh_TW.md", "acquisition.sbatch",
         "acquisition_design.py", "acquisition_case.py", "acquisition_run.py", "acquisition_submit.py",
         "compare_acquisition.py", "test_compare_acquisition.py", "test_acquisition_design.py", "test_acquisition_run.py",
         "test_acquisition_submit.py", "prior_pins.json"}


def verify(deep=True):
    seen = set()
    for line in case.MANIFEST.read_text(encoding="ascii").splitlines():
        expected, name = line.split("  ", 1)
        need(name in FILES and name not in seen and digest(HERE / name) == expected, "Changed package: " + name)
        seen.add(name)
    need(seen == FILES, "Incomplete primary acquisition manifest")
    auth = read(case.AUTH)
    for key, value in dict(schema=case.SCHEMA, stage=case.EXPERIMENT_STAGE, control_array="793925",
                           execution_account="second", corner="tt", maximum_solver_runs=72, prior_input_count=1023,
                           maximum_concurrent_cpus=6, cpus_per_task=1, gib_per_task=8, minutes_per_task=120,
                           solver_timeout_seconds=3600, qos="olympus-academic",
                           full_secondary_loading=True, parent_primary_manifest_sha256=case.PRIMARY_MANIFEST,
                           parent_primary_authorization_sha256=case.PRIMARY_AUTH).items():
        need(type(auth.get(key)) is type(value) and auth[key] == value, "Wrong authorization field: " + key)
    pins = auth["portable_sha256"]
    need(set(pins) == {str(i) for i in range(72)} and len(set(pins.values())) == 72
         and all(re.fullmatch(r"[0-9a-f]{64}", pin) for pin in pins.values()), "Invalid 72-case inventory")
    predecessor = auth["predecessor_portable_sha256"]
    need(re.fullmatch(r"[0-9a-f]{64}", auth["predecessor_manifest_sha256"])
         and set(predecessor) == set(pins) and len(set(predecessor.values())) == 72
         and all(re.fullmatch(r"[0-9a-f]{64}", pin) for pin in predecessor.values())
         and set(pins.values()).isdisjoint(predecessor.values()), "Invalid or overlapping phase inputs")
    if deep:
        prior = design.prior_input_hashes()
        need(len(prior) == auth["prior_input_count"] and not prior.intersection(pins.values()), "Input overlaps a previous run")
        parent.historical_winner(parent.HERE)
        for i in range(72):
            case.bound_input(i, pins[str(i)])
    return pins


def approval_record(root, approved, deep=True):
    owner, home = queue.io.local_identity()
    need(root == queue.validate_root(root, home), "Wrong primary acquisition run directory")
    fingerprint = queue.second_account(owner, home)
    return dict(schema=case.SCHEMA, stage=case.EXPERIMENT_STAGE, approved=approved, root=str(root), cases=72,
                second_account_fingerprint=fingerprint, second_account_proof_sha256=queue.SECOND_APPROVAL_SHA,
                source_phase_sha256=parent.PHASE_SHA, source_slice_sha256=parent.SLICE_SHA,
                max_concurrent_cpus=6, manifest_sha256=digest(case.MANIFEST),
                authorization_sha256=digest(case.AUTH), portable_sha256=verify(deep=deep))


def verify_approval(root, deep=False):
    expected = approval_record(root, True, deep)
    need(read(root/"approval.json") == expected, "Approval differs from this second-account run or its inputs")
    return expected


def run(root, index, recover=False):
    case.check_index(index)
    approval = verify_approval(root)
    ticket = queue.checked_receipt(root, wait_seconds=0 if recover else 90)
    need(ticket["approval_sha256"] == digest(root/"approval.json"), "Wrong accepted authorization")
    job = None if recover else drive.lane_job(ticket, index)
    directory = root / f"case-{index}"
    with parent.case_lock(root, index):
        if not directory.exists():
            need(not recover, "No existing solver results to recover")
            case.execute(root, index, job, ticket, approval)
        directory, facts, status = case.evidence(root, index, ticket, approval)
        if not (directory/"raw_cleanup_complete.json").is_file():
            if not (directory/"phase_receipt.json").is_file():
                case.analyze(directory, facts, status)
            case.verify_command_output(read(directory/"measurements.json"), facts["settings"], facts["wave"])
            sampler.case.retire(directory, facts, status)
        phase, _ = sampler.case.checked(directory, facts, status)
    sensitivity = design.case_spec(index)["timing_sensitivity_only"]
    return dict(case_index=index, timing_sensitivity_only=sensitivity, timing_eligible=not sensitivity,
                experiment_stage=case.EXPERIMENT_STAGE, array_id=phase["array_id"], state="measured",
                stage_case_pass=phase["stage_case_pass"], phase_sha256=digest(directory/"phase_receipt.json"),
                full_112gs_adc_pass=None)


def report(root):
    approval = verify_approval(root)
    ticket = None
    mirror = root / "submission.json"
    if mirror.is_file():
        ticket = queue.checked_receipt(root)
        need(ticket["approval_sha256"] == digest(root/"approval.json"), "Unbound primary acquisition receipt")
    cases, passed, planned = [], {}, {}
    for i in range(72):
        spec = design.case_spec(i)
        planned[i] = spec
        entry = dict(stage="A", experiment_stage=case.EXPERIMENT_STAGE, local_index=i, case_index=i, design=spec,
                     control_stage=spec["control_stage"], control_local_index=spec["control_local_index"],
                     control_global_index=spec["control_case_index"], control_sha256=case.control_pin(spec),
                     timing_sensitivity_only=spec["timing_sensitivity_only"], timing_eligible=not spec["timing_sensitivity_only"])
        directory = root / f"case-{i}"
        if (directory/"raw_cleanup_complete.json").is_file():
            need(ticket is not None, "Completed physical case without accepted submission")
            directory, facts, status = case.evidence(root, i, ticket, approval)
            phase, measures = sampler.case.checked(directory, facts, status)
            passed[i] = phase["stage_case_pass"]
            rows = [drive.with_handoff_residual(row) for row in measures["rows"]]
            entry.update(state="measured", array_id=phase["array_id"], job_id=phase["job_id"],
                         portable_sha256=phase["portable_sha256"], control_sha256=facts["settings"]["control_sha256"],
                         stage_case_pass=passed[i], checks=measures["checks"], clock_train=measures["clock_train"],
                         command_clock_train=measures["command_clock_train"],
                         rows=rows, worst_by_node=sampler.worst_by_node(rows), slice_counts=phase["scoring"]["counts"],
                         slice_gate=phase["scoring"]["gate"], codes=phase["scoring"]["codes"],
                         phase_sha256=digest(directory/"phase_receipt.json"), measurements_sha256=phase["measurements_sha256"],
                         retirement_sha256=digest(directory/"retirement_receipt.json"))
        else:
            entry["state"] = "incomplete" if directory.exists() else "not_run"
        cases.append(entry)
    hardware = sampler.groups(planned, passed)
    for group in hardware:
        indices = list(group["histories"].values())
        sensitivity_only = planned[indices[0]]["timing_sensitivity_only"]
        need(all(planned[i]["timing_sensitivity_only"] is sensitivity_only for i in indices),
             "Inconsistent timing eligibility across matched histories")
        group["timing_sensitivity_only"] = sensitivity_only
        group["timing_eligible"] = not sensitivity_only
    winners = [group["hardware_group"] for group in hardware if group["timing_eligible"] and group["stage_group_pass"]]
    complete = len(passed) == 72
    return dict(schema=case.SCHEMA, stage="A", experiment_stage=case.EXPERIMENT_STAGE, status="complete" if complete else "in_progress",
                accepted_arrays={"A": ticket["job_id"]} if ticket else {}, planned_cases=72,
                completed_cases=len(passed), hardware_groups=hardware, passing_hardware_groups=winners,
                stage_frontend_pass=True if winners else (False if complete else None), full_112gs_adc_pass=None,
                approval_sha256=digest(root/"approval.json"), manifest_sha256=approval["manifest_sha256"],
                authorization_sha256=approval["authorization_sha256"], cases=cases)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    sub.add_parser("verify")
    for name in ("approval-template", "run", "recover", "report"):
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
        elif args.command == "report":
            value = report(root)
        else:
            value = run(root, args.index, recover=args.command == "recover")
    print(json.dumps(value, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()

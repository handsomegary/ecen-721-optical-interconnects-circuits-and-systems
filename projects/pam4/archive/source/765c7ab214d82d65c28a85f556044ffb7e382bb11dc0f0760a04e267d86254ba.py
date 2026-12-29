"""Verify, execute and collect a 6-case matched TT study on its approved account."""
import argparse
import json
import math
import os
from pathlib import Path
import re

from contextlib import contextmanager

import study_case as case
import submit_study as queue
from study_case import design, digest, need, parent, read, grid


HERE = Path(__file__).resolve().parent
import history_metrics
REQUIRED_FILES = {"readsplit_patch.py","step_patch.py","test_step_patch.py","loadreturn_patch.py","loadreturn_read.py","test_loadreturn.py","history_metrics.py","history_vectors.json","test_history_metrics.py","bridge_patch.py","test_bridge_patch.py","cell_patch.py","test_cell_patch.py","bridge_direct.py","test_bridge_direct.py","bridge_direct.json","center_patch.py","test_center_patch.py","bit_patch.py","test_bit_patch.py","ff_input.py","test_ff_input.py","test_release_guard.py","bridge_direct.py","bridge_direct.json","test_bridge_direct.py","DESIGN_zh_TW.md","SUMMARY_zh_TW.md","release_witness.py","test_release_witness.py","AUTHORIZATION.json", "DEPENDENCIES.md", "HANDOFF_zh_TW.md", "study.sbatch",
                  "study_design.py", "study_case.py", "study_run.py", "submit_study.py",
                  "compare_study.py", "test_study_design.py", "test_submit_study.py",
                  "DESIGN_zh_TW.md", "test_study_run.py", "test_compare_study.py",
                  "control_evidence.json", "prior_pins.json", "zero_patch.py","SUMMARY_zh_TW.md"}


def control_report_path():
    default = HERE.parent / (design.TG_NAME + "_RESULTS") / "collect_852260" / "study_report.json"
    return Path(os.environ.get("PAM4_CONTROL_REPORT", default))


def verify(deep=True):
    seen = set()
    for line in case.MANIFEST.read_text(encoding="ascii").splitlines():
        expected, name = line.split("  ", 1)
        path = HERE / name
        need(name not in seen and Path(name).name == name and not name.startswith(".")
             and path.resolve(strict=True) == path and path.is_file() and digest(path) == expected,
             "Changed package: " + name)
        seen.add(name)
    files = {p.name for p in HERE.iterdir() if p.is_file() and p != case.MANIFEST}
    need(REQUIRED_FILES <= seen and seen == files, "Incomplete TT study manifest")
    need(digest(HERE/"history_vectors.json")==history_metrics.PIN,"Modified history vectors")
    auth = read(case.AUTH)
    for key, value in dict(schema=case.SCHEMA, execution_account=queue.ACCOUNT, stage=queue.STAGE, corner="tt",
                           diagnostic_only=(case.STAGE == "A"), full_secondary_loading=True, maximum_solver_runs=queue.CASES,
                           speedup_source="20261216T0045_ti112_speedup_user_decision.md", speedup_source_sha256="2ac5d6b6aee739ceab5c7679dd0e742adaea271f1e40254013172cb97d683702",
                           control_indices=list(design.CONTROL_IDS), intervention_bank=0, active_bank_clocked_tg_units=0,active_bank_clocked_pmos_units=2,active_bank_parked_nmos_units=0,active_bank_pmos_replica_units=2,
                           hold_dummy_nmos_units=2,hold_dummy_nmos_width_nm=1500,hold_dummy_nmos_gate=design.HOLD_GATE,
                           fir_taps=list(design.FIR_TAPS),fir_ui_s=design.FIR_UI,fir_base_array="855931",fir_base_pins=design.FIR_BASE_PINS,
                           decision_base_array="855954",decision_base_pins=design.DECISION_BASE_PINS,
                           center_base_array="856046",center_base_pins=design.CENTER_BASE_PINS,
                           coarse_base_array="856102",coarse_base_pins=design.COARSE_BASE_PINS,single_base_array=design.SINGLE_BASE_ARRAY,single_base_pins=design.SINGLE_BASE_PINS,retx2_base_array="856592",retx2_base_pins=design.RETX2_BASE_PINS,bridge_fF=design.BRIDGE_FF,bridge_connection=design.BRIDGE_CONNECTION,drive_limit_mV=design.DRIVE_LIMIT_MV,extra_hold_fF=design.EXTRA_HOLD_FF,fir_scale=design.FIR_SCALE,
                           quiet_pins=design.QUIET_PINS,quiet_array="855607",driven_array="855405",absent_array="854329",
                           active_bank_parked_tg_units=0, active_bank_replica_units=0,
                           absent_pins=design.ABSENT_PINS,driven_pins=design.DRIVEN_PINS,prior_input_count=design.PRIOR_INPUT_COUNT, cross44_base_array="857044",cross44_base_pins=design.CROSS_PINS,tap_move=1/64,tapshift_base_pins=design.fan.PINS,localreset_base_pins=design.fan.LOCAL,bitfork_base_pins=design.fan.BITFORK,**design.fan.spec(design.MODES[0]), matched_1p2_pins=design.MATCHED_PINS, matched_1p2_array=design.MATCHED_ARRAY, history_vectors_sha256=history_metrics.PIN, control_array="852260", target_fixture_sha256=design.EVIDENCE_SHA,
                           study_mode="PADWIRE", qin_pmos_nm=design.QIN_PMOS_NM,reference_array=design.CONTROL_ARRAY,reference_pins=design.REFERENCE_PINS, delayed_bank=4, open_delay_ps=1.5, input_unilateral=design.UNILATERAL, unilateral_gain=design.U_GAIN, unilateral_bank=design.U_BANK, primary_tg_parallel=3,track_assist_ohm=design.TRACK_OHM,buffer_differential_gain=design.GAIN,shunt_ohm=design.SHUNT_OHM,cross_replica_units=3, study_modes=list(design.MODES), control_cases=6, reference_span_scale=design.SPAN_SCALE,
                           reference_hi_V=design.REF_HI, reference_lo_V=design.REF_LO,
                           reference_common_V=design.REF_CM, actual_reference_span_V=design.REF_HI-design.REF_LO,
                           request_source="20261221T0700_ti112_user_continue_after_lane0.md", request_source_sha256="4c2e911f95901cf55f60ac93427fb3ca0eae3265c57e03dcdc2001280293296d",
                           predecessor_comparison_sha256=design.PAIRED_SHA,
                           control_report_sha256=design.CONTROL_REPORT,
                           maximum_concurrent_cpus=6, cpus_per_task=1, gib_per_task=8, minutes_per_task=180,
                           solver_timeout_seconds=9000, qos="olympus-academic",
                           parent_rc_manifest_sha256=case.RC_MANIFEST,
                           parent_rc_authorization_sha256=case.RC_AUTH,
                           parent_tg_manifest_sha256=design.TG_MANIFEST,
                           parent_tg_authorization_sha256=design.TG_AUTH, **design.precharge_spec()).items():
        need(type(auth.get(key)) is type(value) and auth[key] == value, "Wrong authorization field: " + key)
    pins = auth["portable_sha256"]
    need(set(pins) == {str(i) for i in range(queue.CASES)} and len(set(pins.values())) == queue.CASES
         and all(re.fullmatch(r"[0-9a-f]{64}", pin) for pin in pins.values()), "Invalid 6-case inventory")
    controls = auth["controls"]
    need(queue.ACCOUNT == case.ACCOUNT and queue.STAGE == case.STAGE and set(controls) == set(pins)
         and re.fullmatch(r"[0-9a-f]{64}", auth["control_report_sha256"]), "Wrong native control inventory")
    if deep:
        report = control_report_path().resolve(strict=True)
        paired = Path(os.environ.get("PAM4_TG_COMPARISON", report.with_name("paired_comparison.json")))
        need(digest(report) == design.CONTROL_REPORT and digest(paired) == design.PAIRED_SHA,
             "Measured 852260 TG report or comparison differs")
        controls_from_report = design.verify_evidence(report, paired)
        prior = design.prior_input_hashes()
        need(len(prior) == auth["prior_input_count"] and not prior.intersection(pins.values()),
             "Missing previous inputs or duplicate diagnostic deck")
        parent.historical_winner(parent.HERE)
        for i in range(queue.CASES):
            spec = design.case_spec(i)
            control = controls[str(i)]
            native = controls_from_report[str(spec["control_case_index"])]
            need(all(control[k] == native[field] for k,field in (
                 ("control_phase_sha256","phase_sha256"),("control_measurements_sha256","measurements_sha256"),
                 ("control_sha256","portable_sha256"))), "Control receipt differs from the native report")
            need(type(control["control_case_index"]) is int and control["control_case_index"] == spec["control_case_index"]
                 and control["control_sha256"] == case.control_pin(spec)
                 and all(re.fullmatch(r"[0-9a-f]{64}", control[k])
                         for k in ("control_phase_sha256", "control_measurements_sha256")),
                 "Invalid measured control mapping")
            cdir = report.parent / f"case-{spec['control_case_index']}"
            need(digest(cdir/"phase_receipt.json") == control["control_phase_sha256"]
                 and digest(cdir/"measurements.json") == control["control_measurements_sha256"],
                 "TG control native phase or measurements differ")
            case.bound_input(i, pins[str(i)])
    return pins


def approval_record(root, approved, deep=True):
    owner, home = queue.io.local_identity()
    need(root == queue.validate_root(root, home), "Wrong TT study run directory")
    identity = queue.account_fields(owner, home)
    return dict(schema=case.SCHEMA, approved=approved, root=str(root), cases=queue.CASES,
                stage=queue.STAGE, **identity,
                source_phase_sha256=parent.PHASE_SHA, source_slice_sha256=parent.SLICE_SHA,
                max_concurrent_cpus=6, predecessor_report_sha256=design.CONTROL_REPORT,
                predecessor_comparison_sha256=design.PAIRED_SHA,
                manifest_sha256=digest(case.MANIFEST),
                authorization_sha256=digest(case.AUTH), portable_sha256=verify(deep=deep))


def approval_template(root):
    expected = approval_record(root, False)
    path = root / "approval.json"
    need(path.resolve() == path, "Redirected approval template")
    if path.exists():
        existing = read(path)
        need(path.resolve(strict=True) == path and type(existing.get("approved")) is bool
             and existing == dict(expected, approved=existing["approved"]),
             "Existing approval differs; preserve and reconcile its original identity")
        return existing
    parent.stack()[2].atomic_new(path, expected)
    return expected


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


@contextmanager
def case_lock(root, index):
    # One owner per index, independent of the other lanes and the NFS lock service.
    lock = root / ("cml-loadreturn-analyzing-" + str(index))
    lock.mkdir()
    try:
        yield
    finally:
        lock.rmdir()


def verify_measurements(measured, facts, phase):
    case.verify_gap(measured["bank4_rise"], facts["wave"], facts["settings"])
    case.release_witness.verify(measured["rows"], facts["wave"], facts["settings"])
    case.verify_measurement_paths(measured, facts, phase)
    case.verify_raw_readback(measured["rows"], phase["scoring"]["raw_decisions"], facts["wave"])


def run(root, index, recover=False):
    case.check_index(index)
    approval = verify_approval(root)
    ticket = queue.checked_receipt(root, wait_seconds=0 if recover else 90)
    need(ticket["approval_sha256"] == digest(root/"approval.json"), "Wrong accepted authorization")
    job = None if recover else lane_job(ticket, index)
    directory = root / f"case-{index}"
    with case_lock(root, index):
        if not directory.exists():
            need(not recover, "No existing solver results to recover")
            case.execute(root, index, job, ticket, approval)
        directory, facts, status = case.evidence(root, index, ticket, approval)
        if not (directory/"raw_cleanup_complete.json").is_file():
            if not (directory/"phase_receipt.json").is_file():
                case.analyze(directory, facts, status)
            phase = read(directory/"phase_receipt.json")
            measured = read(directory/"measurements.json")
            verify_measurements(measured, facts, phase)
            grid.case.retire(directory, facts, status)
        phase, measured = grid.case.checked(directory, facts, status)
        verify_measurements(measured, facts, phase)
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
    auth = read(case.AUTH)
    diagnostic = case.STAGE == "A"
    cases, passed, planned = [], {}, {}
    for i in range(queue.CASES):
        spec = design.case_spec(i)
        planned[i] = spec
        entry = dict(stage="A", local_index=i, case_index=i, design=spec, diagnostic_only=diagnostic,
                     study_stage=case.STAGE, execution_account=case.ACCOUNT,
                     control_stage=spec["control_stage"], control_local_index=spec["control_local_index"],
                     control_global_index=spec["control_case_index"], **auth["controls"][str(i)])
        directory = root / f"case-{i}"
        if (directory/"raw_cleanup_complete.json").is_file():
            need(ticket is not None, "Completed diagnostic case without accepted submission")
            directory, facts, status = case.evidence(root, i, ticket, approval)
            phase, measures = grid.case.checked(directory, facts, status)
            verify_measurements(measures, facts, phase)
            passed[i] = phase["stage_case_pass"]
            rows = [with_handoff_residual(row) for row in measures["rows"]]
            entry.update(state="measured", array_id=phase["array_id"], job_id=phase["job_id"],
                         portable_sha256=phase["portable_sha256"],
                         stage_case_pass=passed[i], checks=measures["checks"], clock_train=measures["clock_train"],
                         assist_clock_train=measures["assist_clock_train"],
                         rows=rows, worst_by_node=worst_by_node(rows), slice_counts=phase["scoring"]["counts"],
                         slice_gate=phase["scoring"]["gate"], codes=phase["scoring"]["codes"],
                         raw_decisions=phase["scoring"]["raw_decisions"],
                         phase_sha256=digest(directory/"phase_receipt.json"), measurements_sha256=phase["measurements_sha256"],
                         retirement_sha256=digest(directory/"retirement_receipt.json"))
        else:
            entry["state"] = "incomplete" if directory.exists() else "not_run"
        cases.append(entry)
    groups = [dict(group, diagnostic_only=diagnostic, study_stage=case.STAGE)
              for group in grid.groups(planned, passed)]
    matches = [g["hardware_group"] for g in groups if g["stage_group_pass"]]
    complete = len(passed) == queue.CASES
    winners = [] if diagnostic else matches
    frontend = None if diagnostic else (True if winners else (False if complete else None))
    return dict(schema=case.SCHEMA, stage="A", study_stage=case.STAGE, execution_account=case.ACCOUNT,
                diagnostic_only=diagnostic, status="complete" if complete else "in_progress",
                accepted_arrays={"A": ticket["job_id"]} if ticket else {}, planned_cases=queue.CASES,
                completed_cases=len(passed), hardware_groups=groups, control_array=auth["control_array"],
                control_report_sha256=auth["control_report_sha256"],
                predecessor_comparison_sha256=design.PAIRED_SHA,
                submission_sha256=digest(mirror) if ticket else None,
                parent_array_id=ticket.get("parent_array_id") if ticket else None,
                dependency=ticket.get("dependency") if ticket else None,
                parent_manifest_sha256=ticket.get("parent_manifest_sha256") if ticket else None,
                predecessor_root=ticket.get("predecessor_root") if ticket else None,
                diagnostic_groups_meeting_original_gates=matches if diagnostic else [], passing_hardware_groups=winners,
                stage_frontend_pass=frontend, full_112gs_adc_pass=None,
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
            parser.add_argument("--index", type=int, choices=range(queue.CASES), required=True)
    args = cli.parse_args()
    if args.command == "verify":
        value = verify()
    else:
        root = args.root.absolute()
        if args.command == "approval-template":
            value = approval_template(root)
        elif args.command == "report":
            value = report(root)
        else:
            value = run(root, args.index, recover=args.command == "recover")
    print(json.dumps(value, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()

"""Join original and retry receipts on the native account and compare all three ISO modes."""
import argparse
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import re
import tempfile


HERE = Path(__file__).resolve().parent
ORIGINAL = range(10)
RETRY = range(10, 72)
ALL = range(72)
OLD_RAW = range(10, 16)
PROOFS = {"phase_sha256": "phase_receipt.json", "measurements_sha256": "measurements.json",
          "retirement_sha256": "retirement_receipt.json", "cleanup_sha256": "raw_cleanup_complete.json"}
RAW_CANDIDATES = ("raw/logFile", "raw/tranResponse.tran.tran", "bench.scs.tranResponse.srf")
SCHEMA = "pam4_ti112_iso_retry_acct1_tt_20261201"


def need(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as f:
        result = sha256()
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def checked_path(path):
    need(path.absolute() == path.resolve(strict=True) and path.is_file(), "Unexpected evidence path: " + str(path))
    return path


def comparator(directory):
    path = directory / "compare_iso.py"
    need(digest(checked_path(path)) == "560ba5c3975e8382b32278d7dc51c5321c7c530a414e17c1a73d974bc057b63b",
         "Wrong original ISO comparator")
    spec = importlib.util.spec_from_file_location("_iso_retry_compare_native", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bytes_for(value):
    return (json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False) + "\n").encode("ascii")


def pick_cases(native_report, retry_report, q, cmp):
    old, new = native_report, retry_report
    native_id = q["original_array_id"]
    retry_id = new["accepted_arrays"].get("A")
    need(native_id == "800087" and old["accepted_arrays"] == {"A": native_id}
         and new["accepted_arrays"] == {"A": retry_id} and isinstance(retry_id, str)
         and re.fullmatch(r"[1-9][0-9]*", retry_id) and retry_id not in (native_id, "794080"),
         "Invalid native or retry array")
    for packet in (old, new):
        need(packet["stage"] == "A" and packet["diagnostic_only"] is True
             and packet["stage_frontend_pass"] is None and packet["full_112gs_adc_pass"] is None
             and packet["approval_sha256"] == q["original_approval_sha256"], "Unbound plan or inappropriate pass")
    need(old["status"] == "in_progress" and old["planned_cases"] == 72 and old["completed_cases"] == 10
         and old["manifest_sha256"] == q["original_manifest_sha256"]
         and old["authorization_sha256"] == q["original_authorization_sha256"], "Changed original report")
    need(new["schema"] == SCHEMA and new["original_array_id"] == native_id
         and new["status"] == "complete" and new["planned_cases"] == new["completed_cases"] == 62
         and all(new[k] == q[k] for k in ("original_manifest_sha256", "original_approval_sha256",
                                          "original_submission_sha256")), "Invalid retry scope or original lineage")
    old_cases = cmp.indexed(old["cases"], "case_index", ALL)
    new_cases = cmp.indexed(new["cases"], "case_index", RETRY)
    need({i for i, c in old_cases.items() if c["state"] == "measured"} == set(ORIGINAL),
         "Preserved original completed set differs")
    cases = []
    for i in ALL:
        row = old_cases[i] if i in ORIGINAL else new_cases[i]
        cmp.validate_case(row, native_id if i in ORIGINAL else retry_id)
        cases.append(row)
    need(len({str(c["job_id"]) for c in cases}) == len(cases), "Repeated Slurm task job ID")
    return cases, retry_id


def bind_case(path, row, approval_pin, submission_pin, archive_pins):
    pins = {key: digest(checked_path(path / filename)) for key, filename in PROOFS.items()}
    need(all(row[k] == pins[k] for k in ("phase_sha256", "measurements_sha256", "retirement_sha256"))
         and (archive_pins is None or pins == archive_pins), "Native case proofs differ from the report or export")
    phase = read(path / PROOFS["phase_sha256"])
    cleanup = read(path / PROOFS["cleanup_sha256"])
    retire = read(path / PROOFS["retirement_sha256"])["output_sha256"]
    need(phase["case_index"] == phase["array_task_id"] == row["case_index"]
         and phase["array_id"] == row["array_id"] and phase["job_id"] == row["job_id"]
         and phase["approval_sha256"] == approval_pin and phase["submission_sha256"] == submission_pin
         and phase["portable_sha256"] == row["portable_sha256"]
         and phase["measurements_sha256"] == retire["measurements.json"] == pins["measurements_sha256"]
         and retire["phase_receipt.json"] == pins["phase_sha256"]
         and cleanup["retirement_sha256"] == pins["retirement_sha256"], "Broken case proof linkage")
    return pins


def compare(cases, native, plan, cmp):
    controls = cmp.indexed(native["cases"], "case_index", ALL)
    arms = {}
    for row in cases:
        key = str(row["case_index"])
        pin = plan["controls"][key]
        mode = pin["isolation_mode"]
        need(mode == row["design"]["isolation_mode"] and row["portable_sha256"] == plan["portable_sha256"][key],
             "Case differs from the original physical input or isolation mode")
        control = controls[pin["control_case_index"]]
        cmp.validate_case(control, "794080")
        cmp.validate_pair(row, control, pin)
        group = arms.setdefault(control["case_index"], {"native": control})
        need(mode not in group, "Duplicate isolation mode in matched control")
        group[mode] = row
    expected = {i for i, row in controls.items() if row["design"]["bypass_tau_ps"] == 4}
    need(set(arms) == expected and len(expected) == 24 and all(set(g) == set(cmp.ARMS) for g in arms.values()),
         "Incomplete inventory of native controls and three modes")
    matched, families = [], {}
    for i in sorted(arms):
        entry = cmp.matched_set({mode: arms[i][mode] for mode in cmp.ARMS})
        entry["array_ids"] = {mode: arms[i][mode]["array_id"] for mode in cmp.ARMS}
        entry["task_job_ids"] = {mode: arms[i][mode]["job_id"] for mode in cmp.ARMS}
        matched.append(entry)
        families.setdefault(entry["family"], []).append(entry)
    summaries = [cmp.group_summary(items) for items in families.values()]
    slots = sum(len(item["slots"]) for item in matched)
    need(len(summaries) == 8 and slots == 288, "Incomplete history, family or aperture coverage")
    law = {arm: sum(slot["apertures"][edge]["cml_input_law_observed"][arm] is True
                    for item in matched for slot in item["slots"] for edge in ("master", *cmp.EDGES))
           for arm in cmp.MODES}
    return dict(schema=SCHEMA + "_paired", control_report_sha256=cmp.CONTROL_SHA, tested_hardware_families=8,
                tested_ideal_configurations=24, distinct_controls=24, matched_sets=24, four_arm_slots=slots,
                trial_to_native_slot_comparisons=slots * 3, diagnostic_only=True, cases=matched, groups=summaries,
                native_cml_input_provenance="inferred from direct wiring to measured primary hold",
                ideal_law_observations_by_mode=law, complete_ideal_law_coverage=all(n == slots*3 for n in law.values()),
                stage_frontend_pass=None, full_112gs_adc_pass=None)


def old_raw_entry(original_root, case, q, proofs):
    """Only enumerate original waveform files whose same-input replacement has been verified."""
    i = case["case_index"]
    need(i in OLD_RAW, "Outside the legacy RAW cleanup scope")
    directory = original_root / f"case-{i}"
    replacement = dict(array_id=case["array_id"], job_id=case["job_id"], portable_sha256=case["portable_sha256"],
                       **proofs)
    try:
        facts_path = checked_path(directory / "case.json")
        facts = read(facts_path)
        need(facts["case_index"] == facts["array_task_id"] == i and facts["array_id"] == q["original_array_id"]
             and facts["submission_sha256"] == q["original_submission_sha256"]
             and facts["approval_sha256"] == q["original_approval_sha256"]
             and facts["portable_sha256"] == q["portable_sha256"][str(i)] == replacement["portable_sha256"],
             "Old solver case has no matching original input and receipt")
        files = []
        for relative_name in RAW_CANDIDATES:
            path = directory / relative_name
            if path.is_symlink() or path.exists():
                checked_path(path)
                files.append(dict(path=relative_name, bytes=path.stat().st_size, sha256=digest(path)))
        return dict(case_index=i, replacement=replacement, original_case_sha256=digest(facts_path),
                    eligible=bool(files), files=files, reason=None if files else "No matching legacy RAW remains")
    except (OSError, ValueError, KeyError) as exc:
        return dict(case_index=i, replacement=replacement, eligible=False, files=[], reason=str(exc))


def persist(directory, name, data):
    """Permit repeat publication of identical results and never truncate an existing report."""
    path = directory / name
    if path.exists():
        need(checked_path(path).read_bytes() == data, "Output differs from existing " + name)
        return
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            temp.unlink()
            raise
    try:
        try:
            os.link(temp, path)
        except FileExistsError:
            need(checked_path(path).read_bytes() == data, "Conflicting simultaneous publication")
    finally:
        temp.unlink()


def run(original_root, retry_root, control_path, output_dir):
    import retry_run as retry
    original = retry.original
    q = read(HERE / "AUTHORIZATION.json")
    need(original_root.absolute() == original_root.resolve(strict=True)
         and retry_root.absolute() == retry_root.resolve(strict=True)
         and original_root != retry_root and original_root.name == q["original_root_basename"],
         "Expected distinct original and retry run directories")
    cmp = comparator(original.HERE)
    native_bytes = checked_path(control_path).read_bytes()
    need(sha256(native_bytes).hexdigest() == q["control_report_sha256"] == cmp.CONTROL_SHA, "Wrong 794080 report")
    native = json.loads(native_bytes)
    need(native["status"] == "complete" and native["accepted_arrays"] == {"A": "794080"}, "Invalid control lineage")
    old, new = original.report(original_root), retry.report(retry_root)
    actual = {k: digest(checked_path(path)) for k, path in (
        ("original_approval_sha256", original_root / "approval.json"),
        ("original_submission_sha256", original_root / "submission.json"),
        ("original_manifest_sha256", original.HERE / "SHA256SUMS.txt"),
        ("original_authorization_sha256", original.HERE / "AUTHORIZATION.json"))}
    need(all(q[k] == v for k, v in actual.items()), "Wrong original native sources")
    sealed = {k: digest(checked_path(path)) for k, path in (
        ("approval_sha256", retry_root / "approval.json"), ("submission_sha256", retry_root / "submission.json"),
        ("retry_binding_sha256", retry_root / "retry_binding.json"), ("manifest_sha256", HERE / "SHA256SUMS.txt"),
        ("authorization_sha256", HERE / "AUTHORIZATION.json"))}
    need(all(new[k] == v for k, v in sealed.items()), "Wrong retry report provenance")
    plan = read(original.HERE / "AUTHORIZATION.json")
    need(old["schema"] == plan["schema"] and all(q[field] == {str(i): plan[field][str(i)] for i in RETRY}
         for field in ("portable_sha256", "controls")), "Changed original ISO inputs or controls")
    cases, retry_id = pick_cases(old, new, q, cmp)
    proof_rows = {}
    for c in cases:
        i = c["case_index"]
        root, receipt = (original_root, q["original_submission_sha256"]) if i in ORIGINAL else (retry_root, sealed["submission_sha256"])
        proof_rows[i] = bind_case(root / f"case-{i}", c, q["original_approval_sha256"], receipt,
                                  q["original_exported_evidence"].get(str(i)))
    paired = compare(cases, native, plan, cmp)
    names = original.grid.groups({c["case_index"]: c["design"] for c in cases},
                                 {c["case_index"]: c["stage_case_pass"] for c in cases})
    observed = {g["hardware_groups"][a]: g["observed_original_group_gates"][a] for g in paired["groups"] for a in cmp.MODES}
    need(len(names) == len(observed) == 24 and all(g["complete"] and g["stage_group_pass"] is observed[g["hardware_group"]]
         for g in names), "Hardware grouping differs from original gates")
    ids = dict(original=q["original_array_id"], retry=retry_id)
    merged = dict(schema=SCHEMA + "_merged", stage="A", diagnostic_only=True, status="complete", planned_cases=72,
                  completed_cases=72, accepted_arrays=ids, original_indices=list(ORIGINAL), retry_indices=list(RETRY),
                  canonical_approval_sha256=q["original_approval_sha256"], original_root=str(original_root),
                  retry_root=str(retry_root), original_sources=actual, retry_sources=sealed,
                  control_report_sha256=cmp.CONTROL_SHA, hardware_groups=[dict(g, diagnostic_only=True) for g in names],
                  diagnostic_groups_meeting_original_gates=sorted(k for k, v in observed.items() if v),
                  passing_hardware_groups=[], stage_frontend_pass=None, full_112gs_adc_pass=None, cases=cases)
    merged_bytes = bytes_for(merged)
    merged_pin = sha256(merged_bytes).hexdigest()
    paired.update(accepted_arrays=ids, merged_report_sha256=merged_pin)
    paired_bytes = bytes_for(paired)
    cleanup = dict(schema=SCHEMA + "_legacy_raw_eligibility", original_root=str(original_root), retry_root=str(retry_root),
                   accepted_arrays=ids, merged_report_sha256=merged_pin, paired_comparison_sha256=sha256(paired_bytes).hexdigest(),
                   cases=[old_raw_entry(original_root, cases[i], q, proof_rows[i]) for i in OLD_RAW])
    directory = output_dir.absolute()
    directory.mkdir(parents=True, exist_ok=True)
    need(directory == directory.resolve(strict=True), "Redirected result destination")
    for name, data in (("merged_report.json", merged_bytes), ("paired_comparison.json", paired_bytes),
                       ("old_raw_eligibility.json", bytes_for(cleanup))):
        persist(directory, name, data)
    return dict(accepted_arrays=ids, cases=72, paired_slots=864, merged_sha256=merged_pin,
                cleanup_eligible=[x["case_index"] for x in cleanup["cases"] if x["eligible"]])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for flag in ("original-root", "retry-root", "control-report", "output-dir"):
        cli.add_argument("--" + flag, required=True, type=Path)
    args = cli.parse_args()
    print(json.dumps(run(args.original_root, args.retry_root, args.control_report, args.output_dir), indent=2))

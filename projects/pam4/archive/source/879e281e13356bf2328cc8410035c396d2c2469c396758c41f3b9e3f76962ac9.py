"""Compare the matched physical and ideal peaking results using retained TT measurements."""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
from statistics import median
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
OUTPUTS = HERE.parent
PARENT = "PAM4_TI112_SHUNT_PEAKING_ACCT1_TT_20261207"
OLD = "PAM4_TI112_SETTLING_ACCT2_TT_20261202_RESULTS"
HISTORIES = ("plateau", "alternate", "multilevel")
CHECKS = {"edges_pass", "source_target_pass", "handoff_diff_pass", "handoff_cm_pass",
          "primary_clock_train", "original_slice_code_gates"}
ARTIFACTS = ("case.json", "measurements.json", "phase_receipt.json", "retirement_receipt.json",
             "raw_cleanup_complete.json", "run_status.json")
HEX = re.compile(r"[0-9a-f]{64}")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def verify_manifest(root, expected, names):
    manifest = root / "SHA256SUMS.txt"
    require(HEX.fullmatch(expected) and digest(manifest) == expected, "Wrong manifest fingerprint")
    members = {}
    for line in manifest.read_text(encoding="ascii").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64}) [ *](?:\./)?(.+)", line)
        require(match, "Invalid SHA-256 record")
        pin, name = match.groups()
        require(name in names and name not in members, "Unexpected or repeated manifest member")
        path = root / name
        require(path.resolve(strict=True).relative_to(root.resolve()).as_posix() == name
                and digest(path) == pin, "Changed or redirected member: " + name)
        members[name] = pin
    require(set(members) == set(names), "Incomplete manifest")
    return members


def verify_inputs(outputs):
    verify_manifest(HERE, digest(HERE / "SHA256SUMS.txt"),
                    {"qualify.py","test_qualify.py","AUTHORIZATION.json","HANDOFF_zh_TW.md"})
    auth = read(HERE / "AUTHORIZATION.json")
    require(auth["array"] == "828131" and auth["solver_runs"] == 0, "Unexpected audit authorization")
    parent = outputs / PARENT
    manifest_names = {p.name for p in parent.iterdir() if p.is_file() and p.name != "SHA256SUMS.txt"}
    verify_manifest(parent, auth["parent_manifest"], manifest_names)
    require(digest(parent / "AUTHORIZATION.json") == auth["parent_auth"], "Changed authorization")
    for name, pin in auth["old_inputs"].items():
        require(digest(outputs / OLD / name) == pin, "Wrong historical result")
    control = outputs / "PAM4_TI112_RC_DEGEN_TT_20261128_RESULTS" / "rc_report.json"
    require(digest(control) == auth["control_report"], "Wrong historical native control")
    require(read(outputs / OLD / "study_report.json")["accepted_arrays"] == {"A": "808028"},
            "Wrong ideal peaking predecessor")
    return auth, parent, control


def validate_case(root, case, pins, auth):
    i = case["case_index"]
    label = f"case-{i}"
    path = root / label
    phase = read(path / "phase_receipt.json")
    measure = read(path / "measurements.json")
    cleanup = read(path / "raw_cleanup_complete.json")
    facts = read(path / "case.json")
    status = read(path / "run_status.json")
    retired = read(path / "retirement_receipt.json")["output_sha256"]
    for field, file in (("phase_sha256", "phase_receipt.json"), ("measurements_sha256", "measurements.json"),
                        ("retirement_sha256", "retirement_receipt.json")):
        require(case[field] == pins[label + "/" + file], "Case evidence hash mismatch")
    require(case["state"] == "measured" and cleanup["retirement_sha256"] == case["retirement_sha256"]
            and cleanup["bytes_retired"] > 0 and status["status"] == "spectre_completed"
            and status["exit_code"] == 0, "Incomplete measured case")
    require(all(retired[name] == pins[label + "/" + name] for name in
                ("case.json", "run_status.json", "measurements.json", "phase_receipt.json")), "Retired output differs")
    require(phase["array_id"] == facts["array_id"] == case["array_id"] == auth["array"]
            and phase["case_index"] == facts["case_index"] == i
            and phase["submission_sha256"] == facts["submission_sha256"] == auth["submission"]
            and phase["approval_sha256"] == facts["approval_sha256"] == auth["approval"]
            and phase["portable_sha256"] == facts["portable_sha256"] == case["portable_sha256"]
            and phase["measurements_sha256"] == case["measurements_sha256"]
            and phase["job_id"] == case["job_id"] == status["slurm_job_id"], "Wrong measured run identity")
    gates = measure["checks"]
    require(len(measure["rows"]) == len(case["rows"]) == 12
            and all(all(row.get(k) == v for k,v in source.items()) for row,source in zip(case["rows"],measure["rows"])),
            "Reported apertures differ from retained case measurements")
    require(set(gates) == CHECKS and all(type(v) is bool for v in gates.values()) and gates == case["checks"]
            and phase["scoring"]["gate"] == case["slice_gate"] and phase["scoring"]["codes"] == case["codes"]
            and gates["original_slice_code_gates"] is phase["scoring"]["gate"]["passed"]
            and all(gates.values()) is case["stage_case_pass"] is phase["stage_case_pass"]
            is measure["stage_case_pass"], "Changed original gates")


def pair_index(report, paired):
    lookup = {c["case_index"]: c["design"] for c in report["cases"]}
    result = {}
    for row in paired["cases"]:
        spec = lookup[row["case"]]
        for slot in row["slots"]:
            key = (spec["degeneration_ohm"], spec["parallel_cells"], spec["hold_fF"],
                   row["history"], slot["conversion"], row["mode"])
            require(key not in result and row["history"] == spec["stimulus"], "Duplicate or mismatched trial")
            result[key] = slot
    require(len(result) == 864, "Incomplete paired slots")
    return result


def signed(slot, edge, side):
    node = slot["edges"][edge]["nodes"]["handoff"][side]
    if node is None:
        return None
    v = node["target_error_lsb"]
    require(type(v) in (int, float) and math.isfinite(v), "Nonfinite measured aperture")
    return v


def summarize(values):
    joint = [r for r in values if r["jointly_available"]]
    effects = {}
    for field in ("ideal_rc8_reduction_lsb", "loaded_rc4_reduction_lsb"):
        xs = [r[field] for r in joint]
        effects[field] = dict(available_in_study=sum(r[field] is not None for r in values),
                              joint_denominator=len(xs), median=median(xs) if xs else None,
                              improved=sum(v > 0 for v in xs),
                              within_one_lsb_change=sum(abs(v) < 1 for v in xs),
                              reduction_at_least_one=sum(v >= 1 for v in xs),
                              regression_at_least_one=sum(v <= -1 for v in xs))
    worst = min(joint, key=lambda r:r["loaded_rc4_reduction_lsb"], default=None)
    return dict(slots=len(values), jointly_available=len(joint), unavailable=len(values)-len(joint), effects=effects,
                both_improve_at_least_one=sum(r["ideal_rc8_reduction_lsb"] >= 1 and
                                              r["loaded_rc4_reduction_lsb"] >= 1 for r in joint),
                worst_loaded_delta=worst)


def joined_effects(old, new):
    rows = []
    for key, cap in sorted(new.items()):
        deg, cells, hold, history, conversion, mode = key
        if mode != "CAP":
            continue
        for tau in (3, 6):
            ideal = old[(*key[:-1], f"L{tau}ps")]
            trial = new[(*key[:-1], f"PEAK{tau}")]
            require(ideal["target_code"] == trial["target_code"] == cap["target_code"],
                    "Paired slot has different target")
            for edge in ("low", "main"):
                a, b = signed(ideal, edge, "control"), signed(ideal, edge, "trial")
                c, d = signed(cap, edge, "trial"), signed(trial, edge, "trial")
                old_effect = None if a is None or b is None else abs(a)-abs(b)
                new_effect = None if c is None or d is None else abs(c)-abs(d)
                rows.append(dict(degeneration_ohm=deg, cells=cells, hold_fF=hold, history=history,
                                 conversion=conversion, target_code=cap["target_code"], tau_ps=tau, edge=edge,
                                 rc8_native_signed_lsb=a, rc8_ideal_l_signed_lsb=b, rc4_cap_signed_lsb=c,
                                 rc4_loaded_l_signed_lsb=d, ideal_rc8_reduction_lsb=old_effect,
                                 loaded_rc4_reduction_lsb=new_effect,
                                 jointly_available=old_effect is not None and new_effect is not None))
    groups = defaultdict(list)
    for r in rows:
        groups[r["history"], r["tau_ps"], r["edge"]].append(r)
    require(len(rows) == 1152 and len(groups) == 12 and all(len(v) == 96 for v in groups.values()),
            "Unexpected stratum coverage")
    available = sum(r["jointly_available"] for r in rows)
    return dict(matched_aperture_pairs=len(rows), jointly_available_pairs=available,
                unavailable_pairs=len(rows)-available,
                by_history_time_and_edge=[dict(history=h, tau_ps=t, edge=e, **summarize(v))
                                          for (h,t,e),v in sorted(groups.items())], rows=rows)


def verdict(report):
    passed = defaultdict(dict)
    for row in report["cases"]:
        spec = row["design"]
        histories = passed[spec["hardware_group"]]
        require(spec["stimulus"] not in histories, "Repeated gate result")
        histories[spec["stimulus"]] = row["stage_case_pass"]
    require(len(passed) == 24 and all(set(x) == set(HISTORIES) for x in passed.values()), "Missing physical gates")
    winners = sorted(g for g, h in passed.items() if all(h.values()))
    require(report["stage_frontend_pass"] is bool(winners) and sorted(report["passing_hardware_groups"]) == winners
            and report["full_112gs_adc_pass"] is None, "Published verdict mismatch")
    return dict(passing_hardware_groups=winners, full_112gs_adc_pass=None,
                disposition="qualify_1ohm_fixture_with_actual_AFE_before_array_expansion" if winners else "close_peaking_branch",
                next_hardware_stage_if_AFE_qualifies="one_fixed_group_eight_physical_SARs_in_one_bank" if winners else None)


def collect(outputs, root, seal):
    auth, parent, control = verify_inputs(outputs)
    names = {f"case-{i}/{f}" for i in range(72) for f in ARTIFACTS}
    names.update(("study_report.json","study_report.sha256","paired_comparison.json","approval.json","submission.json"))
    pins = verify_manifest(root, seal, names)
    report = read(root / "study_report.json")
    require(report["status"] == "complete" and report["planned_cases"] == report["completed_cases"] == 72
            and report["study_stage"] == "B" and report["execution_account"] == "first"
            and report["accepted_arrays"] == {"A": auth["array"]} and report["diagnostic_only"] is False
            and report["manifest_sha256"] == auth["parent_manifest"] and report["authorization_sha256"] == auth["parent_auth"]
            and report["approval_sha256"] == auth["approval"] and report["submission_sha256"] == auth["submission"]
            and report["control_report_sha256"] == auth["control_report"], "Unbound or incomplete 828131 result")
    require(len(report["cases"]) == 72 and {c["case_index"] for c in report["cases"]} == set(range(72)),
            "Missing physical trial")
    approval, ticket = read(root / "approval.json"), read(root / "submission.json")
    require(approval["approved"] is True and approval["stage"] == ticket["stage"] == "B"
            and approval["execution_account"] == ticket["execution_account"] == "first"
            and approval["manifest_sha256"] == ticket["manifest_sha256"] == auth["parent_manifest"]
            and ticket["state"] == "accepted" and ticket["job_id"] == auth["array"]
            and ticket["dependency"] is None and ticket["array"] == "0-71%5"
            and ticket["approval_sha256"] == auth["approval"] and approval["cases"] == 72
            and approval["portable_sha256"] == read(parent / "AUTHORIZATION.json")["portable_sha256"],
            "Exported submission or approval differs from accepted run")
    require((root / "study_report.sha256").read_text(encoding="ascii").split() ==
            [pins["study_report.json"],"study_report.json"], "Wrong study report sidecar")
    for c in report["cases"]:
        require(c["portable_sha256"] == approval["portable_sha256"][str(c["case_index"])], "Unapproved input")
        validate_case(root, c, pins, auth)
    # This replays the parent's original per-slot joins, extrema and gate checks.
    rebuilt = subprocess.run([sys.executable,"-B",str(parent / "compare_study.py"),"--trial",str(root / "study_report.json"),
                              "--trial-sha256",pins["study_report.json"],"--controls",str(control)],
                             check=True,stdout=subprocess.PIPE).stdout.replace(b"\r\n",b"\n")
    require(sha256(rebuilt).hexdigest() == pins["paired_comparison.json"], "Native comparison replay differs")
    old = pair_index(read(outputs / OLD / "study_report.json"), read(outputs / OLD / "paired_comparison.json"))
    new = pair_index(report, json.loads(rebuilt))
    return dict(schema="ti112_retained_peaking_qualification_v1", solver_runs=0, trial_array=auth["array"],
                ideal_array="808028", collection_sha256=seal, trial_sha256=pins["study_report.json"],
                results=verdict(report), **joined_effects(old,new))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("verify","collect","approval-template"))
    parser.add_argument("--outputs", type=Path, default=OUTPUTS)
    parser.add_argument("--collection", type=Path)
    parser.add_argument("--collection-sha256")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    auth, _, _ = verify_inputs(args.outputs)
    if args.action != "collect":
        print(json.dumps(auth if args.action == "approval-template" else {"verified":True,"solver_runs":0},indent=2))
        return
    require(args.collection and args.output and args.collection_sha256, "Need export, its receipt fingerprint and output path")
    value = collect(args.outputs.resolve(),args.collection.resolve(),args.collection_sha256)
    data = (json.dumps(value,indent=2,allow_nan=False)+"\n").encode("utf8")
    dst = args.output.resolve()
    if dst.exists():
        require(dst.read_bytes() == data, "Output already exists with different content")
        return
    # Write complete bytes to a sibling private path; a concurrent identical replay is idempotent.
    with tempfile.NamedTemporaryFile(dir=dst.parent,delete=False) as f:
        f.write(data)
        temp = Path(f.name)
    try:
        try:
            if os.name == "nt":
                temp.rename(dst)
            else:
                os.link(temp,dst)
        except FileExistsError:
            require(dst.read_bytes() == data, "Conflicting concurrently published result")
    finally:
        temp.unlink(missing_ok=True)


if __name__ == "__main__":
    main()


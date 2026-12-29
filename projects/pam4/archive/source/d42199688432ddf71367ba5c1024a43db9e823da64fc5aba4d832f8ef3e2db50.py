"""Compare a verified TT study export to the matched apertures of measured array 794080."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import re

import study_design as design


HERE = Path(__file__).resolve().parent
CONTROL_REPORT_SHA = "603dfea3d908d79d042719dc7a77bce36da03a602c029978a927069808c627a3"
EDGES = ("master", "low", "main")
NODES = ("hold", "cml_output", "handoff", "secondary_low", "secondary_main")
MEASURES = ("diff_V", "cm_V", "target_error_lsb", "cm_error_mV")
CHECKS = ("edges_pass", "source_target_pass", "handoff_diff_pass", "handoff_cm_pass",
          "primary_clock_train", "original_slice_code_gates")
RESIDUALS = {"cml_minus_hold": ("cml_output", "hold"), "handoff_minus_cml": ("handoff", "cml_output"),
             "low_minus_handoff": ("secondary_low", "handoff"), "main_minus_handoff": ("secondary_main", "handoff")}


def require(condition, text):
    if not condition:
        raise ValueError(text)


def digest(blob):
    return sha256(blob).hexdigest()


def is_sha(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def job_id(value):
    require(isinstance(value, str) and re.fullmatch(r"[1-9][0-9]*", value), "Invalid Slurm job ID")
    return value


def number(value):
    require(type(value) in (int, float) and math.isfinite(value), "Missing or nonfinite sample")
    return value


def metric(node):
    return {k: number(node[k]) for k in MEASURES}


def indexed(records, key, expected):
    require(isinstance(records, list) and all(type(r[key]) is int for r in records), "Invalid " + key)
    result = {r[key]: r for r in records}
    require(len(result) == len(records) and set(result) == set(expected), "Incomplete or duplicate " + key)
    return result


def native_node(row, edge, node):
    label = "primary_hold_at_" + edge if node == "hold" else "handoff_at_" + edge
    if node == "hold" or (node == "handoff" and edge != "master"):
        value = row[label]
        return None if value is None else metric(value)
    return None


def near(a, b):
    return math.isclose(number(a), number(b), rel_tol=1e-10, abs_tol=1e-9)


def match_rows(row, native, spec):
    require(all(row[k] == native[k] for k in ("conversion", "target_code", "target_diff_V", "intended_edges_s"))
            and len(row["measured_edges_s"]) == 3 and set(row["sample_path"]) == set(EDGES),
            "Native slot, inventory or schedule mismatch")
    edges = {}
    for i, edge in enumerate(EDGES):
        sample = row["sample_path"][edge]
        at = row["measured_edges_s"][i]
        require(at == sample["time_s"] and set(sample["nodes"]) == set(NODES)
                and all(set(sample[k]) == set(RESIDUALS) for k in ("residual_lsb", "residual_cm_mV")),
                "Wrong trial aperture or probe inventory")
        if at is None:
            require(sample["trace_bracket_s"] is None and sample["unity_readback"] is None
                    and all(v is None for d in ("nodes", "residual_lsb", "residual_cm_mV") for v in sample[d].values())
                    and row["edges_pass"] is False, "Inconsistent missing-edge evidence")
        else:
            left, right = sample["trace_bracket_s"]
            strobe = number(sample["strobe_s"])
            require(number(left) <= number(at) <= number(right) and 0 <= right-left <= 1.01*strobe and strobe > 0
                    and sample["unity_readback"] is True, "Invalid sampled aperture")
        observations = {}
        for node in NODES:
            trial = None if at is None else metric(sample["nodes"][node])
            shared = native_node(row, edge, node)
            if node == "hold" or (node == "handoff" and edge != "master"):
                require((shared is None) == (trial is None) and
                        (trial is None or all(near(trial[k], shared[k]) for k in trial)),
                        "Aperture differs from native trial scorer")
            control = native_node(native, edge, node)
            if node.startswith("secondary_") and trial is not None:
                trial = {k: trial[k] for k in ("diff_V", "cm_V")}
            observations[node] = dict(trial=trial, control=control,
                                      trial_minus_control=None if trial is None or control is None
                                      else {key: trial[key]-control[key] for key in trial})
        if at is not None:
            for name, (a, b) in RESIDUALS.items():
                a_node, b_node = sample["nodes"][a], sample["nodes"][b]
                require(near(sample["residual_lsb"][name], a_node["target_error_lsb"]-b_node["target_error_lsb"])
                        and near(sample["residual_cm_mV"][name], 1000*(a_node["cm_V"]-b_node["cm_V"])),
                        "Inconsistent path voltage difference")
            require(all(abs(number(sample["nodes"]["cml_output"][key])-number(sample["nodes"]["handoff"][key])) <= 1e-6
                            for key in ("positive_V", "negative_V")), "Direct transfer readback disagrees")
        edges[edge] = dict(trial_time_s=at, control_time_s=native["measured_edges_s"][i], nodes=observations,
                           residual_lsb=sample["residual_lsb"], residual_cm_mV=sample["residual_cm_mV"])
    return dict(conversion=row["conversion"], target_code=row["target_code"], edges=edges)


def transient_evidence(row):
    windows = {}
    for i, name in enumerate(("master_to_low", "low_to_main")):
        left, right = row["measured_edges_s"][i:i+2]
        w = row["rc_transient"][name]
        if left is None or right is None:
            require(w is None, "Transient with missing aperture")
        else:
            require(w is not None and w["start_s"] == left and w["end_s"] == right and left < right
                    and type(w["sample_count"]) is int and w["sample_count"] >= 2
                    and left <= number(w["handoff_min_time_s"]) <= right
                    and left <= number(w["handoff_max_time_s"]) <= right
                    and number(w["handoff_max_lsb"]) >= number(w["handoff_min_lsb"])
                    and near(w["handoff_peak_to_peak_lsb"], w["handoff_max_lsb"]-w["handoff_min_lsb"]),
                    "Transient extrema differ from aperture window")
        windows[name] = w
    return windows


def opening_evidence(row):
    crossings = row["secondary_openings"]
    require(set(crossings) == {"low", "main"}, "Incomplete secondary clock observations")
    for edge, c in crossings.items():
        t0,t1,v0,v1 = map(number,c["bracket_time_voltage"])
        cmd, measured, threshold = (number(c[k]) for k in ("command_s","measured_s","threshold_V"))
        expected = t0 + (threshold-v0)*(t1-t0)/(v1-v0) if v1>v0 else None
        require(t0 < t1 and v0 <= threshold <= v1 and expected is not None and abs(threshold-0.45)<1e-9
                and abs(expected-measured)<=1e-15 and near(c["error_ps"],(measured-cmd)*1e12)
                and abs(c["error_ps"])<=0.5+1e-8 and measured < row["intended_edges_s"][EDGES.index(edge)],
                "Invalid observed secondary turn-on crossing")
    return crossings


def peak(observations):
    observations = list(observations)
    measured = [x for x in observations if x[0] is not None]
    result = dict(measured=len(measured), expected=len(observations), max_abs=None, signed_value=None,
                  stimulus=None, conversion=None, edge=None)
    if measured:
        value, h, k, edge = max(measured, key=lambda x: abs(x[0]))
        result.update(max_abs=abs(value), signed_value=value, stimulus=h, conversion=k, edge=edge)
    return result


def group_peaks(histories):
    result = {}
    for who in ("trial", "control"):
        for node in ("handoff", "hold"):
            for field in ("target_error_lsb", "cm_error_mV"):
                observations = []
                for h, slots in histories:
                    for slot in slots:
                        for edge in ("low", "main"):
                            node_sample = slot["edges"][edge]["nodes"][node][who]
                            observations.append((None if node_sample is None else node_sample[field], h, slot["conversion"], edge))
                result[f"{who}_{node}_{field}"] = peak(observations)
    for name in ("cml_minus_hold", "handoff_minus_cml", "low_minus_handoff", "main_minus_handoff"):
        edges = ("low",) if name.startswith("low_") else ("main",) if name.startswith("main_") else ("low", "main")
        result[name + "_lsb"] = peak(
            (slot["edges"][e]["residual_lsb"][name], h, slot["conversion"], e)
            for h, slots in histories for slot in slots for e in edges)
    return result


def native_contrasts(families, peaks):
    results = []
    for family, modes in families.items():
        require(set(modes) == set(design.MODES), "Missing matched settings for " + family)
        for mode, group in modes.items():
            summaries = {}
            for node in ("hold", "handoff"):
                for unit in ("target_error_lsb", "cm_error_mV"):
                    key = node + "_" + unit
                    candidate = peaks[group]["trial_" + key]
                    baseline = peaks[group]["control_" + key]
                    full = all(v["measured"] == v["expected"] for v in (candidate, baseline))
                    summaries[key] = dict(study_peak=candidate, reference_peak=baseline,
                                          difference_of_max_abs=candidate["max_abs"]-baseline["max_abs"] if full else None)
            results.append(dict(control_hardware_group=family, study_group=group, mode=mode,
                                reference_kind="measured_794080_native", peaks=summaries))
    return results


def check_parent(report, auth, stage, job):
    parent = job_id(report["parent_array_id"])
    require(parent != job and (stage == "B" or parent == "805030")
            and report["parent_manifest_sha256"] == auth["predecessor_manifest_sha256"]
            and is_sha(report["parent_manifest_sha256"]), "Unexpected predecessor")
    if report["dependency"] is None:
        require(report.get("completed_predecessor") is True and is_sha(report.get("terminal_command_sha256")), "Missing completed predecessor evidence")
    else:
        require(report["dependency"] == "afterok:" + parent and report.get("completed_predecessor") is False, "Invalid predecessor dependency")


def gate_receipt(report, stage, job):
    gate = report["predecessor_gate"]
    def canonical(x):
        return json.dumps(x, sort_keys=True, separators=(",",":"), allow_nan=False).encode()
    require(gate["schema"] == "pam4_ti112_dec2_gate_v1" and gate["stage"] == stage
            and gate["array_id"] == job and gate["parent_array_id"] == report["parent_array_id"]
            and all(gate[k] == report[k] for k in ("parent_manifest_sha256","approval_sha256","submission_sha256"))
            and gate["control_report_sha256"] == CONTROL_REPORT_SHA and set(gate["native_report_sha256"]) == {"A","B"}
            and all(is_sha(value) for value in gate["native_report_sha256"].values())
            and gate["content_sha256"] == digest(canonical({k:v for k,v in gate.items() if k!="content_sha256"}))
            and report["gate_receipt_sha256"] == digest(canonical(gate) + b"\n"), "Different predecessor decision receipt")
    require((gate["action"],gate["reason"]) in {("run","measured_stage_signature"),("skip","no_measured_stage_signature"),
                                                ("skip","805030_physical_frontend_pass")}, "Invalid predecessor verdict")
    return gate


def skipped_comparison(report, gate, job, trial_sha256):
    cases = indexed(report["cases"], "case_index", range(72))
    require(gate["action"] == "skip" and report["completed_cases"] == 0 and report["skipped_cases"] == 72
            and report["stage_frontend_pass"] is None and not report["passing_hardware_groups"]
            and len({job_id(row["job_id"]) for row in cases.values()}) == 72
            and all(row["state"] == "skipped" and row["array_id"] == job and is_sha(row["skip_receipt_sha256"])
                    and row["gate_receipt_sha256"] == report["gate_receipt_sha256"] and not row.get("rows")
                    for row in cases.values()),
            "Inconsistent skipped campaign")
    return dict(schema=report["schema"], study_stage=report["study_stage"], execution_account=report["execution_account"],
                status="skipped", array_id=job, gate=gate, gate_receipt_sha256=report["gate_receipt_sha256"],
                measured_trial_report_sha256=trial_sha256, native_report_sha256=CONTROL_REPORT_SHA,
                trial_to_control_slots=0, historical_controls=0, comparisons=[], passing_hardware_groups=[],
                stage_frontend_pass=None, full_112gs_adc_pass=None)


def compare(trial_path, control_path, trial_sha256):
    auth_bytes = (HERE/"AUTHORIZATION.json").read_bytes()
    auth = json.loads(auth_bytes)
    manifest_bytes = (HERE/"SHA256SUMS.txt").read_bytes()
    require(manifest_bytes.decode("ascii").splitlines().count(digest(auth_bytes)+"  AUTHORIZATION.json") == 1,
            "Authorization differs from package seal")
    trial_bytes, native_bytes = trial_path.read_bytes(), control_path.read_bytes()
    require(is_sha(trial_sha256) and digest(trial_bytes) == trial_sha256, "Study export digest mismatch")
    require(digest(native_bytes) == CONTROL_REPORT_SHA, "Wrong measured control report")
    report, native = json.loads(trial_bytes), json.loads(native_bytes)
    stage = design.STAGE
    require(report["schema"] == auth["schema"] == HERE.name.lower() and report["study_stage"] == auth["stage"] == stage
            and report["execution_account"] == auth["execution_account"] == design.ACCOUNT
            and report["stage"] == "A" and report["control_array"] == auth["control_array"] == "794080"
            and report["control_report_sha256"] == auth["control_report_sha256"] == CONTROL_REPORT_SHA
            and report["diagnostic_only"] is (stage == "A") and report["status"] in ("complete", "skipped")
            and report["planned_cases"] == 72
            and report["authorization_sha256"] == digest(auth_bytes) and report["manifest_sha256"] == digest(manifest_bytes)
            and is_sha(report["approval_sha256"]) and is_sha(report["submission_sha256"])
            and report["full_112gs_adc_pass"] is None, "Wrong or incomplete study export")
    require(native["status"] == "complete" and native["accepted_arrays"] == {"A":"794080"}, "Wrong control array")
    require(set(report["accepted_arrays"]) == {"A"}, "Wrong study array stage")
    job = job_id(report["accepted_arrays"]["A"])
    check_parent(report, auth, stage, job)
    gate = gate_receipt(report, stage, job)
    if report["status"] == "skipped":
        return skipped_comparison(report, gate, job, trial_sha256)
    require(gate["action"] == "run" and report["completed_cases"] == 72 and report["skipped_cases"] == 0,
            "Incomplete measurement group or conflicting gate")
    samples = indexed(report["cases"], "case_index", range(72))
    controls = indexed(native["cases"], "case_index", range(72))
    require(len({job_id(c["job_id"]) for c in samples.values()}) == 72, "Repeated task job ID")
    paired, groups, families, outcomes = [], {}, {}, {}
    for i in range(72):
        case = samples[i]
        spec = design.case_spec(i)
        binding = auth["controls"][str(i)]
        j = binding["control_case_index"]
        baseline = controls[j]
        require(case["design"] == spec and case["state"] == "measured" and case["local_index"] == i
                and case["study_stage"] == stage and case["execution_account"] == design.ACCOUNT
                and case["diagnostic_only"] is (stage == "A") and case["array_id"] == job
                and case["portable_sha256"] == auth["portable_sha256"][str(i)]
                and case["control_global_index"] == case["control_local_index"] == spec["control_case_index"] == j
                and case["control_stage"] == "A" and all(case[key] == value for key,value in binding.items())
                and baseline["state"] == "measured" and spec["control_hardware_group"] == baseline["design"]["hardware_group"]
                and spec["stimulus"] == baseline["design"]["stimulus"], "Case or control provenance mismatch")
        for field, key in (("portable_sha256","control_sha256"), ("phase_sha256","control_phase_sha256"),
                           ("measurements_sha256","control_measurements_sha256")):
            require(baseline[field] == binding[key], "Native evidence digest mismatch")
        require(all(is_sha(case[k]) for k in ("phase_sha256","measurements_sha256","retirement_sha256"))
                and set(case["checks"]) == set(CHECKS) and all(type(v) is bool for v in case["checks"].values())
                and case["stage_case_pass"] is all(case["checks"].values()), "Invalid case evidence or gates")
        old_rows, rows = (indexed(c["rows"], "conversion", range(12)) for c in (baseline, case))
        old_codes, codes = (indexed(c["codes"], "conversion", range(12)) for c in (baseline, case))
        slots = []
        for k in range(12):
            slot = match_rows(rows[k], old_rows[k], spec)
            require(codes[k]["expected_code"] == old_codes[k]["expected_code"] == slot["target_code"], "SAR target mismatch")
            slot.update(trial_code=codes[k], control_code=old_codes[k])
            slot["transient_windows"] = dict(trial=transient_evidence(rows[k]), control=transient_evidence(old_rows[k]))
            if stage == "B":
                slot["secondary_openings"] = opening_evidence(rows[k])
            slots.append(slot)
        for flag in CHECKS[:4]:
            require(all(type(r[flag]) is bool for r in rows.values())
                    and case["checks"][flag] is all(r[flag] for r in rows.values()), "Row gate differs from case")
        group, mode, history = spec["hardware_group"], spec["study_mode"], spec["stimulus"]
        groups.setdefault(group, []).append((history, slots))
        families.setdefault(spec["control_hardware_group"], {})[mode] = group
        outcomes.setdefault(group, {})[history] = (i,case["stage_case_pass"])
        paired.append(dict(case=i, control=j, hardware_group=group, mode=mode, history=history,
                           phase_sha256=case["phase_sha256"], measurements_sha256=case["measurements_sha256"],
                           checks=case["checks"], stage_case_pass=case["stage_case_pass"], slots=slots))
    require(len(groups) == 24 and len(families) == 8 and len({c["control"] for c in paired}) == 24, "Wrong family count")
    reported_groups = {g["hardware_group"]:g for g in report["hardware_groups"]}
    require(len(report["hardware_groups"]) == 24 and set(reported_groups) == set(groups), "Incomplete hardware groups")
    winning = []
    for group, histories in outcomes.items():
        entry = reported_groups[group]
        require(set(histories) == set(design.STIMULI) and entry["complete"] is True
                and entry["stage"] == "A" and entry["study_stage"] == stage and entry["diagnostic_only"] is (stage == "A")
                and entry["histories"] == {h:v[0] for h,v in histories.items()}
                and entry["stage_group_pass"] is all(v[1] for v in histories.values()), "Invalid hardware group gate")
        if entry["stage_group_pass"]:
            winning.append(group)
    require(report["stage_frontend_pass"] is (None if stage == "A" else bool(winning)), "Invalid frontend verdict")
    require(sorted(report["passing_hardware_groups"]) == sorted([] if stage == "A" else winning)
            and sorted(report["diagnostic_groups_meeting_original_gates"]) == sorted(winning if stage == "A" else []),
            "Invalid published hardware winners")
    peaks = {g:group_peaks(histories) for g,histories in groups.items()}
    return dict(schema=auth["schema"], study_stage=stage, execution_account=design.ACCOUNT, array_id=job,
                measured_trial_report_sha256=trial_sha256, native_report_sha256=CONTROL_REPORT_SHA,
                trial_to_control_slots=864, historical_controls=24, groups=peaks,
                comparisons=native_contrasts(families, peaks), cases=paired, status="complete",
                gate=gate, gate_receipt_sha256=report["gate_receipt_sha256"],
                passing_hardware_groups=report["passing_hardware_groups"], stage_frontend_pass=report["stage_frontend_pass"],
                full_112gs_adc_pass=None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trial", required=True, type=Path)
    parser.add_argument("--controls", required=True, type=Path)
    parser.add_argument("--trial-sha256", required=True, help="Digest recorded at verified report export")
    args = parser.parse_args()
    print(json.dumps(compare(args.trial, args.controls, args.trial_sha256), separators=(",", ":"), allow_nan=False))


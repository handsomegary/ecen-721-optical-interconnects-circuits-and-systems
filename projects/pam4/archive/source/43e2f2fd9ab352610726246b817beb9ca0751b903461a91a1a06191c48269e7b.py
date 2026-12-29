"""Compare a verified TT study export to the matched apertures of measured array 827610."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import re

import study_design as design


HERE = Path(__file__).resolve().parent
CONTROL_REPORT_SHA = "e362433f4c3fedd220ed8f34cae72aa5308c31ca3306b5b6a67bd8a8b8137058"
EDGES = ("master", "low", "main")
NODES = ("hold", "cml_output", "handoff", "secondary_low", "secondary_main")
MEASURES = ("diff_V", "cm_V", "target_error_lsb", "cm_error_mV")
CHECKS = ("edges_pass", "source_target_pass", "handoff_diff_pass", "handoff_cm_pass",
          "primary_clock_train", "original_slice_code_gates")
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


def near(a, b):
    return math.isclose(number(a), number(b), rel_tol=1e-10, abs_tol=1e-9)


def code_evidence(code, expected):
    require(code["expected_code"] == expected, "SAR target mismatch")
    comparator, register = code["comparator_code"], code["registered_565_code"]
    for value, key in ((comparator, "comparator_error"), (register, "registered_error")):
        require(value is None or (type(value) is int and 0 <= value <= 127), "Invalid SAR output")
        require(code[key] == (None if value is None else value-expected), "Incorrect signed code error")
    require(code["comparator_registered_agreement"] is (comparator is not None and register is not None
                                                        and comparator == register), "Incorrect code agreement")
    return code


def trace_point(node, fraction):
    result = metric(node)
    legs = node["bracket_voltage"]
    for name in ("positive_V", "negative_V"):
        left, right = map(number, legs[name])
        require(abs(number(node[name]) - (left + fraction*(right-left))) <= 1e-9, "Inconsistent trace interpolation")
    require(near(node["diff_V"], node["positive_V"]-node["negative_V"]) and
            near(node["cm_V"], (node["positive_V"]+node["negative_V"])/2), "Invalid differential or common mode")
    return result


def edge_readback(row, native, edge, mode):
    i = EDGES.index(edge)
    at, base_at = (r["measured_edges_s"][i] for r in (row, native))
    sample, base = (r["sample_path"][edge] for r in (row, native))
    active = edge != "master" or mode in design.EARLY_MODES
    item = dict(active=active, time_s=at, control_time_s=base_at, fixture_valid=False, issues=[], trial={}, control={})
    require(sample["time_s"] == at and base["time_s"] == base_at and set(sample["nodes"]) == set(NODES),
            "Aperture evidence mismatch")
    if at is None or base_at is None:
        item["issues"].append("missing_edge")
        return item
    left, right = map(number, sample["trace_bracket_s"])
    require(left <= number(at) <= right and 0 <= right-left <= 1.01*number(sample["strobe_s"]), "Invalid slot bracket")
    if abs(at-base_at) > 0.25e-12 + 1e-22:
        item["issues"].append("edge_alignment")
    fraction = (at-left)/(right-left) if right != left else 0.0
    for node in NODES:
        item["trial"][node] = trace_point(sample["nodes"][node], fraction)
        item["control"][node] = metric(base["nodes"][node])
    if edge != "master":
        for source, observations in ((row, item["trial"]), (native, item["control"])):
            for k in MEASURES:
                require(near(source["handoff_at_"+edge][k], observations["handoff"][k]), "Original handoff scorer mismatch")
    blend, command = (sample["fixture_bracket"][k] for k in design.CONTROL_NODES)
    drain = sample["nodes"]["cml_output"]["bracket_voltage"]
    handoff = sample["nodes"]["handoff"]["bracket_voltage"]
    target = number(row["target_diff_V"])
    item["blend"] = list(blend)
    for j in (0, 1):
        alpha, cmd = number(blend[j]), number(command[j])
        if abs(alpha-int(active)) > 1e-6:
            item["issues"].append("wrong_window")
        # A disabled command can legitimately change as the next frame is prepared.
        if active and abs(cmd-target) > 1e-6:
            item["issues"].append("wrong_target")
        p, n = (number(drain[leg][j]) for leg in ("positive_V","negative_V"))
        correction = 0.5*alpha*(cmd-(p-n))
        if max(abs(handoff["positive_V"][j]-p-correction),abs(handoff["negative_V"][j]-n+correction)) > 1e-6:
            item["issues"].append("output_law")
    reached = item["trial"]["handoff"]
    upstream = item["trial"]["cml_output"]
    if abs(reached["cm_V"]-upstream["cm_V"]) > 1e-6:
        item["issues"].append("common_mode")
    if abs(reached["diff_V"] - (target if active else upstream["diff_V"])) > 2e-6:
        item["issues"].append("differential")
    item["issues"] = sorted(set(item["issues"]))
    item["fixture_valid"] = not item["issues"]
    return item


def match_rows(row, native, spec):
    require(all(row[k] == native[k] for k in ("conversion", "target_code", "target_diff_V", "intended_edges_s"))
            and len(row["measured_edges_s"]) == len(native["measured_edges_s"]) == 3
            and set(row["sample_path"]) == set(native["sample_path"]) == set(EDGES), "Native slot or schedule mismatch")
    edges = {e:edge_readback(row, native, e, spec["study_mode"]) for e in EDGES}
    return dict(conversion=row["conversion"], target_code=row["target_code"], target_diff_V=row["target_diff_V"],
                edges_pass=row["edges_pass"], source_target_pass=row["source_target_pass"],
                fixture_valid=all(e["fixture_valid"] for e in edges.values()) and row["edges_pass"] and row["source_target_pass"],
                edges=edges)


def phase_readout(report_path, case):
    """Read native decision rails via the phase evidence sealed by the aggregate."""
    phase_path = report_path.parent / ("case-" + str(case["case_index"])) / "phase_receipt.json"
    contents = phase_path.read_bytes()
    require(digest(contents) == case["phase_sha256"], "Changed phase evidence")
    phase = json.loads(contents)
    require(phase["case_index"] == case["case_index"] and phase["array_id"] == case["array_id"]
            and phase["measurements_sha256"] == case["measurements_sha256"]
            and phase["scoring"]["codes"] == case["codes"]
            and phase["scoring"]["counts"] == case["slice_counts"], "Scoring receipt differs from report")
    if "source_approval_sha256" in case:
        require(case["source_approval_sha256"] == phase["approval_sha256"] and
                case["source_submission_sha256"] == phase["submission_sha256"] and
                case["portable_sha256"] == phase["portable_sha256"], "Mismatched recovery phase source")
    decisions = phase["scoring"]["raw_decisions"]
    require("raw_decisions" not in case or case["raw_decisions"] == decisions, "Case and phase raw decisions differ")
    raw = indexed(decisions, "conversion", range(12))
    cm = indexed(phase["scoring"]["common_mode_records"], "conversion", range(12))
    for item in cm.values():
        values = [abs(number(item[k])) for k in ("active_last_read_change_mV","readout_565_change_mV")]
        require(item["valid"] is (max(values) <= 10), "Common-mode gate differs from native measurements")
    return [(raw[k]["bits_msb_to_lsb"],cm[k]) for k in range(12)]


def checked_decision(bits, code):
    require(isinstance(bits,list) and len(bits) == 7
            and all(b is None or (type(b) is int and b in (0,1)) for b in bits), "Invalid raw trial evidence")
    value = None if None in bits else sum(b << (6-i) for i,b in enumerate(bits))
    require(value == code["comparator_code"], "Comparator word differs from its original raw bits")
    return bits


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
            and report["stage"] == "A" and report["control_array"] == auth["control_array"] == "827610"
            and report["control_report_sha256"] == auth["control_report_sha256"] == CONTROL_REPORT_SHA
            and report["diagnostic_only"] is (stage == "A") and report["status"] == "complete"
            and report["planned_cases"] == report["completed_cases"] == 72
            and report["authorization_sha256"] == digest(auth_bytes) and report["manifest_sha256"] == digest(manifest_bytes)
            and is_sha(report["approval_sha256"]) and is_sha(report["submission_sha256"])
            and report["full_112gs_adc_pass"] is None, "Wrong or incomplete study export")
    require(native["status"] == "complete" and native["accepted_arrays"] == {"A":"827610"}, "Wrong control array")
    arrays = report["accepted_arrays"]
    require(arrays and set(arrays) <= {"original","pilot","retry"} and len(set(arrays.values()))==len(arrays), "Wrong recovery source arrays")
    require("original" not in arrays or arrays["original"] == "828138", "Wrong original source")
    job = job_id(report["last_array_id"])
    require(job == next(arrays[k] for k in ("retry","pilot","original") if k in arrays), "Wrong final source")
    sources=report["case_sources"]
    require(set(sources)==set(map(str,range(72))), "Incomplete recovery lineage")
    samples = indexed(report["cases"], "case_index", range(72))
    controls = indexed(native["cases"], "case_index", range(72))
    require(len({job_id(c["job_id"]) for c in samples.values()}) == 72, "Repeated task job ID")
    paired, groups, families, outcomes = [], {}, {}, {}
    for i in range(72):
        case = samples[i]
        lineage=sources[str(i)]
        require(lineage["array_id"] == arrays[lineage["source"]] == case["array_id"] and
                all(lineage[key]==case[key] for key in ("job_id","portable_sha256","phase_sha256","measurements_sha256","retirement_sha256")),
                "Wrong row provenance")
        case=dict(case,source_approval_sha256=lineage["approval_sha256"],source_submission_sha256=lineage["submission_sha256"])
        spec = design.case_spec(i)
        binding = auth["controls"][str(i)]
        j = binding["control_case_index"]
        baseline = controls[j]
        require(case["design"] == spec and case["state"] == "measured" and case["local_index"] == i
                and case["study_stage"] == stage and case["execution_account"] == design.ACCOUNT
                and case["diagnostic_only"] is (stage == "A") and case["array_id"] == lineage["array_id"]
                and case["portable_sha256"] == auth["portable_sha256"][str(i)]
                and case["control_global_index"] == case["control_local_index"] == spec["control_case_index"] == j
                and case["control_stage"] == "A" and all(case[key] == value for key,value in binding.items())
                and baseline["design"]["study_mode"] == "STRONG"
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
        raw, old_raw = (phase_readout(path, entry) for path,entry in ((trial_path,case),(control_path,baseline)))
        sibling = controls[j+3]
        require(sibling["design"]["study_mode"]=="EARLY_STRONG" and sibling["design"]["stimulus"]==spec["stimulus"]
                and sibling["design"]["control_hardware_group"]==baseline["design"]["control_hardware_group"],
                "Mismatched retained EARLY_STRONG family")
        sibling_rows = indexed(sibling["rows"],"conversion",range(12))
        sibling_codes = indexed(sibling["codes"],"conversion",range(12))
        slots = []
        for k in range(12):
            slot = match_rows(rows[k], old_rows[k], spec)
            require(codes[k]["expected_code"] == old_codes[k]["expected_code"] == slot["target_code"], "SAR target mismatch")
            slot.update(trial_code=code_evidence(codes[k],slot["target_code"]),
                        control_code=code_evidence(old_codes[k],slot["target_code"]))
            for key, row, bits, code in (("trial",rows[k],raw[k],codes[k]), ("control",old_rows[k],old_raw[k],old_codes[k])):
                slot[key+"_bits"] = checked_decision(bits[0], code)
                slot[key+"_common_mode"] = bits[1]
                sample = row["sampled_dac"]
                slot[key+"_sampled_dac"] = None if sample is None else metric(sample)
                if sample is None:
                    slot["fixture_valid"] = False
            require(sibling_rows[k]["target_code"]==slot["target_code"], "Wrong retained target")
            sibling_sample = sibling_rows[k]["sampled_dac"]
            sibling_err = sibling_codes[k]["registered_error"]
            slot["retained_early_strong_good_dac_wrong_register"] = (sibling_sample is not None and
                abs(number(sibling_sample["target_error_lsb"]))<=1 and sibling_err is not None and abs(sibling_err)>1)
            slots.append(slot)
        for flag in CHECKS[:4]:
            require(all(type(r[flag]) is bool for r in rows.values())
                    and case["checks"][flag] is all(r[flag] for r in rows.values()), "Row gate differs from case")
        group, mode, history = spec["hardware_group"], spec["study_mode"], spec["stimulus"]
        groups.setdefault(group, []).append(history)
        families.setdefault(spec["control_hardware_group"], {})[mode] = group
        outcomes.setdefault(group, {})[history] = (i,case["stage_case_pass"])
        paired.append(dict(case=i, control=j, hardware_group=group, mode=mode, history=history,
                           phase_sha256=case["phase_sha256"], measurements_sha256=case["measurements_sha256"],
                           family=spec["control_hardware_group"], checks=case["checks"], control_checks=baseline["checks"],
                           slice_gate=case["slice_gate"], slice_counts=case["slice_counts"],
                           control_slice_gate=baseline["slice_gate"], control_slice_counts=baseline["slice_counts"],
                           stage_case_pass=case["stage_case_pass"], slots=slots))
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
    require(all(set(m) == set(design.MODES) for m in families.values()), "Missing intervention mode")
    return dict(schema=auth["schema"], study_stage=stage, execution_account=design.ACCOUNT, array_id=job,
                measured_trial_report_sha256=trial_sha256, native_report_sha256=CONTROL_REPORT_SHA,
                trial_to_control_slots=864, historical_controls=24, cases=paired,
                diagnostic_only=True, diagnostic_groups_meeting_original_gates=sorted(winning),
                passing_hardware_groups=report["passing_hardware_groups"], stage_frontend_pass=report["stage_frontend_pass"],
                full_112gs_adc_pass=None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trial", required=True, type=Path)
    parser.add_argument("--controls", required=True, type=Path)
    parser.add_argument("--trial-sha256", required=True, help="Digest recorded at verified report export")
    args = parser.parse_args()
    print(json.dumps(compare(args.trial, args.controls, args.trial_sha256), separators=(",", ":"), allow_nan=False))


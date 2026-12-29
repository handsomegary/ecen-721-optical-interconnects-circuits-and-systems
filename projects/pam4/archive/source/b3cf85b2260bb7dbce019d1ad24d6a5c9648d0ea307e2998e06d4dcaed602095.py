"""Pair native LOW and MAIN switch-strength measurements at identical conversions."""
import argparse
import hashlib
import json
import math
import os
import statistics
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
SCHEMA = "pam4_ti112_split_switch_acct2_tt_20261208"
ARMS = ("BOTH", "MAIN_ONLY", "LOW_ONLY", "STRONG")
SIZES = dict(zip(ARMS, ((2, 1), (4, 1), (2, 2), (4, 2))))
HISTORIES = ("plateau", "alternate", "multilevel")
GATES = ("edges_pass", "source_target_pass", "handoff_diff_pass", "handoff_cm_pass",
         "primary_clock_train", "original_slice_code_gates")
SLICE_GATES = ("all_original_raw_bits_resolved", "all_comparator_registered_codes_agree",
               "maximum_abs_code_error_at_most_1", "wrong_code_limit",
               "all_original_physical_read_windows_valid",
               "all_active_and_readout_common_modes_within_10mV")
PHYSICAL = ("source_ohm", "hold_fF", "load_per_cell_ohm", "degeneration_ohm",
            "parallel_cells", "primary_tg_parallel", "bypass_tau_ps", "bypass_fF",
            "output_resistance_ratio", "output_resistance_ohm")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_pinned(path, expected):
    data = Path(path).read_bytes()
    require(digest(data) == expected, "SHA-256 mismatch: " + str(path))
    return json.loads(data)


def number(value):
    if value is None:
        return None
    require(type(value) in (int, float) and math.isfinite(value), "invalid numeric measurement")
    return value


def by_index(records, key, count):
    require(isinstance(records, list) and len(records) == count, "incomplete " + key)
    result = {row[key]: row for row in records}
    require(all(type(row[key]) is int for row in records) and set(result) == set(range(count)),
            "duplicate, missing or wrong " + key)
    return result


def control_pin(case):
    return dict(control_case_index=case["case_index"], control_sha256=case["portable_sha256"],
                control_phase_sha256=case["phase_sha256"],
                control_measurements_sha256=case["measurements_sha256"])


def certified_case(directory, report, case, index, mode, history):
    array = str(report["accepted_arrays"]["A"])
    spec = case["design"]
    require(case["case_index"] == case["local_index"] == spec["index"] == index
            and spec["stimulus"] == history and spec["study_mode"] == mode
            and (spec["secondary_main_parallel"], spec["secondary_low_parallel"]) == SIZES[mode]
            and case["state"] == "measured" and case["diagnostic_only"] is True
            and case["execution_account"] == "second" and case["study_stage"] == "A"
            and str(case["array_id"]) == array and str(case["job_id"]).isdigit(),
            "case identity or physical strength mismatch at " + str(index))
    cdir = directory / ("case-" + str(index))
    phase = read_pinned(cdir / "phase_receipt.json", case["phase_sha256"])
    measurements = read_pinned(cdir / "measurements.json", case["measurements_sha256"])
    require(phase["stage"] == case["stage"] == "A" and phase["case_index"] == index
            and phase["array_task_id"] == index and str(phase["array_id"]) == array
            and str(phase["job_id"]) == str(case["job_id"])
            and all(phase[key] == report[key] for key in ("approval_sha256", "submission_sha256"))
            and phase["portable_sha256"] == case["portable_sha256"]
            and phase["measurements_sha256"] == case["measurements_sha256"]
            and measurements["case"] == spec and measurements["full_112gs_adc_pass"] is None
            and phase["full_112gs_adc_pass"] is None, "native receipt identity mismatch")
    scoring = phase["scoring"]
    require(scoring["gate"] == case["slice_gate"] and scoring["counts"] == case["slice_counts"]
            and scoring["codes"] == case["codes"] and measurements["checks"] == case["checks"]
            and measurements["clock_train"] == case["clock_train"], "native scoring mismatch")
    if "raw_decisions" in case:
        require(scoring["raw_decisions"] == case["raw_decisions"], "raw decisions mismatch")
    native_checks, slice_checks = case["checks"], case["slice_gate"]["checks"]
    require(set(native_checks) == set(GATES) and set(slice_checks) == set(SLICE_GATES)
            and all(type(v) is bool for v in list(native_checks.values()) + list(slice_checks.values()))
            and native_checks["original_slice_code_gates"] is all(slice_checks.values())
            and case["slice_gate"]["passed"] is native_checks["original_slice_code_gates"]
            and all(x is all(native_checks.values()) for x in
                    [case["stage_case_pass"], phase["stage_case_pass"], measurements["stage_case_pass"]]),
            "native gate mismatch")
    series = {name: by_index(scoring[name], "conversion", 12) for name in
              ("codes", "raw_decisions", "common_mode_records", "physical_read_windows")}
    cases = by_index(case["rows"], "conversion", 12)
    rows = by_index(measurements["rows"], "conversion", 12)
    for k, row in rows.items():
        require(all(cases[k].get(field) == v for field, v in row.items()),
                "native and merged rows differ")
    return [observe(rows[k], *(series[name][k] for name in series)) for k in range(12)]


def nested(record, *keys):
    for key in keys:
        if record is None:
            break
        require(isinstance(record, dict), "invalid nested measurement")
        record = record.get(key)
    return number(record)


def observe(row, code, raw, cm, window):
    expect = code["expected_code"]
    require(expect == row["target_code"], "expected code differs from target")
    for prefix, code_key in (("comparator", "comparator_code"), ("registered", "registered_565_code")):
        output = code[code_key]
        require(output is None or (type(output) is int and 0 <= output <= 127), "invalid output code")
        require(code[prefix + "_error"] == (None if output is None else output - expect),
                "inconsistent " + prefix + " code error")
    bits = raw["bits_msb_to_lsb"]
    require(isinstance(bits, list) and len(bits) == 7 and
            all(b is None or (type(b) is int and b in (0, 1)) for b in bits), "invalid raw bits")
    obs = {"registered_error": number(code["registered_error"]), "comparator_error": number(code["comparator_error"]),
           "sampled_dac_lsb": nested(row, "sampled_dac", "target_error_lsb"),
           "readout_cm_mV": number(cm["readout_565_change_mV"]),
           "active_cm_mV": number(cm["active_last_read_change_mV"]),
           "common_mode_valid": cm["valid"], "read_window_valid": window["valid"],
           "raw_bits_msb_to_lsb": bits}
    require(all(obs[name] is None or type(obs[name]) is bool
                for name in ("common_mode_valid", "read_window_valid")), "invalid gate observation")
    for edge in ("low", "main"):
        obs[edge + "_handoff_lsb"] = nested(row, "handoff_at_" + edge, "target_error_lsb")
        obs[edge + "_plate_lsb"] = nested(row, "sample_path", edge, "nodes", "secondary_" + edge,
                                          "target_error_lsb")
        obs[edge + "_plate_cm_mV"] = nested(row, "sample_path", edge, "nodes", "secondary_" + edge,
                                           "cm_error_mV")
    return (expect, row["target_diff_V"], tuple(row["intended_edges_s"])), obs


METRICS = ("low_plate_lsb", "main_plate_lsb", "low_handoff_lsb", "main_handoff_lsb",
           "low_plate_cm_mV", "main_plate_cm_mV", "sampled_dac_lsb", "registered_error",
           "comparator_error", "active_cm_mV", "readout_cm_mV")


def contrast(values, coefficients):
    terms = [(values[k], weight) for k, weight in coefficients.items()]
    if any(value is None for value, _ in terms):
        return None
    return sum(value * weight for value, weight in terms)


CONTRASTS = {"main_at_low1": {"MAIN_ONLY": 1, "BOTH": -1},
             "main_at_low2": {"STRONG": 1, "LOW_ONLY": -1},
             "low_at_main2": {"LOW_ONLY": 1, "BOTH": -1},
             "low_at_main4": {"STRONG": 1, "MAIN_ONLY": -1},
             "both_minus_base": {"STRONG": 1, "BOTH": -1},
             "interaction": {"STRONG": 1, "MAIN_ONLY": -1, "LOW_ONLY": -1, "BOTH": 1}}


def effects(arms):
    result = {}
    for metric in METRICS:
        values = {arm: arms[arm][metric] for arm in ARMS}
        absolute = {arm: abs(v) if v is not None else None for arm, v in values.items()}
        result[metric] = {name: {"signed": contrast(values, coef), "absolute_error": contrast(absolute, coef)}
                          for name, coef in CONTRASTS.items()}
    return result


def stats(values):
    valid = [v for v in values if v is not None]
    return {"available": len(valid), "missing": len(values) - len(valid),
            "mean": statistics.mean(valid) if valid else None,
            "median": statistics.median(valid) if valid else None,
            "min": min(valid) if valid else None, "max": max(valid) if valid else None}


def arm_summary(observations):
    summary = {"conversions": len(observations),
               "unresolved_by_bit": {"b" + str(6 - j): sum(row["raw_bits_msb_to_lsb"][j] is None
                                                              for row in observations) for j in range(7)}}
    for metric in METRICS:
        values = [row[metric] for row in observations]
        summary[metric] = {"signed": stats(values), "absolute": stats([abs(v) if v is not None else None for v in values])}
        if metric.endswith("_lsb") or metric in ("registered_error", "comparator_error"):
            summary[metric]["outside_one"] = sum(v is not None and abs(v) > 1 for v in values)
    for signal in ("plate", "handoff"):
        vals = [r[e+"_"+signal+"_lsb"] for r in observations for e in ("low", "main")]
        summary[signal+"_two_apertures"] = {"expected":len(vals), "available":sum(v is not None for v in vals),
                                            "outside_one":sum(v is not None and abs(v)>1 for v in vals)}
    for gate in ("common_mode_valid", "read_window_valid"):
        summary[gate] = {key: sum(r[gate] is v for r in observations)
                         for key, v in (("passed", True), ("failed", False), ("missing", None))}
    dac_good = [r for r in observations if r["sampled_dac_lsb"] is not None and abs(r["sampled_dac_lsb"]) <= 1]
    summary["dac_within_one"] = {"count":len(dac_good),
                                 "registered_available":sum(r["registered_error"] is not None for r in dac_good),
                                 "registered_outside_one":sum(r["registered_error"] is not None and
                                                              abs(r["registered_error"])>1 for r in dac_good)}
    return summary


def fixed_cohorts(slots):
    # Freeze membership on STRONG so a changed DAC denominator cannot masquerade as a repair.
    cohorts = {"strong_cm_failed": [], "strong_dac_good_registered_outside_one": []}
    for s in slots:
        st = s["arms"]["STRONG"]
        if st["common_mode_valid"] is False:
            cohorts["strong_cm_failed"].append(s)
        if (st["sampled_dac_lsb"] is not None and abs(st["sampled_dac_lsb"]) <= 1 and
                st["registered_error"] is not None and abs(st["registered_error"]) > 1):
            cohorts["strong_dac_good_registered_outside_one"].append(s)
    return {name:{"slots":len(chosen), "arms":{arm:arm_summary([s["arms"][arm] for s in chosen]) for arm in ARMS}}
            for name, chosen in cohorts.items()}


def load_report(path, sha, schema, array, count):
    obj = read_pinned(path, sha)
    require(obj["schema"] == schema and obj["status"] == "complete" and obj["diagnostic_only"] is True
            and obj["stage"] == obj["study_stage"] == "A" and obj["execution_account"] == "second"
            and obj["accepted_arrays"] == {"A": array} and array.isdigit()
            and obj["planned_cases"] == obj["completed_cases"] == count
            and obj["stage_frontend_pass"] is None and obj["full_112gs_adc_pass"] is None
            and obj["passing_hardware_groups"] == [], "wrong report, stage or array")
    return obj, by_index(obj["cases"], "case_index", count)


def compare(report, trial_sha256, control, strong):
    import study_design
    evidence = json.loads((BASE/"evidence.json").read_bytes())
    sources = []
    for path, tag in ((control, "control"), (strong, "strong")):
        pin = evidence[tag]
        sources.append(load_report(path, pin["report_sha256"], pin["schema"], pin["array"], 72))
    (base_r, base_c), (strong_r, strong_c) = sources
    trial_array = read_pinned(report, trial_sha256)["accepted_arrays"]["A"]
    trial_r, trial_c = load_report(report, trial_sha256, SCHEMA, trial_array, 48)
    auth = read_pinned(BASE/"AUTHORIZATION.json", trial_r["authorization_sha256"])
    require(auth["schema"] == SCHEMA and auth["stage"] == "A" and auth["corner"] == "tt"
            and auth["execution_account"] == "second" and auth["diagnostic_only"] is True
            and trial_r["manifest_sha256"] == digest((BASE/"SHA256SUMS.txt").read_bytes())
            and strong_r["control_report_sha256"] == trial_r["control_report_sha256"] == auth["control_report_sha256"] == evidence["control"]["report_sha256"]
            and strong_r["control_array"] == trial_r["control_array"] == auth["control_array"] == "817838"
            and trial_r["strong_control_array"] == auth["strong_control_array"] == "827610"
            and trial_r["strong_report_sha256"] == auth["strong_report_sha256"] == evidence["strong"]["report_sha256"]
            and trial_r["recovery_merge_sha256"] == evidence["prior_dummy_recovery"]["merge_sha256"]
            and trial_array not in ("817838","827610"), "trial authorization or historical report mismatch")
    slots, gates = [], []
    for family in range(8):
        for h, history in enumerate(HISTORIES):
            j, k = 9*family + 6 + h, 9*family + 3 + h
            bc, sc = base_c[j], strong_c[k]
            basepin, strongpin = control_pin(bc), control_pin(sc)
            require(all(sc[key] == v for key,v in basepin.items()), "STRONG control mismatch")
            cases = {"BOTH": (Path(control).parent,base_r,bc,j), "STRONG": (Path(strong).parent,strong_r,sc,k)}
            for m, arm in enumerate(("MAIN_ONLY", "LOW_ONLY")):
                i = 6*family+3*m+h
                c = trial_c[i]
                require(c["design"] == study_design.case_spec(i) and c["portable_sha256"] == auth["portable_sha256"][str(i)]
                        and all(c[key] == v for key,v in basepin.items()) and c["strong_control"] == strongpin
                        and auth["controls"][str(i)] == basepin and auth["strong_controls"][str(i)] == strongpin,
                        "mismatched trial family or control pins")
                cases[arm] = (Path(report).parent, trial_r, c, i)
            data = {}
            for arm, (directory, r, c, i) in cases.items():
                require(all(c["design"][field] == bc["design"][field] for field in PHYSICAL),
                        "mismatched hardware family")
                data[arm] = certified_case(directory, r, c, i, arm, history)
                gates.append(dict(family=family, history=history, arm=arm, array=c["array_id"], case_index=i,
                                  passed=c["stage_case_pass"], checks=c["checks"], slice_checks=c["slice_gate"]["checks"],
                                  hardware_group=c["design"]["hardware_group"], **control_pin(c)))
            for t in range(12):
                target = data["BOTH"][t][0]
                require(all(data[arm][t][0] == target for arm in ARMS), "mismatched conversion target or aperture timing")
                arms = {arm:data[arm][t][1] for arm in ARMS}
                slots.append(dict(family=family, history=history, conversion=t, target_code=target[0],
                                  target_diff_V=target[1], intended_edges_s=target[2], arms=arms,
                                  effects=effects(arms)))
    summary = {}
    for label in ("all",) + HISTORIES:
        chosen = [s for s in slots if label == "all" or s["history"] == label]
        summary[label] = {"arms": {arm:arm_summary([s["arms"][arm] for s in chosen]) for arm in ARMS},
                          "effects": {metric:{key:{scale:stats([s["effects"][metric][key][scale] for s in chosen])
                                                  for scale in ("signed","absolute_error")} for key in CONTRASTS}
                                      for metric in METRICS}}
    passing = {arm:[f for f in range(8) if all(x["passed"] for x in gates if x["family"]==f and x["arm"]==arm)]
               for arm in ARMS}
    return dict(schema=SCHEMA+"_comparison", evidence=evidence, trial_array=trial_array,
                trial_report_sha256=trial_sha256, diagnostic_only=True, stage_frontend_pass=None,
                full_112gs_adc_pass=None, diagnostic_families_meeting_original_gates=passing,
                matched_slots=len(slots), summary=summary, fixed_strong_cohorts=fixed_cohorts(slots),
                case_gates=gates, slots=slots)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("report", "trial-sha256", "control", "strong", "output"):
        parser.add_argument("--"+flag, required=True)
    args = parser.parse_args()
    result = compare(args.report, args.trial_sha256, args.control, args.strong)
    save_result(Path(args.output), result)


def save_result(path, result):
    payload = (json.dumps(result, allow_nan=False, ensure_ascii=False, separators=(",",":"))+"\n").encode("utf-8")
    if path.exists():
        require(path.read_bytes() == payload, "output already exists with different contents")
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".split-", delete=False) as handle:
        temp_path = Path(handle.name)
    try:
        temp_path.write_bytes(payload)
        try:
            if os.name == "nt":
                os.rename(temp_path, path)  # On Windows, rename fails if destination exists.
            else:
                os.link(temp_path, path)
        except FileExistsError:
            require(path.read_bytes() == payload, "another writer used the output path")
    finally:
        if temp_path.exists():
            temp_path.unlink()


if __name__ == "__main__":
    main()

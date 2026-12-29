"""Pair each loaded differential-output trial with its measured RC4ps control."""
import argparse
from hashlib import sha256
import json
from math import isclose, isfinite
from pathlib import Path


HERE = Path(__file__).resolve().parent
CONTROL_SHA = "603dfea3d908d79d042719dc7a77bce36da03a602c029978a927069808c627a3"
VLSB = 0.1 / 128
APERTURES = ("low", "main")
HISTORIES = {"plateau", "alternate", "multilevel"}
RATIOS = (6, 10, 18)
FACTORS = ("stimulus", "source_ohm", "hold_fF", "load_per_cell_ohm", "parallel_cells",
           "primary_tg_parallel", "degeneration_ohm", "bypass_tau_ps", "bypass_fF")
GATES = ("edges_pass", "source_target_pass", "handoff_diff_pass", "handoff_cm_pass",
         "primary_clock_train", "original_slice_code_gates")
INTERVALS = ("master_to_low", "low_to_main")


def need(condition, message):
    if not condition:
        raise ValueError(message)


def finite(value):
    need(type(value) in (int, float) and isfinite(value), "Invalid numeric observation")
    return value


def delta(a, b):
    return None if a is None or b is None else a - b


def contrast(trial, control):
    return {"trial": trial, "control": control, "change": delta(trial, control)}


def interval_metrics(row):
    """Validate extrema against each arm's own measured clock and keep compact metrics."""
    traces = row["rc_transient"]
    need(finite(traces["strobe_s"]) > 0, "Invalid trace strobe")
    master, low, main = row["measured_edges_s"]
    result = {}
    for name, start, end in (("master_to_low", master, low), ("low_to_main", low, main)):
        trace = traces[name]
        if trace is None:
            result[name] = None
            continue
        need(start is not None and end is not None and finite(start) < finite(end)
             and trace["start_s"] == trace["start"]["time_s"] == start
             and trace["end_s"] == trace["end"]["time_s"] == end
             and type(trace["sample_count"]) is int and trace["sample_count"] >= 2,
             "Transient interval mismatches measured edge")
        minimum, maximum = finite(trace["handoff_min_lsb"]), finite(trace["handoff_max_lsb"])
        swing = finite(trace["handoff_peak_to_peak_lsb"])
        residual = finite(trace["peak_abs_handoff_minus_hold_lsb"])
        need(minimum <= maximum and isclose(swing, maximum - minimum, abs_tol=1e-9)
             and residual == abs(finite(trace["signed_handoff_minus_hold_at_peak_lsb"]))
             and all(start <= finite(trace[field]) <= end for field in
                     ("handoff_min_time_s", "handoff_max_time_s", "peak_abs_handoff_minus_hold_time_s")),
             "Invalid extrema or timestamp")
        result[name] = {"swing_lsb": swing, "peak_abs_handoff_minus_hold_lsb": residual}
    return result


def measured_point(row, key):
    point = row[key]
    if point is None:
        return None, None, None
    volts = finite(point["diff_V"])
    error = finite(point["target_error_lsb"])
    need(isclose(error, (volts - row["target_diff_V"]) / VLSB, abs_tol=1e-8),
         "Reported differential error inconsistent with measured volts")
    return volts, error, finite(point["cm_error_mV"])


def aperture(a, b, edge, fraction):
    v, err, cm = measured_point(a, "handoff_at_" + edge)
    cv, cerr, ccm = measured_point(b, "handoff_at_" + edge)
    hv, herr, hcm = measured_point(a, "primary_hold_at_" + edge)
    chv, cherr, chcm = measured_point(b, "primary_hold_at_" + edge)
    predicted_v = None if cv is None else cv * fraction
    predicted_error = None if predicted_v is None else (predicted_v - b["target_diff_V"]) / VLSB
    return dict(handoff_diff_V=contrast(v, cv), hold_diff_V=contrast(hv, chv),
                handoff_error_lsb=contrast(err, cerr), hold_error_lsb=contrast(herr, cherr),
                handoff_cm_error_mV=contrast(cm, ccm), hold_cm_error_mV=contrast(hcm, chcm),
                handoff_minus_hold_lsb=contrast(delta(err, herr), delta(cerr, cherr)),
                change_in_abs_handoff_error_lsb=None if err is None or cerr is None else abs(err) - abs(cerr),
                scalar_predicted_diff_V=predicted_v, scalar_predicted_error_lsb=predicted_error,
                observed_minus_scalar_lsb=delta(err, predicted_error))


def ordered(case):
    rows = sorted(case["rows"], key=lambda row: row["conversion"])
    need([r["conversion"] for r in rows] == list(range(12)), "Missing or duplicated conversion")
    return rows


def compare(case, control, binding):
    trial, old = case["design"], control["design"]
    ci = binding["control_case_index"]
    need(case["state"] == control["state"] == "measured" and control["array_id"] == "794080"
         and case["stage"] == control["stage"] == case["control_stage"] == "A"
         and ci == control["case_index"] == control["local_index"] == old["index"]
         and ci == case["control_global_index"] == case["control_local_index"] == trial["control_case_index"]
         and case["case_index"] == case["local_index"] == trial["index"]
         and binding["control_sha256"] == control["portable_sha256"] == case["control_sha256"]
         and trial["control_hardware_group"] == old["hardware_group"]
         and all(trial[k] == old[k] for k in FACTORS), "Control index, physical input, history or factors differ")
    ratio = trial["shunt_ratio"]
    cells = old["parallel_cells"]
    fraction = ratio / (ratio + 2)
    need(ratio in RATIOS and cells in (4, 6) and old["hold_fF"] in (2.5, 5)
         and old["load_per_cell_ohm"] == 1100 and old["primary_tg_parallel"] == 3
         and old["source_ohm"] == 1 and old["degeneration_ohm"] in (125, 250)
         and old["bypass_tau_ps"] == 4 and old["bypass_fF"] * old["degeneration_ohm"] == 4000
         and isclose(trial["nominal_diff_fraction"], fraction)
         and isclose(trial["shunt_ohm"], ratio * round(old["load_per_cell_ohm"] / cells, 3)),
         "Unexpected shunt or RC4ps control")
    gates = case["checks"]
    need(all(type(gates[k]) is bool for k in GATES)
         and case["stage_case_pass"] is all(gates[k] for k in GATES), "Inconsistent case gate result")
    slots = []
    interval_counts = {name: {"trial": 0, "control": 0, "both": 0} for name in INTERVALS}
    interval_peaks = {name: {"trial": None, "control": None} for name in INTERVALS}
    for a, b in zip(ordered(case), ordered(control), strict=True):
        need(all(a[k] == b[k] for k in ("conversion", "target_code", "target_diff_V", "intended_edges_s")),
             "Mismatched target or nominal clock")
        slot = dict(conversion=a["conversion"], target_code=a["target_code"], target_diff_V=a["target_diff_V"],
                    apertures={e: aperture(a, b, e, fraction) for e in APERTURES})
        slots.append(slot)
        traces = {"trial": interval_metrics(a), "control": interval_metrics(b)}
        for name in INTERVALS:
            interval_counts[name]["both"] += all(trace[name] is not None for trace in traces.values())
            for arm, trace in traces.items():
                observation = trace[name]
                if observation is None:
                    continue
                interval_counts[name][arm] += 1
                peaks = interval_peaks[name][arm]
                if peaks is None:
                    peaks = interval_peaks[name][arm] = {}
                for metric, value in observation.items():
                    if metric not in peaks or value > peaks[metric]["value"]:
                        peaks[metric] = dict(value=value, conversion=a["conversion"])
    return dict(case_index=case["case_index"], control_case_index=ci, control_input_sha256=binding["control_sha256"],
                stage=case["stage"], group=trial["hardware_group"], control_group=old["hardware_group"],
                history=trial["stimulus"], shunt_ratio=ratio, nominal_diff_fraction=fraction,
                stage_case_pass=case["stage_case_pass"], interval_counts=interval_counts,
                interval_peaks=interval_peaks, slots=slots)


def peak(cases, edge, arm):
    entries = [(s["apertures"][edge]["handoff_error_lsb"][arm], c["history"], s["conversion"])
               for c in cases for s in c["slots"]]
    if any(v is None for v, _, _ in entries):
        return None
    value, history, conversion = max(entries, key=lambda e: abs(e[0]))
    return dict(absolute_lsb=abs(value), signed_lsb=value, history=history, conversion=conversion)


def physical_slot_difference(a, b):
    """Report a minus b in physical-voltage LSB units even if the target codes differ."""
    result = {}
    for edge in APERTURES:
        ea, eb = a["apertures"][edge], b["apertures"][edge]
        result[edge] = {}
        for key in ("handoff_diff_V", "hold_diff_V"):
            values = {}
            for arm in ("trial", "control"):
                diff = delta(ea[key][arm], eb[key][arm])
                values[arm] = None if diff is None else diff / VLSB
            result[edge][key.removesuffix("_V") + "_lsb"] = contrast(values["trial"], values["control"])
    return dict(target_codes=[a["target_code"], b["target_code"]], apertures=result)


def group_summary(cases):
    by_history = {c["history"]: c for c in cases}
    need(len(cases) == 3 and set(by_history) == HISTORIES and
         len({(c["stage"], c["group"], c["control_group"], c["shunt_ratio"]) for c in cases}) == 1,
         "Mixed hardware or incomplete three-history group")
    peaks = {arm: {e: peak(cases, e, arm) for e in APERTURES} for arm in ("trial", "control")}
    worst = {}
    for arm, p in peaks.items():
        worst[arm] = None if None in p.values() else max(v["absolute_lsb"] for v in p.values())
    p, m = by_history["plateau"]["slots"], by_history["multilevel"]["slots"]
    alternate = by_history["alternate"]["slots"]
    need(p[9]["target_code"] == m[9]["target_code"] == alternate[9]["target_code"] == 1,
         "Unexpected target in conversion 9")
    return dict(group=cases[0]["group"], control_group=cases[0]["control_group"], shunt_ratio=cases[0]["shunt_ratio"],
                peaks=peaks, worst_both_lsb=worst, change_in_worst_lsb=delta(worst["trial"], worst["control"]),
                original_gate_pass=all(c["stage_case_pass"] is True for c in cases),
                plateau_c9_minus_alternate_c9=physical_slot_difference(p[9], alternate[9]),
                plateau_c9_minus_multilevel_c9=physical_slot_difference(p[9], m[9]),
                plateau_c11_minus_multilevel_c6=physical_slot_difference(p[11], m[6]))


def run(report_path, control_path):
    raw, baseline = Path(report_path).read_bytes(), Path(control_path).read_bytes()
    need(sha256(baseline).hexdigest() == CONTROL_SHA, "Wrong measured 794080 report")
    old = json.loads(baseline)
    controls = {c["case_index"]: c for c in old["cases"]}
    auth_bytes = (HERE / "AUTHORIZATION.json").read_bytes()
    auth, report = json.loads(auth_bytes), json.loads(raw)
    need(auth["control_report_sha256"] == CONTROL_SHA and str(auth["control_array"]) == "794080"
         and auth["full_secondary_loading"] is True and old["accepted_arrays"] == {"A": "794080"}
         and set(controls) == set(range(72)), "Unbound control context")
    need(report["schema"] == auth["schema"] and report["authorization_sha256"] == sha256(auth_bytes).hexdigest()
         and report["manifest_sha256"] == sha256((HERE / "SHA256SUMS.txt").read_bytes()).hexdigest()
         and report["status"] == "complete" and report["stage"] == "A" and set(report["accepted_arrays"]) == {"A"}
         and report["planned_cases"] == report["completed_cases"] == len(report["cases"]) == 72
         and {c["case_index"] for c in report["cases"]} == set(range(72)), "Incomplete or unbound trial report")
    cases, groups, used = [], {}, {}
    for c in sorted(report["cases"], key=lambda case: case["case_index"]):
        key = str(c["case_index"])
        pin = auth["controls"][key]
        need(c["portable_sha256"] == auth["portable_sha256"][key]
             and c["array_id"] == report["accepted_arrays"]["A"], "Wrong trial input or array")
        result = compare(c, controls[pin["control_case_index"]], pin)
        cases.append(result)
        groups.setdefault(result["group"], []).append(result)
        used.setdefault(result["control_case_index"], []).append(result["shunt_ratio"])
    need(len(groups) == len(used) == 24 and all(tuple(sorted(v)) == RATIOS for v in used.values()),
         "Wrong matched control inventory")
    summaries = [group_summary(group) for group in groups.values()]
    winners = {g["group"] for g in summaries if g["original_gate_pass"]}
    need(winners == set(report["passing_hardware_groups"]) and report["stage_frontend_pass"] is bool(winners)
         and report["full_112gs_adc_pass"] is None, "Inconsistent original gate result")
    counts = {name: {arm: sum(c["interval_counts"][name][arm] for c in cases)
                     for arm in ("trial", "control", "both")} for name in INTERVALS}
    return dict(schema=auth["schema"], report_sha256=sha256(raw).hexdigest(), control_sha256=CONTROL_SHA,
                paired_cases=len(cases), paired_slots=sum(len(c["slots"]) for c in cases), distinct_controls=len(used),
                observed_interval_counts=counts, groups=summaries, cases=cases,
                stage_frontend_pass=bool(winners), full_112gs_adc_pass=None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--control-report", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.report, args.control_report), indent=2, allow_nan=False))

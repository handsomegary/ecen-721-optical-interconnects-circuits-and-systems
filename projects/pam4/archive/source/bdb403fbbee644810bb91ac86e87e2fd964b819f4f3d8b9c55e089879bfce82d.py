"""Compare measured master acquisition, hold motion, and the driven handoff at matched times."""
import argparse
import json
from pathlib import Path

import compare_study as comparison
import study_design as design


EDGES = ("master", "low", "main")
OUTPUT_EDGES = ("low", "main")
CONTRASTS = (("FOLLOW", "native"), ("CAPTURE", "FOLLOW"), ("TARGET", "CAPTURE"))
TOLERANCES = dict(clock_ps=0.1, gate_law_V=1e-6, equivalent_diff_lsb=0.25, equivalent_cm_mV=0.25)


def difference(a, b):
    return None if a is None or b is None else a - b


def observe(slot, side):
    data = {}
    for edge in EDGES:
        reading = slot["edges"][edge]
        time = reading[side + "_time_s"]
        values = {"time_ps": None if time is None else 1e12 * time}
        if side == "trial":
            values["gate_law"] = reading["trial_gate_law"]
        for node in ("hold", "handoff", "cml_input"):
            v = reading["nodes"][node][side]
            values[node] = None if v is None else {k: v[k] for k in ("diff_V", "cm_V", "target_error_lsb")}
        data[edge] = values
    return data


def value(arm, edge, node, field):
    sample = arm[edge][node]
    return None if sample is None else sample[field]


def within(a, b, tolerance):
    change = difference(a, b)
    return change is not None and abs(change) <= tolerance


def fixture_issues(record):
    arms = record["arms"]
    native = arms["native"]
    reasons = set()
    for mode in design.MODES:
        arm = arms[mode]
        if not all(record["aperture_checks"][mode].values()):
            reasons.add(mode + "_clock_or_source_gate")
        for edge in EDGES:
            if not within(arm[edge]["time_ps"], native[edge]["time_ps"], TOLERANCES["clock_ps"]):
                reasons.add(mode + "_clock_alignment")
            hold_cm = value(arm, edge, "hold", "cm_V")
            gate_cm = value(arm, edge, "cml_input", "cm_V")
            if not within(gate_cm, hold_cm, TOLERANCES["gate_law_V"]):
                reasons.add(mode + "_gate_common_mode_law")
            if not within(value(arm, edge, "cml_input", "diff_V"), arm[edge]["gate_law"]["diff_V"],
                          TOLERANCES["gate_law_V"]):
                reasons.add(mode + "_bracket_gate_differential_law")
            if not within(gate_cm, value(arms["FOLLOW"], edge, "cml_input", "cm_V"),
                          TOLERANCES["equivalent_cm_mV"] * 1e-3):
                reasons.add(mode + "_common_mode_changed_from_follow")
            if mode == "FOLLOW" or edge in OUTPUT_EDGES:
                reference = {"FOLLOW": value(arm, edge, "hold", "diff_V"),
                             "CAPTURE": value(native, "master", "hold", "diff_V"),
                             "TARGET": record["target_diff_V"]}[mode]
                if not within(value(arm, edge, "cml_input", "diff_V"), reference, TOLERANCES["gate_law_V"]):
                    reasons.add(mode + "_gate_differential_law")
            for node in ("hold", "handoff") if edge in OUTPUT_EDGES else ("hold",):
                if value(arm, edge, node, "diff_V") is None:
                    reasons.add(mode + "_missing_" + node)
                if mode == "FOLLOW":
                    if not within(value(arm, edge, node, "target_error_lsb"),
                                  value(native, edge, node, "target_error_lsb"), TOLERANCES["equivalent_diff_lsb"]):
                        reasons.add("FOLLOW_native_" + node + "_differential")
                    if not within(value(arm, edge, node, "cm_V"), value(native, edge, node, "cm_V"),
                                  TOLERANCES["equivalent_cm_mV"] * 1e-3):
                        reasons.add("FOLLOW_native_" + node + "_common_mode")
        if not within(value(arm, "master", "hold", "target_error_lsb"),
                      value(native, "master", "hold", "target_error_lsb"), TOLERANCES["equivalent_diff_lsb"]):
            reasons.add(mode + "_master_acquisition_changed")
    return sorted(reasons)


def slot_summary(record):
    arms = record["arms"]
    issues = fixture_issues(record)
    metrics = {}
    for mode, arm in arms.items():
        gate_name = "hold" if mode == "native" else "cml_input"
        gate_master = value(arm, "master", gate_name, "target_error_lsb")
        row = {"master_hold_error_lsb": value(arm, "master", "hold", "target_error_lsb")}
        for edge in OUTPUT_EDGES:
            gate = value(arm, edge, gate_name, "target_error_lsb")
            handoff = value(arm, edge, "handoff", "target_error_lsb")
            row[edge + "_gate_error_lsb"] = gate
            row[edge + "_gate_change_since_master_lsb"] = difference(gate, gate_master)
            row[edge + "_handoff_error_lsb"] = handoff
            row[edge + "_handoff_minus_gate_lsb"] = difference(handoff, gate)
        metrics[mode] = row
    deltas = {}
    for mode, ref in CONTRASTS:
        edges = {}
        for edge in OUTPUT_EDGES:
            a, b = (metrics[m][edge + "_handoff_error_lsb"] for m in (mode, ref))
            edges[edge] = dict(signed_change_lsb=difference(a, b),
                               absolute_error_reduction_lsb=None if a is None or b is None else abs(b) - abs(a))
        deltas[mode + "_vs_" + ref] = edges
    return dict(**record, eligible=not issues, fixture_issues=issues, metrics=metrics, contrasts=deltas)


def family_summary(records):
    expected = {(h, k) for h in design.STIMULI for k in range(12)}
    comparison.require(set(records) == expected, "Incomplete matched history and conversion coverage")
    slots = [slot_summary(records[key]) for key in sorted(records)]
    eligible = [s for s in slots if s["eligible"]]
    peaks = {}
    for mode in ("native", *design.MODES):
        peaks[mode] = {
            edge: comparison.peak((s["metrics"][mode][edge + "_handoff_error_lsb"], s["history"], s["conversion"], edge)
                                  for s in eligible) for edge in OUTPUT_EDGES
        }
    counts = {}
    for mode, ref in CONTRASTS:
        key = mode + "_vs_" + ref
        counts[key] = {}
        for edge in OUTPUT_EDGES:
            changes = [s["contrasts"][key][edge]["absolute_error_reduction_lsb"] for s in eligible]
            counts[key][edge] = dict(eligible_apertures=len(changes), improved_at_least_1lsb=sum(x >= 1 for x in changes),
                                     worsened_at_least_1lsb=sum(x <= -1 for x in changes))
    return dict(eligible_slots=len(eligible), total_slots=len(slots), all_slots_eligible=len(eligible) == len(slots),
                eligible_handoff_peaks=peaks, eligible_handoff_contrasts=counts, slots=slots)


def summarize(trial, controls, trial_sha256):
    paired = comparison.compare(trial, controls, trial_sha256)
    families = {}
    for case in paired["cases"]:
        spec = design.case_spec(case["case"])
        group = families.setdefault(spec["control_hardware_group"], {})
        mode = case["mode"]
        for slot in case["slots"]:
            key = case["history"], slot["conversion"]
            native = observe(slot, "control")
            record = group.setdefault(key, dict(history=key[0], conversion=key[1], target_code=slot["target_code"],
                target_diff_V=slot["target_diff_V"], control_case=case["control"], arms={"native": native},
                aperture_checks={}))
            comparison.require(record["arms"]["native"] == native and mode not in record["arms"]
                               and case["control"] == record["control_case"] and record["target_diff_V"] == slot["target_diff_V"],
                               "Inconsistent matched native, target, or duplicate arm")
            record["arms"][mode] = observe(slot, "trial")
            record["aperture_checks"][mode] = {k: slot[k] for k in ("edges_pass", "source_target_pass")}
    results = {name: family_summary(rows) for name, rows in families.items()}
    return dict(array_id=paired["array_id"], trial_sha256=trial_sha256, native_report_sha256=paired["native_report_sha256"],
                native_control_array="794080", diagnostic_only=True, tolerances=TOLERANCES,
                eligible_slots=sum(r["eligible_slots"] for r in results.values()), total_slots=sum(r["total_slots"] for r in results.values()),
                families=results, passing_hardware_groups=[], stage_frontend_pass=None, full_112gs_adc_pass=None)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--trial", type=Path, required=True)
    cli.add_argument("--controls", type=Path, required=True)
    cli.add_argument("--trial-sha256", required=True)
    args = cli.parse_args()
    print(json.dumps(summarize(args.trial, args.controls, args.trial_sha256), indent=2, allow_nan=False))

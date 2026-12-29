"""Summarize original SAR codes after separately controlling the two handoff apertures."""
import argparse
from collections import Counter
import json
from pathlib import Path

import compare_study as comparison


def code_counts(slots, code_key):
    counts = Counter(dict(slots=len(slots), comparator_available=0, register_available=0, agreements=0,
                          comparator_exact=0, register_exact=0, comparator_within_one=0, register_within_one=0,
                          agreed_exact=0, agreed_within_one=0))
    for slot in slots:
        code = slot[code_key]
        for key, label in (("comparator_error", "comparator"), ("registered_error", "register")):
            error = code[key]
            if error is not None:
                counts[label+"_available"] += 1
                counts[label+"_exact"] += error == 0
                counts[label+"_within_one"] += abs(error) <= 1
        if code["comparator_registered_agreement"]:
            counts["agreements"] += 1
            counts["agreed_exact"] += code["comparator_error"] == 0
            counts["agreed_within_one"] += abs(code["comparator_error"]) <= 1
    return dict(counts)


def edge_class(slot, side):
    observations = [slot["edges"][e][side].get("handoff") for e in ("low", "main")]
    if any(node is None for node in observations):
        return "missing"
    low, main = (abs(node["target_error_lsb"]) <= 1 for node in observations)
    return "both" if low and main else "low_only" if low else "main_only" if main else "neither"


def describe(cases):
    slots = [s for c in cases for s in c["slots"]]
    valid = [s for s in slots if s["fixture_valid"]]
    peaks = {}
    for edge in ("low", "main"):
        for node in ("handoff", "secondary_"+edge):
            values = [(s["edges"][edge]["trial"][node]["target_error_lsb"], c["case"], c["history"],
                       s["conversion"], s["target_code"]) for c in cases for s in c["slots"] if s["fixture_valid"]]
            peak = max(values, key=lambda t: abs(t[0])) if values else None
            peaks[edge+"_"+node] = dict(zip(("signed_error_lsb", "case", "history", "conversion", "target_code"), peak)) if peak else None
    issues = Counter(i for s in slots for e in s["edges"].values() for i in e["issues"])
    cases_by_name = {k:sum(c["checks"][k] for c in cases) for k in comparison.CHECKS}
    gates = Counter(k for c in cases for k in c["slice_gate"]["failed_checks"])
    by_class = {}
    for label in ("both", "low_only", "main_only", "neither", "missing"):
        observed = [s for s in valid if edge_class(s,"trial")==label]
        matched = [s for s in valid if edge_class(s,"control")==label]
        by_class[label] = dict(trial=code_counts(observed, "trial_code"), control=code_counts(matched, "control_code"))
    return dict(cases=len(cases), slots=len(slots), eligible_slots=len(valid), invalid_slot_count=len(slots)-len(valid),
                fixture_issues_by_edge=dict(issues), original_checks_pass_count=cases_by_name,
                original_slice_failed_checks=dict(gates), cases_meeting_all_original_gates=sum(c["stage_case_pass"] for c in cases),
                original_case_outcomes=[dict(case=c["case"], history=c["history"], checks=c["checks"], slice_gate=c["slice_gate"])
                                        for c in cases], eligible_trial_codes=code_counts(valid, "trial_code"),
                same_slot_r0_codes=code_counts(valid, "control_code"), measured_handoff_within_one_lsb=by_class,
                worst_eligible_errors=peaks)


def build_summary(report):
    groups = {}
    modes = {m:[] for m in ("LOW","MAIN","BOTH")}
    for case in report["cases"]:
        mode, family, history = case["mode"], case["family"], case["history"]
        comparison.require(mode in modes, "Unknown mode")
        siblings = groups.setdefault(family, {}).setdefault(history, {})
        comparison.require(mode not in siblings, "Duplicate history arm")
        siblings[mode] = case
        modes[mode].append(case)
    comparison.require(len(groups)==8 and all(set(histories)=={"plateau","alternate","multilevel"}
        for histories in groups.values()), "Incomplete family and history inventory")
    joint_eligible = 0
    matched_by_mode = {m:[] for m in modes}
    for histories in groups.values():
        for arms in histories.values():
            comparison.require(set(arms)==set(modes) and len({c["control"] for c in arms.values()})==1,
                               "Unmatched R0 control or missing window")
            slot_sets = {m:comparison.indexed(c["slots"],"conversion",range(12)) for m,c in arms.items()}
            for i in range(12):
                slots = {m:d[i] for m,d in slot_sets.items()}
                reference = slots["BOTH"]
                comparison.require(all(s["control_code"] == reference["control_code"] and s["target_code"] == reference["target_code"]
                                   and s["target_diff_V"] == reference["target_diff_V"] for s in slots.values()),
                                   "Unequal controls or targets")
                if all(s["fixture_valid"] for s in slots.values()):
                    joint_eligible += 1
                    for m,s in slots.items():
                        matched_by_mode[m].append(s)
    return dict(array_id=report["array_id"], trial_sha256=report["measured_trial_report_sha256"],
                control_sha256=report["native_report_sha256"], control_array="805029", diagnostic_only=True,
                trial_slots=864, unique_control_slots=288, jointly_eligible_slots=joint_eligible,
                code_counts_on_same_eligible_conversions={**{m:code_counts(slots,"trial_code")
                      for m,slots in matched_by_mode.items()}, "R0":code_counts(matched_by_mode["BOTH"],"control_code")},
                arms={m:describe(cases) for m,cases in modes.items()},
                by_family={family:{mode:describe([arms[mode] for arms in histories.values()]) for mode in modes}
                           for family,histories in groups.items()},
                diagnostic_groups_meeting_original_gates=report["diagnostic_groups_meeting_original_gates"],
                passing_hardware_groups=[], stage_frontend_pass=None, full_112gs_adc_pass=None)


def summarize(trial_path, control_path, trial_sha256):
    return build_summary(comparison.compare(trial_path,control_path,trial_sha256))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trial", required=True, type=Path)
    parser.add_argument("--controls", required=True, type=Path)
    parser.add_argument("--trial-sha256", required=True)
    args = parser.parse_args()
    print(json.dumps(summarize(args.trial,args.controls,args.trial_sha256),separators=(",", ":"),allow_nan=False))

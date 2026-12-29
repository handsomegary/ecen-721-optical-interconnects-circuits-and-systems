"""Compare secondary acquisition and the original SAR code decisions in matched slots."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median

import compare_study as comparison


MODES = comparison.design.MODES
CONTRASTS = (("PARK","STRONG"), ("ANTI","PARK"), ("SYNC","PARK"), ("ANTI","SYNC"))
POINTS = ("low_plate", "main_plate", "sampled_dac")
CM = ("low_cm", "main_cm", "sampled_dac_cm", "active_last_read_change_mV", "readout_565_change_mV")


def observe(slot, side):
    low, main = (slot["edges"][e][side]["secondary_"+e] for e in ("low","main"))
    return dict(code=slot[side+"_code"], bits=slot[side+"_bits"],
                low_cm=low["cm_error_mV"], main_cm=main["cm_error_mV"], sampled_dac_cm=slot[side+"_sampled_dac"]["cm_error_mV"],
                **{k:slot[side+"_common_mode"][k] for k in CM[-2:]}, low_plate=low["target_error_lsb"], main_plate=main["target_error_lsb"],
                sampled_dac=slot[side+"_sampled_dac"]["target_error_lsb"])


def mode_stats(frames, mode):
    records = [f["arms"][mode] for f in frames]
    codes = [r["code"] for r in records]
    stats = dict(conversions=len(frames))
    for field, label in (("registered_error","registered"), ("comparator_error","comparator")):
        errors = [c[field] for c in codes if c[field] is not None]
        stats[label] = dict(available=len(errors), unavailable=len(codes)-len(errors), exact=errors.count(0),
                            within_one=sum(abs(e)<=1 for e in errors), outside_one=sum(abs(e)>1 for e in errors))
    stats["agreement"] = sum(c["comparator_registered_agreement"] for c in codes)
    by_acquisition = {}
    for key, within_one in (("within_one_lsb",True), ("outside_one_lsb",False)):
        subset = [r["code"] for r in records if (abs(r["sampled_dac"])<=1) == within_one]
        errors = [c["registered_error"] for c in subset if c["registered_error"] is not None]
        by_acquisition[key] = dict(conversions=len(subset), register_available=len(errors),
            register_within_one=sum(abs(e)<=1 for e in errors), register_outside_one=sum(abs(e)>1 for e in errors),
            comparator_available=sum(c["comparator_error"] is not None for c in subset))
    stats["codes_by_sampled_dac_error_at_67ps"] = by_acquisition
    stats["unresolved_trials_by_bit"] = {"b"+str(6-i):sum(r["bits"][i] is None for r in records) for i in range(7)}
    stats["samples"] = {}
    for point in POINTS:
        errors = [r[point] for r in records]
        peak = max(frames, key=lambda f:abs(f["arms"][mode][point]), default=None)
        stats["samples"][point] = dict(
            median_abs_error_lsb=median(map(abs,errors)) if errors else None,
            within_one=sum(abs(x)<=1 for x in errors),
            worst=None if peak is None else dict(control_case=peak["control_case"], case=peak["cases"][mode],
                history=peak["history"], conversion=peak["conversion"], target_code=peak["target_code"],
                signed_error_lsb=peak["arms"][mode][point],code=peak["arms"][mode]["code"]))
    joint = Counter()
    for r in records:
        cm_fail = max(abs(r[k]) for k in CM[-2:]) > 10
        err = r["code"]["registered_error"]
        code_class = "missing" if err is None else "outside" if abs(err)>1 else "within"
        bits = "unresolved" if None in r["bits"] else "resolved"
        joint[(cm_fail,code_class,bits)] += 1
    stats["cm_register_resolution"] = [dict(cm_fail=key[0], register_within_one_class=key[1],
        raw_decision=key[2], n=n) for key,n in sorted(joint.items())]
    stats["common_mode_mV"] = {}
    for key in CM:
        values = [r[key] for r in records]
        stats["common_mode_mV"][key] = dict(median_signed=median(values) if values else None,
            median_abs=median(map(abs,values)) if values else None, worst_abs=max(map(abs,values), default=None))
    stats["outside_native_common_mode_gate"] = sum(max(abs(r[k]) for k in CM[-2:]) > 10 for r in records)
    return stats


def paired_effect(frames, mode, reference):
    result = {}
    for point in POINTS:
        delta = [abs(f["arms"][mode][point])-abs(f["arms"][reference][point]) for f in frames]
        result[point] = dict(count=len(delta), median_change_in_absolute_error_lsb=median(delta) if delta else None,
                             improved_by_at_least_one_lsb=sum(d<=-1 for d in delta),
                             worsened_by_at_least_one_lsb=sum(d>=1 for d in delta))
    for field in ("registered_error", "comparator_error"):
        pairs = [(f["arms"][mode]["code"][field], f["arms"][reference]["code"][field]) for f in frames]
        valid = [(v,b) for v,b in pairs if v is not None and b is not None]
        result[field] = dict(both_available=len(valid), moved_into_one=sum(abs(v)<=1<abs(b) for v,b in valid),
                             moved_out_of_one=sum(abs(b)<=1<abs(v) for v,b in valid),
                             newly_available=sum(v is not None and b is None for v,b in pairs),
                             newly_unavailable=sum(v is None and b is not None for v,b in pairs))
    result["common_mode_paired_mV"] = {}
    for key in CM:
        deltas = [f["arms"][mode][key]-f["arms"][reference][key] for f in frames]
        result["common_mode_paired_mV"][key] = dict(median_signed_change=median(deltas) if deltas else None,
            median_change_in_absolute_mV=median([abs(f["arms"][mode][key])-abs(f["arms"][reference][key])
                                                  for f in frames]) if frames else None)
    return result


def describe(frames):
    return dict(joint_eligible=len(frames), arms={m:mode_stats(frames,m) for m in ("STRONG",*MODES)},
                paired_effects={m+"_vs_"+b:paired_effect(frames,m,b) for m,b in CONTRASTS})


def build_summary(report):
    grouped = {}
    case_checks = {m:[] for m in ("STRONG",*MODES)}
    invalid = []
    for case in report["cases"]:
        mode, family, history = case["mode"], case["family"], case["history"]
        siblings = grouped.setdefault((family,history), {})
        comparison.require(mode in MODES and mode not in siblings, "Duplicate or unknown arm")
        siblings[mode] = case
        case_checks[mode].append(dict(case=case["case"], family=family, history=history, checks=case["checks"],
                                  slice_gate=case["slice_gate"], stage_case_pass=case["stage_case_pass"]))
    families = sorted({family for family,_ in grouped})
    comparison.require(len(families)==8 and set(grouped)=={(f,h) for f in families for h in comparison.design.STIMULI},
                       "Family or input history missing")
    frames = []
    for (family,history), arms in grouped.items():
        comparison.require(set(arms)==set(MODES) and len({c["control"] for c in arms.values()})==1,
                           "Incomplete or mismatched matched intervention arms")
        ref = arms["PARK"]
        case_checks["STRONG"].append(dict(case=ref["control"], family=family, history=history,
            checks=ref["control_checks"], slice_gate=ref["control_slice_gate"], stage_case_pass=all(ref["control_checks"].values())))
        slots_by_mode = {m:comparison.indexed(c["slots"],"conversion",range(12)) for m,c in arms.items()}
        for k in range(12):
            slots = {m:rows[k] for m,rows in slots_by_mode.items()}
            exemplar = slots["PARK"]
            comparison.require(all(s["control_code"]==exemplar["control_code"] and s["control_bits"]==exemplar["control_bits"]
                and s["target_diff_V"]==exemplar["target_diff_V"] and s["target_code"]==exemplar["target_code"]
                for s in slots.values()), "Different original decisions or targets")
            problems = {}
            for mode, slot in slots.items():
                if not slot["fixture_valid"]:
                    issues = [edge + "_" + issue for edge, evidence in slot["edges"].items() for issue in evidence["issues"]]
                    issues.extend(flag for flag in ("edges_pass", "source_target_pass") if not slot[flag])
                    issues.extend(side+"_sampled_dac_missing" for side in ("trial","control") if slot[side+"_sampled_dac"] is None)
                    problems[mode] = issues
            if problems:
                invalid.append(dict(family=family,history=history,conversion=k,invalid_arms=problems))
                continue
            frames.append(dict(family=family, history=history, conversion=k, control_case=ref["control"],
                          target_code=exemplar["target_code"], early_strong_sentinel=exemplar["retained_early_strong_good_dac_wrong_register"],
                          cases={"STRONG":ref["control"],**{m:c["case"] for m,c in arms.items()}},
                          arms={"STRONG":observe(exemplar,"control"),**{m:observe(s,"trial") for m,s in slots.items()}}))
    gate_counts = {}
    for m, records in case_checks.items():
        gate_counts[m] = dict(cases=len(records), original_checks_pass_count={k:sum(r["checks"][k] for r in records) for k in comparison.CHECKS},
                            cases_meeting_all_original_gates=sum(r["stage_case_pass"] for r in records),
                            failed_slice_checks=dict(Counter(k for r in records for k in r["slice_gate"]["failed_checks"])), cases_detail=records)
    return dict(array_id=report["array_id"], trial_sha256=report["measured_trial_report_sha256"],
                control_sha256=report["native_report_sha256"], control_array="827610", control_arm="STRONG",
                trial_to_control_slots=report["trial_to_control_slots"], unique_control_slots=288,
                diagnostic_only=True, all_histories=describe(frames), invalid_slot_count=len(invalid), invalid_slots=invalid,
                by_history={h:describe([f for f in frames if f["history"]==h]) for h in comparison.design.STIMULI},
                by_target={str(code):describe([f for f in frames if f["target_code"]==code])
                           for code in sorted({f["target_code"] for f in frames})},
                fixed_native_strong_good_dac_wrong_register=describe([f for f in frames if abs(f["arms"]["STRONG"]["sampled_dac"])<=1
                    and f["arms"]["STRONG"]["code"]["registered_error"] is not None and abs(f["arms"]["STRONG"]["code"]["registered_error"])>1]),
                fixed_native_early_strong_good_dac_wrong_register=describe([f for f in frames if f["early_strong_sentinel"]]),
                fixed_native_strong_readout_cm_failure=describe([f for f in frames if abs(f["arms"]["STRONG"]["readout_565_change_mV"])>10]),
                by_family={q:describe([f for f in frames if f["family"]==q]) for q in families},
                original_gate_counts=gate_counts, diagnostic_groups_meeting_original_gates=report["diagnostic_groups_meeting_original_gates"],
                passing_hardware_groups=[], stage_frontend_pass=None, full_112gs_adc_pass=None)


def summarize(trial_path, control_path, trial_sha256):
    return build_summary(comparison.compare(trial_path,control_path,trial_sha256))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trial", required=True, type=Path)
    parser.add_argument("--controls", required=True, type=Path)
    parser.add_argument("--trial-sha256", required=True)
    args = parser.parse_args()
    print(json.dumps(summarize(args.trial,args.controls,args.trial_sha256),separators=(",",":"),allow_nan=False))

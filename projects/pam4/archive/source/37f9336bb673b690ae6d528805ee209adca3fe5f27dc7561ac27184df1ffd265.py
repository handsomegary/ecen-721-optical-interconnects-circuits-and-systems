"""Compare two measured main-switch controls with parked and early-release assist fingers."""
import argparse
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARENT = "PAM4_TI112_SPLIT_SWITCH_ACCT2_TT_20261208"
BASELINE = "PAM4_TI112_HANDOFF_TARGET_ACCT2_TT_20261204"
CONTROL_REPORT = "d70374ec8a6a53f36d8dc0ddfea34aa273d15d90a7493101b8a20156106773aa"
BASELINE_REPORT = "e307bd78edf5eb332293258bc18be7e199b8523c202d6b9c5f3adb822c7027f3"
READER_SHA = "b3cf85b2260bb7dbce019d1ad24d6a5c9648d0ea307e2998e06d4dcaed602095"
ARMS = ("BOTH", "MAIN_ONLY", "PARKED", "EARLY_OFF")
TRIAL_ARMS = ARMS[2:]
HISTORIES = ("plateau", "alternate", "multilevel")
COMPARISONS = {
    "parked_minus_both": ("PARKED", "BOTH"),
    "early_off_minus_parked": ("EARLY_OFF", "PARKED"),
    "early_off_minus_main_only": ("EARLY_OFF", "MAIN_ONLY"),
    "main_only_minus_both": ("MAIN_ONLY", "BOTH"),
}
WITNESSES = ("slot_start","opens_pre","opens_mid","opens_post","early_pre","early_mid","early_post",
             "main_pre","main_mid","main_post")


def need(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


@lru_cache(maxsize=1)
def reader():
    # Use the identical receipt validator and SAR/plate metrics used to establish the controls.
    package = Path(os.environ.get("PAM4_SPLIT_PACKAGE", HERE.parent / PARENT))
    path = package / "compare_study.py"
    need(digest(path) == READER_SHA, "Changed 833681 native measurement reader")
    spec = spec_from_file_location("main_assist_native_observations", path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    # Both new modes retain the four physical main units and the single low unit.
    module.SIZES.update(PARKED=(4,1), EARLY_OFF=(4,1))
    return module


def witness_data(row, wave, mode):
    import study_case
    study_case.verify_witness(row, wave, mode)
    return {label: ({key:point[key] for key in ("time_s","clock_V","nodes")} if point is not None else None)
            for label,point in row["assist_witness"].items()}


def difference(a, b):
    return None if a is None or b is None else a - b


def summarize(group):
    result = {}
    for name in ARMS:
        observations = [r["arms"][name] for r in group]
        summary = reader().arm_summary(observations)
        summary["conversions_with_unresolved_bits"] = sum(None in r["raw_bits_msb_to_lsb"] for r in observations)
        for key in ("registered_error","comparator_error"):
            summary[key]["available_conversions"] = sum(r[key] is not None for r in observations)
        result[name] = summary
    return result


def witness_changes(witnesses):
    changes = {}
    for prefix in ("early", "main"):
        before, after = witnesses[prefix+"_pre"]["nodes"], witnesses[prefix+"_post"]["nodes"]
        changes[prefix] = {key:{field:after[key][field]-before[key][field] for field in ("diff_V","cm_V")}
                           for key in ("secondary_main","secondary_low","handoff")}
    return changes


def edge_summary(group):
    # Diff/CM movement across each 2 ps edge bracket, in volts. Clock signs are available per slot.
    return {mode:{edge:{node:{field:reader().stats([s["witness_changes"][mode][edge][node][field] for s in group])
                               for field in ("diff_V","cm_V")} for node in ("secondary_main","secondary_low","handoff")}
                  for edge in ("early","main")} for mode in TRIAL_ARMS}


def fixed_cohorts(slots):
    by_name = {"main_registered_outside_one":[], "main_plateau_registered_outside_one":[],
               "main_common_mode_failed":[], "main_dac_within_one_registered_outside_one":[]}
    for slot in slots:
        obs = slot["arms"]["MAIN_ONLY"]
        wrong = obs["registered_error"] is not None and abs(obs["registered_error"]) > 1
        if wrong:
            by_name["main_registered_outside_one"].append(slot)
            if slot["history"] == "plateau":
                by_name["main_plateau_registered_outside_one"].append(slot)
            if obs["sampled_dac_lsb"] is not None and abs(obs["sampled_dac_lsb"]) <= 1:
                by_name["main_dac_within_one_registered_outside_one"].append(slot)
        if obs["common_mode_valid"] is False:
            by_name["main_common_mode_failed"].append(slot)
    need([len(v) for v in by_name.values()] == [40,24,48,4], "Unexpected native MAIN_ONLY cohort sizes")
    return {name:{"slots":[[s["family"],s["history"],s["conversion"]] for s in chosen],
                  "per_arm":summarize(chosen), "transition_steps_V":edge_summary(chosen)} for name,chosen in by_name.items()}


def compare(report_path, trial_sha256, control_path, baseline_path):
    import study_design
    import study_case
    native = reader()
    report_path, control_path, baseline_path = map(Path, (report_path, control_path, baseline_path))
    base_report, base_cases = native.load_report(baseline_path, BASELINE_REPORT, BASELINE.lower(), "817838", 72)
    control_report, control_cases = native.load_report(control_path, CONTROL_REPORT, PARENT.lower(), "833681", 48)
    job = native.read_pinned(report_path, trial_sha256)["accepted_arrays"]["A"]
    need(job not in ("817838","833681","827610"), "Trial reuses a control job")
    trial_report, trials = native.load_report(report_path, trial_sha256, HERE.name.lower(), job, 48)
    manifest = HERE / "SHA256SUMS.txt"
    auth = native.read_pinned(HERE/"AUTHORIZATION.json", trial_report["authorization_sha256"])
    need(digest(manifest) == trial_report["manifest_sha256"] and
         manifest.read_text("ascii").splitlines().count(trial_report["authorization_sha256"]+"  AUTHORIZATION.json")==1
         and auth["schema"] == trial_report["schema"] and auth["execution_account"] == "second"
         and auth["stage"] == "A" and auth["corner"] == "tt" and auth["diagnostic_only"] is True
         and trial_report["control_array"] == auth["control_array"] == "833681"
         and trial_report["control_report_sha256"] == auth["control_report_sha256"] == CONTROL_REPORT
         and trial_report["both_control_array"] == auth["both_control_array"] == "817838"
         and trial_report["both_report_sha256"] == auth["both_report_sha256"] == BASELINE_REPORT,
         "Trial manifest, authorization or source mismatch")
    slots, gates = [], []
    for family in range(8):
        for h, history in enumerate(HISTORIES):
            k, j = 9*family+6+h, 6*family+h
            bc, mc = base_cases[k], control_cases[j]
            basepin, mainpin = native.control_pin(bc), native.control_pin(mc)
            need(all(mc[key] == v for key,v in basepin.items()), "Incorrect 833681 relationship to 817838")
            cases = {"BOTH":(baseline_path,base_report,bc,k), "MAIN_ONLY":(control_path,control_report,mc,j)}
            for m, mode in enumerate(TRIAL_ARMS):
                i = j+3*m
                c = trials[i]
                need(c["design"] == study_design.case_spec(i) and c["portable_sha256"] == auth["portable_sha256"][str(i)]
                     and auth["controls"][str(i)] == mainpin and auth["both_controls"][str(i)] == basepin
                     and all(c[key] == v for key,v in mainpin.items()) and c["both_control"] == basepin,
                     "Unexpected trial arm, input or original control")
                cases[mode] = report_path, trial_report, c, i
            data, clocks = {}, {}
            for mode, (path, report, case, index) in cases.items():
                need(all(case["design"][k] == bc["design"][k] for k in native.PHYSICAL), "Mismatched family")
                data[mode] = native.certified_case(path.parent, report, case, index, mode, history)
                if mode in TRIAL_ARMS:
                    rows = native.by_index(case["rows"], "conversion", 12)
                    _, bound = study_design.build(index)
                    need(bound["portable_sha256"] == case["portable_sha256"], "Different bound timing input")
                    measured = native.read_pinned(path.parent / ("case-"+str(index)) / "measurements.json", case["measurements_sha256"])
                    train = measured["assist_clock_train"]
                    need(case["assist_clock_train"] == train, "Different native and merged assist clock trains")
                    study_case.verify_clock_train(train, bound["wave"], mode)
                    clocks[mode] = [witness_data(rows[t], bound["wave"], mode) for t in range(12)]
                gates.append(dict(family=family, history=history, mode=mode, case_index=index,
                                  array_id=case["array_id"], passed=case["stage_case_pass"], checks=case["checks"],
                                  slice_checks=case["slice_gate"]["checks"], **native.control_pin(case)))
            for t in range(12):
                target = data["BOTH"][t][0]
                need(all(data[m][t][0] == target for m in ARMS), "Different target, conversion or aperture")
                arms = {m:data[m][t][1] for m in ARMS}
                timings = {m:clocks[m][t] for m in TRIAL_ARMS}
                need(all((timings["PARKED"][w] or {}).get("time_s") == (timings["EARLY_OFF"][w] or {}).get("time_s") for w in WITNESSES),
                     "Different inter-arm assist observation time")
                effects = {key:{metric:difference(arms[a][metric],arms[b][metric]) for metric in native.METRICS}
                           for key,(a,b) in COMPARISONS.items()}
                slots.append(dict(family=family, history=history, conversion=t, target_code=target[0],
                                  target_diff_V=target[1], intended_edges_s=target[2], arms=arms,
                                  signed_effects=effects, assist_witness=timings,
                                  witness_changes={m:witness_changes(timings[m]) for m in TRIAL_ARMS}))
    family_worst = {}
    for family in range(8):
        family_worst[str(family)] = {}
        for mode in ARMS:
            worst = {}
            for metric in native.METRICS:
                samples = [(abs(s["arms"][mode][metric]), s["history"], s["conversion"])
                           for s in slots if s["family"] == family and s["arms"][mode][metric] is not None]
                peak = max((x[0] for x in samples), default=None)
                worst[metric] = dict(max_abs=peak, available=len(samples), planned=36,
                                     slots=[[h,t] for value,h,t in samples if value == peak])
            family_worst[str(family)][mode] = worst
    summaries = {}
    for label in ("all",)+HISTORIES:
        group = [s for s in slots if label == "all" or s["history"] == label]
        summaries[label] = dict(arms=summarize(group), transition_steps_V=edge_summary(group),
                                signed_effects={key:{m:native.stats([s["signed_effects"][key][m] for s in group])
                                                       for m in native.METRICS} for key in COMPARISONS})
    passing = {m:[f for f in range(8) if all(g["passed"] for g in gates if g["family"] == f and g["mode"] == m)]
               for m in ARMS}
    need(sorted(trial_report["diagnostic_groups_meeting_original_gates"]) ==
         sorted(trials[6*f+3*m]["design"]["hardware_group"] for m,mode in enumerate(TRIAL_ARMS) for f in passing[mode]),
         "Mismatch between paired three-history passes and the original group decision")
    complete = sum(all(s["arms"][m][edge+"_plate_lsb"] is not None and
                       s["arms"][m][edge+"_handoff_lsb"] is not None for m in ARMS)
                   for s in slots for edge in ("low", "main"))
    return dict(schema=HERE.name.lower()+"_paired", trial_array=job, trial_report_sha256=trial_sha256,
                source_reports_sha256={"817838":BASELINE_REPORT,"833681":CONTROL_REPORT},
                diagnostic_only=True, stage_frontend_pass=None, full_112gs_adc_pass=None,
                matched_conversions=len(slots), planned_apertures=len(slots)*2, fully_comparable_apertures=complete,
                summary=summaries, family_worst_over_three_histories=family_worst, fixed_main_only_cohorts=fixed_cohorts(slots),
                diagnostic_families_meeting_original_gates=passing, case_gates=gates, slots=slots)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for flag in ("report", "control", "baseline", "output"):
        cli.add_argument("--"+flag, type=Path, required=True)
    cli.add_argument("--trial-sha256", required=True)
    args = cli.parse_args()
    result = compare(args.report, args.trial_sha256, args.control, args.baseline)
    reader().save_result(args.output, result)


if __name__=="__main__":
    main()

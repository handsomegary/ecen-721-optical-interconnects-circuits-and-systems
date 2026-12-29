"""Compare the fixed EARLY_OFF cases against a 4 ps later b1 regeneration command."""
import argparse
from collections import Counter
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import math
import os
from pathlib import Path
import json


HERE = Path(__file__).resolve().parent
PARENT = "PAM4_TI112_MAIN_ASSIST_ACCT2_TT_20261208"
CONTROL = "becae312d1acd52eaad6d6b5271c7e96c9cab39a9ad309deb165e70a0b7188e7"
SPLIT = "PAM4_TI112_SPLIT_SWITCH_ACCT2_TT_20261208"
READER = "b3cf85b2260bb7dbce019d1ad24d6a5c9648d0ea307e2998e06d4dcaed602095"
HISTORIES = ("plateau", "alternate", "multilevel")
ARMS = ("EARLY_OFF", "B1_SETUP4")


def need(cond, message):
    if not cond:
        raise ValueError(message)


@lru_cache(maxsize=1)
def native_reader():
    directory = Path(os.environ.get("PAM4_SPLIT_PACKAGE", HERE.parent / SPLIT))
    path = directory / "compare_study.py"
    need(sha256(path.read_bytes()).hexdigest() == READER, "Wrong native acquisition reader")
    spec = spec_from_file_location("setup4_native_measurements", path)
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SIZES.update({arm: (4, 1) for arm in ARMS})
    return mod


def error_class(error):
    if error is None:
        return "unresolved"
    return "over_one" if abs(error) > 1 else "within_one"


def summarize(slots):
    native = native_reader()
    arms = {}
    for arm in ARMS:
        rows = [slot["arms"][arm] for slot in slots]
        summary = native.arm_summary(rows)
        for k in ("registered_error", "comparator_error"):
            summary[k]["available_conversions"] = sum(r[k] is not None for r in rows)
        for k in ("active_cm_mV", "readout_cm_mV"):
            summary[k]["outside_10mV"] = sum(r[k] is not None and abs(r[k]) > 10 for r in rows)
        summary["conversions_with_unresolved_bits"] = sum(None in r["raw_bits_msb_to_lsb"] for r in rows)
        arms[arm] = summary
    transitions = {}
    for field in ("registered_error", "comparator_error"):
        totals = Counter()
        for slot in slots:
            old, new = (error_class(slot["arms"][arm][field]) for arm in ARMS)
            totals[old + "_to_" + new] += 1
        transitions[field] = dict(totals)
    return dict(conversions=len(slots), arms=arms, error_transitions=transitions)


def ideal_b1(target, dac_error):
    # This projection assumes a binary DAC with the correct higher-bit prefix.
    # It describes the acquisition at 67 ps. Actual b1 voltage is observed later.
    if dac_error is None:
        return None
    center = target + 0.5
    boundary = 4*(target//4) + 2
    sampled_code_units = center + dac_error
    raw = int(sampled_code_units >= boundary)
    expected = (target >> 1) & 1
    return dict(threshold_code_units=boundary, sampled_code_units=sampled_code_units,
                sampled_margin_lsb=sampled_code_units-boundary, ideal_b1=raw, target_b1=expected,
                target_side=raw == expected, ideal_quantized_code=max(0, min(127, math.floor(sampled_code_units))))


def fixed_cohorts(slots):
    groups = {"dac_good_b1_only_register_error": [], "dac_bad_register_error": [],
              "dac_good_b1_projected_crossed": [], "dac_good_b1_projected_target_side": []}
    for slot in slots:
        control = slot["arms"][ARMS[0]]
        if error_class(control["registered_error"]) != "over_one":
            continue
        dac = control["sampled_dac_lsb"]
        need(dac is not None, "Missing native acquisition in fixed error cohorts")
        if abs(dac) > 1:
            groups["dac_bad_register_error"].append(slot)
            continue
        target = slot["target_code"]
        code = target + control["registered_error"]
        need(type(code) is int and (code ^ target) == 2 and control["raw_bits_msb_to_lsb"][5] == ((code >> 1) & 1),
             "Different b1 control cohort")
        groups["dac_good_b1_only_register_error"].append(slot)
        side = "target_side" if slot["ideal_b1_projection"][ARMS[0]]["target_side"] else "crossed"
        groups["dac_good_b1_projected_"+side].append(slot)
    need([len(g) for g in groups.values()] == [32,16,20,12], "Different fixed 834006 control cohorts")
    output = {}
    for name, chosen in groups.items():
        keys = [[r["family"], r["history"], r["conversion"]] for r in chosen]
        output[name] = dict(members=keys, outcomes=summarize(chosen))
        if name in ("dac_good_b1_only_register_error","dac_bad_register_error"):
            want_good = name == "dac_good_b1_only_register_error"
            output[name]["new_over_one_in_original_dac_stratum"] = [
                [r["family"], r["history"], r["conversion"]] for r in slots
                if error_class(r["arms"][ARMS[0]]["registered_error"]) == "within_one"
                and error_class(r["arms"][ARMS[1]]["registered_error"]) == "over_one"
                and r["arms"][ARMS[0]]["sampled_dac_lsb"] is not None
                and (abs(r["arms"][ARMS[0]]["sampled_dac_lsb"]) <= 1) == want_good]
    return output


def check_families(trial, expected):
    cases = native_reader().by_index(trial["cases"],"case_index",24)
    groups = {g["hardware_group"]: g for g in trial["hardware_groups"]}
    need(len(groups) == len(trial["hardware_groups"]) == 8 and set(groups)==set(expected), "Wrong three-history families")
    winners = []
    for name, members in expected.items():
        group = groups[name]
        passed = all(cases[i]["stage_case_pass"] for i in members.values())
        need(group["histories"] == members and group["complete"] is True and group["diagnostic_only"] is True
             and group["stage_group_pass"] is passed, "Changed three-history qualification")
        if passed:
            winners.append(name)
    need(sorted(winners) == sorted(trial["diagnostic_groups_meeting_original_gates"]), "Wrong diagnostic winner list")
    return sorted(winners)


def case_evidence(directory, report, case, meta):
    native = native_reader()
    idx = case["case_index"]
    cdir = directory / ("case-"+str(idx))
    retired = native.read_pinned(cdir/"retirement_receipt.json", case["retirement_sha256"])["output_sha256"]
    clean = json.loads((cdir/"raw_cleanup_complete.json").read_bytes())
    facts = native.read_pinned(cdir/"case.json", retired["case.json"])
    status = native.read_pinned(cdir/"run_status.json", retired["run_status.json"])
    need(clean["retirement_sha256"] == case["retirement_sha256"]
         and retired["phase_receipt.json"] == case["phase_sha256"]
         and retired["measurements.json"] == case["measurements_sha256"]
         and retired["case.json"] == status["case_sha256"]
         and status["status"] == "spectre_completed" and status["exit_code"] == 0
         and status["design_source_sha256"] == report["manifest_sha256"]
         and status["input_deck_sha256_before"] == status["input_deck_sha256_after"] == facts["bench_sha256"]
         and facts["campaign_schema"] == status["format"] == report["schema"]
         and facts["stage"] == facts["study_stage"] == case["study_stage"] == "A"
         and facts["execution_account"] == case["execution_account"] == "second"
         and facts["case_index"] == facts["array_task_id"] == idx
         and facts["array_id"] == case["array_id"] and facts["slurm_job_id"] == case["job_id"] == status["slurm_job_id"]
         and facts["approval_sha256"] == report["approval_sha256"] and facts["submission_sha256"] == report["submission_sha256"]
         and facts["portable_sha256"] == case["portable_sha256"] == meta["portable_sha256"]
         and facts["settings"] == meta["diagnostic"] and facts["wave"] == meta["wave"],
         "Unbound per-case electrical input, phase, retirement or solver receipt")
    return facts


def witness_summary(decisions):
    # The full time brackets and voltages remain in the hashed measurements.
    output = {}
    fields = ("time_s","mp_minus_mn_V","lp_minus_ln_V","sensep_minus_sensen_V",
              "x_minus_y_V","rawp_minus_rawn_V","bottomp_minus_bottomn_V")
    for label in ("b3","b2","b1"):
        output[label] = {name: {field: point[field] for field in fields} for name,point in decisions[label].items()
                         if name != "clock_crossings"}
    output["b1"]["clock_crossings"] = decisions["b1"]["clock_crossings"]
    return output


def compare(report_path, trial_sha, control_path):
    import study_case
    import study_design
    control_path, report_path = Path(control_path), Path(report_path)
    native = native_reader()
    control, olds = native.load_report(control_path, CONTROL, PARENT.lower(), "834006", 48)
    job = native.read_pinned(report_path, trial_sha)["accepted_arrays"]["A"]
    need(type(job) is str and job.isdecimal() and int(job)>0 and job not in ("834006","833681","817838"),
         "Wrong new array")
    trial, newcases = native.load_report(report_path, trial_sha, HERE.name.lower(), job, 24)
    manifest = HERE / "SHA256SUMS.txt"
    auth = native.read_pinned(HERE/"AUTHORIZATION.json", trial["authorization_sha256"])
    need(trial["schema"] == auth["schema"] and auth["execution_account"] == "second" and auth["stage"] == "A"
         and auth["corner"] == "tt" and auth["diagnostic_only"] is True
         and trial["control_array"] == auth["control_array"] == "834006"
         and trial["control_report_sha256"] == auth["control_report_sha256"] == CONTROL
         and trial["predecessor_comparison_sha256"] == auth["predecessor_comparison_sha256"] == study_design.PAIRED_SHA
         and auth["parent_assist_manifest_sha256"] == control["manifest_sha256"] == study_design.ASSIST_MANIFEST
         and auth["parent_assist_authorization_sha256"] == control["authorization_sha256"] == study_design.ASSIST_AUTH
         and sha256(manifest.read_bytes()).hexdigest() == trial["manifest_sha256"]
         and manifest.read_text("ascii").splitlines().count(trial["authorization_sha256"]+"  AUTHORIZATION.json")==1,
         "Unbound trial authorization, manifest or native control")
    slots, gates, families = [], [], {}
    for i, c in sorted(newcases.items()):
        family, hist_index = divmod(i,3)
        history = HISTORIES[hist_index]
        j = 6*family+3+hist_index
        old = olds[j]
        spec = study_design.case_spec(i)
        _, meta = study_design.build(i)
        link = native.control_pin(old)
        need(c["design"] == spec and spec["control_case_index"] == j
             and auth["controls"][str(i)] == link and all(c[k]==v for k,v in link.items())
             and c["portable_sha256"] == auth["portable_sha256"][str(i)] == meta["portable_sha256"]
             and c["portable_sha256"] != old["portable_sha256"], "Wrong native control or new electrical input")
        families.setdefault(spec["hardware_group"], {})[history] = i
        obs = {}
        for pkgpath, report, case, idx, arm in ((control_path,control,old,j,ARMS[0]),(report_path,trial,c,i,ARMS[1])):
            facts = case_evidence(pkgpath.parent, report, case, meta if arm == ARMS[1] else study_design._control(j)[1])
            obs[arm] = native.certified_case(pkgpath.parent, report, case, idx, arm, history)
            if arm == ARMS[1]:
                measured = native.read_pinned(pkgpath.parent/("case-"+str(idx))/"measurements.json",case["measurements_sha256"])
                study_case.verify_measurement_paths(measured, facts)
                study_case.verify_raw_readback(measured["rows"],case["raw_decisions"],facts["wave"])
            gates.append(dict(family=family, history=history, arm=arm, case_index=idx, passed=case["stage_case_pass"],
                              original_gates=case["checks"], slice_gate=case["slice_gate"], counts=case["slice_counts"],
                              phase_sha256=case["phase_sha256"], measurements_sha256=case["measurements_sha256"],
                              portable_sha256=case["portable_sha256"]))
        rows = native.by_index(c["rows"], "conversion",12)
        for t in range(12):
            target, ctl = obs[ARMS[0]][t]
            newtarget, new = obs[ARMS[1]][t]
            need(newtarget == target, "Different input code or sampling aperture")
            arms = {ARMS[0]:ctl, ARMS[1]:new}
            for arm in ARMS:
                bits = arms[arm]["raw_bits_msb_to_lsb"]
                decoded = None if None in bits else sum(b << (6-k) for k,b in enumerate(bits))
                need(arms[arm]["comparator_error"] == (None if decoded is None else decoded-target[0]),
                     "Original comparator code contradicts raw bits")
            witness = witness_summary(rows[t]["decision_witness"])
            slots.append(dict(family=family,history=history,conversion=t,target_code=target[0],target_diff_V=target[1],
                              arms=arms,ideal_b1_projection={arm:ideal_b1(target[0],arms[arm]["sampled_dac_lsb"]) for arm in ARMS},
                              b1_setup_witness={ARMS[0]:None, ARMS[1]:witness}))
    winners = check_families(trial, families)
    complete = sum(all(s["arms"][arm][edge+"_"+name+"_lsb"] is not None for arm in ARMS for name in ("plate","handoff"))
                   for s in slots for edge in ("low","main"))
    return dict(schema=trial["schema"]+"_paired", diagnostic_only=True, stage_frontend_pass=None, full_112gs_adc_pass=None,
                trial_array=job, trial_report_sha256=trial_sha, control_array="834006",control_report_sha256=CONTROL,
                matched_conversions=len(slots), planned_apertures=2*len(slots), fully_comparable_apertures=complete,
                overall=summarize(slots), by_history={h:summarize([s for s in slots if s["history"]==h]) for h in HISTORIES},
                by_family={str(f):summarize([s for s in slots if s["family"]==f]) for f in range(8)},
                fixed_control_cohorts=fixed_cohorts(slots), diagnostic_groups_meeting_original_gates=winners,
                passing_hardware_groups=[], case_gates=gates, slots=slots)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("report", "control", "output"):
        cli.add_argument("--"+name,type=Path,required=True)
    cli.add_argument("--trial-sha256",required=True)
    args = cli.parse_args()
    native_reader().save_result(args.output, compare(args.report,args.trial_sha256,args.control))


if __name__ == "__main__":
    main()

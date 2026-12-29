"""Compare two physical factors at matched conversions and measured apertures."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIGS = {
    "PAM4_TI112_GAIN_NEUT_ACCT1_TT_20261203":
        ("first", "809483", "809675", ("RD80", "BIAS520", "RD80_BIAS520"), "NEUT"),
    "PAM4_TI112_SWITCH_TIMING_ACCT2_TT_20261203":
        ("second", "808029", "805030", ("OPEN8ps", "OPEN24ps", "OPEN40ps"), "M1L1"),
}
HISTORIES = ("plateau", "alternate", "multilevel")
EDGES = ("low", "main")
ARMS = ("native", "variable", "fixed", "both")
FIELDS = ("handoff_error_lsb", "hold_error_lsb", "handoff_cm_error_mV", "hold_cm_error_mV", "edge_error_ps")
PINS = (("portable_sha256", "control_sha256"), ("measurements_sha256", "control_measurements_sha256"),
        ("phase_sha256", "control_phase_sha256"))


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def hashed_json(path, expected):
    raw = path.read_bytes()
    require(sha256(raw).hexdigest() == expected, "Source digest mismatch: " + path.name)
    return json.loads(raw)


def index(items, key, count):
    indexed = {item[key]:item for item in items}
    require(len(items) == count and len(indexed) == count, "Missing or repeated " + key)
    return indexed


def factors(report, job, account, control_pin):
    require(report["accepted_arrays"] == {"A":job} and report["execution_account"] == account and
            report["study_stage"] == "B" and report["diagnostic_only"] is False and
            report["control_report_sha256"] == control_pin and report["status"] == "complete" and
            report["completed_cases"] == 72 and report["full_112gs_adc_pass"] is None, "Incomplete physical factor")
    by_arm = {}
    for case in report["cases"]:
        spec = case["design"]
        key = (case["control_case_index"], spec["study_mode"])
        require(key not in by_arm and case["array_id"] == job and case["state"] == "measured",
                "Duplicate or unmeasured factor arm")
        by_arm[key] = case
    require(len(by_arm) == 72, "Incomplete factor case coverage")
    return by_arm


def matched_cases(pair, native, combined, variable, fixed, fixed_mode):
    n = native[pair["control"]]
    b = combined[pair["case"]]
    v = variable[(pair["control"], pair["mode"])]
    f = fixed[(pair["control"], fixed_mode)]
    for arm in (b,v,f):
        require(arm["control_case_index"] == n["case_index"] and
                arm["design"]["stimulus"] == n["design"]["stimulus"] == pair["history"] and
                arm["design"]["control_hardware_group"] == n["design"]["hardware_group"] and
                all(n[src] == arm[dst] for src,dst in PINS), "Native family, history or evidence differs")
    require(b["design"]["study_mode"] == v["design"]["study_mode"] == pair["mode"] and
            b["design"]["hardware_group"] == pair["hardware_group"] and
            b["phase_sha256"] == pair["phase_sha256"] and b["measurements_sha256"] == pair["measurements_sha256"],
            "Combined case does not match the replay")
    return dict(native=n, variable=v, fixed=f, both=b)


def sample(row, edge):
    i = 1 if edge == "low" else 2
    at, intended = row["measured_edges_s"][i], row["intended_edges_s"][i]
    result = {"measured_time_s": at, "intended_time_s": intended, "edge_error_ps": row["edge_error_ps"][i]}
    if at is not None:
        require(math.isfinite(at) and abs((at-intended)*1e12-result["edge_error_ps"]) < 1e-5,
                "Reported aperture time differs from edge error")
    else:
        require(result["edge_error_ps"] is None, "Missing measured aperture was assigned a timing error")
    # Only the newer exports include the instrumented internal nodes and opening crossings.
    probes = row.get("sample_path", {}).get(edge, {}).get("nodes", {})
    result["internal_nodes"] = {}
    for name in ("cml_output", "secondary_low", "secondary_main"):
        probe = probes.get(name)
        result["internal_nodes"][name] = None if probe is None else {k:probe[k] for k in ("diff_V","cm_V")}
    crossing = row.get("secondary_openings", {}).get(edge)
    result["opening_measured_s"] = None if crossing is None else crossing["measured_s"]
    result["opening_to_close_ps"] = (None if crossing is None or at is None else
                                     (at - crossing["measured_s"]) * 1e12)
    for name, prefix in (("hold","primary_hold_at_"), ("handoff","handoff_at_")):
        node = row[prefix + edge]
        require(at is not None or node is None, "Missing aperture was assigned a reading")
        for metric, field in (("target_error_lsb","error_lsb"),("cm_error_mV","cm_error_mV")):
            value = None if node is None else node[metric]
            require(value is None or math.isfinite(value), "Nonfinite aperture measurement")
            result[name+"_"+field] = value
    return result


def contrast(values):
    n,v,f,b = (values[a] for a in ARMS)
    def minus(x,y):
        return None if x is None or y is None else x-y
    complete = all(x is not None for x in (n,v,f,b))
    return dict(variable_minus_native=minus(v,n), fixed_minus_native=minus(f,n),
                both_minus_variable=minus(b,v), both_minus_fixed=minus(b,f),
                signed_interaction=b-v-f+n if complete else None,
                abs_improvement_over_native=None if n is None or b is None else abs(n)-abs(b),
                abs_improvement_over_better_single=None if None in (b,v,f) else min(abs(v),abs(f))-abs(b))


def extrema(slots, getter):
    points = []
    for slot in slots:
        v = getter(slot)
        if v is not None:
            points.append(dict(value=v, history=slot["history"], conversion=slot["conversion"],
                               edge=slot["edge"], target_code=slot["target_code"]))
    key = lambda x:x["value"]
    return dict(measured=len(points), expected=len(slots), minimum=min(points,key=key,default=None),
                maximum=max(points,key=key,default=None), max_abs=max(points,key=lambda x:abs(key(x)),default=None))


def group_summary(cases, native, combined, variable, fixed, fixed_mode):
    slots, gates = [], {}
    for pair in cases:
        history = pair["history"]
        require(history not in gates, "Duplicate history for the same physical setting")
        arms = matched_cases(pair,native,combined,variable,fixed,fixed_mode)
        gates[history] = {arm:dict(case=c["case_index"], array_id=c["array_id"], phase_sha256=c["phase_sha256"],
                                   measurements_sha256=c["measurements_sha256"],
                                   checks=c["checks"], stage_case_pass=c["stage_case_pass"]) for arm,c in arms.items()}
        rows = {arm:index(c["rows"],"conversion",12) for arm,c in arms.items()}
        for k in range(12):
            ref = rows["native"][k]
            require(all(all(rs[k][col] == ref[col] for col in ("conversion","target_code","target_diff_V","intended_edges_s"))
                        for rs in rows.values()), "Mismatched target or aperture schedule")
            for edge in EDGES:
                readings = {arm:sample(rs[k],edge) for arm,rs in rows.items()}
                contrasts = {field:contrast({a:s[field] for a,s in readings.items()}) for field in FIELDS}
                slots.append(dict(history=history, conversion=k, target_code=ref["target_code"], edge=edge,
                                  arms=readings, contrasts=contrasts))
    require(set(gates)==set(HISTORIES) and len(slots)==72, "Incomplete three-history coverage")
    summaries = {}
    for field in FIELDS:
        worst = {a:extrema(slots,lambda s:s["arms"][a][field]) for a in ARMS}
        # Report envelope improvement separately. Each arm's peak may occur at a different slot.
        complete = all(e["measured"] == e["expected"] for e in worst.values())
        if complete:
            p = {a:abs(e["max_abs"]["value"]) for a,e in worst.items()}
            delta_native = p["native"]-p["both"]
            delta_better = min(p["variable"],p["fixed"])-p["both"]
        else:
            delta_native = delta_better = None
        sums = {c:extrema(slots,lambda s:s["contrasts"][field][c]) for c in
                ("signed_interaction","abs_improvement_over_native","abs_improvement_over_better_single")}
        summaries[field] = dict(same_slot=sums,arm_extrema=worst,
                                difference_of_worst_magnitudes_native_minus_both=delta_native,
                                difference_of_worst_magnitudes_better_single_minus_both=delta_better)
    return dict(slots=slots, original_case_gates=gates, all_three_histories_pass={
        a:all(g[a]["stage_case_pass"] is True for g in gates.values()) for a in ARMS}, summaries=summaries)


def summarize(paired, trial, native_report, variable_report, fixed_report):
    account,v_job,f_job,modes,fixed_mode = CONFIGS[HERE.name]
    require(trial["status"] == "complete" and paired["trial_to_control_slots"] == 864 and
            paired["execution_account"] == account and paired["full_112gs_adc_pass"] is None,
            "A completed measured physical interaction study is required")
    v = factors(variable_report,v_job,account,paired["native_report_sha256"])
    f = factors(fixed_report,f_job,account,paired["native_report_sha256"])
    native = index(native_report["cases"],"case_index",72)
    combined = index(trial["cases"],"case_index",72)
    groups = {}
    labels = set()
    for pair in paired["cases"]:
        n = native[pair["control"]]
        require(pair["mode"] in modes, "Unrecognized variable factor setting")
        key = (n["design"]["hardware_group"],pair["mode"])
        groups.setdefault(key,[]).append(pair)
        labels.add((pair["control"],pair["mode"],pair["history"]))
    require(len(groups)==24 and len(labels)==72, "Incomplete matched family/mode coverage")
    results = {}
    for (family,mode), rows in groups.items():
        results.setdefault(family,{})[mode] = group_summary(rows,native,combined,v,f,fixed_mode)
    require(len(results)==8 and all(set(d)==set(modes) for d in results.values()), "Unbalanced interaction grid")
    return dict(schema="ti112_physical_interaction_summary_v1", array_id=paired["array_id"], account=account,
                fixed_mode=fixed_mode, variable_modes=modes,
                native_report_sha256=paired["native_report_sha256"], trial_report_sha256=paired["measured_trial_report_sha256"],
                factor_arrays=dict(variable=v_job,fixed=f_job),
                factor_reports_sha256=trial["predecessor_gate"]["factor_reports_sha256"],
                unique_family_history_apertures=576, mode_specific_four_arm_apertures=1728,
                signed_interaction="both - variable - fixed + native",
                passing_hardware_groups=paired["passing_hardware_groups"], stage_frontend_pass=paired["stage_frontend_pass"],
                full_112gs_adc_pass=None, families=results)


def verified_summary(paired_path, trial_path, control_path, trial_sha256, variable_path, fixed_path):
    import compare_study

    raw = paired_path.read_bytes()
    paired = json.loads(raw)
    replay = compare_study.compare(trial_path,control_path,trial_sha256)
    require(canonical(paired)==canonical(replay), "Paired comparison differs from native report replay")
    trial = hashed_json(trial_path,trial_sha256)
    require(trial["status"] == "complete" and paired["trial_to_control_slots"] == 864,
            "Skipped or incomplete array has no interaction measurements")
    control = hashed_json(control_path,paired["native_report_sha256"])
    pins = trial["predecessor_gate"]["factor_reports_sha256"]
    variable = hashed_json(variable_path,pins["variable"])
    fixed = hashed_json(fixed_path,pins["fixed"])
    result = summarize(paired,trial,control,variable,fixed)
    result["paired_comparison_sha256"] = sha256(raw).hexdigest()
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("paired","trial","controls","variable-report","fixed-report"):
        cli.add_argument("--"+name, type=Path, required=True)
    cli.add_argument("--trial-sha256", required=True)
    args = cli.parse_args()
    result = verified_summary(args.paired,args.trial,args.controls,args.trial_sha256,args.variable_report,args.fixed_report)
    print(json.dumps(result, allow_nan=False, separators=(",",":")))

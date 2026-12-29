"""Matched physical measurements of gate loading, drain loading, and neutralization."""
import argparse
from hashlib import sha256
import json
from pathlib import Path


ARMS = ("native", "IN", "DIAG", "NEUT")
CONTRASTS = (("IN", "native"), ("DIAG", "IN"), ("NEUT", "DIAG"))
EDGES = ("low", "main")
HISTORIES = ("plateau", "alternate", "multilevel")
FIELDS = {
    "hold_error_lsb": ("hold", "target_error_lsb"),
    "handoff_error_lsb": ("handoff", "target_error_lsb"),
    "hold_cm_error_mV": ("hold", "cm_error_mV"),
    "handoff_cm_error_mV": ("handoff", "cm_error_mV"),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sub(a, b):
    return None if a is None or b is None else a - b


def observe(edge, source):
    sample = {"time_s": edge["trial_time_s" if source == "trial" else "control_time_s"]}
    for field, (node, metric) in FIELDS.items():
        reading = edge["nodes"][node][source]
        sample[field] = None if reading is None else reading[metric]
    return sample


def compare_arms(left, right):
    metrics = {}
    for field in FIELDS:
        a, b = left[field], right[field]
        metrics[field] = {
            "signed_change": sub(a, b),
            "abs_error_reduction": None if a is None or b is None else abs(b) - abs(a),
        }
    return metrics


def location(slot):
    return {key: slot[key] for key in ("history", "conversion", "edge", "target_code")}


def measure_effect(slots, name, field):
    changes = []
    for slot in slots:
        metric = slot["contrasts"][name][field]
        if metric["abs_error_reduction"] is not None:
            changes.append(dict(slot=location(slot), **metric))
    key = lambda c: c["abs_error_reduction"]
    improved = [c for c in changes if key(c) > 0]
    worsened = [c for c in changes if key(c) < 0]
    return dict(measured=len(changes), expected=len(slots),
                improved_slots=len(improved), worsened_slots=len(worsened),
                strongest_improvement=max(improved, key=key, default=None),
                strongest_worsening=min(worsened, key=key, default=None))


def worst(slots, arm, field):
    observed = [(slot, slot["arms"][arm][field]) for slot in slots if slot["arms"][arm][field] is not None]
    result = dict(measured=len(observed), expected=len(slots), max_abs=None, signed_value=None, slot=None)
    if observed:
        slot, value = max(observed, key=lambda point: abs(point[1]))
        result.update(max_abs=abs(value), signed_value=value, slot=location(slot))
    return result


def same_code_history(slots, edge):
    pair = {s["history"]:s for s in slots if s["edge"] == edge and s["conversion"] == 9}
    plateau, alternate = pair["plateau"], pair["alternate"]
    require(plateau["target_code"] == alternate["target_code"] == 1, "Changed c9 same-code comparison")
    result = {}
    for arm in ARMS:
        result[arm] = {field:sub(plateau["arms"][arm][field], alternate["arms"][arm][field])
                       for field in FIELDS}
    return dict(conversion=9, target_code=1, plateau_minus_alternate=result)


def family_summary(family, cases, controls):
    observations = {}
    gates = {arm:{} for arm in ARMS}
    for case in cases:
        mode, history = case["mode"], case["history"]
        require(mode in ARMS[1:] and history in HISTORIES and history not in gates[mode],
                "Repeated or unknown treatment/history")
        native = controls[case["control"]]
        require(native["design"]["hardware_group"] == family and native["design"]["stimulus"] == history,
                "Native control family or history differs")
        control_gate = dict(case=case["control"], checks=native["checks"], stage_case_pass=native["stage_case_pass"])
        require(gates["native"].setdefault(history, control_gate) == control_gate, "Native gate differs across arms")
        gates[mode][history] = dict(case=case["case"], checks=case["checks"], stage_case_pass=case["stage_case_pass"])
        for row in case["slots"]:
            for edge in EDGES:
                index = row["conversion"]
                entry = observations.setdefault((history, index, edge), dict(history=history, conversion=index,
                                                edge=edge, target_code=row["target_code"], arms={}))
                require(entry["target_code"] == row["target_code"] and mode not in entry["arms"],
                        "Repeated or inconsistent matched aperture")
                control = observe(row["edges"][edge], "control")
                require(entry["arms"].setdefault("native", control) == control, "Native measurement differs across arms")
                entry["arms"][mode] = observe(row["edges"][edge], "trial")
    expected = [(history, i, edge) for history in HISTORIES for i in range(12) for edge in EDGES]
    require(set(observations) == set(expected) and all(set(h) == set(HISTORIES) for h in gates.values()),
            "Incomplete physical study")
    slots = [observations[key] for key in expected]
    for slot in slots:
        arms = slot["arms"]
        require(set(arms) == set(ARMS), "Missing matched treatment")
        slot["contrasts"] = {f"{a}_minus_{b}":compare_arms(arms[a], arms[b]) for a, b in CONTRASTS}
    effects = {}
    for name in slots[0]["contrasts"]:
        effects[name] = {field:measure_effect(slots, name, field) for field in FIELDS}
        reductions = [[s["contrasts"][name][f]["abs_error_reduction"] for f in ("hold_error_lsb","handoff_error_lsb")]
                      for s in slots]
        observed = [d for d in reductions if None not in d]
        effects[name]["hold_and_handoff_improve_by_at_least_1_lsb"] = dict(
            count=sum(min(d) >= 1 for d in observed), measured=len(observed), expected=len(slots))
    return dict(slots=slots, original_case_gates=gates,
                all_three_histories_pass={arm:all(c["stage_case_pass"] is True for c in histories.values())
                                          for arm, histories in gates.items()},
                worst_over_three_histories={arm:{field:worst(slots, arm, field) for field in FIELDS} for arm in ARMS},
                same_slot_effects=effects, c9_history_by_edge={edge:same_code_history(slots, edge) for edge in EDGES})


def summarize(paired, native):
    require(paired["study_stage"] == "B" and paired["full_112gs_adc_pass"] is None
            and paired["trial_to_control_slots"] == 864, "Expected a completed physical comparison")
    families = {p["study_group"]:p["control_hardware_group"] for p in paired["comparisons"]}
    groups = {}
    for case in paired["cases"]:
        groups.setdefault(families[case["hardware_group"]], []).append(case)
    require(len(groups) == 8 and len(families) == 24, "Incomplete hardware family coverage")
    controls = {c["case_index"]:c for c in native["cases"]}
    results = {name:family_summary(name,cases,controls) for name,cases in groups.items()}
    return dict(schema="ti112_neutralization_summary_v1", study_schema=paired["schema"], array_id=paired["array_id"],
                native_report_sha256=paired["native_report_sha256"], trial_report_sha256=paired["measured_trial_report_sha256"],
                unique_matched_apertures=sum(len(f["slots"]) for f in results.values()),
                effect_convention="For A_minus_B, signed_change = A - B; abs_error_reduction = abs(B) - abs(A).",
                passing_hardware_groups=paired["passing_hardware_groups"], stage_frontend_pass=paired["stage_frontend_pass"],
                full_112gs_adc_pass=None, families=results)


def verified_summary(paired_path, trial_path, controls_path, trial_sha256):
    import compare_study

    data = paired_path.read_bytes()
    paired = json.loads(data)
    replay = compare_study.compare(trial_path, controls_path, trial_sha256)
    def canonical(obj):
        return json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":"))
    require(canonical(paired) == canonical(replay), "Paired comparison differs from verified report replay")
    raw = controls_path.read_bytes()
    require(sha256(raw).hexdigest() == replay["native_report_sha256"], "Native control report changed")
    result = summarize(paired, json.loads(raw))
    result["paired_comparison_sha256"] = sha256(data).hexdigest()
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ("paired", "trial", "controls"):
        cli.add_argument("--" + arg, type=Path, required=True)
    cli.add_argument("--trial-sha256", required=True)
    args = cli.parse_args()
    report = verified_summary(args.paired, args.trial, args.controls, args.trial_sha256)
    print(json.dumps(report, allow_nan=False, separators=(",", ":")))

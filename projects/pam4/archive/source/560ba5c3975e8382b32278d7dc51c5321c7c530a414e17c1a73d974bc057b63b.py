"""Compare ideal CML input isolation against native 794080 at matched apertures."""
import argparse
from hashlib import sha256
import json
from math import isclose, isfinite
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent
CONTROL_SHA = "603dfea3d908d79d042719dc7a77bce36da03a602c029978a927069808c627a3"
VLSB = 0.1 / 128
MODES = ("follow", "nominal", "high")
ARMS = ("native", *MODES)
EDGES = ("low", "main")
HISTORIES = {"plateau", "alternate", "multilevel"}
GATES = ("edges_pass", "source_target_pass", "handoff_diff_pass", "handoff_cm_pass",
         "primary_clock_train", "original_slice_code_gates")
FIELDS = ("source_ohm", "hold_fF", "load_per_cell_ohm", "degeneration_ohm", "parallel_cells",
          "primary_tg_parallel", "bypass_tau_ps", "bypass_fF", "stimulus", "stage",
          "parent_case_index", "x4_control_case_index")
SHA_FIELDS = ("portable_sha256", "measurements_sha256", "phase_sha256", "retirement_sha256")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def finite(x):
    require(type(x) in (int, float) and isfinite(x), "Invalid observation")
    return x


def difference(a, b):
    return None if a is None or b is None else a - b


def absolute(value):
    return None if value is None else abs(value)


def contrasts(values):
    out = dict(values)
    for previous, arm in zip(ARMS, MODES):
        out[f"{arm}_minus_{previous}"] = difference(values[arm], values[previous])
    return out


def indexed(items, key, expected):
    out = {entry[key]: entry for entry in items}
    require(len(items) == len(out) and set(out) == set(expected)
            and all(type(i) is int for i in out), "Missing or duplicated " + key)
    return out


def validate_case(case, array):
    i = case["case_index"]
    require(case["state"] == "measured" and case["stage"] == case["design"]["stage"] == "A"
            and i == case["local_index"] == case["design"]["index"] and case["array_id"] == array
            and re.fullmatch(r"[1-9][0-9]*", str(case["job_id"]))
            and all(re.fullmatch(r"[0-9a-f]{64}", case[k]) for k in SHA_FIELDS),
            "Invalid measured case index, receipt or input SHA")
    gates = case["checks"]
    require(all(type(gates[k]) is bool for k in GATES)
            and gates["original_slice_code_gates"] is case["slice_gate"]["passed"]
            and case["stage_case_pass"] is all(gates[k] for k in GATES), "Inconsistent original gates")


def nominal_cm(control):
    point = control["rows"][0]["source_at_master"]
    require(point is not None, "Missing native CM reference")
    return finite(point["cm_V"]) - finite(point["cm_error_mV"]) / 1000


def validate_pair(case, control, pin):
    spec, old = case["design"], control["design"]
    index = control["case_index"]
    mode = spec["isolation_mode"]
    require(mode in MODES and old["diagnostic_only"] is False and spec["diagnostic_only"] is True
            and all(spec[k] == old[k] for k in FIELDS)
            and spec["control_hardware_group"] == old["hardware_group"]
            and case["control_stage"] == spec["control_stage"] == "A"
            and index == pin["control_case_index"] == spec["control_case_index"]
            == case["control_global_index"] == case["control_local_index"]
            == spec["control_global_index"] == spec["control_local_index"]
            and case["control_sha256"] == pin["control_sha256"] == control["portable_sha256"],
            "Trial differs from its pinned physical control or history")
    require(old["load_per_cell_ohm"] == 1100 and old["source_ohm"] == 1
            and old["parallel_cells"] in (4, 6) and old["hold_fF"] in (2.5, 5)
            and old["primary_tg_parallel"] == 3 and old["degeneration_ohm"] in (125, 250)
            and old["bypass_tau_ps"] == 4 and old["degeneration_ohm"] * old["bypass_fF"] == 4000,
            "Unexpected physical baseline")
    target = {"follow": None, "nominal": nominal_cm(control), "high": 0.815}[mode]
    cm = spec["cml_input_cm_V"]
    require((cm is None if target is None else isclose(finite(cm), target, abs_tol=1e-12)),
            "Incorrect diagnostic input common mode")


def point(row, node, edge, edge_index, reference_cm):
    obs = row[node + "_at_" + edge]
    if obs is None:
        return dict(diff_V=None, error_lsb=None, cm_V=None, cm_error_mV=None)
    require(row["measured_edges_s"][edge_index] is not None, "Observation without a measured aperture")
    diff, error = finite(obs["diff_V"]), finite(obs["target_error_lsb"])
    cm, cm_error = finite(obs["cm_V"]), finite(obs["cm_error_mV"])
    require(isclose(error, (diff - row["target_diff_V"]) / VLSB, abs_tol=1e-8)
            and isclose(cm_error, (cm - reference_cm) * 1000, abs_tol=1e-8),
            "Reported error inconsistent with physical observation")
    return dict(diff_V=diff, error_lsb=error, cm_V=cm, cm_error_mV=cm_error)


def aperture(rows, edge, reference_cm, setpoints):
    edge_index = ("master", "low", "main").index(edge)
    metrics = {}
    law = {}
    for arm, row in rows.items():
        hold = point(row, "primary_hold", edge, edge_index, reference_cm)
        nodes = {"hold": hold}
        values = {}
        if arm == "native":
            nodes["cml_input"] = hold
        else:
            gate = nodes["cml_input"] = point(row, "cml_input", edge, edge_index, reference_cm)
            expected_cm = hold["cm_V"] if arm == "follow" else setpoints[arm]
            diff_residual = difference(gate["diff_V"], hold["diff_V"])
            cm_residual = difference(gate["cm_V"], expected_cm)
            observed = diff_residual is not None and cm_residual is not None
            law[arm] = (abs(diff_residual) <= 1e-6 and abs(cm_residual) <= 1e-6) if observed else None
            require(law[arm] is not False and law[arm] is row["cml_input_law_at_edge"][edge],
                    "Measured CML gate violates the ideal-source law or its receipt")
        if edge != "master":
            nodes["handoff"] = point(row, "handoff", edge, edge_index, reference_cm)
            residual = difference(nodes["handoff"]["error_lsb"], hold["error_lsb"])
            values["handoff_minus_hold_lsb"] = residual
            values["abs_handoff_minus_hold_lsb"] = absolute(residual)
        for node, reading in nodes.items():
            values.update({node + "_" + key: value for key, value in reading.items()})
            values[node + "_abs_error_lsb"] = absolute(reading["error_lsb"])
            values[node + "_abs_cm_error_mV"] = absolute(reading["cm_error_mV"])
        for metric, value in values.items():
            metrics.setdefault(metric, {})[arm] = value
    return dict(cml_input_law_observed=law, **{metric: contrasts(values) for metric, values in metrics.items()})


def matched_set(arms):
    native = arms["native"]
    specs = {a: c["design"] for a, c in arms.items()}
    rows = {a: indexed(c["rows"], "conversion", range(12)) for a, c in arms.items()}
    codes = {a: indexed(c["codes"], "conversion", range(12)) for a, c in arms.items()}
    cm = nominal_cm(native)
    setpoints = {a: specs[a]["cml_input_cm_V"] for a in MODES}
    slots = []
    for i in range(12):
        matched = {a: series[i] for a, series in rows.items()}
        ref = matched["native"]
        require(all(r[k] == ref[k] for r in matched.values() for k in
                    ("target_code", "target_diff_V", "intended_edges_s"))
                and len(ref["intended_edges_s"]) == 3
                and all(len(r["measured_edges_s"]) == 3 for r in matched.values())
                and all(c[i]["expected_code"] == ref["target_code"] for c in codes.values()),
                "Mismatched target, code or declared aperture")
        slots.append(dict(conversion=i, target_code=ref["target_code"], target_diff_V=ref["target_diff_V"],
                          intended_edges_s=ref["intended_edges_s"],
                          measured_edges_s={a: r["measured_edges_s"] for a, r in matched.items()},
                          apertures={e: aperture(matched, e, cm, setpoints) for e in ("master", *EDGES)},
                          codes={a: c[i] for a, c in codes.items()}))
    return dict(family=specs["native"]["hardware_group"], history=specs["native"]["stimulus"],
                case_indices={a: c["case_index"] for a, c in arms.items()},
                hardware_groups={a: s["hardware_group"] for a, s in specs.items()},
                cml_input_cm_V=setpoints,
                original_gates={a: c["checks"] for a, c in arms.items()},
                original_case_gate_pass={a: c["stage_case_pass"] for a, c in arms.items()},
                slice_counts={a: c["slice_counts"] for a, c in arms.items()},
                slice_gate={a: c["slice_gate"] for a, c in arms.items()},
                receipt_sha256={a: {k: c[k] for k in SHA_FIELDS} for a, c in arms.items()}, slots=slots)


def peak(items, arm, metric):
    readings = [(slot["apertures"][edge][metric][arm], item["history"], slot["conversion"], edge)
                for item in items for slot in item["slots"] for edge in EDGES]
    if any(x[0] is None for x in readings):
        return None
    v, history, conversion, edge = max(readings, key=lambda x: abs(x[0]))
    return dict(signed=v, absolute=abs(v), history=history, conversion=conversion, aperture=edge)


def group_summary(items):
    by_history = {item["history"]: item for item in items}
    require(len(items) == 3 and set(by_history) == HISTORIES and
            all(item["hardware_groups"] == items[0]["hardware_groups"] for item in items),
            "Incomplete or mixed family")
    peaks = {}
    for metric in ("handoff_error_lsb", "hold_error_lsb", "handoff_cm_error_mV", "hold_cm_error_mV",
                   "handoff_minus_hold_lsb"):
        observations = {a: peak(items, a, metric) for a in ARMS}
        peaks[metric] = dict(peaks=observations, worst_and_changes=contrasts(
            {a: None if p is None else p["absolute"] for a, p in observations.items()}))
    plateau, alternate = (by_history[h]["slots"][9] for h in ("plateau", "alternate"))
    require(plateau["target_code"] == alternate["target_code"] == 1
            and plateau["target_diff_V"] == alternate["target_diff_V"], "Different c9 targets")
    c9 = {}
    for edge in EDGES:
        p, a = plateau["apertures"][edge], alternate["apertures"][edge]
        c9[edge] = {k: contrasts({arm: difference(p[k][arm], a[k][arm]) for arm in ARMS})
                    for k in ("hold_error_lsb", "handoff_error_lsb", "handoff_minus_hold_lsb",
                              "hold_cm_error_mV", "handoff_cm_error_mV")}
    return dict(family=items[0]["family"], hardware_groups=items[0]["hardware_groups"], worst=peaks,
                observed_original_group_gates={arm: all(c["original_case_gate_pass"][arm] for c in items)
                                               for arm in ARMS}, plateau_c9_minus_alternate_c9=c9)


def run(report_path, control_path):
    control_bytes = Path(control_path).read_bytes()
    require(sha256(control_bytes).hexdigest() == CONTROL_SHA, "Wrong 794080 control report")
    raw = Path(report_path).read_bytes()
    auth_bytes = (HERE / "AUTHORIZATION.json").read_bytes()
    auth, report, old = map(json.loads, (auth_bytes, raw, control_bytes))
    require(auth["control_report_sha256"] == CONTROL_SHA and str(auth["control_array"]) == "794080"
            and auth["full_secondary_loading"] is True and old["accepted_arrays"] == {"A": "794080"}
            and old["status"] == "complete", "Unbound native controls")
    require(report["schema"] == auth["schema"]
            and report["authorization_sha256"] == sha256(auth_bytes).hexdigest()
            and report["manifest_sha256"] == sha256((HERE / "SHA256SUMS.txt").read_bytes()).hexdigest()
            and re.fullmatch(r"[a-f0-9]{64}", report["approval_sha256"])
            and report["stage"] == "A" and report["status"] == "complete"
            and report["planned_cases"] == report["completed_cases"] == 72
            and report["stage_frontend_pass"] is None and report["full_112gs_adc_pass"] is None,
            "Unsealed, incomplete or promoted ideal diagnostic report")
    receipt = report["accepted_arrays"]
    require(set(receipt) == {"A"} and re.fullmatch(r"[1-9][0-9]*", str(receipt["A"]))
            and str(receipt["A"]) != "794080", "Invalid accepted diagnostic array")
    trial = indexed(report["cases"], "case_index", range(72))
    native = indexed(old["cases"], "case_index", range(72))
    keys = {str(i) for i in trial}
    require(set(auth["controls"]) == set(auth["portable_sha256"]) == keys
            and len(set(auth["portable_sha256"].values())) == 72
            and len({str(c["job_id"]) for c in trial.values()}) == 72, "Invalid input or job inventory")
    sets = {}
    for i, c in sorted(trial.items()):
        pin, spec = auth["controls"][str(i)], c["design"]
        mode = spec["isolation_mode"]
        require(mode == pin["isolation_mode"], "Isolation mode differs from authorization")
        require(c["portable_sha256"] == auth["portable_sha256"][str(i)], "Unbound trial SHA")
        index = pin["control_case_index"]
        require(type(index) is int and index in native, "Unknown measured control")
        baseline = native[index]
        validate_case(c, receipt["A"])
        validate_case(baseline, "794080")
        validate_pair(c, baseline, pin)
        arms = sets.setdefault(index, {"native": baseline})
        require(mode not in arms, "Duplicated isolation mode")
        arms[mode] = c
    required = {i for i, c in native.items() if c["design"]["bypass_tau_ps"] == 4}
    require(set(sets) == required and len(sets) == 24 and all(set(a) == set(ARMS) for a in sets.values()),
            "Incomplete triplets or wrong physical control inventory")
    cases = [matched_set({a: arms[a] for a in ARMS}) for _, arms in sorted(sets.items())]
    families = {}
    for case in cases:
        families.setdefault(case["family"], []).append(case)
    summaries = [group_summary(items) for items in families.values()]
    observed = {g["hardware_groups"][a]: g["observed_original_group_gates"][a]
                for g in summaries for a in MODES}
    hardware = report["hardware_groups"]
    require(len(families) == 8 and len(hardware) == len(observed) == 24
            and all(g["complete"] is True and g["stage"] == "A" for g in hardware)
            and {g["hardware_group"]: g["stage_group_pass"] for g in hardware} == observed,
            "Hardware inventory differs from measured original gates")
    index_sets = {g["hardware_groups"][a]: {c["history"]: c["case_indices"][a] for c in families[g["family"]]}
                  for g in summaries for a in MODES}
    require(all(g["histories"] == index_sets[g["hardware_group"]] for g in hardware),
            "Reported hardware groups reference different cases")
    require(report["passing_hardware_groups"] == [] and
            set(report["diagnostic_groups_meeting_original_gates"]) == {k for k, v in observed.items() if v},
            "Diagnostic gate counts disagree or imply an implementable pass")
    slots = sum(len(c["slots"]) for c in cases)
    gate_law_observations = {a: sum(slot["apertures"][e]["cml_input_law_observed"][a] is True
                                    for c in cases for slot in c["slots"] for e in ("master", *EDGES))
                             for a in MODES}
    return dict(schema=auth["schema"], diagnostic_only=True, accepted_array=receipt["A"],
                report_sha256=sha256(raw).hexdigest(), control_report_sha256=CONTROL_SHA,
                tested_hardware_families=len(families), tested_ideal_configurations=len(observed),
                distinct_controls=len(sets), matched_sets=len(cases), four_arm_slots=slots,
                native_cml_input_provenance="inferred from direct wiring to measured primary hold",
                ideal_law_observations_by_mode=gate_law_observations,
                complete_ideal_law_coverage=all(n == slots * 3 for n in gate_law_observations.values()),
                trial_to_native_slot_comparisons=slots * len(MODES), cases=cases, groups=summaries,
                stage_frontend_pass=None, full_112gs_adc_pass=None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--control-report", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.report, args.control_report), allow_nan=False, separators=(",", ":")))

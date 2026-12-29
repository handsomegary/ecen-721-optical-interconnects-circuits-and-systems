"""Compare each primary-switch configuration with its measured N2/P3 control."""
import argparse
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path


HERE = Path(__file__).resolve().parent
CONTROL_SHA = "0a3cd6388ec1e18ee526b07c4e600498422d251fcaabfd88169bc6317a7e2be6"
FACTORS = ("source_ohm", "hold_fF", "load_per_cell_ohm", "degeneration_ohm",
           "parallel_cells", "primary_nmos_parallel", "stimulus")
POINTS = ("bus_at_master", "primary_hold_at_master", "primary_hold_at_low",
          "handoff_at_low", "primary_hold_at_main", "handoff_at_main")
OFFSETS = (-3, -1.5, -0.5, 0, 0.5, 1.5, 3)
HISTORIES = {"alternate", "plateau", "multilevel"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def finite(value):
    require(type(value) in (int, float) and isfinite(value), "Invalid numeric observation")
    return value


def error(row, key):
    item = row[key]
    return None if item is None else finite(item["target_error_lsb"])


def change(after, before):
    return None if before is None or after is None else after - before


def window(row):
    event = row["primary_track_window"]
    samples = event["samples"]
    require(tuple(x["offset_ps"] for x in samples) == OFFSETS, "Unexpected clock-edge offsets")
    edge = event["measured_edge_s"]
    require(edge == row["measured_edges_s"][0] and finite(event["strobe_s"]) > 0, "Unbound sampling edge")
    for s in samples:
        t = s["time_s"]
        bracket = s["trace_bracket_s"]
        if edge is None:
            require(t is None, "Window without a measured edge")
        else:
            require(abs(finite(t) - (finite(edge) + s["offset_ps"]*1e-12)) <= 1e-22, "Wrong observation time")
        if bracket is None:
            require(all(s[k] is None for k in ("hold_minus_bus_lsb","hold_target_lsb","bus_target_lsb","hold_cm_V")),
                    "Unbracketed observation")
        else:
            require(t is not None and finite(bracket[0]) <= t <= finite(bracket[1]), "Invalid interpolation bracket")
            residual = finite(s["hold_target_lsb"]) - finite(s["bus_target_lsb"])
            require(abs(residual - finite(s["hold_minus_bus_lsb"])) < 1e-8, "Inconsistent hold/bus reading")
    # The new pre/post readings have no counterpart in the old compact control.
    a, b = samples[2], samples[4]
    return dict(measured_edge_s=edge, strobe_s=event["strobe_s"], samples=samples,
                hold_bus_change_across_slew_lsb=change(b["hold_minus_bus_lsb"], a["hold_minus_bus_lsb"]))


def ordered(case):
    rows = sorted(case["rows"], key=lambda r: r["conversion"])
    require([r["conversion"] for r in rows] == list(range(12)), "Missing or duplicated slot")
    return rows


def compare(case, control, index, pin):
    trial, old = case["design"], control["design"]
    require(case["state"] == control["state"] == "measured" and case["control_sha256"] == pin == control["portable_sha256"]
            and control["array_id"] == "792686" and index == control["case_index"] == trial["control_case_index"]
            and all(trial[k] == old[k] for k in FACTORS) and old["primary_pmos_parallel"] == 3
            and trial["primary_pmos_parallel"] in (2,4,6,8), "Wrong physical control")
    rows = []
    for new, ref in zip(ordered(case), ordered(control), strict=True):
        require(all(new[k] == ref[k] for k in ("conversion", "target_code", "target_diff_V", "intended_edges_s")),
                "Unmatched source or slot")
        points = {}
        for k in POINTS:
            a, b = error(new,k), error(ref,k)
            points[k] = dict(trial_lsb=a, control_lsb=b, change_lsb=change(a,b))
        rows.append(dict(conversion=new["conversion"], target_code=new["target_code"], points=points, event=window(new)))
    return dict(index=case["case_index"], control_index=index, group=trial["hardware_group"], history=trial["stimulus"],
                stage_case_pass=case["stage_case_pass"], rows=rows)


def peak(cases, side, point):
    values = [(row["points"][point][side], c["history"], row["conversion"]) for c in cases for row in c["rows"]]
    if any(v is None for v, _, _ in values):
        return None
    v, history, slot = max(values, key=lambda entry:abs(entry[0]))
    return dict(absolute_lsb=abs(v), signed_lsb=v, history=history, conversion=slot)


def group_summary(cases):
    require(len(cases) == 3 and {c["history"] for c in cases} == HISTORIES, "Incomplete hardware group")
    by_aperture, worst = {}, {}
    for side in ("control_lsb", "trial_lsb"):
        peaks = {edge:peak(cases, side, "handoff_at_" + edge) for edge in ("low", "main")}
        by_aperture[side] = peaks
        worst[side] = None if None in peaks.values() else max(v["absolute_lsb"] for v in peaks.values())
    alt = next(c for c in cases if c["history"] == "alternate")
    return dict(group=cases[0]["group"], stage_group_pass=all(c["stage_case_pass"] is True for c in cases),
                peaks=by_aperture, worst_both_apertures=worst,
                change_in_worst_lsb=change(worst["trial_lsb"],worst["control_lsb"]),
                alternate_conversion_2=alt["rows"][2])


def run(report_path, control_path):
    raw, baseline = report_path.read_bytes(), control_path.read_bytes()
    require(sha256(baseline).hexdigest() == CONTROL_SHA, "Wrong 792686 report")
    controls = {c["case_index"]:c for c in json.loads(baseline)["cases"]}
    auth_bytes = (HERE/"AUTHORIZATION.json").read_bytes()
    auth, report = json.loads(auth_bytes), json.loads(raw)
    require(report["schema"] == auth["schema"] and report["authorization_sha256"] == sha256(auth_bytes).hexdigest()
            and report["manifest_sha256"] == sha256((HERE/"SHA256SUMS.txt").read_bytes()).hexdigest()
            and report["status"] == "complete" and report["completed_cases"] == len(report["cases"]) == 72
            and {c["case_index"] for c in report["cases"]} == set(range(72)), "Incomplete or unbound report")
    cases, groups = [], {}
    for c in report["cases"]:
        k = str(c["case_index"])
        bound = auth["controls"][k]
        idx = bound["control_case_index"]
        require(c["portable_sha256"] == auth["portable_sha256"][k], "Wrong trial input")
        match = compare(c, controls[idx], idx, bound["control_sha256"])
        cases.append(match)
        groups.setdefault(match["group"], []).append(match)
    require(len(groups) == 24 and len({c["control_index"] for c in cases}) == 18, "Wrong control inventory")
    summaries = [group_summary(items) for items in groups.values()]
    winners = {g["group"] for g in summaries if g["stage_group_pass"]}
    require(winners == set(report["passing_hardware_groups"]) and report["stage_frontend_pass"] is bool(winners)
            and report["full_112gs_adc_pass"] is None, "Inconsistent original pass gates")
    return dict(report_sha256=sha256(raw).hexdigest(), control_report_sha256=CONTROL_SHA, matched_cases=72,
                paired_slots=864, groups=summaries, cases=cases, stage_frontend_pass=bool(winners), full_112gs_adc_pass=None)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--report", required=True, type=Path)
    cli.add_argument("--control-report", required=True, type=Path)
    args = cli.parse_args()
    print(json.dumps(run(args.report, args.control_report), indent=2, allow_nan=False))

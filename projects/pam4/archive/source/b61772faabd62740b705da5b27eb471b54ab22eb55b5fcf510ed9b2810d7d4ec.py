"""Compare primary-clock experiments with their measured 793925 no-dummy controls."""
import argparse
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path


HERE = Path(__file__).resolve().parent
CONTROL = "765efeb8d80d15e223739d8835ada17819afa6ed610e35739f16a677f5f575a8"
FACTORS = ("source_ohm", "hold_fF", "load_per_cell_ohm", "degeneration_ohm", "parallel_cells",
           "primary_nmos_parallel", "primary_pmos_parallel", "stimulus")
POINTS = ("source_at_master", "bus_at_master", "primary_hold_at_master", "bus_at_low", "primary_hold_at_low",
          "handoff_at_low", "bus_at_main", "primary_hold_at_main", "handoff_at_main")
OFFSETS = (-3, -1.5, -0.5, 0, 0.5, 1.5, 3)
LEVELS = {"A": (-2, 0.375, 2), "B": (0.5, 2, 4)}
WINDOW_FIELDS = ("source_target_lsb", "bus_target_lsb", "hold_target_lsb", "hold_minus_bus_lsb", "hold_cm_V")


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def finite(v):
    need(type(v) in (int, float) and isfinite(v), "Invalid measurement")
    return v


def pair(new, old):
    return dict(trial=new, control=old, change=None if new is None or old is None else finite(new)-finite(old))


def ordered(case):
    rows = sorted(case["rows"], key=lambda r: r["conversion"])
    need([r["conversion"] for r in rows] == list(range(12)), "Missing or repeated conversion")
    return rows


def window(row):
    w = row["primary_track_window"]
    edge = row["measured_edges_s"][0]
    need(w["measured_edge_s"] == edge and finite(w["strobe_s"]) > 0
         and tuple(x["offset_ps"] for x in w["samples"]) == OFFSETS,
         "Window detached from measured primary edge")
    for dt, x in zip(OFFSETS, w["samples"], strict=True):
        t, bracket = x["time_s"], x["trace_bracket_s"]
        if edge is None:
            need(t is None and bracket is None, "Unmeasured master edge")
        else:
            need(abs(finite(t)-finite(edge)-dt*1e-12) < 1e-21, "Unexpected window time")
        if bracket is None:
            need(all(x[k] is None for k in WINDOW_FIELDS), "Reading lacks waveform support")
        else:
            need(len(bracket) == 2 and finite(bracket[0]) <= t <= finite(bracket[1]), "Invalid waveform bracket")
            for k in WINDOW_FIELDS:
                finite(x[k])
            need(abs(x["hold_target_lsb"]-x["bus_target_lsb"]-x["hold_minus_bus_lsb"]) < 1e-8,
                 "Inconsistent signed hold/bus residual")
    return w["samples"]


def command(row, shift, slew):
    cmd = row["primary_command"]
    nominal = row["intended_edges_s"][0]
    prescribed = nominal + shift*1e-12
    need(cmd["nominal_master_s"] == nominal and cmd["commanded_master_s"] == prescribed
         and cmd["strobe_s"] == row["primary_track_window"]["strobe_s"], "Clock command differs from sealed timing")
    times = []
    for label in ("90pct", "50pct", "10pct"):
        item = cmd["falling_crossings"][label]
        t, bounds = item["time_s"], item["trace_bracket_s"]
        if t is None:
            need(bounds is None, "Missing crossing has a trace bracket")
        else:
            need(abs(finite(t)-prescribed) <= 3e-12 and bounds is not None and len(bounds) == 2
                 and finite(bounds[0]) <= t <= finite(bounds[1]) and bounds[0] < bounds[1],
                 "Invalid measured primary command crossing")
        times.append(t)
    high, mid, low = times
    width = (low-high)*1e12 if None not in times and high < mid < low else None
    # The original and commanded searches can find different evidence when shifted.
    need((shift != 0 or mid == row["measured_edges_s"][0]) and cmd["measured_master_s"] == mid
         and cmd["measured_minus_command_ps"] == (None if mid is None else (mid-prescribed)*1e12)
         and cmd["measured_minus_nominal_ps"] == (None if mid is None else (mid-nominal)*1e12)
         and cmd["expected_90_10_ps"] == .8*slew and cmd["measured_90_10_ps"] == width
         and cmd["measured_minus_expected_90_10_ps"] == (None if width is None else width-.8*slew),
         "Reported clock diagnostic differs from the measured transitions")
    return cmd


def original_gate(case):
    expected = {}
    for row in case["rows"]:
        nominal, edges = row["intended_edges_s"], row["measured_edges_s"]
        need(len(nominal) == len(edges) == 3, "Incomplete primary or secondary aperture triplet")
        errors = [None if t is None else (finite(t)-finite(n))*1e12 for t, n in zip(edges, nominal)]
        source, low, main = (row[k] for k in ("source_at_master", "handoff_at_low", "handoff_at_main"))
        checks = dict(
            edges_pass=all(v is not None and abs(v) <= .5 for v in errors) and edges[0] < edges[1] < edges[2],
            source_target_pass=source is not None and abs(finite(source["target_error_lsb"])) <= .05,
            handoff_diff_pass=all(x is not None and abs(finite(x["target_error_lsb"])) <= 1 for x in (low, main)),
            handoff_cm_pass=all(x is not None and abs(finite(x["cm_error_mV"])) <= 10 for x in (low, main)))
        need(row["edge_error_ps"] == errors and all(row[k] is passed for k, passed in checks.items()),
             "Row gate differs from nominal timing or physical limits")
        for key, passed in checks.items():
            expected[key] = expected.get(key, True) and passed
    train, code_gate = case["clock_train"], case["slice_gate"]
    for clock in (train, case["command_clock_train"]):
        peak = clock["peak_edge_error_ps"]
        passed = (clock["measured_count"] == clock["expected_count"] and clock["bank_order_errors"] == 0
                  and peak is not None and 0 <= finite(peak) <= .5)
        need(clock["actual_clock_train_pass"] is passed, "Clock-train verdict differs from its measured edges")
    expected.update(primary_clock_train=train["actual_clock_train_pass"], original_slice_code_gates=code_gate["full_tt_pass"])
    need(all(type(v) is bool for v in expected.values()) and case["checks"] == expected
         and case["stage_case_pass"] is all(expected.values()), "Reported original case gate is inconsistent")


def slots(case, ctrl, shift, slew):
    out = []
    for r, c in zip(ordered(case), ordered(ctrl), strict=True):
        need(all(r[k] == c[k] for k in ("conversion", "target_code", "target_diff_V", "intended_edges_s")),
             "Original timing plan, target or conversion changed")
        cmd = command(r, shift, slew)
        points = {}
        for key in POINTS:
            points[key] = {f:pair(None if r[key] is None else finite(r[key][f]),
                                  None if c[key] is None else finite(c[key][f]))
                           for f in ("target_error_lsb", "cm_error_mV")}
        samples = []
        need(r["primary_track_window"]["strobe_s"] == c["primary_track_window"]["strobe_s"], "Unmatched waveform strobe")
        for x,y in zip(window(r), window(c), strict=True):
            samples.append(dict(offset_ps=x["offset_ps"], time_s=pair(x["time_s"], y["time_s"]),
                                trace_bracket_s=dict(trial=x["trace_bracket_s"], control=y["trace_bracket_s"]),
                                **{k:pair(x[k], y[k]) for k in WINDOW_FIELDS}))
        out.append(dict(conversion=r["conversion"], target_code=r["target_code"], primary_command=cmd,
                        measured_edges_s={"trial":r["measured_edges_s"], "control":c["measured_edges_s"]},
                        readings=points, measured_edge_window=samples))
    return out


def worst(items, arm, metric):
    readings = [(s["readings"]["handoff_at_"+edge][metric][arm],c["history"],s["conversion"],edge)
                for c in items for s in c["slots"] for edge in ("low","main")]
    if any(v is None for v,_,_,_ in readings):
        return None
    v,h,i,e = max(readings, key=lambda a:abs(a[0]))
    return dict(absolute=abs(v), signed=v, history=h, conversion=i, aperture=e)


def run(report_path, control_path):
    old = Path(control_path).read_bytes()
    need(sha256(old).hexdigest() == CONTROL, "Wrong 793925 physical control report")
    control = {c["case_index"]:c for c in json.loads(old)["cases"]}
    raw = Path(report_path).read_bytes()
    report = json.loads(raw)
    auth_bytes = (HERE/"AUTHORIZATION.json").read_bytes()
    auth = json.loads(auth_bytes)
    stage = auth["stage"]
    need(stage in LEVELS and auth["control_report_sha256"] == CONTROL and auth["control_array"] == "793925"
         and report["schema"] == auth["schema"] and report["stage"] == "A"
         and report["experiment_stage"] == stage and report["authorization_sha256"] == sha256(auth_bytes).hexdigest()
         and report["manifest_sha256"] == sha256((HERE/"SHA256SUMS.txt").read_bytes()).hexdigest()
         and report["status"] == "complete" and report["planned_cases"] == report["completed_cases"]
         == len(report["cases"]) == 72 and set(report["accepted_arrays"]) == {"A"}
         and {c["case_index"] for c in report["cases"]} == set(range(72)), "Unbound or incomplete report")
    cases, groups, uses = [], {}, {}
    for c in sorted(report["cases"], key=lambda c:c["case_index"]):
        i = c["case_index"]
        pin = auth["controls"][str(i)]
        j = pin["control_case_index"]
        ref = control[j]
        spec = c["design"]
        shift, slew = spec["primary_phase_shift_ps"], spec["primary_turnoff_slew_ps"]
        level = shift if stage == "A" else slew
        eligible = abs(shift) <= 0.5
        label = f"_phase{shift:g}ps_fall{slew:g}ps".replace(".", "p").replace("-", "minus")
        need(c["state"] == ref["state"] == "measured" and c["array_id"] == report["accepted_arrays"]["A"]
             and c["stage"] == spec["stage"] == "A" and c["experiment_stage"] == stage and c["local_index"] == i
             and ref["array_id"] == "793925" and spec["index"] == i and j == spec["control_case_index"]
             and c["control_local_index"] == c["control_global_index"] == j
             and all(spec[k] == pin[k] for k in ("control_local_index", "control_global_index", "control_stage",
                                                  "control_hardware_group", "stimulus", "timing_sensitivity_only"))
             and c["control_stage"] == pin["control_stage"] == ref["stage"] == "A"
             and c["portable_sha256"] == auth["portable_sha256"][str(i)]
             and c["control_sha256"] == ref["portable_sha256"] == pin["control_sha256"]
             and ref["phase_sha256"] == pin["control_phase_sha256"]
             and ref["measurements_sha256"] == pin["control_measurements_sha256"]
             and all(spec[k] == ref["design"][k] for k in FACTORS)
             and spec["control_hardware_group"] == ref["design"]["hardware_group"]
             and spec["hardware_group"] == spec["control_hardware_group"] + label
             and ref["design"]["parallel_cells"] in (6,10) and ref["design"]["primary_pmos_parallel"] in (2,4)
             and ref["design"]["hold_fF"] in (2.5,5) and level in LEVELS[stage]
             and (slew == 1 if stage == "A" else shift == 0)
             and shift == pin["primary_phase_shift_ps"] and slew == pin["primary_turnoff_slew_ps"]
             and spec["timing_sensitivity_only"] is (not eligible)
             and c["timing_sensitivity_only"] is (not eligible) and c["timing_eligible"] is eligible,
             "Wrong trial, timing eligibility or native control")
        original_gate(c)
        need(shift != 0 or c["clock_train"] == c["command_clock_train"], "Fixed-midpoint clock trains differ")
        out = dict(case_index=i, control_case_index=j, group=spec["hardware_group"], history=spec["stimulus"],
                   timing_eligible=eligible, primary_phase_shift_ps=shift, primary_turnoff_slew_ps=slew,
                   checks=c["checks"], control_checks=ref["checks"], stage_case_pass=c["stage_case_pass"],
                   clock_train=c["clock_train"], command_clock_train=c["command_clock_train"],
                   control_clock_train=ref["clock_train"], slice_gate=c["slice_gate"], control_slice_gate=ref["slice_gate"],
                   slice_counts=c["slice_counts"], control_slice_counts=ref["slice_counts"],
                   slots=slots(c,ref,shift,slew))
        cases.append(out)
        groups.setdefault(out["group"],[]).append(out)
        uses.setdefault(j,[]).append(level)
    need(len(uses) == len(groups) == 24 and all(tuple(sorted(v)) == LEVELS[stage] for v in uses.values()),
         "Incomplete timing/control factorial")
    summaries = []
    reported_groups = {g["hardware_group"]: g for g in report["hardware_groups"]}
    need(len(report["hardware_groups"]) == len(reported_groups) == len(groups) and set(reported_groups) == set(groups),
         "Mismatch in report hardware groups")
    for g, items in groups.items():
        need(len(items) == 3 and {x["history"] for x in items} == {"plateau","multilevel","alternate"},
             "Missing histories for hardware")
        summary = dict(group=g, timing_eligible=items[0]["timing_eligible"],
                       original_group_pass=all(x["stage_case_pass"] is True for x in items))
        published = reported_groups[g]
        need(published["histories"] == {x["history"]: x["case_index"] for x in items}
             and published["complete"] is True and published["stage_group_pass"] is summary["original_group_pass"]
             and published["timing_eligible"] is summary["timing_eligible"]
             and published["timing_sensitivity_only"] is (not summary["timing_eligible"]),
             "Hardware group differs from its matched histories or eligibility")
        for field in ("target_error_lsb","cm_error_mV"):
            peaks = {arm:worst(items,arm,field) for arm in ("trial","control")}
            summary[field] = dict(peaks=peaks, worst_absolute=pair(*[v["absolute"] if v is not None else None
                                                                  for v in peaks.values()]))
        summaries.append(summary)
    winners = {g["group"] for g in summaries if g["timing_eligible"] and g["original_group_pass"]}
    need(set(report["passing_hardware_groups"]) == winners and report["stage_frontend_pass"] is bool(winners)
         and report["full_112gs_adc_pass"] is None, "Incorrect stage gate verdict")
    return dict(experiment_stage=stage, report_sha256=sha256(raw).hexdigest(), control_sha256=CONTROL,
                paired_cases=len(cases), distinct_controls=len(uses), paired_slots=sum(len(c["slots"]) for c in cases),
                groups=summaries, cases=cases, stage_frontend_pass=bool(winners), full_112gs_adc_pass=None)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--report",type=Path,required=True)
    cli.add_argument("--control-report",type=Path,required=True)
    args = cli.parse_args()
    print(json.dumps(run(args.report,args.control_report),allow_nan=False,separators=(",",":")))

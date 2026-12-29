"""Pair the bypass-capacitor trials with the measured shared-output controls."""
import argparse
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path


HERE = Path(__file__).resolve().parent
CONTROL_SHA = "27191ebb2da37d2d21b4584901d46dd802e2ad05951187451aafb0176b5b2aaa"
FACTORS = ("stimulus", "source_ohm", "hold_fF", "load_per_cell_ohm", "degeneration_ohm",
           "parallel_cells", "primary_tg_parallel")
POINTS = ("bus_at_master", "primary_hold_at_master", "primary_hold_at_low", "primary_hold_at_main",
          "handoff_at_low", "handoff_at_main")
HISTORIES = {"alternate", "plateau", "multilevel"}


def need(condition, message):
    if not condition:
        raise ValueError(message)


def difference(a, b):
    return None if a is None or b is None else a - b


def pair(a, b):
    return dict(bypass_lsb=a, control_lsb=b, change_lsb=difference(a,b))


def error(row, key):
    obs = row[key]
    if obs is None:
        return None
    val = obs["target_error_lsb"]
    need(type(val) in (int, float) and isfinite(val), "Nonfinite observation")
    return val


def ordered(case):
    rows = sorted(case["rows"], key=lambda row: row["conversion"])
    need([r["conversion"] for r in rows] == list(range(12)), "Missing or duplicated conversion")
    return rows


def transient(row):
    observation = row["rc_transient"]
    need(isfinite(observation["strobe_s"]) and observation["strobe_s"] > 0, "Invalid trace strobe")
    master, low, main = row["measured_edges_s"]
    for key, start, end in (("master_to_low",master,low), ("low_to_main",low,main)):
        trace = observation[key]
        if trace is None:
            continue
        need(start is not None and end is not None and start < end and trace["start_s"] == start
             and trace["end_s"] == end and trace["sample_count"] >= 2, "Unbound transient interval")
        lo, hi = trace["handoff_min_lsb"], trace["handoff_max_lsb"]
        need(isfinite(lo) and isfinite(hi) and lo <= hi and trace["handoff_peak_to_peak_lsb"] == hi-lo
             and trace["peak_abs_handoff_minus_hold_lsb"] == abs(trace["signed_handoff_minus_hold_at_peak_lsb"])
             and all(start <= trace[k] <= end for k in ("handoff_min_time_s","handoff_max_time_s",
                                                         "peak_abs_handoff_minus_hold_time_s")), "Invalid transient extrema")
    return observation


def compare(case, control, binding):
    trial, old = case["design"], control["design"]
    ci = binding["control_case_index"]
    need(case["state"] == control["state"] == "measured" and case["control_sha256"] == binding["control_sha256"]
         and control["stage"] == "A" and control["array_id"] == "790971"
         and ci == control["case_index"] == trial["control_case_index"] and old["hardware_group"] == trial["control_hardware_group"]
         and all(trial[k] == old[k] for k in FACTORS), "Control, history or physical factors differ")
    rc = trial["bypass_tau_ps"]
    need(rc in (4,8,16) and trial["bypass_fF"] == 1000*rc/old["degeneration_ohm"], "Unexpected RC value")
    slots = []
    for a, b in zip(ordered(case), ordered(control), strict=True):
        need(all(a[k] == b[k] for k in ("conversion", "target_code", "target_diff_V", "intended_edges_s")),
             "Mismatched stimulus or nominal aperture")
        values = {key:pair(error(a,key),error(b,key)) for key in POINTS}
        residuals = {}
        for edge in ("low", "main"):
            x, y = values["primary_hold_at_"+edge], values["handoff_at_"+edge]
            residuals[edge] = pair(difference(y["bypass_lsb"], x["bypass_lsb"]),
                                   difference(y["control_lsb"], x["control_lsb"]))
        slots.append(dict(conversion=a["conversion"], target_code=a["target_code"], readings=values,
                          handoff_minus_hold=residuals, bypass_transient=transient(a)))
    return dict(case_index=case["case_index"], control_case_index=ci, group=trial["hardware_group"],
                history=trial["stimulus"], stage_case_pass=case["stage_case_pass"], slots=slots)


def peak(items, side, edge):
    values = [(s["readings"]["handoff_at_"+edge][side],c["history"],s["conversion"])
              for c in items for s in c["slots"]]
    if any(v is None for v,_,_ in values):
        return None
    v,h,i = max(values,key=lambda t:abs(t[0]))
    return dict(absolute_lsb=abs(v), signed_lsb=v, history=h, conversion=i)


def group_summary(items):
    need(len(items) == 3 and {c["history"] for c in items} == HISTORIES, "Incomplete three-history group")
    scores, peaks = {}, {}
    for side in ("bypass_lsb", "control_lsb"):
        p = {edge:peak(items,side,edge) for edge in ("low","main")}
        peaks[side] = p
        scores[side] = None if None in p.values() else max(v["absolute_lsb"] for v in p.values())
    return dict(group=items[0]["group"], peaks=peaks, worst_both_lsb=scores,
                change_in_worst_lsb=difference(scores["bypass_lsb"],scores["control_lsb"]),
                original_gate_pass=all(c["stage_case_pass"] is True for c in items))


def run(report_path, control_path):
    raw, baseline = report_path.read_bytes(), control_path.read_bytes()
    need(sha256(baseline).hexdigest() == CONTROL_SHA, "Wrong 790971/790972 control report")
    controls = {c["case_index"]:c for c in json.loads(baseline)["cases"]}
    auth_bytes = (HERE/"AUTHORIZATION.json").read_bytes()
    auth, report = json.loads(auth_bytes), json.loads(raw)
    need(report["schema"] == auth["schema"] and report["authorization_sha256"] == sha256(auth_bytes).hexdigest()
         and report["manifest_sha256"] == sha256((HERE/"SHA256SUMS.txt").read_bytes()).hexdigest()
         and report["status"] == "complete" and report["completed_cases"] == len(report["cases"]) == 72
         and {c["case_index"] for c in report["cases"]} == set(range(72)), "Incomplete or unbound report")
    cases, groups, used = [], {}, {}
    for c in report["cases"]:
        key = str(c["case_index"])
        pin = auth["controls"][key]
        need(c["portable_sha256"] == auth["portable_sha256"][key], "Wrong physical trial input")
        result = compare(c,controls[pin["control_case_index"]],pin)
        cases.append(result)
        groups.setdefault(result["group"],[]).append(result)
        used.setdefault(result["control_case_index"],[]).append(c["design"]["bypass_tau_ps"])
    need(len(groups) == len(used) == 24 and all(sorted(t)==[4,8,16] for t in used.values()), "Wrong matched inventory")
    summaries = [group_summary(items) for items in groups.values()]
    winners = {g["group"] for g in summaries if g["original_gate_pass"]}
    need(winners == set(report["passing_hardware_groups"]) and report["stage_frontend_pass"] is bool(winners)
         and report["full_112gs_adc_pass"] is None, "Inconsistent original pass gates")
    intervals = {k:sum(s["bypass_transient"][k] is not None for case in cases for s in case["slots"])
                 for k in ("master_to_low","low_to_main")}
    return dict(report_sha256=sha256(raw).hexdigest(), control_sha256=CONTROL_SHA, paired_cases=72, paired_slots=864,
                observed_interval_counts=intervals, groups=summaries, cases=cases,
                stage_frontend_pass=bool(winners), full_112gs_adc_pass=None)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--report", type=Path, required=True)
    cli.add_argument("--control-report", type=Path, required=True)
    args = cli.parse_args()
    print(json.dumps(run(args.report,args.control_report), indent=2, allow_nan=False))

"""Pair the finished split-output batch with its measured full-load controls."""
import argparse
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path


HERE = Path(__file__).resolve().parent
CONTROL_REPORT = "27191ebb2da37d2d21b4584901d46dd802e2ad05951187451aafb0176b5b2aaa"
FACTORS = ("stimulus", "source_ohm", "hold_fF", "load_per_cell_ohm", "degeneration_ohm",
           "parallel_cells", "primary_tg_parallel")
POINTS = ("primary_hold_at_master", "primary_hold_at_low", "handoff_at_low",
          "primary_hold_at_main", "handoff_at_main")
HISTORIES = {"plateau", "alternate", "multilevel"}


def need(condition, message):
    if not condition:
        raise ValueError(message)


def error(row, point):
    reading = row[point]
    if reading is None:
        return None
    value = reading["target_error_lsb"]
    need(type(value) in (float, int) and isfinite(value), "Nonfinite target error")
    return value


def delta(new, old):
    return None if new is None or old is None else new - old


def pair_values(new, old):
    return {"split": new, "control": old, "split_minus_control": delta(new, old)}


def ordered(case):
    rows = sorted(case["rows"], key=lambda r: r["conversion"])
    need([r["conversion"] for r in rows] == list(range(12)), "Missing or repeated conversion")
    return rows


def match(case, control, binding):
    hardware, old_hardware = case["design"], control["design"]
    ci = control["case_index"]
    need(ci == hardware["control_case_index"] == binding["control_global_index"] == case["control_global_index"]
         and case["control_sha256"] == binding["control_sha256"]
         and case["control_local_index"] == control["local_index"]
         and case["control_stage"] == control["stage"]
         and control["array_id"] == {"A": "790971", "B": "790972"}[control["stage"]]
         and all(hardware[k] == old_hardware[k] for k in FACTORS)
         and hardware["control_hardware_group"] == old_hardware["hardware_group"],
         "Physical control or design factors differ")
    need(case["state"] == control["state"] == "measured", "Missing physical case")
    slots = []
    for new, old in zip(ordered(case), ordered(control), strict=True):
        need(all(new[k] == old[k] for k in ("conversion", "target_code", "target_diff_V", "intended_edges_s")),
             "Nominal slot or target differs")
        readings = {k: pair_values(error(new, k), error(old, k)) for k in POINTS}
        residual = {}
        for edge in ("low", "main"):
            y, x = readings["handoff_at_" + edge], readings["primary_hold_at_" + edge]
            residual[edge] = pair_values(delta(y["split"], x["split"]), delta(y["control"], x["control"]))
        slots.append(dict(conversion=new["conversion"], target_code=new["target_code"],
                          readings_lsb=readings, handoff_minus_hold_lsb=residual))
    return dict(case_index=case["case_index"], control_index=ci, group=hardware["hardware_group"],
                history=hardware["stimulus"], stage_case_pass=case["stage_case_pass"], slots=slots)


def peak(cases, edge, side):
    observations = [(r["readings_lsb"]["handoff_at_" + edge][side], c["history"], r["conversion"])
                    for c in cases for r in c["slots"]]
    if any(v is None for v, _, _ in observations):
        return None
    value, history, slot = max(observations, key=lambda x: abs(x[0]))
    return dict(absolute_lsb=abs(value), signed_lsb=value, history=history, conversion=slot)


def summarize(cases):
    need(len(cases) == 3 and {c["history"] for c in cases} == HISTORIES, "Incomplete matched histories")
    peaks, worst = {}, {}
    for side in ("split", "control"):
        peaks[side] = {edge: peak(cases, edge, side) for edge in ("low", "main")}
        both = list(peaks[side].values())
        worst[side] = None if None in both else max(p["absolute_lsb"] for p in both)
    return dict(group=cases[0]["group"], peaks_by_aperture=peaks,
                worst_both_apertures_lsb=pair_values(worst["split"], worst["control"]),
                stage_group_pass=all(c["stage_case_pass"] is True for c in cases))


def run(report_path, baseline_path):
    baseline, new = baseline_path.read_bytes(), report_path.read_bytes()
    need(sha256(baseline).hexdigest() == CONTROL_REPORT, "Unexpected A/B baseline report")
    controls = {c["case_index"]: c for c in json.loads(baseline)["cases"]}
    auth_bytes = (HERE / "AUTHORIZATION.json").read_bytes()
    auth, report = json.loads(auth_bytes), json.loads(new)
    need(report["authorization_sha256"] == sha256(auth_bytes).hexdigest()
         and report["manifest_sha256"] == sha256((HERE / "SHA256SUMS.txt").read_bytes()).hexdigest()
         and report["schema"] == auth["schema"] and report["status"] == "complete"
         and report["completed_cases"] == len(report["cases"]) == 72
         and {c["case_index"] for c in report["cases"]} == set(range(72)), "Incomplete or unbound fanout report")
    cases = []
    for c in report["cases"]:
        key = str(c["case_index"])
        need(c["portable_sha256"] == auth["portable_sha256"][key], "Wrong split input")
        binding = auth["controls"][key]
        cases.append(match(c, controls[binding["control_global_index"]], binding))
    groups = {}
    for c in cases:
        groups.setdefault(c["group"], []).append(c)
    need(len(groups) == 24 and len({c["control_index"] for c in cases}) == 72, "Mismatched hardware inventory")
    summary = [summarize(group) for group in groups.values()]
    need({g["group"] for g in summary if g["stage_group_pass"]} == set(report["passing_hardware_groups"])
         and report["stage_frontend_pass"] is bool(report["passing_hardware_groups"])
         and report["full_112gs_adc_pass"] is None, "Inconsistent gate results")
    return dict(report_sha256=sha256(new).hexdigest(), control_report_sha256=CONTROL_REPORT,
                paired_cases=72, paired_slots=864, groups=summary, cases=cases,
                stage_frontend_pass=report["stage_frontend_pass"], full_112gs_adc_pass=None)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--report", type=Path, required=True)
    cli.add_argument("--control-report", type=Path, required=True)
    args = cli.parse_args()
    print(json.dumps(run(args.report, args.control_report), indent=2, allow_nan=False))

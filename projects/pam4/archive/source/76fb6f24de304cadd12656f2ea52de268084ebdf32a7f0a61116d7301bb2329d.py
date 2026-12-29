"""Compare measured apertures with the six existing D250/X6 controls."""
import argparse
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
from statistics import mean


CONTROL_REPORT = "1e14e106d8ae600efc46802312406ba876788ba1160e60ee6232bacd02c4003b"
LSB_V = 0.1 / 128


def require(ok, message):
    if not ok:
        raise ValueError(message)


def aperture(rows, name):
    valid = []
    for row in rows:
        x = row["primary_hold_at_" + name]
        y = row["handoff_at_" + name]
        if x is not None and y is not None:
            require(all(isfinite(v) for v in (x["diff_V"], y["diff_V"], y["target_error_lsb"])),
                    "Nonfinite aperture measurement")
            valid.append((row["conversion"], x["diff_V"], y["diff_V"], y["target_error_lsb"]))
    result = dict(valid_slots=len(valid), peak_target_error_lsb=None, peak_conversion=None,
                  signed_peak_target_error_lsb=None, slope=None, fit_intercept_mV=None, peak_fit_residual_lsb=None)
    if not valid:
        return result
    slot = max(valid, key=lambda item: abs(item[3]))
    result.update(peak_conversion=slot[0], peak_target_error_lsb=abs(slot[3]), signed_peak_target_error_lsb=slot[3])
    if len(valid) != len(rows):
        return result
    hold = [item[1] for item in valid]
    handoff = [item[2] for item in valid]
    x, y = mean(hold), mean(handoff)
    power = sum((a - x) ** 2 for a in hold)
    if power == 0:
        return result
    gain = sum((a - x) * (b - y) for a, b in zip(hold, handoff)) / power
    result.update(slope=gain, fit_intercept_mV=1000*(y - gain*x),
                  peak_fit_residual_lsb=max(abs(b-y-gain*(a-x)) for a, b in zip(hold, handoff))/LSB_V)
    return result


def slots(case):
    rows = sorted(case["rows"], key=lambda r: r["conversion"])
    require([r["conversion"] for r in rows] == list(range(12)), "Missing or duplicated conversion slots")
    return rows


def compare(case, control):
    trial, reference = case["design"], control["design"]
    require(control["case_index"] == trial["control_case_index"] and
            all(trial[k] == reference[k] for k in ("source_ohm", "hold_fF", "load_per_cell_ohm",
                "primary_nmos_parallel", "primary_pmos_parallel", "stimulus")), "Mismatched control")
    require(reference["parallel_cells"] == 6 and reference["degeneration_ohm"] == 250
            and control["array_id"] == "790932", "Unexpected baseline design")
    a, b = slots(case), slots(control)
    require(all(all(x[k] == y[k] for k in ("conversion", "target_code", "intended_edges_s"))
                for x, y in zip(a, b)), "Mismatched stimulus or nominal aperture")
    apertures = {}
    for name in ("low", "main"):
        new, old = aperture(a, name), aperture(b, name)
        paired = {"measured": new, "control": old}
        for output, metric in (("peak_error_change_lsb","peak_target_error_lsb"),
                               ("peak_fit_residual_change_lsb","peak_fit_residual_lsb")):
            comparable = new["valid_slots"] == old["valid_slots"] == 12 and None not in (new[metric],old[metric])
            paired[output] = new[metric] - old[metric] if comparable else None
        apertures[name] = paired
    return {"index": case["case_index"], "control": control["case_index"], "group": trial["hardware_group"],
            "history": trial["stimulus"], "apertures": apertures}


def run(report_path, baseline_path):
    baseline = baseline_path.read_bytes()
    require(sha256(baseline).hexdigest() == CONTROL_REPORT, "Unexpected baseline report")
    controls = {c["case_index"]: c for c in json.loads(baseline)["cases"]}
    data = report_path.read_bytes()
    report = json.loads(data)
    require(report["schema"] == "pam4_ti112_drive_degen_tt_20261128" and report["status"] == "complete" and
            all(c["state"] == "measured" for c in report["cases"]) and len(report["cases"]) == 72 and
            {c["case_index"] for c in report["cases"]} == set(range(72)), "Incomplete drive/degeneration batch")
    matched = [compare(c, controls[c["design"]["control_case_index"]]) for c in report["cases"]]
    require(len({c["group"] for c in matched}) == 24 and {c["control"] for c in matched} == set(range(207, 213)),
            "Unexpected hardware or baseline count")
    return {"report_sha256": sha256(data).hexdigest(), "control_report_sha256": CONTROL_REPORT,
            "matched_cases": len(matched), "cases": matched,
            "stage_frontend_pass": report["stage_frontend_pass"], "full_112gs_adc_pass": report["full_112gs_adc_pass"]}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--report", type=Path, required=True)
    cli.add_argument("--control-report", type=Path, required=True)
    args = cli.parse_args()
    print(json.dumps(run(args.report, args.control_report), indent=2, allow_nan=False))

"""Quantify hold-phase bus coupling and acquisition cost on matched conversions."""
import argparse
import json
from pathlib import Path
from statistics import median

import compare_study as comparison
import study_design as design


def movement(row):
    before, after = ("low", "main")
    values = {}
    for key, node in (("bus", "bus"), ("hold", "primary_hold")):
        first, last = [row[node+"_at_"+edge] for edge in (before,after)]
        if first is None or last is None:
            return None
        values[key] = last["target_error_lsb"] - first["target_error_lsb"]
    values["master_hold_error_lsb"] = (row["primary_hold_at_master"] or {}).get("target_error_lsb")
    return values


def summarize(trial, controls, pin):
    paired = comparison.compare(trial, controls, pin)
    data = json.loads(trial.read_bytes())
    native = {c["case_index"]:c for c in json.loads(controls.read_bytes())["cases"]}
    by_index = {c["case_index"]:c for c in data["cases"]}
    families = {}
    for c in paired["cases"]:
        i, j = c["case"], c["control"]
        spec = design.case_spec(i)
        table = families.setdefault(spec["control_hardware_group"], {})
        for k, row in enumerate(by_index[i]["rows"]):
            slot = table.setdefault((c["history"], k),{})
            slot["native"] = movement(native[j]["rows"][k])
            observation = row["clamp_observation"]
            comparison.require(observation["commanded_enabled"] is (c["mode"]=="CLAMP_ON"), "Clamp switch mode differs")
            slot[c["mode"]] = dict(motion=movement(row), command=observation,
                master_hold_error_lsb=(row["primary_hold_at_master"] or {}).get("target_error_lsb"),
                handoff_low_lsb=(row["handoff_at_low"] or {}).get("target_error_lsb"),
                handoff_main_lsb=(row["handoff_at_main"] or {}).get("target_error_lsb"),
                midpoint_differential_V={edge: None if reading is None else reading["diff_V"]
                    for edge in ("master","low","main")
                    for reading in [row["sample_path"][edge]["nodes"]["primary_mid"]]})
    results={}
    for family,slots in families.items():
        ratios = {m:[] for m in ("native",*design.MODES)}
        selected=0
        for arms in slots.values():
            n=arms["native"]
            if n is not None and abs(n["bus"])>=50:
                selected+=1
                for m in ratios:
                    v=n if m=="native" else arms[m]["motion"]
                    if v is not None and abs(v["bus"])>=1:
                        ratios[m].append(v["hold"]/v["bus"])
        results[family]=dict(native_large_bus_slots=selected,
            signed_median_hold_motion_over_bus_motion={m:median(v) if v else None for m,v in ratios.items()},
            ratios_measured={m:len(v) for m,v in ratios.items()},
            slots=[dict(history=h,conversion=k,arms=a) for (h,k),a in slots.items()])
    return dict(array_id=paired["array_id"],trial_sha256=pin,control_sha256=paired["native_report_sha256"],
                matched_cases=72,matched_conversions=864,unique_native_conversions=288,groups=results,
                peaks=paired["groups"],passing_groups=paired["passing_hardware_groups"],
                stage_frontend_pass=paired["stage_frontend_pass"],full_112gs_adc_pass=None)


if __name__ == "__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--trial",type=Path,required=True)
    cli.add_argument("--controls",type=Path,required=True)
    cli.add_argument("--trial-sha256",required=True)
    a=cli.parse_args()
    print(json.dumps(summarize(a.trial,a.controls,a.trial_sha256),allow_nan=False,indent=2))

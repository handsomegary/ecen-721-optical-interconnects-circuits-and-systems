"""Quantify matched primary acquisition, hold feedthrough and handoff errors."""
import argparse
import json
from pathlib import Path
from statistics import median

import compare_study as comparison
import study_design as design


CONTRASTS = (("DIAG", "native"), ("SAME", "DIAG"), ("CROSS", "DIAG"), ("CROSS", "SAME"))


def delta(value, baseline):
    return None if value is None or baseline is None else value - baseline


def observe(slot, arm):
    def sample(node, edge):
        record = slot["edges"][edge]["nodes"][node][arm]
        return record["target_error_lsb"] if record is not None else None

    hold = sample("hold", "master")
    bus = sample("bus", "master")
    values = dict(master_source_error_lsb=sample("source", "master"), master_bus_error_lsb=bus,
                  master_hold_error_lsb=hold, master_hold_minus_bus_lsb=delta(hold, bus),
                  handoff_low_error_lsb=sample("handoff", "low"), handoff_main_error_lsb=sample("handoff", "main"))
    for node in ("source", "bus", "hold"):
        values[node+"_motion_lsb"] = delta(sample(node, "main"), sample(node, "low"))
    return values


def summarize_slots(slots):
    histories = set(design.STIMULI)
    comparison.require(set(slots) == {(h, k) for h in histories for k in range(12)},
                       "Missing or duplicate paired history and conversion")
    arms = ("native", *design.MODES)
    selected = []
    records = []
    for (history, conversion), values in sorted(slots.items()):
        comparison.require(set(values) == set(arms), "Incomplete native/DIAG/SAME/CROSS contrast")
        motion = values["native"]["bus_motion_lsb"]
        large = motion is not None and abs(motion) >= 50
        if large:
            selected.append(values)
        differences = {}
        for mode, ref in CONTRASTS:
            differences[f"{mode}_minus_{ref}"] = {k: delta(v, values[ref][k]) for k, v in values[mode].items()}
        records.append(dict(history=history, conversion=conversion, native_large_bus_step=large,
                            arms=values, differences=differences))
    # Align each excursion with the sign of the same native bus step before comparing arms.
    arm_results = {}
    for arm in arms:
        ratios = []
        aligned = []
        for values in selected:
            v = values[arm]
            bus, hold = v["bus_motion_lsb"], v["hold_motion_lsb"]
            if hold is not None:
                aligned.append(hold if values["native"]["bus_motion_lsb"] > 0 else -hold)
            if hold is not None and bus is not None and abs(bus) >= 1:
                ratios.append(hold / bus)
        arm_results[arm] = dict(aligned_slots=len(aligned), ratio_slots=len(ratios),
                                median_aligned_hold_motion_lsb=median(aligned) if aligned else None,
                                median_signed_hold_over_bus=median(ratios) if ratios else None)
    directional = {}
    for mode, ref in CONTRASTS:
        differences = []
        for values in selected:
            change = delta(values[mode]["hold_motion_lsb"], values[ref]["hold_motion_lsb"])
            if change is not None:
                differences.append(change if values["native"]["bus_motion_lsb"] > 0 else -change)
        directional[f"{mode}_minus_{ref}"] = dict(measured=len(differences),
            reduced_aligned_motion_slots=sum(x < 0 for x in differences),
            median_paired_aligned_hold_change_lsb=median(differences) if differences else None)
    return dict(native_large_bus_slots=len(selected), by_arm=arm_results,
                large_step_contrasts=directional, slots=records)


def summarize(trial, controls, trial_sha256):
    paired = comparison.compare(trial, controls, trial_sha256)
    families = {}
    for case in paired["cases"]:
        spec = design.case_spec(case["case"])
        family = families.setdefault(spec["control_hardware_group"], {})
        for slot in case["slots"]:
            key = case["history"], slot["conversion"]
            values = family.setdefault(key, {})
            native = observe(slot, "control")
            comparison.require(values.setdefault("native", native) == native and case["mode"] not in values,
                               "Repeated mode or inconsistent native slot")
            values[case["mode"]] = observe(slot, "trial")
    return dict(array_id=paired["array_id"], trial_sha256=paired["measured_trial_report_sha256"],
                native_report_sha256=paired["native_report_sha256"], trial_to_control_slots=864,
                unique_native_slots=288, groups={g:summarize_slots(v) for g,v in families.items()},
                group_peaks=paired["groups"], passing_hardware_groups=paired["passing_hardware_groups"],
                stage_frontend_pass=paired["stage_frontend_pass"], full_112gs_adc_pass=None)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--trial", type=Path, required=True)
    cli.add_argument("--controls", type=Path, required=True)
    cli.add_argument("--trial-sha256", required=True)
    args = cli.parse_args()
    print(json.dumps(summarize(args.trial, args.controls, args.trial_sha256), indent=2, allow_nan=False))

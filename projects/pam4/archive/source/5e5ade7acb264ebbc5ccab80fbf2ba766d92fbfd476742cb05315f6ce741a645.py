"""Evaluate acquisition cost and signed hold motion of permanent-OFF primary replicas."""
import argparse
import json
from pathlib import Path
from statistics import median

import compare_study as comparison
import study_design as design


ARMS = ("native", "SAME3", "CROSS1", "CROSS3")
CONTRASTS = (("SAME3", "native"), ("CROSS1", "native"), ("CROSS3", "native"),
             ("CROSS3", "SAME3"), ("CROSS3", "CROSS1"))
ERRORS = ("master_hold_error_lsb", "master_hold_minus_bus_lsb", "handoff_low_error_lsb",
          "handoff_main_error_lsb", "hold_motion_lsb")


def delta(value, baseline):
    return None if value is None or baseline is None else value - baseline


def observe(slot, arm):
    def sample(node, edge):
        record = slot["edges"][edge]["nodes"][node][arm]
        return record["target_error_lsb"] if record else None

    bus, hold = sample("bus", "master"), sample("hold", "master")
    values = dict(master_bus_error_lsb=bus, master_hold_error_lsb=hold,
                  master_hold_minus_bus_lsb=delta(hold, bus),
                  handoff_low_error_lsb=sample("handoff", "low"),
                  handoff_main_error_lsb=sample("handoff", "main"))
    for node in ("bus", "source", "hold"):
        values[node+"_motion_lsb"] = delta(sample(node, "main"), sample(node, "low"))
    return values


def median_of(values):
    return median(values) if values else None


def summarize_slots(slots):
    expected = {(h,k) for h in design.STIMULI for k in range(12)}
    comparison.require(set(slots) == expected, "Incomplete stimulus or conversion coverage")
    records = []
    large = []
    for (history,k), values in sorted(slots.items()):
        comparison.require(set(values) == set(ARMS), "Incomplete native/replica coverage")
        bus = values["native"]["bus_motion_lsb"]
        selected = bus is not None and abs(bus) >= 50
        if selected:
            large.append((1 if bus > 0 else -1, values))
        records.append(dict(history=history, conversion=k, native_large_bus_step=selected, arms=values))

    arms = {}
    for name in ARMS:
        aligned = []
        ratios = []
        for sign, values in large:
            hold, bus = values[name]["hold_motion_lsb"], values[name]["bus_motion_lsb"]
            if hold is not None:
                aligned.append(sign*hold)
                if bus is not None and abs(bus) >= 1:
                    ratios.append(hold/bus)
        arms[name] = dict(large_step_hold_count=len(aligned), large_step_ratio_count=len(ratios),
                          opposite_to_native_bus_slots=sum(x < 0 for x in aligned),
                          median_signed_hold_over_bus=median_of(ratios),
                          median_aligned_hold_lsb=median_of(aligned),
                          median_absolute_hold_motion_lsb=median_of([abs(x) for x in aligned]))

    contrasts = {}
    for trial, control in CONTRASTS:
        absolute_error = {}
        for field in ERRORS:
            changes = [abs(v[trial][field])-abs(v[control][field]) for v in slots.values()
                       if v[trial][field] is not None and v[control][field] is not None]
            absolute_error[field] = dict(measured=len(changes), lower_slots=sum(x<0 for x in changes),
                                         median_paired_change_lsb=median_of(changes))
        direction = []
        magnitude = []
        for sign, values in large:
            t, c = values[trial]["hold_motion_lsb"], values[control]["hold_motion_lsb"]
            if t is not None and c is not None:
                direction.append(sign*(t-c))
                magnitude.append(abs(t)-abs(c))
        contrasts[trial+"_minus_"+control] = dict(
            all_slot_absolute_errors=absolute_error, large_step_pairs=len(direction),
            large_step_reduced_absolute_motion=sum(x<0 for x in magnitude),
            median_paired_aligned_change_lsb=median_of(direction),
            median_paired_absolute_motion_change_lsb=median_of(magnitude))
    return dict(native_large_bus_slots=len(large), arms=arms, contrasts=contrasts, slots=records)


def summarize(trial, controls, trial_sha256):
    paired = comparison.compare(trial, controls, trial_sha256)
    families = {}
    for case in paired["cases"]:
        spec = design.case_spec(case["case"])
        family = families.setdefault(spec["control_hardware_group"], {})
        for slot in case["slots"]:
            values = family.setdefault((case["history"], slot["conversion"]), {})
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

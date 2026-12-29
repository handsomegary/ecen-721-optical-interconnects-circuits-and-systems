"""Audit retained SAR timing and prefix evidence without launching a simulator."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
HISTORIES = ("plateau", "alternate", "multilevel")
ROOT_NAMES = {
    "b2": "PAM4_TI112_B2_Z_SWITCH_ACCT2_TT_20261208_RESULTS/collect_834782",
    "b1": "PAM4_TI112_B1_SETUP_ACCT2_TT_20261208_RESULTS/collect_834550",
    "cml": "PAM4_TI112_SCALE_EARLY_OFF_ACCT1_TT_20261208_RESULTS/collect_834577",
}
PINS = {
    "b2": ("072091683fb707e68adc93c1f9f86672fe2e87ba2598e8e006f381896df8e43f",
           "bcfd5aa22495af67c78ebfc7a092d7e0c126334ce32b007ff06b2b02c0ea39e6", "834782"),
    "b1": ("9cf4c5144553a7fd60d7a280a2708c1fa508178bd8e168c78d738d6b4c9f7f5f",
           "215e4f64ac524423ab72f141a601bdc1be7aa6917dcb350a7340adc69180c1cb", "834550"),
    "cml": ("0fee669a5f446ad5aef189a8da0968bcbef619ec8d1538b29d24cb5fd45fddf0",
            "3220265ebdd612b96bb8047cd7facb8d37aae0b7d279300f4c4bd79699a0c682", "834577"),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_pinned(path, expected):
    data = path.read_bytes()
    require(sha256(data).hexdigest() == expected, "Digest mismatch for " + path.name)
    return json.loads(data)


def finite(value, name):
    require(type(value) in (int, float) and math.isfinite(value), "Invalid numeric value for " + name)
    return value


def indexed(rows, field, count):
    result = {row[field]: row for row in rows}
    require(len(rows) == len(result) == count and set(result) == set(range(count)), "Incomplete " + field)
    return result


def slot_key(slot):
    return slot["family"], slot["history"], slot["conversion"]


def load_bundle(root, label):
    report_pin, pair_pin, job = PINS[label]
    report = read_pinned(root / "study_report.json", report_pin)
    pair = read_pinned(root / "paired_comparison.json", pair_pin)
    require(report["status"] == "complete" and report["accepted_arrays"] == {"A": job}
            and report["planned_cases"] == report["completed_cases"] == 24,
            "Wrong completed source " + label)
    require(pair["trial_array"] == job and pair.get("trial_sha256", pair.get("trial_report_sha256")) == report_pin
            and pair["fully_comparable_apertures"] == 576, "Wrong paired source " + label)
    require(all(document["diagnostic_only"] is True and document["stage_frontend_pass"] is None
                and document["full_112gs_adc_pass"] is None for document in (report, pair)),
            "Unexpected source verdict")
    slots = {slot_key(row): row for row in pair["slots"]}
    require(len(pair["slots"]) == len(slots) == 288, "Incomplete source slots")
    return report, pair, indexed(report["cases"], "case_index", 24), slots


def load_case(root, case):
    directory = root / ("case-" + str(case["case_index"]))
    retire = read_pinned(directory / "retirement_receipt.json", case["retirement_sha256"])
    facts = read_pinned(directory / "case.json", retire["output_sha256"]["case.json"])
    measured = read_pinned(directory / "measurements.json", case["measurements_sha256"])
    require(retire["output_sha256"]["measurements.json"] == case["measurements_sha256"]
            and facts["portable_sha256"] == case["portable_sha256"]
            and facts["settings"]["case"] == measured["case"] == case["design"]
            and measured["checks"] == case["checks"] and measured["stage_case_pass"] == case["stage_case_pass"],
            "Unbound source case")
    return facts, indexed(measured["rows"], "conversion", 12)


def code_record(case, conversion, paired_arm, target):
    codes = indexed(case["codes"], "conversion", 12)[conversion]
    bits = indexed(case["raw_decisions"], "conversion", 12)[conversion]["bits_msb_to_lsb"]
    require(type(target) is int and 0 <= target <= 127 and len(bits) == 7
            and all(bit is None or type(bit) is int and bit in (0, 1) for bit in bits), "Invalid code or bits")
    registered = codes["registered_565_code"]
    require(registered is None or type(registered) is int and 0 <= registered <= 127, "Invalid registered code")
    expected_error = None if registered is None else registered - target
    require(codes["expected_code"] == target and expected_error == codes["registered_error"]
            == paired_arm["registered_error"] and bits == paired_arm["raw_bits_msb_to_lsb"],
            "Native code and paired code differ")
    return dict(target=target, registered=registered, error=expected_error, raw_bits_msb_to_lsb=bits)


def prefix_status(bits, target, first_bit):
    higher = bits[:6-first_bit]
    expected = [(target >> bit) & 1 for bit in range(6, first_bit, -1)]
    missing = [6-index for index, bit in enumerate(higher) if bit is None]
    wrong = [6-index for index, (bit, goal) in enumerate(zip(higher, expected)) if bit is not None and bit != goal]
    return dict(known=not missing, missing_bits=missing, mismatched_known_bits=wrong,
                fully_correct=not missing and not wrong)


def nullable_bit(code, bit):
    return None if code is None else (code >> bit) & 1


def sign(value):
    return "positive" if value > 0 else "negative" if value < 0 else "zero"


def point_record(point, origin, bit):
    voltage = point["voltage_V"]
    time = finite(point["time_s"], "time")
    bracket = point["trace_bracket_s"]
    require(len(bracket) == 2 and bracket[0] <= time <= bracket[1], "Invalid retained sample bracket")
    held = finite(point["mp_minus_mn_V"], "held")
    sensed = finite(point["sensep_minus_sensen_V"], "sense")
    raw = finite(point["rawp_minus_rawn_V"], "raw differential")
    require(math.isclose(held, voltage["mp"]-voltage["mn"], abs_tol=1e-14)
            and math.isclose(sensed, voltage["sensep"]-voltage["sensen"], abs_tol=1e-14),
            "Inconsistent retained signed voltage")
    names = ["q" + str(bit) + side for side in ("p", "n")]
    names += ["bit2", "bit2b", "trial2", "c2z", "cb2z", "c2o", "cb2o", "b2p", "b2n", "rhi", "rlo", "clk1"]
    observed = {name: finite(voltage[name], name) for name in names if name in voltage}
    result = dict(offset_ps=round((time-origin)*1e12, 6), held_mV=1000*held, sense_mV=1000*sensed,
                  sense_sign=sign(sensed), raw_diff_mV=1000*raw, observed_V=observed)
    reference_nodes = ("c2z", "cb2z", "c2o", "cb2o", "b2p", "b2n", "rhi", "rlo")
    if all(node in voltage for node in reference_nodes):
        z_on = voltage["c2z"] >= 0.72 and voltage["cb2z"] <= 0.18
        o_on = voltage["c2o"] >= 0.72 and voltage["cb2o"] <= 0.18
        z_off = voltage["c2z"] <= 0.18 and voltage["cb2z"] >= 0.72
        o_off = voltage["c2o"] <= 0.18 and voltage["cb2o"] >= 0.72
        state = "Z" if z_on and o_off else "O" if o_on and z_off else "indeterminate"
        plate = voltage["b2p"] - voltage["b2n"]
        span = voltage["rhi"] - voltage["rlo"]
        require(span > 0, "Inverted source reference")
        selected = span if state == "Z" else -span if state == "O" else None
        result.update(command=state, bottom_diff_mV=1000*plate,
                      bottom_minus_selected_mV=None if selected is None else 1000*(plate-selected),
                      bottom_on_selected_side=None if selected is None else plate*selected > 0)
    return result


def build_row(key, row, facts, code, reference_row, reference_facts, reference_code, cml_code, cohort):
    conversion = key[2]
    origin = conversion * facts["wave"]["period_s"]
    reference_origin = conversion * reference_facts["wave"]["period_s"]
    trial = {item["bit"]: item for item in facts["wave"]["conversions"][conversion]["trials"]}
    stages = []
    for bit in range(6, -1, -1):
        witness = row["decision_witness"]["b"+str(bit)]
        raw_bit = code["raw_bits_msb_to_lsb"][6-bit]
        expected = (code["target"] >> bit) & 1
        final_bit = nullable_bit(code["registered"], bit)
        registered_prefix = None if code["registered"] is None else (code["registered"] >> (bit+1)) == (code["target"] >> (bit+1))
        stages.append(dict(bit=bit, expected=expected, raw=raw_bit, registered_final=final_bit,
            raw_status="unresolved" if raw_bit is None else "correct" if raw_bit == expected else "wrong",
            registered_status="unresolved" if final_bit is None else "correct" if final_bit == expected else "wrong",
            prior_raw_prefix_at_original_deadlines=prefix_status(code["raw_bits_msb_to_lsb"], code["target"], bit),
            final_registered_prefix_correct=registered_prefix,
            trial_release_ps=round((trial[bit]["trial_release_s"]-origin)*1e12, 6),
            points={label: point_record(witness[label], origin, bit) for label in ("pre", "compare", "plus5", "read")}))
    current = row["decision_witness"]["b1"]
    other = reference_row["decision_witness"]["b1"]
    labels = {"pre": "native_pre", "compare": "native_compare", "delayed_pre": "pre",
              "delayed_compare": "compare", "delayed_plus5": "plus5", "read": "read"}
    shared = {}
    for label, source in labels.items():
        actual = point_record(current[label], origin, 1)
        earlier = point_record(other[source], reference_origin, 1)
        require(actual["offset_ps"] == earlier["offset_ps"], "Reference physical observation times differ")
        shared[label] = dict(b2_switch2=actual, delayed_b1_reference=earlier)
    require([shared[label]["b2_switch2"]["offset_ps"] for label in ("pre", "compare", "delayed_compare", "delayed_plus5", "read")]
            == [453.0, 453.5, 457.5, 462.5, 497.5], "Unexpected corrected timeline")
    crossings = {}
    for arm, witness, arm_origin in (("b2_switch2", current, origin), ("delayed_b1_reference", other, reference_origin)):
        crossings[arm] = {name: round((entry["time_s"]-arm_origin)*1e12, 6)
                          for name, entry in witness["clock_crossings"].items()}
    require(crossings["b2_switch2"]["compare_rise"] == 453.5
            and crossings["delayed_b1_reference"]["compare_rise"] == 457.5, "Unexpected actual comparator edge")
    unresolved = [stage["bit"] for stage in stages if stage["raw"] is None]
    wrong = [stage["bit"] for stage in stages if stage["raw_status"] == "wrong"]
    return dict(family=key[0], history=key[1], conversion=conversion, persistent_cohort=cohort,
                target_code=code["target"], result=code, delayed_b1_result=reference_code, cml_result=cml_code,
                earliest_unresolved_bit=unresolved[0] if unresolved else None,
                earliest_known_wrong_bit=wrong[0] if wrong else None, stages=stages,
                b2_to_b1_observations=shared, actual_clock_crossings_ps=crossings)


def counter_values(values):
    return dict(sorted(Counter("none" if value is None else str(value) for value in values).items()))


def summarize(rows):
    wrong = [row for row in rows if row["result"]["error"] is not None and abs(row["result"]["error"]) > 1]
    return dict(conversions=len(rows), registered_over_one=len(wrong),
        registered_unresolved=sum(row["result"]["registered"] is None for row in rows),
        earliest_unresolved_bit=counter_values(row["earliest_unresolved_bit"] for row in rows),
        earliest_known_wrong_bit=counter_values(row["earliest_known_wrong_bit"] for row in rows),
        raw_status_by_bit={str(bit): dict(Counter(row["stages"][6-bit]["raw_status"] for row in rows)) for bit in range(6,-1,-1)},
        registered_prefix_b6_to_b2_correct=sum(row["result"]["registered"] is not None
            and row["result"]["registered"] >> 2 == row["target_code"] >> 2 for row in rows),
        b1_compare_sense_sign=dict(Counter(row["stages"][5]["points"]["compare"]["sense_sign"] for row in rows)),
        b1_compare_z_command=dict(Counter(row["b2_to_b1_observations"]["compare"]["b2_switch2"]["command"] for row in rows)))


def audit(b2_root, b1_root, cml_root):
    b2, pair, cases, slots = load_bundle(b2_root, "b2")
    delayed, delayed_pair, delayed_cases, delayed_slots = load_bundle(b1_root, "b1")
    cml, cml_pair, cml_cases, cml_slots = load_bundle(cml_root, "cml")
    require(slots.keys() == delayed_slots.keys() == cml_slots.keys(), "Different source slot coverage")
    persistent = {tuple(member) for member in pair["fixed_control_cohorts"]["persistent_42_96"]["members"]}
    require(len(persistent) == 24, "Unexpected persistent cohort")
    rows = []
    for index in range(24):
        facts, measurements = load_case(b2_root, cases[index])
        reference_facts, reference_measurements = load_case(b1_root, delayed_cases[index])
        require(facts["wave"]["period_s"] == reference_facts["wave"]["period_s"], "Different conversion period")
        for conversion in range(12):
            key = index//3, HISTORIES[index%3], conversion
            target = slots[key]["target_code"]
            require(target == delayed_slots[key]["target_code"] == cml_slots[key]["target_code"]
                    == measurements[conversion]["target_code"], "Different paired target")
            code = code_record(cases[index], conversion, slots[key]["arms"]["B2_Z_SWITCH2"], target)
            previous = code_record(delayed_cases[index], conversion, delayed_slots[key]["arms"]["B1_SETUP4"], target)
            physical = code_record(cml_cases[index], conversion, cml_slots[key]["arms"]["SCALE_EARLY_OFF"], target)
            rows.append(build_row(key, measurements[conversion], facts, code, reference_measurements[conversion],
                                  reference_facts, previous, physical, key in persistent))
    result = dict(schema="pam4_ti112_retained_chronology_20261212", diagnostic_only=True,
        simulation_runs=0, stage_frontend_pass=None, full_112gs_adc_pass=None,
        source_pins={label: dict(report_sha256=pins[0], paired_sha256=pins[1], array=pins[2]) for label,pins in PINS.items()},
        source_gate_results={label: dict(case_passes=sum(case["stage_case_pass"] is True for case in report["cases"]),
            diagnostic_groups_meeting_original_gates=report["diagnostic_groups_meeting_original_gates"],
            stage_frontend_pass=None, full_112gs_adc_pass=None) for label,report in (("b2",b2),("b1",delayed),("cml",cml))},
        interpretation_limits=[
            "Raw prefix describes each higher bit at its own original read deadline.",
            "Registered prefix describes the final register sample, not the earlier decision state.",
            "834550 has a different b1 comparator clock. Shared times are physical observation references.",
            "Sparse retained observations cannot identify continuous threshold crossing or settling time.",
            "Sign observations alone do not establish the effective comparator decision threshold.",
        ],
        corrected_b1_observation_offsets_ps={"pre":453.0,"compare":453.5,"delayed_compare":457.5,"delayed_plus5":462.5,"read":497.5},
        summary=summarize(rows),
        groups={"persistent_42":summarize([row for row in rows if row["persistent_cohort"] and row["target_code"]==42]),
                "persistent_96":summarize([row for row in rows if row["persistent_cohort"] and row["target_code"]==96]),
                "registered_within_one":summarize([row for row in rows if row["result"]["error"] is not None and abs(row["result"]["error"])<=1])},
        rows=rows)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for label, name in ROOT_NAMES.items():
        parser.add_argument("--"+label+"-root", type=Path, default=HERE.parent/name)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.b2_root, args.b1_root, args.cml_root)
    data = (json.dumps(result,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+"\n").encode("utf-8")
    with args.output.open("xb") as stream:
        stream.write(data)
    print(json.dumps({"output_sha256":sha256(data).hexdigest(),"summary":result["summary"]},sort_keys=True))


if __name__ == "__main__":
    main()

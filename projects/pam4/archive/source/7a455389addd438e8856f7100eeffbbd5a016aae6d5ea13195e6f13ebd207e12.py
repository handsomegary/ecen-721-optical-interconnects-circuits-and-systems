"""Decide the CML transfer from the completed, independently pinned 834782 export."""
import hashlib
import json
import math
import os
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASELINE = "bf2783f51b5f983ff9553ed1b8ea297da32d073376ff2cf850e9ff7482c1c93b"
APPROVAL = "7b3169668fd0b7e75182038875495f786db8f4076a3729161dbbe458ad5280d4"
SUBMISSION = "60c76416f34fad02b6f9f5561e2463546b6869feb569f8f55158e583b28590c1"
AUTH = "944df79e0acb73c34f7f5d5ab1bfe71ad7762322e0dd7283031a5407725af2a2"
MANIFEST = "f808ca320850b7162fef12ef08617f6651bf63abf37c5e83684d5e2a8d39e8bf"
CONTROL = "becae312d1acd52eaad6d6b5271c7e96c9cab39a9ad309deb165e70a0b7188e7"
HISTORIES = ("plateau", "alternate", "multilevel")
SCHEMA = "pam4_ti112_b2_z_switch_acct2_tt_20261208"


def need(ok, message):
    if not ok:
        raise ValueError(message)


def pinned(path, expected):
    need(isinstance(expected, str) and re.fullmatch(r"[a-f0-9]{64}", expected),
         "Missing or invalid independently recorded evidence digest")
    data = path.read_bytes()
    need(hashlib.sha256(data).hexdigest() == expected, "Evidence digest mismatch for " + path.name)
    return json.loads(data)


def in_limit(error):
    return error is not None and abs(error) <= 1


def genuine_repair(baseline, slot):
    if not baseline["shared_b1"]:
        return False
    target = slot["target_code"]
    before = baseline["old"]["registered_error"]
    arm = slot["arms"]["B2_Z_SWITCH2"]
    after = arm["registered_error"]
    bit = (target >> 1) & 1
    if (in_limit(before) or not in_limit(after) or ((target + before) >> 1) & 1 == bit
            or ((target + after) >> 1) & 1 != bit or arm["raw_bits_msb_to_lsb"][5] != bit):
        return False
    trial = slot["trial_original_b1_clock"]
    a = trial["pre_original_rise"]
    b = slot["discovery_different_b1_clock"]["pre_original_rise"]
    need(math.isclose(a["time_s"], b["time_s"], rel_tol=0, abs_tol=1e-18), "Unmatched analog observation")
    if a["gate"] != "Z" or b["gate"] != "Z":
        return False
    return (abs(a["b2_minus_selected_reference_mV"]) < abs(b["b2_minus_selected_reference_mV"])
            and trial["original_rise"]["b1_sense_target_side"] == "correct")


def adjudicate(report, pair, ref, report_sha, pair_sha):
    need(report["schema"] == SCHEMA and report["status"] == "complete"
         and report["accepted_arrays"] == {"A": "834782"} and report["execution_account"] == "second"
         and report["stage"] == "A" and report["completed_cases"] == report["planned_cases"] == 24
         and report["authorization_sha256"] == AUTH and report["manifest_sha256"] == MANIFEST
         and report["approval_sha256"] == APPROVAL and report["submission_sha256"] == SUBMISSION
         and report["control_report_sha256"] == CONTROL, "Wrong/incomplete native 834782 report")
    need(pair["schema"] == SCHEMA + "_paired" and pair["trial_array"] == "834782"
         and pair["trial_sha256"] == report_sha and pair["control_array"] == "834006"
         and pair["control_sha256"] == CONTROL and pair["discovery_array"] == "834550"
         and pair["discovery_pair_sha256"] == ref["discovery_pair_sha256"]
         and pair["matched_conversions"] == 288 and pair["fully_comparable_apertures"] == 576
         and pair["planned_apertures"] == 576 and all(doc["diagnostic_only"] is True and
         doc["stage_frontend_pass"] is None and doc["full_112gs_adc_pass"] is None for doc in (report, pair)),
         "Mismatched diagnostic control, coverage or verdict")
    cases = {c["case_index"]: c for c in report["cases"]}
    need(len(report["cases"]) == 24 and set(cases) == set(range(24)), "Missing trial case")
    scores = {}
    for i, case in cases.items():
        need(case["array_id"] == "834782" and case["state"] == "measured"
             and case["portable_sha256"] == ref["portable_sha256"][str(i)]
             and case["design"]["study_mode"] == "B2_Z_SWITCH2", "Wrong trial case or portable input")
        codes = {r["conversion"]: r for r in case["codes"]}
        raw = {r["conversion"]: r["bits_msb_to_lsb"] for r in case["raw_decisions"]}
        need(len(case["codes"]) == len(case["raw_decisions"]) == 12 and
             codes.keys() == raw.keys() == set(range(12)), "Incomplete native bit or register evidence")
        for n in range(12):
            scores[(i // 3, HISTORIES[i % 3], n)] = codes[n], raw[n]
    fixed = {tuple(row["key"]): row for row in ref["fixed"]}
    slots = {(r["family"], r["history"], r["conversion"]): r for r in pair["slots"]}
    need(len(pair["slots"]) == len(fixed) == 288 and fixed.keys() == scores.keys() == slots.keys(),
         "Different family/history/conversion inventory")
    repairs = []
    totals = {arm: dict(within=0, unresolved=0, bad_cm=0, bad_read=0) for arm in ("EARLY_OFF", "B2_Z_SWITCH2")}
    for key, base in fixed.items():
        slot = slots[key]
        arms = slot["arms"]
        code, raw = scores[key]
        trial = arms["B2_Z_SWITCH2"]
        need(arms["EARLY_OFF"] == base["old"] and slot["target_code"] == base["target"] == code["expected_code"]
             and code["registered_error"] == trial["registered_error"] and code["comparator_error"] == trial["comparator_error"]
             and raw == trial["raw_bits_msb_to_lsb"], "Native result and comparison disagree")
        if genuine_repair(base, slot):
            repairs.append(list(key))
        for name in totals:
            arm = arms[name]
            totals[name]["within"] += in_limit(arm["registered_error"])
            totals[name]["unresolved"] += arm["registered_error"] is None
            totals[name]["bad_cm"] += arm["common_mode_valid"] is not True
            totals[name]["bad_read"] += arm["read_window_valid"] is not True
    before, after = totals["EARLY_OFF"], totals["B2_Z_SWITCH2"]
    checks = dict(shared_b1_repair_with_analog_support=bool(repairs),
                  more_valid_in_tolerance=after["within"] > before["within"],
                  no_more_missing_codes=after["unresolved"] <= before["unresolved"],
                  common_mode_preserved=after["bad_cm"] <= before["bad_cm"],
                  read_windows_preserved=after["bad_read"] <= before["bad_read"])
    return dict(execute=all(checks.values()), source_array="834782", report_sha256=report_sha,
                paired_sha256=pair_sha, baseline_sha256=BASELINE, checks=checks,
                shared_repaired_slots=repairs, register_and_window_counts=totals)


def verified_decision():
    root = Path(os.environ["PAM4_B2_RESULT_DIR"])
    a = os.environ["PAM4_B2_REPORT_SHA256"]
    b = os.environ["PAM4_B2_COMPARISON_SHA256"]
    return adjudicate(pinned(root / "study_report.json", a), pinned(root / "paired_comparison.json", b),
                      pinned(HERE / "transfer_baseline.json", BASELINE), a, b)


if __name__ == "__main__":
    print(json.dumps(verified_decision(), sort_keys=True, indent=2))

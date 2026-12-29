"""Trial-controlled b1 command assist of the measured 834577 CML fixture."""
from trial_patch import patch_b1
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
EARLY_NAME = "PAM4_TI112_SCALE_EARLY_OFF_ACCT1_TT_20261208"
EARLY_MANIFEST = "5a528c28b109c6572a64f5fa3daad94134c5de61a0f0cc59d7d140636059c7a3"
EARLY_AUTH = "275baac2d5236b8920331a92d2abafa2fa90b7e2629292910ddd86724d816304"
CONTROL_REPORT = "0fee669a5f446ad5aef189a8da0968bcbef619ec8d1538b29d24cb5fd45fddf0"
PAIRED_SHA = "3220265ebdd612b96bb8047cd7facb8d37aae0b7d279300f4c4bd79699a0c682"
EVIDENCE_SHA = "c9b335799495c9d08e0d1a0c127def30eb42a8f960c7a15ba702ebb6683a0105"
INVENTORY_SHA = "96eb788166ac292f7eb58f6eb3b4f44ed093df632ed01b3f11938c2a1047b86f"
PRIOR_INPUT_COUNT = 2991
STAGE, ACCOUNT = "A", "first"
MODES = ("B1_TRIAL_ASSIST",)
CASE_IDS = tuple(range(24))
STIMULI = ("plateau", "alternate", "multilevel")
GATE_PAIR = ["ti_freeze_gp", "ti_freeze_gn"]
CONTROL_NODES = ["ti_freeze_blend", "ti_freeze_command"]


def checked(condition, message):
    if not condition:
        raise ValueError(message)


def sealed(path, pin):
    raw = Path(path).read_bytes()
    checked(sha256(raw).hexdigest() == pin, "Changed source: " + Path(path).name)
    return raw


@lru_cache(maxsize=1)
def load_design(env, name, manifest, authorization):
    folder = Path(os.environ.get(env, HERE.parent/name)).resolve(strict=True)
    for line in sealed(folder/"SHA256SUMS.txt", manifest).decode("ascii").splitlines():
        pin, entry = line.split("  ", 1)
        checked(Path(entry).name == entry, "Unexpected source manifest path")
        sealed(folder/entry, pin)
    source = spec_from_file_location("_original_" + name.lower(), folder/"study_design.py")
    native = module_from_spec(source)
    source.loader.exec_module(native)
    return native, json.loads(sealed(folder/"AUTHORIZATION.json", authorization))["portable_sha256"]


def _parent():
    return load_design("PAM4_EARLY_PACKAGE", EARLY_NAME, EARLY_MANIFEST, EARLY_AUTH)


@lru_cache(maxsize=1)
def prior_input_hashes():
    inventory = json.loads(sealed(HERE/"prior_pins.json", INVENTORY_SHA))
    prior = {pin for entry in inventory.values() for pin in entry["portable_sha256"]}
    native, pins = _parent()
    checked(inventory[EARLY_NAME]["authorization_sha256"] == EARLY_AUTH
            and set(inventory[EARLY_NAME]["portable_sha256"]) == set(pins.values()), "Incomplete CML control pins")
    checked(_parent()[0].prior_input_hashes() <= prior and len(prior) == PRIOR_INPUT_COUNT,
            "Incorrect prior input inventory")
    return frozenset(prior)


@lru_cache(maxsize=1)
def evidence():
    doc = json.loads(sealed(HERE/"control_evidence.json", EVIDENCE_SHA))
    checked(doc["control_array"] == "834577" and doc["control_report_sha256"] == CONTROL_REPORT
            and doc["paired_comparison_sha256"] == PAIRED_SHA and set(doc["controls"]) == set(map(str, CASE_IDS)),
            "Incorrect CML EARLY_OFF evidence")
    return doc["controls"]


def verify_evidence(report_path, paired_path=None):
    p = Path(report_path)
    report = json.loads(sealed(p, CONTROL_REPORT))
    paired = json.loads(sealed(paired_path or os.environ.get("PAM4_EARLY_COMPARISON",p.with_name("paired_comparison.json")), PAIRED_SHA))
    native, pins = _parent()
    checked(report["status"] == "complete" and report["planned_cases"] == report["completed_cases"] == len(CASE_IDS)
            and report["accepted_arrays"] == {"A":"834577"} and report["manifest_sha256"] == EARLY_MANIFEST
            and report["authorization_sha256"] == EARLY_AUTH and paired["trial_array"] == "834577"
            and paired["trial_sha256"] == CONTROL_REPORT and paired["control_array"] == "834305"
            and paired["matched_conversions"] == 288 and paired["fully_comparable_apertures"] == 576,
            "Incomplete measured EARLY_OFF predecessor")
    for index in CASE_IDS:
        c, entry = report["cases"][index], evidence()[str(index)]
        spec = native.case_spec(index)
        checked(c["case_index"] == index and c["design"] == spec and c["state"] == "measured"
                and c["portable_sha256"] == pins[str(index)]
                and all(entry[k] == c[k] for k in ("portable_sha256","measurements_sha256","phase_sha256","retirement_sha256"))
                and entry["slots"] == native.evidence()[str(spec["control_case_index"])]["slots"]
                and all(entry[k] == spec[k] for k in ("rc_control_case_index","scale_control_case_index")),
                "Mismatched native control evidence")
        for slot, row in zip(entry["slots"], c["rows"], strict=True):
            checked(row["conversion"] == slot["conversion"] and row["target_code"] == slot["target_code"]
                    and row["target_diff_V"] == slot["target_diff_V"] and row["handoff_diff_pass"] is True,
                    "Changed paired CML stimulus")
    return evidence()


def case_ids():
    return CASE_IDS


def case_spec(index):
    checked(type(index) is int and index in CASE_IDS, "Invalid paired case index")
    native = _parent()[0].case_spec(index)
    checked(native["index"] == native["control_case_index"] == index and native["study_mode"] == "SCALE_EARLY_OFF"
            and native["stimulus"] == STIMULI[index%3] and native["assist_parked"] is False
            and native["assist_advance_ps"] == 6 and native["secondary_main_parallel"] == 4
            and native["secondary_low_parallel"] == 1 and native["study_account"] == ACCOUNT
            and native["output_isolated"] is True and native["differential_scale"] == native["buffer_differential_gain"],
            "Unexpected direct CML control")
    return dict(native, study_mode=MODES[0], hardware_group=native["hardware_group"]+"_"+MODES[0],
                control_hardware_group=native["hardware_group"], b1_trial_assist_nodes=["c1z","cb1o"], b1_assist_enable="trial1")


def command_points(slots, mode):
    checked(mode == MODES[0], "Unknown CML mode")
    return _parent()[0].command_points(slots, "SCALE_EARLY_OFF")


@lru_cache(maxsize=24)
def _control(index):
    checked(type(index) is int and index in CASE_IDS, "Invalid measured 834577 index")
    native, pins = _parent()
    raw, meta = native.build(index)
    pin = sha256(raw).hexdigest()
    checked(pin == pins[str(index)] == meta["portable_sha256"] == evidence()[str(index)]["portable_sha256"]
            and meta["diagnostic"]["case"] == native.case_spec(index)
            and meta["diagnostic"]["freeze_slots"] == evidence()[str(index)]["slots"], "Wrong direct CML control")
    return raw, meta, pin


def build(index):
    spec = case_spec(index)
    raw, baseline, control_pin = _control(index)
    trial, wave = patch_b1(raw, baseline["wave"])
    pin = sha256(trial).hexdigest()
    checked(pin not in prior_input_hashes(), "Duplicate historical input")
    diagnostic = dict(baseline["diagnostic"], case=spec, study_mode=MODES[0], control_sha256=control_pin)
    return trial, dict(baseline, wave=wave, diagnostic=diagnostic, portable_sha256=pin)

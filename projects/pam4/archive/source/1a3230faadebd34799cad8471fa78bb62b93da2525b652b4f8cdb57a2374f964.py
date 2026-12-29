"""Matched internal x/y precharge sizing on the measured 842588 CML fixture."""
from zero_patch import patch_precharge
SPAN_SCALE = 1.0
REF_HI, REF_LO, REF_CM = 0.4818708150445895, 0.4181291849554105, 0.45
PRECHARGE_BITS = (5,1,0)
PRECHARGE_WIDTH_NM = 240
CONTROL_PRECHARGE_WIDTH_NM = 500


def precharge_spec():
    return dict(precharge_devices=["SX","SY"], precharge_bits=list(PRECHARGE_BITS), precharge_width_nm=PRECHARGE_WIDTH_NM,
                control_precharge_width_nm=CONTROL_PRECHARGE_WIDTH_NM)


from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
ZERO_NAME = "PAM4_TI112_CML_ZERO_ACCT1_TT_20261213"
ZERO_MANIFEST = "a8f9b18533de568634f7bd305b20f8143534d6a0663ed8ae2cc290b2edc259a1"
ZERO_AUTH = "1006063071b3c81673590b4377203567851401a477dcaa2f540eb25c7d45fcf3"
CONTROL_REPORT = "9100e085af4f65fc90cdd2d7938f3afde2351aca81020b1b359b9c3a92a6021f"
PAIRED_SHA = "d0b28241c1d15381e87415b394f6fb5d6a2d4e46b1de0e387156d49e998ce8b0"
EVIDENCE_SHA = "97e9b666c86eb712ebcc9dbeaa17eed2ec592d31c8bff1b8f03d77f27aefd9ee"
INVENTORY_SHA = "12472efe3d2315909ee180abc020afd7a8cccc7b8ccfc078245b4c1b7a80c070"
PRIOR_INPUT_COUNT = 3183
STAGE, ACCOUNT = "A", "first"
MODES = ("PRECHARGE",)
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
    # The two packages deliberately share a local helper name. Bind the sealed
    # predecessor to its own unmodified helper without changing sys.modules.
    patch_spec = spec_from_file_location("_zero_control_helper", folder/"zero_patch.py")
    helper = module_from_spec(patch_spec)
    patch_spec.loader.exec_module(helper)
    native.patch_zero = helper.patch_zero
    return native, json.loads(sealed(folder/"AUTHORIZATION.json", authorization))["portable_sha256"]


def _parent():
    return load_design("PAM4_ZERO_PACKAGE", ZERO_NAME, ZERO_MANIFEST, ZERO_AUTH)


@lru_cache(maxsize=1)
def prior_input_hashes():
    inventory = json.loads(sealed(HERE/"prior_pins.json", INVENTORY_SHA))
    prior = {pin for entry in inventory.values() for pin in entry["portable_sha256"]}
    native, pins = _parent()
    checked(inventory[ZERO_NAME]["authorization_sha256"] == ZERO_AUTH
            and set(inventory[ZERO_NAME]["portable_sha256"]) == set(pins.values()), "Incomplete CML control pins")
    checked(_parent()[0].prior_input_hashes() <= prior and len(prior) == PRIOR_INPUT_COUNT,
            "Incorrect prior input inventory")
    return frozenset(prior)


@lru_cache(maxsize=1)
def evidence():
    doc = json.loads(sealed(HERE/"control_evidence.json", EVIDENCE_SHA))
    checked(doc["control_array"] == "842588" and doc["control_report_sha256"] == CONTROL_REPORT
            and doc["paired_comparison_sha256"] == PAIRED_SHA and set(doc["controls"]) == set(map(str, CASE_IDS)),
            "Incorrect CML ZERO_HISTORY evidence")
    return doc["controls"]


def verify_evidence(report_path, paired_path=None):
    p = Path(report_path)
    report = json.loads(sealed(p, CONTROL_REPORT))
    paired = json.loads(sealed(paired_path or os.environ.get("PAM4_ZERO_COMPARISON",p.with_name("paired_comparison.json")), PAIRED_SHA))
    native, pins = _parent()
    checked(report["status"] == "complete" and report["planned_cases"] == report["completed_cases"] == len(CASE_IDS)
            and report["accepted_arrays"] == {"A":"842588"} and report["manifest_sha256"] == ZERO_MANIFEST
            and report["authorization_sha256"] == ZERO_AUTH and paired["trial_array"] == "842588"
            and paired["trial_sha256"] == CONTROL_REPORT and paired["control_array"] == "834577"
            and paired["matched_conversions"] == 288 and paired["fully_comparable_apertures"] == 576,
            "Incomplete measured ZERO_HISTORY predecessor")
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
    checked(native["index"] == native["control_case_index"] == index and native["study_mode"] == "ZERO_HISTORY"
            and native["stimulus"] == STIMULI[index%3] and native["assist_parked"] is False
            and native["assist_advance_ps"] == 6 and native["secondary_main_parallel"] == 4
            and native["secondary_low_parallel"] == 1 and native["study_account"] == ACCOUNT
            and native["output_isolated"] is True and native["differential_scale"] == native["buffer_differential_gain"],
            "Unexpected direct CML control")
    return dict(native, study_mode=MODES[0], hardware_group=native["hardware_group"]+"_"+MODES[0],
                control_hardware_group=native["hardware_group"], reference_span_scale=SPAN_SCALE,
                reference_hi_V=REF_HI, reference_lo_V=REF_LO, reference_common_V=REF_CM,
                actual_reference_span_V=REF_HI-REF_LO, **precharge_spec())


def command_points(slots, mode):
    checked(mode == MODES[0], "Unknown CML mode")
    return _parent()[0].command_points(slots, "ZERO_HISTORY")


@lru_cache(maxsize=24)
def _control(index):
    checked(type(index) is int and index in CASE_IDS, "Invalid measured 842588 index")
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
    trial, wave = patch_precharge(raw, baseline["wave"])
    pin = sha256(trial).hexdigest()
    checked(pin not in prior_input_hashes(), "Duplicate historical input")
    diagnostic = dict(baseline["diagnostic"], case=spec, study_mode=MODES[0], control_sha256=control_pin)
    return trial, dict(baseline, wave=wave, diagnostic=diagnostic, portable_sha256=pin)

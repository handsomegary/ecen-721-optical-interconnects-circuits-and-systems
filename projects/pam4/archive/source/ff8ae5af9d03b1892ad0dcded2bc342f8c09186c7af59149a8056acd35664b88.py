"""Retain ZERO_HISTORY 842600 while resizing matched comparator precharge devices."""
from zero_patch import patch_precharge, ZERO_NODES, zero_factor
REF_HI,REF_LO,REF_CM = .4818708150445895,.4181291849554105,.45
SPAN_SCALE = 1.0


def precharge_spec():
    return dict(precharge_bits=[5,1,0], precharge_devices=["SX","SY"],
                control_precharge_width_nm=500, precharge_width_nm=240)


import sys
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
ZERO_NAME = "PAM4_TI112_IDEAL_ZERO_ACCT2_TT_20261213"
ZERO_MANIFEST = "a124ef14546a015cb87d040474711eef628a08f91ecaf4025729ba706892efb4"
ZERO_AUTH = "89d8338375c8896a0280927236ca20f025b75d91c9cb43369d97a091245d850c"
CONTROL_REPORT = "394f74cd6627230d261df9ab1ddfa153e8835b3a317204198d32f1c525a9a203"
PAIRED_SHA = "2247abcbf73f0ee68de80b3bfb6dc117bf7aefc7c73ded667680788b23c99202"
EVIDENCE_SHA = "219a0bedb1578013a161643d3d1ad12ada08341f3bef33b6931456996e8c9e93"
INVENTORY_SHA = "12472efe3d2315909ee180abc020afd7a8cccc7b8ccfc078245b4c1b7a80c070"
PRIOR_INPUT_COUNT = 3183

STAGE, ACCOUNT = "A", "second"
MODES = ("PRECHARGE",)
EARLY_MODES = ()   # The ideal handoff command keeps its nominal opening.
CONTROL_TAU_PS = 8
TARGET_NODES = ["ti_target_blend", "ti_target_command"]
CONTROL_NODES = TARGET_NODES + ZERO_NODES
ASSIST_NODES = ["ti_assist", "ti_assistb"]
CASE_IDS = tuple(range(24))
STIMULI = ("plateau","alternate","multilevel")
ZERO_INDICES = CASE_IDS
PS = 1e-12


def checked(condition, message):
    if not condition:
        raise ValueError(message)


def sealed(path, pin):
    path = Path(path)
    raw = path.read_bytes()
    checked(sha256(raw).hexdigest() == pin, "Changed source: " + path.name)
    return raw


@lru_cache(maxsize=1)
def _parent():
    folder = Path(os.environ.get("PAM4_ZERO_PACKAGE", HERE.parent/ZERO_NAME)).resolve(strict=True)
    for line in sealed(folder/"SHA256SUMS.txt", ZERO_MANIFEST).decode("ascii").splitlines():
        pin, name = line.split("  ",1)
        checked(Path(name).name == name, "Unexpected native package entry")
        sealed(folder/name, pin)
    auth = json.loads(sealed(folder/"AUTHORIZATION.json", ZERO_AUTH))
    # The two sealed packages each ship a zero_patch module. Resolve the native
    # import against its own manifest, then put the trial module back.
    patch_spec = spec_from_file_location("_native_zero_patch",folder/"zero_patch.py")
    native_patch = module_from_spec(patch_spec)
    patch_spec.loader.exec_module(native_patch)
    spec = spec_from_file_location("_native_zero_history_control",folder/"study_design.py")
    module = module_from_spec(spec)
    saved = sys.modules["zero_patch"]
    try:
        sys.modules["zero_patch"] = native_patch
        spec.loader.exec_module(module)
    finally:
        sys.modules["zero_patch"] = saved
    return module, auth["portable_sha256"]


@lru_cache(maxsize=1)
def prior_input_hashes():
    native, pins = _parent()
    inv = json.loads(sealed(HERE/"prior_pins.json", INVENTORY_SHA))
    prior = {h for record in inv.values() for h in record["portable_sha256"]}
    checked(len(prior)==PRIOR_INPUT_COUNT and inv[ZERO_NAME]["authorization_sha256"]==ZERO_AUTH
            and set(inv[ZERO_NAME]["portable_sha256"])==set(pins.values())
            and native.prior_input_hashes() <= prior, "Incomplete historical input inventory")
    return frozenset(prior)


@lru_cache(maxsize=1)
def evidence():
    doc = json.loads(sealed(HERE/"control_evidence.json", EVIDENCE_SHA))
    checked(doc["control_array"]=="842600" and doc["control_report_sha256"]==CONTROL_REPORT
            and doc["paired_comparison_sha256"]==PAIRED_SHA
            and set(doc["controls"])==set(map(str,ZERO_INDICES)), "Invalid ZERO_HISTORY evidence")
    return doc["controls"]


def verify_evidence(report_path, paired_path=None):
    p = Path(report_path)
    report = json.loads(sealed(p, CONTROL_REPORT))
    paired = json.loads(sealed(paired_path or os.environ.get("PAM4_ZERO_COMPARISON",p.with_name("paired_comparison.json")), PAIRED_SHA))
    native, pins = _parent()
    checked(report["status"]=="complete" and report["planned_cases"]==report["completed_cases"]==24
            and report["accepted_arrays"]=={"A":"842600"} and report["manifest_sha256"]==ZERO_MANIFEST
            and report["authorization_sha256"]==ZERO_AUTH and paired["trial_array"]=="842600"
            and paired["trial_sha256"]==CONTROL_REPORT and paired["fully_comparable_apertures"]==576,
            "Incomplete or mismatched ZERO_HISTORY predecessor")
    for j in ZERO_INDICES:
        c, entry = report["cases"][j], evidence()[str(j)]
        spec = native.case_spec(j)
        checked(c["case_index"]==j and c["state"]=="measured" and c["design"]==spec and spec["study_mode"]=="ZERO_HISTORY"
                and pins[str(j)]==c["portable_sha256"] and all(c[k]==entry[k] for k in ("portable_sha256","phase_sha256","measurements_sha256"))
                and entry["slots"]==native.evidence()[str(spec["control_case_index"])]["slots"], "Unmatched measured control")
    return evidence()


def case_ids():
    return CASE_IDS


def case_spec(index):
    checked(type(index) is int and index in CASE_IDS, "Unknown precharge case index")
    family, h = divmod(index,3)
    j = index
    control = _parent()[0].case_spec(j)
    checked(control["study_mode"]=="ZERO_HISTORY" and control["stimulus"]==STIMULI[h]
            and control["assist_parked"] is False and control["assist_advance_ps"]==6
            and (control["secondary_main_parallel"],control["secondary_low_parallel"])==(4,1), "Invalid source arm")
    return dict(control,index=index,group_index=family,hardware_group=control["hardware_group"]+"_PRECHARGE",
                **precharge_spec(),reference_span_scale=SPAN_SCALE,reference_common_V=REF_CM,
                actual_reference_span_V=REF_HI-REF_LO,reference_hi_V=REF_HI,reference_lo_V=REF_LO,
                study_mode=MODES[0],control_case_index=j,control_global_index=j,control_local_index=j,
                control_hardware_group=control["hardware_group"],neutral_edges_ps=[1,2,38,39])


def command_points(slots, mode):
    checked(mode == MODES[0], "Unknown precharge arm")
    return _parent()[0].command_points(slots,"ZERO_HISTORY")


@lru_cache(maxsize=24)
def _control(index):
    checked(type(index) is int and index in ZERO_INDICES, "Invalid ZERO_HISTORY index")
    native, pins = _parent()
    raw, meta = native.build(index)
    pin = sha256(raw).hexdigest()
    checked(pin == pins[str(index)] == meta["portable_sha256"] == evidence()[str(index)]["portable_sha256"]
            and meta["diagnostic"]["case"] == native.case_spec(index)
            and meta["diagnostic"]["target_slots"] == evidence()[str(index)]["slots"], "Wrong native circuit")
    return raw, meta, pin


def build(index):
    spec = case_spec(index)
    raw, control, control_pin = _control(spec["control_case_index"])
    trial, wave = patch_precharge(raw, control["wave"])
    trial_pin = sha256(trial).hexdigest()
    checked(trial_pin not in prior_input_hashes(), "Duplicate prior electrical input")
    diagnostic = dict(control["diagnostic"],case=spec,control_sha256=control_pin,study_mode=MODES[0])
    return trial, dict(control, wave=wave, diagnostic=diagnostic, portable_sha256=trial_pin)

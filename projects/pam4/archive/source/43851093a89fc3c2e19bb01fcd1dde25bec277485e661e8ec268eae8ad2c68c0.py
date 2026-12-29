"""Keep CLEAR acquisition fixed and test a symmetric reference span increase."""
from zero_patch import (patch_restore, ZERO_NODES, zero_factor, CLEAR_NODES, clear_spec,
                        clear_points, clear_levels, REF_HI, REF_LO, REF_CM, SPAN_SCALE)


def trim_spec():
    return dict(control_neutral_edges_ps=[],mask_dc_V=0.0,control_precharge_width_nm=240,precharge_width_nm=240,trim_bits=[5,1,0], trim_pq_aF={"b5":[6,4],"b1":[4,6],"b0":[9,1]},
                control_trim_pq_aF={"b5":[6,4],"b1":[4,6],"b0":[9,1]})


import sys
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLEAR_NAME = "PAM4_TI112_IDEAL_CLEAR_ACCT2_TT_20261214"
CLEAR_MANIFEST = "d3a2fd59c777c7d512c26bab65fda628cdef92795722e45d3d7c34d521e20148"
CLEAR_AUTH = "2c5bd6cc211f7ed4b1c399cf53a19f0919b080095b7fb55d03e6f4ca6a17b917"
CONTROL_REPORT = "c49554e91de98f2cf275f0ebf4ff5255592ef1f66166e6456e7703342c144108"
PAIRED_SHA = "3e70318d2cc7418bd519d722c285d26707397845988a80a66196d00ad4f6aa32"
EVIDENCE_SHA = "6e85147f06f2f4d68d72cd9b4ffe94dd138150a886aea406b3626a0fccaea787"
INVENTORY_SHA = "decf0da1f9cc2f4a7d5a13859d95e5a2ab74a025cdfbb96a59095592b43f52fb"
PRIOR_INPUT_COUNT = 3375

STAGE, ACCOUNT = "A", "second"
MODES = ("RESTORE",)
EARLY_MODES = ()   # The ideal handoff command keeps its nominal opening.
CONTROL_TAU_PS = 8
TARGET_NODES = ["ti_target_blend", "ti_target_command"]
CONTROL_NODES = TARGET_NODES + ZERO_NODES
ASSIST_NODES = ["ti_assist", "ti_assistb"]
CASE_IDS = tuple(range(24))
STIMULI = ("plateau","alternate","multilevel")
CLEAR_INDICES = CASE_IDS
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
    folder = Path(os.environ.get("PAM4_CLEAR_PACKAGE", HERE.parent/CLEAR_NAME)).resolve(strict=True)
    for line in sealed(folder/"SHA256SUMS.txt", CLEAR_MANIFEST).decode("ascii").splitlines():
        pin, name = line.split("  ",1)
        checked(Path(name).name == name, "Unexpected native package entry")
        sealed(folder/name, pin)
    auth = json.loads(sealed(folder/"AUTHORIZATION.json", CLEAR_AUTH))
    # The two sealed packages each ship a zero_patch module. Resolve the native
    # import against its own manifest, then put the trial module back.
    patch_spec = spec_from_file_location("_native_zero_patch",folder/"zero_patch.py")
    native_patch = module_from_spec(patch_spec)
    patch_spec.loader.exec_module(native_patch)
    spec = spec_from_file_location("_native_clear_control",folder/"study_design.py")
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
    checked(len(prior)==PRIOR_INPUT_COUNT and inv[CLEAR_NAME]["authorization_sha256"]==CLEAR_AUTH
            and set(inv[CLEAR_NAME]["portable_sha256"])==set(pins.values())
            and native.prior_input_hashes() <= prior, "Incomplete historical input inventory")
    return frozenset(prior)


@lru_cache(maxsize=1)
def evidence():
    doc = json.loads(sealed(HERE/"control_evidence.json", EVIDENCE_SHA))
    checked(doc["control_array"]=="847367" and doc["control_report_sha256"]==CONTROL_REPORT
            and doc["paired_comparison_sha256"]==PAIRED_SHA
            and set(doc["controls"])==set(map(str,CLEAR_INDICES)), "Invalid CLEAR evidence")
    return doc["controls"]


def verify_evidence(report_path, paired_path=None):
    p = Path(report_path)
    report = json.loads(sealed(p, CONTROL_REPORT))
    paired = json.loads(sealed(paired_path or os.environ.get("PAM4_CLEAR_COMPARISON",p.with_name("paired_comparison.json")), PAIRED_SHA))
    native, pins = _parent()
    checked(report["status"]=="complete" and report["planned_cases"]==report["completed_cases"]==24
            and report["accepted_arrays"]=={"A":"847367"} and report["manifest_sha256"]==CLEAR_MANIFEST
            and report["authorization_sha256"]==CLEAR_AUTH and paired["trial_array"]=="847367"
            and paired["trial_sha256"]==CONTROL_REPORT and paired["fully_comparable_apertures"]==576
            and report["control_array"]==paired["control_array"]=="846936"
            and report["control_report_sha256"]==paired["control_sha256"]==native.CONTROL_REPORT
            and report["predecessor_comparison_sha256"]==native.PAIRED_SHA
            and report["stage_frontend_pass"] is report["full_112gs_adc_pass"] is None,
            "Incomplete or mismatched CLEAR predecessor")
    for j in CLEAR_INDICES:
        c, entry = report["cases"][j], evidence()[str(j)]
        spec = native.case_spec(j)
        checked(c["case_index"]==j and c["state"]=="measured" and c["design"]==spec and spec["study_mode"]=="CLEAR"
                and pins[str(j)]==c["portable_sha256"] and all(c[k]==entry[k] for k in ("portable_sha256","phase_sha256","measurements_sha256"))
                and entry["slots"]==native.evidence()[str(spec["control_case_index"])]["slots"], "Unmatched measured control")
    return evidence()


def case_ids():
    return CASE_IDS


def case_spec(index):
    checked(type(index) is int and index in CASE_IDS, "Unknown RESTORE case index")
    family, h = divmod(index,3)
    j = index
    control = _parent()[0].case_spec(j)
    checked(control["reference_span_scale"]==1.0 and control["reference_common_V"]==.45
            and control["reference_hi_V"]==.4818708150445895 and control["reference_lo_V"]==.4181291849554105
            and all(control[k]==v for k,v in clear_spec().items()) and control["neutral_edges_ps"]==[] and control["mask_dc_V"]==0. and control["trim_pq_aF"]==trim_spec()["trim_pq_aF"]
            and control["study_mode"]=="CLEAR" and control["stimulus"]==STIMULI[h]
            and control["assist_parked"] is False and control["assist_advance_ps"]==6
            and (control["secondary_main_parallel"],control["secondary_low_parallel"])==(4,1), "Invalid source arm")
    return dict(control,index=index,group_index=family,hardware_group=control["hardware_group"]+"_RESTORE",
                **trim_spec(),**clear_spec(),reference_span_scale=SPAN_SCALE,reference_common_V=REF_CM,
                actual_reference_span_V=REF_HI-REF_LO,reference_hi_V=REF_HI,reference_lo_V=REF_LO,
                study_mode=MODES[0],control_case_index=j,control_global_index=j,control_local_index=j,
                control_hardware_group=control["hardware_group"],neutral_edges_ps=[])


def command_points(slots, mode):
    checked(mode == MODES[0], "Unknown RESTORE arm")
    return _parent()[0].command_points(slots,"CLEAR")


@lru_cache(maxsize=24)
def _control(index):
    checked(type(index) is int and index in CLEAR_INDICES, "Invalid CLEAR index")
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
    trial, wave = patch_restore(raw, control["wave"])
    trial_pin = sha256(trial).hexdigest()
    checked(trial_pin not in prior_input_hashes(), "Duplicate prior electrical input")
    diagnostic = dict(control["diagnostic"],case=spec,control_sha256=control_pin,study_mode=MODES[0])
    return trial, dict(control, wave=wave, diagnostic=diagnostic, portable_sha256=trial_pin)

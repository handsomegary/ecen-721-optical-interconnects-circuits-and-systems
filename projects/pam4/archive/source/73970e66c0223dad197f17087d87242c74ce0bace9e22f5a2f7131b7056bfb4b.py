"""Hold the RESTORE span fixed and change only the b0 differential load split."""
from zero_patch import (patch_midpoint, ZERO_NODES, zero_factor, CLEAR_NODES, clear_spec,
                        clear_points, clear_levels, REF_HI, REF_LO, REF_CM, SPAN_SCALE)


def trim_spec():
    return dict(control_neutral_edges_ps=[],mask_dc_V=0.0,control_precharge_width_nm=240,precharge_width_nm=240,trim_bits=[5,1,0], trim_pq_aF={"b5":[6,4],"b1":[4,6],"b0":[8.5,1.5]},
                control_trim_pq_aF={"b5":[6,4],"b1":[4,6],"b0":[9,1]})


import sys
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESTORE_NAME = "PAM4_TI112_IDEAL_RESTORE_ACCT2_TT_20261215"
RESTORE_MANIFEST = "f8f0eecf267bac1ccbe77e620b1fd9d887d5918d581a91465e1f520b27e55f4d"
RESTORE_AUTH = "a0e5e5d16e8ef6345e49c2cdb1e9c4752eca748164b7cd5b1717d801f36efef6"
CONTROL_REPORT = "22a191338f12349cae42b678ae2511bcf19082e2e141934f84c76b80addb8047"
PAIRED_SHA = "73e5ab0bf817102d2b6f206bb32f137172ff10e30511b08a97bf1cbeedaad00f"
EVIDENCE_SHA = "0f3dcd8e7d7d0db765c954ec1191230647eed70cc91013defb0d143edfc72a68"
INVENTORY_SHA = "3f3182b3453eccc2622493389c4d1c8c67f416907798eb512b1a0890f93b1fe2"
PRIOR_INPUT_COUNT = 3423

STAGE, ACCOUNT = "A", "second"
MODES = ("MIDPOINT",)
EARLY_MODES = ()   # The ideal handoff command keeps its nominal opening.
CONTROL_TAU_PS = 8
TARGET_NODES = ["ti_target_blend", "ti_target_command"]
CONTROL_NODES = TARGET_NODES + ZERO_NODES
ASSIST_NODES = ["ti_assist", "ti_assistb"]
CASE_IDS = tuple(range(24))
STIMULI = ("plateau","alternate","multilevel")
RESTORE_INDICES = CASE_IDS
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
    folder = Path(os.environ.get("PAM4_RESTORE_PACKAGE", HERE.parent/RESTORE_NAME)).resolve(strict=True)
    for line in sealed(folder/"SHA256SUMS.txt", RESTORE_MANIFEST).decode("ascii").splitlines():
        pin, name = line.split("  ",1)
        checked(Path(name).name == name, "Unexpected native package entry")
        sealed(folder/name, pin)
    auth = json.loads(sealed(folder/"AUTHORIZATION.json", RESTORE_AUTH))
    # The two sealed packages each ship a zero_patch module. Resolve the native
    # import against its own manifest, then put the trial module back.
    patch_spec = spec_from_file_location("_native_zero_patch",folder/"zero_patch.py")
    native_patch = module_from_spec(patch_spec)
    patch_spec.loader.exec_module(native_patch)
    spec = spec_from_file_location("_native_restore_control",folder/"study_design.py")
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
    checked(len(prior)==PRIOR_INPUT_COUNT and inv[RESTORE_NAME]["authorization_sha256"]==RESTORE_AUTH
            and set(inv[RESTORE_NAME]["portable_sha256"])==set(pins.values())
            and native.prior_input_hashes() <= prior, "Incomplete historical input inventory")
    return frozenset(prior)


@lru_cache(maxsize=1)
def evidence():
    doc = json.loads(sealed(HERE/"control_evidence.json", EVIDENCE_SHA))
    checked(doc["control_array"]=="847724" and doc["control_report_sha256"]==CONTROL_REPORT
            and doc["paired_comparison_sha256"]==PAIRED_SHA
            and set(doc["controls"])==set(map(str,RESTORE_INDICES)), "Invalid RESTORE evidence")
    return doc["controls"]


def verify_evidence(report_path, paired_path=None):
    p = Path(report_path)
    report = json.loads(sealed(p, CONTROL_REPORT))
    paired = json.loads(sealed(paired_path or os.environ.get("PAM4_RESTORE_COMPARISON",p.with_name("paired_comparison.json")), PAIRED_SHA))
    native, pins = _parent()
    checked(report["status"]=="complete" and report["planned_cases"]==report["completed_cases"]==24
            and report["accepted_arrays"]=={"A":"847724"} and report["manifest_sha256"]==RESTORE_MANIFEST
            and report["authorization_sha256"]==RESTORE_AUTH and paired["trial_array"]=="847724"
            and paired["trial_sha256"]==CONTROL_REPORT and paired["fully_comparable_apertures"]==576
            and report["control_array"]==paired["control_array"]=="847367"
            and report["control_report_sha256"]==paired["control_sha256"]==native.CONTROL_REPORT
            and report["predecessor_comparison_sha256"]==native.PAIRED_SHA
            and report["stage_frontend_pass"] is report["full_112gs_adc_pass"] is None,
            "Incomplete or mismatched RESTORE predecessor")
    for j in RESTORE_INDICES:
        c, entry = report["cases"][j], evidence()[str(j)]
        spec = native.case_spec(j)
        checked(c["case_index"]==j and c["state"]=="measured" and c["design"]==spec and spec["study_mode"]=="RESTORE"
                and pins[str(j)]==c["portable_sha256"] and all(c[k]==entry[k] for k in ("portable_sha256","phase_sha256","measurements_sha256"))
                and entry["slots"]==native.evidence()[str(spec["control_case_index"])]["slots"], "Unmatched measured control")
    return evidence()


def case_ids():
    return CASE_IDS


def case_spec(index):
    checked(type(index) is int and index in CASE_IDS, "Unknown MIDPOINT case index")
    family, h = divmod(index,3)
    j = index
    control = _parent()[0].case_spec(j)
    checked(control["reference_span_scale"]==SPAN_SCALE and control["reference_common_V"]==.45
            and control["reference_hi_V"]==REF_HI and control["reference_lo_V"]==REF_LO
            and all(control[k]==v for k,v in clear_spec().items()) and control["neutral_edges_ps"]==[] and control["mask_dc_V"]==0. and control["trim_pq_aF"]==trim_spec()["control_trim_pq_aF"]
            and control["study_mode"]=="RESTORE" and control["stimulus"]==STIMULI[h]
            and control["assist_parked"] is False and control["assist_advance_ps"]==6
            and (control["secondary_main_parallel"],control["secondary_low_parallel"])==(4,1), "Invalid source arm")
    return dict(control,index=index,group_index=family,hardware_group=control["hardware_group"]+"_MIDPOINT",
                **trim_spec(),**clear_spec(),reference_span_scale=SPAN_SCALE,reference_common_V=REF_CM,
                actual_reference_span_V=REF_HI-REF_LO,reference_hi_V=REF_HI,reference_lo_V=REF_LO,
                study_mode=MODES[0],control_case_index=j,control_global_index=j,control_local_index=j,
                control_hardware_group=control["hardware_group"],neutral_edges_ps=[])


def command_points(slots, mode):
    checked(mode == MODES[0], "Unknown MIDPOINT arm")
    return _parent()[0].command_points(slots,"RESTORE")


@lru_cache(maxsize=24)
def _control(index):
    checked(type(index) is int and index in RESTORE_INDICES, "Invalid RESTORE index")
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
    trial, wave = patch_midpoint(raw, control["wave"])
    trial_pin = sha256(trial).hexdigest()
    checked(trial_pin not in prior_input_hashes(), "Duplicate prior electrical input")
    diagnostic = dict(control["diagnostic"],case=spec,control_sha256=control_pin,study_mode=MODES[0])
    return trial, dict(control, wave=wave, diagnostic=diagnostic, portable_sha256=trial_pin)

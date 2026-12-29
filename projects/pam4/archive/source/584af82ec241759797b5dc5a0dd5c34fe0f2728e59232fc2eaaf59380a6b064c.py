"""Study fixed per-comparator drain trim using the original PRECHARGE inputs and clocks."""
from zero_patch import patch_trim, ZERO_NODES, zero_factor
REF_HI,REF_LO,REF_CM = .4818708150445895,.4181291849554105,.45
SPAN_SCALE = 1.0


def trim_spec():
    return dict(control_precharge_width_nm=240,precharge_width_nm=240,trim_bits=[5,1,0], trim_pq_aF={"b5":[6,4],"b1":[4,6],"b0":[9,1]},
                control_trim_pq_aF={"b5":[0,0],"b1":[0,0],"b0":[8,2]})


import sys
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRECHARGE_NAME = "PAM4_TI112_IDEAL_PRECHARGE_ACCT2_TT_20261213"
PRECHARGE_MANIFEST = "60ad767306e9fbe31fbce94a9535a093de7d78b488971fa5c9283b169be9573e"
PRECHARGE_AUTH = "a8a9167b3d0970702a5c36943cd6badbd1554569dd9bcf93e071ac97107d3c45"
CONTROL_REPORT = "133b5cb78ee6671876ccee091a1d9fce7e2ab91d587060b6190b640ceead4405"
PAIRED_SHA = "0baeab944058c5247d2ba5c161534e323c3d9e6accdb2656644964365a7ba6c3"
EVIDENCE_SHA = "e0ec696f59e75fc0b7477bc4feb8467fca5c74b8e45b51acef7cfd69ab0f451e"
INVENTORY_SHA = "b9ee0eceb40ca55f1c60e65dcf09697e36c6593ab0310f46e24a9b18704ce5a2"
PRIOR_INPUT_COUNT = 3231

STAGE, ACCOUNT = "A", "second"
MODES = ("TRIM",)
EARLY_MODES = ()   # The ideal handoff command keeps its nominal opening.
CONTROL_TAU_PS = 8
TARGET_NODES = ["ti_target_blend", "ti_target_command"]
CONTROL_NODES = TARGET_NODES + ZERO_NODES
ASSIST_NODES = ["ti_assist", "ti_assistb"]
CASE_IDS = tuple(range(24))
STIMULI = ("plateau","alternate","multilevel")
PRECHARGE_INDICES = CASE_IDS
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
    folder = Path(os.environ.get("PAM4_PRECHARGE_PACKAGE", HERE.parent/PRECHARGE_NAME)).resolve(strict=True)
    for line in sealed(folder/"SHA256SUMS.txt", PRECHARGE_MANIFEST).decode("ascii").splitlines():
        pin, name = line.split("  ",1)
        checked(Path(name).name == name, "Unexpected native package entry")
        sealed(folder/name, pin)
    auth = json.loads(sealed(folder/"AUTHORIZATION.json", PRECHARGE_AUTH))
    # The two sealed packages each ship a zero_patch module. Resolve the native
    # import against its own manifest, then put the trial module back.
    patch_spec = spec_from_file_location("_native_zero_patch",folder/"zero_patch.py")
    native_patch = module_from_spec(patch_spec)
    patch_spec.loader.exec_module(native_patch)
    spec = spec_from_file_location("_native_precharge_control",folder/"study_design.py")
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
    checked(len(prior)==PRIOR_INPUT_COUNT and inv[PRECHARGE_NAME]["authorization_sha256"]==PRECHARGE_AUTH
            and set(inv[PRECHARGE_NAME]["portable_sha256"])==set(pins.values())
            and native.prior_input_hashes() <= prior, "Incomplete historical input inventory")
    return frozenset(prior)


@lru_cache(maxsize=1)
def evidence():
    doc = json.loads(sealed(HERE/"control_evidence.json", EVIDENCE_SHA))
    checked(doc["control_array"]=="845982" and doc["control_report_sha256"]==CONTROL_REPORT
            and doc["paired_comparison_sha256"]==PAIRED_SHA
            and set(doc["controls"])==set(map(str,PRECHARGE_INDICES)), "Invalid PRECHARGE evidence")
    return doc["controls"]


def verify_evidence(report_path, paired_path=None):
    p = Path(report_path)
    report = json.loads(sealed(p, CONTROL_REPORT))
    paired = json.loads(sealed(paired_path or os.environ.get("PAM4_PRECHARGE_COMPARISON",p.with_name("paired_comparison.json")), PAIRED_SHA))
    native, pins = _parent()
    checked(report["status"]=="complete" and report["planned_cases"]==report["completed_cases"]==24
            and report["accepted_arrays"]=={"A":"845982"} and report["manifest_sha256"]==PRECHARGE_MANIFEST
            and report["authorization_sha256"]==PRECHARGE_AUTH and paired["trial_array"]=="845982"
            and paired["trial_sha256"]==CONTROL_REPORT and paired["fully_comparable_apertures"]==576
            and report["control_array"]==paired["control_array"]=="842600"
            and report["control_report_sha256"]==paired["control_sha256"]==native.CONTROL_REPORT
            and report["predecessor_comparison_sha256"]==native.PAIRED_SHA
            and report["stage_frontend_pass"] is report["full_112gs_adc_pass"] is None,
            "Incomplete or mismatched PRECHARGE predecessor")
    for j in PRECHARGE_INDICES:
        c, entry = report["cases"][j], evidence()[str(j)]
        spec = native.case_spec(j)
        checked(c["case_index"]==j and c["state"]=="measured" and c["design"]==spec and spec["study_mode"]=="PRECHARGE"
                and pins[str(j)]==c["portable_sha256"] and all(c[k]==entry[k] for k in ("portable_sha256","phase_sha256","measurements_sha256"))
                and entry["slots"]==native.evidence()[str(spec["control_case_index"])]["slots"], "Unmatched measured control")
    return evidence()


def case_ids():
    return CASE_IDS


def case_spec(index):
    checked(type(index) is int and index in CASE_IDS, "Unknown trim case index")
    family, h = divmod(index,3)
    j = index
    control = _parent()[0].case_spec(j)
    checked(control["study_mode"]=="PRECHARGE" and control["stimulus"]==STIMULI[h]
            and control["assist_parked"] is False and control["assist_advance_ps"]==6
            and (control["secondary_main_parallel"],control["secondary_low_parallel"])==(4,1), "Invalid source arm")
    return dict(control,index=index,group_index=family,hardware_group=control["hardware_group"]+"_TRIM",
                **trim_spec(),reference_span_scale=SPAN_SCALE,reference_common_V=REF_CM,
                actual_reference_span_V=REF_HI-REF_LO,reference_hi_V=REF_HI,reference_lo_V=REF_LO,
                study_mode=MODES[0],control_case_index=j,control_global_index=j,control_local_index=j,
                control_hardware_group=control["hardware_group"],neutral_edges_ps=[1,2,38,39])


def command_points(slots, mode):
    checked(mode == MODES[0], "Unknown trim arm")
    return _parent()[0].command_points(slots,"PRECHARGE")


@lru_cache(maxsize=24)
def _control(index):
    checked(type(index) is int and index in PRECHARGE_INDICES, "Invalid PRECHARGE index")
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
    trial, wave = patch_trim(raw, control["wave"])
    trial_pin = sha256(trial).hexdigest()
    checked(trial_pin not in prior_input_hashes(), "Duplicate prior electrical input")
    diagnostic = dict(control["diagnostic"],case=spec,control_sha256=control_pin,study_mode=MODES[0])
    return trial, dict(control, wave=wave, diagnostic=diagnostic, portable_sha256=trial_pin)

"""Pass the complete early history through the existing TRIM path."""
from zero_patch import patch_unmask, ZERO_NODES, zero_factor
REF_HI,REF_LO,REF_CM = .4818708150445895,.4181291849554105,.45
SPAN_SCALE = 1.0


def trim_spec():
    return dict(control_neutral_edges_ps=[1,2,38,39],mask_dc_V=0.0,control_precharge_width_nm=240,precharge_width_nm=240,trim_bits=[5,1,0], trim_pq_aF={"b5":[6,4],"b1":[4,6],"b0":[9,1]},
                control_trim_pq_aF={"b5":[6,4],"b1":[4,6],"b0":[9,1]})


import sys
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
TRIM_NAME = "PAM4_TI112_IDEAL_TRIM_ACCT2_TT_20261214"
TRIM_MANIFEST = "4cf27b2e4fb444ff53a40c9fec481948d7dd8f6ebd6c7470353f449a90b24d19"
TRIM_AUTH = "aa404cdaa5670df66a5f96bce2343f0dfe95cdc1d42bc5e42a3cc05789a4053e"
CONTROL_REPORT = "b116ca76066326e429dc09afeceaf15c4465ee87f7686beb9021ff325ecebeb4"
PAIRED_SHA = "bf90320a1078d4643d5d49e7cddaf2f60706f1fc5939ae2c02d1063abfa3cfeb"
EVIDENCE_SHA = "bcf2e710083f4b9a1309bac4c5b2376cfc7c8e5cd306859a3362dfdf63acea43"
INVENTORY_SHA = "1c842d78af422c32cebc58cc934d964edfa40ae3068254c365b416926fe0483e"
PRIOR_INPUT_COUNT = 3279

STAGE, ACCOUNT = "A", "second"
MODES = ("UNMASK",)
EARLY_MODES = ()   # The ideal handoff command keeps its nominal opening.
CONTROL_TAU_PS = 8
TARGET_NODES = ["ti_target_blend", "ti_target_command"]
CONTROL_NODES = TARGET_NODES + ZERO_NODES
ASSIST_NODES = ["ti_assist", "ti_assistb"]
CASE_IDS = tuple(range(24))
STIMULI = ("plateau","alternate","multilevel")
TRIM_INDICES = CASE_IDS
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
    folder = Path(os.environ.get("PAM4_TRIM_PACKAGE", HERE.parent/TRIM_NAME)).resolve(strict=True)
    for line in sealed(folder/"SHA256SUMS.txt", TRIM_MANIFEST).decode("ascii").splitlines():
        pin, name = line.split("  ",1)
        checked(Path(name).name == name, "Unexpected native package entry")
        sealed(folder/name, pin)
    auth = json.loads(sealed(folder/"AUTHORIZATION.json", TRIM_AUTH))
    # The two sealed packages each ship a zero_patch module. Resolve the native
    # import against its own manifest, then put the trial module back.
    patch_spec = spec_from_file_location("_native_zero_patch",folder/"zero_patch.py")
    native_patch = module_from_spec(patch_spec)
    patch_spec.loader.exec_module(native_patch)
    spec = spec_from_file_location("_native_trim_control",folder/"study_design.py")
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
    checked(len(prior)==PRIOR_INPUT_COUNT and inv[TRIM_NAME]["authorization_sha256"]==TRIM_AUTH
            and set(inv[TRIM_NAME]["portable_sha256"])==set(pins.values())
            and native.prior_input_hashes() <= prior, "Incomplete historical input inventory")
    return frozenset(prior)


@lru_cache(maxsize=1)
def evidence():
    doc = json.loads(sealed(HERE/"control_evidence.json", EVIDENCE_SHA))
    checked(doc["control_array"]=="846398" and doc["control_report_sha256"]==CONTROL_REPORT
            and doc["paired_comparison_sha256"]==PAIRED_SHA
            and set(doc["controls"])==set(map(str,TRIM_INDICES)), "Invalid TRIM evidence")
    return doc["controls"]


def verify_evidence(report_path, paired_path=None):
    p = Path(report_path)
    report = json.loads(sealed(p, CONTROL_REPORT))
    paired = json.loads(sealed(paired_path or os.environ.get("PAM4_TRIM_COMPARISON",p.with_name("paired_comparison.json")), PAIRED_SHA))
    native, pins = _parent()
    checked(report["status"]=="complete" and report["planned_cases"]==report["completed_cases"]==24
            and report["accepted_arrays"]=={"A":"846398"} and report["manifest_sha256"]==TRIM_MANIFEST
            and report["authorization_sha256"]==TRIM_AUTH and paired["trial_array"]=="846398"
            and paired["trial_sha256"]==CONTROL_REPORT and paired["fully_comparable_apertures"]==576
            and report["control_array"]==paired["control_array"]=="845982"
            and report["control_report_sha256"]==paired["control_sha256"]==native.CONTROL_REPORT
            and report["predecessor_comparison_sha256"]==native.PAIRED_SHA
            and report["stage_frontend_pass"] is report["full_112gs_adc_pass"] is None,
            "Incomplete or mismatched TRIM predecessor")
    for j in TRIM_INDICES:
        c, entry = report["cases"][j], evidence()[str(j)]
        spec = native.case_spec(j)
        checked(c["case_index"]==j and c["state"]=="measured" and c["design"]==spec and spec["study_mode"]=="TRIM"
                and pins[str(j)]==c["portable_sha256"] and all(c[k]==entry[k] for k in ("portable_sha256","phase_sha256","measurements_sha256"))
                and entry["slots"]==native.evidence()[str(spec["control_case_index"])]["slots"], "Unmatched measured control")
    return evidence()


def case_ids():
    return CASE_IDS


def case_spec(index):
    checked(type(index) is int and index in CASE_IDS, "Unknown unmasked case index")
    family, h = divmod(index,3)
    j = index
    control = _parent()[0].case_spec(j)
    checked(control["neutral_edges_ps"]==[1,2,38,39] and control["trim_pq_aF"]==trim_spec()["trim_pq_aF"]
            and control["study_mode"]=="TRIM" and control["stimulus"]==STIMULI[h]
            and control["assist_parked"] is False and control["assist_advance_ps"]==6
            and (control["secondary_main_parallel"],control["secondary_low_parallel"])==(4,1), "Invalid source arm")
    return dict(control,index=index,group_index=family,hardware_group=control["hardware_group"]+"_UNMASK",
                **trim_spec(),reference_span_scale=SPAN_SCALE,reference_common_V=REF_CM,
                actual_reference_span_V=REF_HI-REF_LO,reference_hi_V=REF_HI,reference_lo_V=REF_LO,
                study_mode=MODES[0],control_case_index=j,control_global_index=j,control_local_index=j,
                control_hardware_group=control["hardware_group"],neutral_edges_ps=[])


def command_points(slots, mode):
    checked(mode == MODES[0], "Unknown unmasked arm")
    return _parent()[0].command_points(slots,"TRIM")


@lru_cache(maxsize=24)
def _control(index):
    checked(type(index) is int and index in TRIM_INDICES, "Invalid TRIM index")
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
    trial, wave = patch_unmask(raw, control["wave"])
    trial_pin = sha256(trial).hexdigest()
    checked(trial_pin not in prior_input_hashes(), "Duplicate prior electrical input")
    diagnostic = dict(control["diagnostic"],case=spec,control_sha256=control_pin,study_mode=MODES[0])
    return trial, dict(control, wave=wave, diagnostic=diagnostic, portable_sha256=trial_pin)

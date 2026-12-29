"""Split-bank clearing on the measured 846930 CML fixture."""
from zero_patch import patch_clear, clear_spec
SPAN_SCALE = 1.0
REF_HI, REF_LO, REF_CM = 0.4818708150445895, 0.4181291849554105, 0.45
PRECHARGE_BITS = (5,1,0)
PRECHARGE_WIDTH_NM = 240
CONTROL_PRECHARGE_WIDTH_NM = 240


def precharge_spec():
    return dict(precharge_devices=["SX","SY"], precharge_bits=list(PRECHARGE_BITS), precharge_width_nm=PRECHARGE_WIDTH_NM,
                control_precharge_width_nm=CONTROL_PRECHARGE_WIDTH_NM,
                trim_bits=[5,1,0], trim_pq_aF={"b5":[6,4],"b1":[4,6],"b0":[9,1]},
                control_trim_pq_aF={"b5":[6,4],"b1":[4,6],"b0":[9,1]},
                zero_window_ps=[], neutral_edges_ps=[], control_neutral_edges_ps=[], mask_dc_V=0.0, **clear_spec())


from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
UNMASK_NAME = "PAM4_TI112_CML_UNMASK_ACCT1_TT_20261214"
UNMASK_MANIFEST = "37dcd39791b00bdb728ca934dd4d7860b9e6e6e80aae70fd8a73dcc16bd0f4f7"
UNMASK_AUTH = "ddc4efc7cc3e5dcbe4f6c86af14011a27998137efb3ab6eb863246653285ae56"
CONTROL_REPORT = "9a7e8637a956fddc4f2f859498e46023df0459d8044b1086a078b8aaa47f3330"
PAIRED_SHA = "63784b0208a6ef4452b2460e0dda475e0f839996ab6e398101a97469e9f6fa40"
EVIDENCE_SHA = "65cba241584b8577c05deeb70f3da8504ac1707325439a5959ad17d504332860"
INVENTORY_SHA = "32e77cac9db7401c124e514ccb73571ef96511b732a8e2f0306ef03e0d36a369"
PRIOR_INPUT_COUNT = 3327
STAGE, ACCOUNT = "A", "first"
MODES = ("CLEAR",)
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
    patch_spec = spec_from_file_location("_unmask_control_helper", folder/"zero_patch.py")
    helper = module_from_spec(patch_spec)
    patch_spec.loader.exec_module(helper)
    native.patch_unmask = helper.patch_unmask
    return native, json.loads(sealed(folder/"AUTHORIZATION.json", authorization))["portable_sha256"]


def _parent():
    return load_design("PAM4_UNMASK_PACKAGE", UNMASK_NAME, UNMASK_MANIFEST, UNMASK_AUTH)


@lru_cache(maxsize=1)
def prior_input_hashes():
    inventory = json.loads(sealed(HERE/"prior_pins.json", INVENTORY_SHA))
    prior = {pin for entry in inventory.values() for pin in entry["portable_sha256"]}
    native, pins = _parent()
    checked(inventory[UNMASK_NAME]["authorization_sha256"] == UNMASK_AUTH
            and set(inventory[UNMASK_NAME]["portable_sha256"]) == set(pins.values()), "Incomplete CML control pins")
    checked(_parent()[0].prior_input_hashes() <= prior and len(prior) == PRIOR_INPUT_COUNT,
            "Incorrect prior input inventory")
    return frozenset(prior)


@lru_cache(maxsize=1)
def evidence():
    doc = json.loads(sealed(HERE/"control_evidence.json", EVIDENCE_SHA))
    checked(doc["control_array"] == "846930" and doc["control_report_sha256"] == CONTROL_REPORT
            and doc["paired_comparison_sha256"] == PAIRED_SHA and set(doc["controls"]) == set(map(str, CASE_IDS)),
            "Incorrect CML UNMASK evidence")
    return doc["controls"]


def verify_evidence(report_path, paired_path=None):
    p = Path(report_path)
    report = json.loads(sealed(p, CONTROL_REPORT))
    paired = json.loads(sealed(paired_path or os.environ.get("PAM4_UNMASK_COMPARISON",p.with_name("paired_comparison.json")), PAIRED_SHA))
    native, pins = _parent()
    checked(report["status"] == "complete" and report["planned_cases"] == report["completed_cases"] == len(CASE_IDS)
            and report["accepted_arrays"] == {"A":"846930"} and report["manifest_sha256"] == UNMASK_MANIFEST
            and report["authorization_sha256"] == UNMASK_AUTH and paired["trial_array"] == "846930"
            and paired["trial_sha256"] == CONTROL_REPORT and paired["control_array"] == "846395"
            and paired["matched_conversions"] == 288 and paired["fully_comparable_apertures"] == 576,
            "Incomplete measured UNMASK predecessor")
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
    checked(native["index"] == native["control_case_index"] == index and native["study_mode"] == "UNMASK"
            and native["zero_window_ps"] == [] and native["mask_dc_V"] == 0. and native["zero_lane"] == 0
            and native["trim_pq_aF"] == precharge_spec()["trim_pq_aF"] 
            and native["precharge_width_nm"] == 240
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
    return _parent()[0].command_points(slots, "UNMASK")


@lru_cache(maxsize=24)
def _control(index):
    checked(type(index) is int and index in CASE_IDS, "Invalid measured 846930 index")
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
    trial, wave = patch_clear(raw, baseline["wave"])
    pin = sha256(trial).hexdigest()
    checked(pin not in prior_input_hashes(), "Duplicate historical input")
    diagnostic = dict(baseline["diagnostic"], case=spec, study_mode=MODES[0], control_sha256=control_pin)
    return trial, dict(baseline, wave=wave, diagnostic=diagnostic, portable_sha256=pin)

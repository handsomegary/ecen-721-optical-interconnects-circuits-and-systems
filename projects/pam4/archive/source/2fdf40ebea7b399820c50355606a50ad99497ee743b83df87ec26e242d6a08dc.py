"""Break the return-current path at the measured lane-zero BARE input."""
from zero_patch import clear_spec, SPAN_SCALE, REF_HI, REF_LO, REF_CM
CONTROL_HI, CONTROL_LO = REF_HI, REF_LO
PRECHARGE_BITS = (5,1,0)
PRECHARGE_WIDTH_NM = 240
CONTROL_PRECHARGE_WIDTH_NM = 240


def precharge_spec():
    return dict(precharge_devices=["SX","SY"], precharge_bits=list(PRECHARGE_BITS), precharge_width_nm=PRECHARGE_WIDTH_NM,
                control_precharge_width_nm=CONTROL_PRECHARGE_WIDTH_NM,
                trim_bits=[5,1,0], trim_pq_aF={"b5":[6,4],"b1":[4,6],"b0":[8.5,1.5]},
                control_trim_pq_aF={"b5":[6,4],"b1":[4,6],"b0":[8.5,1.5]},
                zero_window_ps=[], neutral_edges_ps=[], control_neutral_edges_ps=[], mask_dc_V=0.0, **clear_spec(),
                control_reference_span_scale=1.02,control_reference_hi_V=CONTROL_HI,control_reference_lo_V=CONTROL_LO)


from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
SWITCH_NAME = 'PAM4_TI112_CML_BARE_ACCT2_TT_20261216'
SWITCH_MANIFEST = 'bcdbe8237a104c9ee171680790dcca0fe1012577582301acce1e5721c40f3217'
SWITCH_AUTH = '40d7b5e1c307d3a8a23673b2bec514e23563ac3ce113f65caa02a801924ea2a1'
CONTROL_REPORT = '4dfa1a0289c93de59c29e9f8c486b645216035a53075ac7762d5a17d7182d1ba'
PAIRED_SHA = '1c35a15dc402d1b87f094af9da1aae988a5be9a0eac38c204d81f4f834541841'
EVIDENCE_SHA = 'c53245923b0963f05bcc08e66633e2b6b9c276c0c6104fee80c55e08d2a18587'
INVENTORY_SHA = '3a17c653ddd253c06a4bd69a39e689a7e99314717403431c226894ddcafe8dec'
PRIOR_INPUT_COUNT = 3531
STAGE, ACCOUNT = "A", "second"
MODES = ('UBARE',)
CONTROL_ARRAY = "850223"
CONTROL_IDS = tuple(range(6))
CASE_IDS = tuple(range(6))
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
    patch_spec = spec_from_file_location("_switch_control_helper", folder/"zero_patch.py")
    helper = module_from_spec(patch_spec)
    patch_spec.loader.exec_module(helper)
    native.patch_midpoint = helper.patch_midpoint
    native.clear_spec = helper.clear_spec
    return native, json.loads(sealed(folder/"AUTHORIZATION.json", authorization))["portable_sha256"]


def _parent():
    return load_design("PAM4_SWITCH_PACKAGE", SWITCH_NAME, SWITCH_MANIFEST, SWITCH_AUTH)


@lru_cache(maxsize=1)
def prior_input_hashes():
    inventory = json.loads(sealed(HERE/"prior_pins.json", INVENTORY_SHA))
    prior = {pin for entry in inventory.values() for pin in entry["portable_sha256"]}
    native, pins = _parent()
    checked(inventory[SWITCH_NAME]["authorization_sha256"] == SWITCH_AUTH
            and set(inventory[SWITCH_NAME]["portable_sha256"]) == set(pins.values()), "Incomplete CML control pins")
    checked(_parent()[0].prior_input_hashes() <= prior and len(prior) == PRIOR_INPUT_COUNT,
            "Incorrect prior input inventory")
    return frozenset(prior)


@lru_cache(maxsize=1)
def evidence():
    doc = json.loads(sealed(HERE/"control_evidence.json", EVIDENCE_SHA))
    checked(doc["control_array"] == "850223" and doc["control_report_sha256"] == CONTROL_REPORT
            and doc["paired_comparison_sha256"] == PAIRED_SHA and set(doc["controls"]) == set(map(str, CONTROL_IDS)),
            "Incorrect CML SWITCH evidence")
    return doc["controls"]


def verify_evidence(report_path, paired_path=None):
    p = Path(report_path)
    report = json.loads(sealed(p, CONTROL_REPORT))
    paired = json.loads(sealed(paired_path or os.environ.get("PAM4_SWITCH_COMPARISON",p.with_name("paired_comparison.json")), PAIRED_SHA))
    native, pins = _parent()
    checked(report["status"] == "complete" and report["planned_cases"] == report["completed_cases"] == 6
            and report["accepted_arrays"] == {"A":"850223"} and report["manifest_sha256"] == SWITCH_MANIFEST
            and report["authorization_sha256"] == SWITCH_AUTH and paired["trial_array"] == "850223"
            and paired["trial_sha256"] == CONTROL_REPORT and paired["control_array"] == "849453"
            and paired["matched_conversions"] == 72 and paired["fully_comparable_apertures"] == 144,
            "Incomplete measured SWITCH predecessor")
    for index in CONTROL_IDS:
        c, entry = report["cases"][index], evidence()[str(index)]
        spec = native.case_spec(index)
        checked(c["case_index"] == index and c["design"] == spec and c["state"] == "measured"
                and c["portable_sha256"] == pins[str(index)]
                and all(entry[k] == c[k] for k in ("portable_sha256","measurements_sha256","phase_sha256","retirement_sha256"))
                and entry["slots"] == native.evidence()[str(spec["control_case_index"])]["slots"]
                and all(entry[k] == spec[k] for k in ("rc_control_case_index","scale_control_case_index")),
                "Mismatched native control evidence")
        checked(c["stage_case_pass"] is (index%3 == 0) and spec["study_mode"] == MODES[0][1:] and spec["group_index"] == index//3
                and spec["degeneration_ohm"] == 125 and len(c["rows"]) == 12
                and not report["diagnostic_groups_meeting_original_gates"],
                "Expected measured BARE controls")
        for slot, row, master in zip(entry["slots"], c["rows"], entry["master_diff_V"], strict=True):
            checked(row["primary_hold_at_master"]["diff_V"] == master and -0.1 < master < 0.1,
                    "Wrong SWITCH master differential")
            checked(row["conversion"] == slot["conversion"] and row["target_code"] == slot["target_code"]
                    and row["target_diff_V"] == slot["target_diff_V"] and type(row["handoff_diff_pass"]) is bool,
                    "Changed paired CML stimulus")
    return evidence()


def case_ids():
    return CASE_IDS


def case_spec(index):
    checked(type(index) is int and index in CASE_IDS, "Unknown local case")
    old = _parent()[0].case_spec(index)
    kept = 3 if MODES[0]=="UPARK" else 0
    checked(old["study_mode"] == MODES[0][1:] and old["study_account"] == ACCOUNT
            and old["control_case_index"] == 12+index and old["group_index"] == index//3
            and old["intervention_bank"] == old["active_bank_clocked_tg_units"] == 0
            and old["active_bank_replica_units"] == old["active_bank_parked_tg_units"] == kept
            and old["parallel_cells"] == 4 and old["hold_fF"] == (2.5 if index<3 else 5.)
            and old["stimulus"] == STIMULI[index%3] and old["track_assist_ohm"] == 10.
            and old["mask_dc_V"] == 0. and old["zero_window_ps"] == []
            and old["reference_span_scale"] == 1.02 and old["reference_common_V"] == .45
            and old["zero_lane"] == 0 and old["assist_advance_ps"] == 6 and old["output_isolated"] is True
            and all(old[k] == v for k,v in clear_spec().items()),"Unexpected switch control")
    return dict(old,study_mode=MODES[0],control_case_index=index,control_local_index=index,
                control_global_index=index,control_hardware_group=old["hardware_group"],
                hardware_group=old["hardware_group"]+"_UNILATERAL",input_unilateral=True,
                unilateral_bank=0,unilateral_gain=1.0,control_array=CONTROL_ARRAY)


def command_points(slots, mode):
    checked(mode in MODES, "Wrong intervention")
    pts=_parent()[0].command_points(slots,mode[1:])
    checked(all(v==0 for seq in pts for t,v in seq), "Command must be zero")
    return pts


def isolate(data,spec):
    """Read both actual hold voltages without returning gate current to the capacitors."""
    index=spec["index"]
    checked(spec==case_spec(index) and sha256(data).hexdigest()==evidence()[str(index)]["portable_sha256"],
            "Unbound intervention")
    lines=data.splitlines(keepends=True)
    for side in ("p","n"):
        name="BTIfreeze"+side
        gate,hold="ti_freeze_g"+side, "ti_h1"+side+"0"
        match=[i for i,b in enumerate(lines) if b.startswith((name+" ").encode())]
        checked(len(match)==1,"Expected one series source per side")
        n=match[0]
        old=lines[n]
        checked(old.startswith(f"{name} ({gate} {hold}) bsource v=".encode())
                and old.endswith(b"\n") and b"ti_freeze_blend" in old and b"ti_freeze_command" in old,
                "Unexpected series-source terminals or input")
        lines[n]=f"{name} ({gate} 0) bsource v=v({hold})\n".encode("ascii")
    return b"".join(lines)


@lru_cache(maxsize=6)
def _control(index):
    checked(type(index) is int and index in CONTROL_IDS, "Invalid measured 850223 index")
    native, pins = _parent()
    raw, meta = native.build(index)
    pin = sha256(raw).hexdigest()
    checked(pin == pins[str(index)] == meta["portable_sha256"] == evidence()[str(index)]["portable_sha256"]
            and meta["diagnostic"]["case"] == native.case_spec(index)
            and meta["diagnostic"]["freeze_slots"] == evidence()[str(index)]["slots"], "Wrong direct CML control")
    return raw, meta, pin


def build(index):
    spec = case_spec(index)
    raw, baseline, control_pin = _control(spec["control_case_index"])
    trial, wave = isolate(raw, spec), dict(baseline["wave"])
    pin = sha256(trial).hexdigest()
    checked(pin not in prior_input_hashes(), "Duplicate historical input")
    diagnostic = dict(baseline["diagnostic"], case=spec, study_account=ACCOUNT, study_mode=spec["study_mode"], control_sha256=control_pin)
    return trial, dict(baseline, wave=wave, diagnostic=diagnostic, portable_sha256=pin)

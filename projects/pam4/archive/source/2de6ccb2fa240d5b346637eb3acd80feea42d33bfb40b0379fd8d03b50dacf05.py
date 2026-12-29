"""Separate the opposite bank opening from lane-zero hold."""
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
UNILATERAL_NAME = 'PAM4_TI112_CML_UBARE_ACCT2_TT_20261216'
UNILATERAL_MANIFEST = '169f30e92ec51b21621f11a48e4189d1e247ede52f6eb74c732ef795ac35d0bb'
UNILATERAL_AUTH = '01c057c404d0fc7856d90459bcec12294cc8e7ade8886f75fc286a90575fc695'
CONTROL_REPORT = '526041852152d74b8627527302ffdfb2c2cfb26073563b8f7e8dc2a5b5c6c68e'
PAIRED_SHA = 'd6e3ebcdeef1a55faf14c743b5cef454bdf9c8cc50b31a28875da73d231c66d9'
EVIDENCE_SHA = 'da65f95fa6cf78fe73be70a80a4322243298816d7718aac67ea49a70dbe77bbf'
INVENTORY_SHA = '5209fd2121dc5479f4f5933d7d9b3ecefda9d012574e3d2ca94915f390ea8de8'
PRIOR_INPUT_COUNT = 3543
STAGE, ACCOUNT = "A", "second"
MODES = ('GUBARE',)
CONTROL_ARRAY = "850362"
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
    patch_spec = spec_from_file_location("_unilateral_control_helper", folder/"zero_patch.py")
    helper = module_from_spec(patch_spec)
    patch_spec.loader.exec_module(helper)
    native.patch_midpoint = helper.patch_midpoint
    native.clear_spec = helper.clear_spec
    return native, json.loads(sealed(folder/"AUTHORIZATION.json", authorization))["portable_sha256"]


def _parent():
    return load_design("PAM4_UNILATERAL_PACKAGE", UNILATERAL_NAME, UNILATERAL_MANIFEST, UNILATERAL_AUTH)


@lru_cache(maxsize=1)
def prior_input_hashes():
    inventory = json.loads(sealed(HERE/"prior_pins.json", INVENTORY_SHA))
    prior = {pin for entry in inventory.values() for pin in entry["portable_sha256"]}
    native, pins = _parent()
    checked(inventory[UNILATERAL_NAME]["authorization_sha256"] == UNILATERAL_AUTH
            and set(inventory[UNILATERAL_NAME]["portable_sha256"]) == set(pins.values()), "Incomplete CML control pins")
    checked(_parent()[0].prior_input_hashes() <= prior and len(prior) == PRIOR_INPUT_COUNT,
            "Incorrect prior input inventory")
    return frozenset(prior)


@lru_cache(maxsize=1)
def evidence():
    doc = json.loads(sealed(HERE/"control_evidence.json", EVIDENCE_SHA))
    checked(doc["control_array"] == "850362" and doc["control_report_sha256"] == CONTROL_REPORT
            and doc["paired_comparison_sha256"] == PAIRED_SHA and set(doc["controls"]) == set(map(str, CONTROL_IDS)),
            "Incorrect CML UNILATERAL evidence")
    return doc["controls"]


def verify_evidence(report_path, paired_path=None):
    p = Path(report_path)
    report = json.loads(sealed(p, CONTROL_REPORT))
    paired = json.loads(sealed(paired_path or os.environ.get("PAM4_UNILATERAL_COMPARISON",p.with_name("paired_comparison.json")), PAIRED_SHA))
    native, pins = _parent()
    checked(report["status"] == "complete" and report["planned_cases"] == report["completed_cases"] == 6
            and report["accepted_arrays"] == {"A":"850362"} and report["manifest_sha256"] == UNILATERAL_MANIFEST
            and report["authorization_sha256"] == UNILATERAL_AUTH and paired["trial_array"] == "850362"
            and paired["trial_sha256"] == CONTROL_REPORT and paired["control_array"] == "850223"
            and paired["matched_conversions"] == 72 and paired["fully_comparable_apertures"] == 144,
            "Incomplete measured UNILATERAL predecessor")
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
                "Expected measured UBARE controls")
        for slot, row, master in zip(entry["slots"], c["rows"], entry["master_diff_V"], strict=True):
            checked(row["primary_hold_at_master"]["diff_V"] == master and -0.1 < master < 0.1,
                    "Wrong UNILATERAL master differential")
            checked(row["conversion"] == slot["conversion"] and row["target_code"] == slot["target_code"]
                    and row["target_diff_V"] == slot["target_diff_V"] and type(row["handoff_diff_pass"]) is bool,
                    "Changed paired CML stimulus")
    return evidence()


def case_ids():
    return CASE_IDS


def case_spec(index):
    checked(type(index) is int and index in CASE_IDS, "Unknown local case")
    old = _parent()[0].case_spec(index)
    kept = 3 if MODES[0]=="GUPARK" else 0
    checked(old["study_mode"] == MODES[0][1:] and old["study_account"] == ACCOUNT
            and old["input_unilateral"] is True and old["unilateral_gain"]==1. and old["unilateral_bank"]==0
            and old["control_case_index"] == index and old["group_index"] == index//3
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
                hardware_group=old["hardware_group"]+"_GAP",delayed_bank=4,open_delay_ps=1.5,input_unilateral=True,
                unilateral_bank=0,unilateral_gain=1.0,control_array=CONTROL_ARRAY)


def command_points(slots, mode):
    checked(mode in MODES, "Wrong intervention")
    pts=_parent()[0].command_points(slots,mode[1:])
    checked(all(v==0 for seq in pts for t,v in seq), "Command must be zero")
    return pts


def delay_open(data,spec):
    """Shift only both ends of each bank 4 track-on ramp and its complement."""
    import re
    index=spec["index"]
    checked(spec==case_spec(index) and sha256(data).hexdigest()==evidence()[str(index)]["portable_sha256"],
            "Unbound intervention")
    changes=[]
    for rail,complement in ((b"Vti_phi1_4",False),(b"Vti_phi1b_4",True)):
        match=list(re.finditer(rb"^"+rail+rb" [^\n\[]*\[([^\]]+)\]",data,re.M))
        checked(len(match)==1,"Missing complementary source")
        block=match[0]
        tokens=list(re.finditer(rb"[^\\\s]+",block.group(1)))
        checked(len(tokens)==2*(2+4*96),"Unexpected opening train length")
        stamps=[float(x.group()) for x in tokens[::2]]
        volts=[float(x.group()) for x in tokens[1::2]]
        for k in range(96):
            j=3+k*4
            checked(volts[j:j+2] == ([.9,0.] if complement else [0.,.9]), "Wrong ramp polarity")
            for off in (0,1):
                t=stamps[j+off]
                checked(abs(t*1e12-(37.5+k*1000./14.+off))<1.e-8, "Wrong opening time")
                new=t+1.5e-12
                checked(stamps[j-1]<new<stamps[j+2], "Overlapping edge")
                token=tokens[2*(j+off)]
                changes.append((block.start(1)+token.start(),block.start(1)+token.end(),
                                format(new,'.16g').encode('ascii')))
    checked(len(changes)==384,"Incomplete complementary shift")
    for first,last,numeric in sorted(changes,reverse=True):
        data=data[:first]+numeric+data[last:]
    return data


@lru_cache(maxsize=6)
def _control(index):
    checked(type(index) is int and index in CONTROL_IDS, "Invalid measured 850362 index")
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
    trial, wave = delay_open(raw, spec), dict(baseline["wave"])
    pin = sha256(trial).hexdigest()
    checked(pin not in prior_input_hashes(), "Duplicate historical input")
    diagnostic = dict(baseline["diagnostic"], case=spec, study_account=ACCOUNT, study_mode=spec["study_mode"], control_sha256=control_pin)
    return trial, dict(baseline, wave=wave, diagnostic=diagnostic, portable_sha256=pin)

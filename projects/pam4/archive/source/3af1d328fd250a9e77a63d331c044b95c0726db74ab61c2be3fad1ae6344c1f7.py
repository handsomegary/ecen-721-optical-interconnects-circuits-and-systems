"""Isolate the lane-zero sampling switch on the measured 849453 CROSS control."""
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
CONDUCT_NAME = "PAM4_TI112_CML_CONDUCT_ACCT1_TT_20261215"
CONDUCT_MANIFEST = 'e14041ce774f986861bfb9da0d1bfcb0eaefff3c07660046811fc6152dd59e0e'
CONDUCT_AUTH = 'a81da8975e8cfe8d58ae748091155fe33fdde7545b9ef031dab9f051d9e480a9'
CONTROL_REPORT = '9a634eee39154be00207b80a303fbc514a0afb9902592e9cce2b992793827679'
PAIRED_SHA = '80d98b4d75ee1aacb06f0b4e2349869ac092a092148b2df2fed965d042f77ece'
EVIDENCE_SHA = 'ae1fdd05d2578cc4ecb1b187480ec32309afb01ea98e15db4ec4da3ca26f4d72'
INVENTORY_SHA = 'b6cac644397e82402a71709848cda5791f727eef94668a9e537458113955a2e6'
PRIOR_INPUT_COUNT = 3519
STAGE, ACCOUNT = "A", "second"
MODES = ('BARE',)
CONTROL_IDS = tuple(range(12,18))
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
    patch_spec = spec_from_file_location("_conduct_control_helper", folder/"zero_patch.py")
    helper = module_from_spec(patch_spec)
    patch_spec.loader.exec_module(helper)
    native.patch_midpoint = helper.patch_midpoint
    native.clear_spec = helper.clear_spec
    return native, json.loads(sealed(folder/"AUTHORIZATION.json", authorization))["portable_sha256"]


def _parent():
    return load_design("PAM4_CONDUCT_PACKAGE", CONDUCT_NAME, CONDUCT_MANIFEST, CONDUCT_AUTH)


@lru_cache(maxsize=1)
def prior_input_hashes():
    inventory = json.loads(sealed(HERE/"prior_pins.json", INVENTORY_SHA))
    prior = {pin for entry in inventory.values() for pin in entry["portable_sha256"]}
    native, pins = _parent()
    checked(inventory[CONDUCT_NAME]["authorization_sha256"] == CONDUCT_AUTH
            and set(inventory[CONDUCT_NAME]["portable_sha256"]) == set(pins.values()), "Incomplete CML control pins")
    checked(_parent()[0].prior_input_hashes() <= prior and len(prior) == PRIOR_INPUT_COUNT,
            "Incorrect prior input inventory")
    return frozenset(prior)


@lru_cache(maxsize=1)
def evidence():
    doc = json.loads(sealed(HERE/"control_evidence.json", EVIDENCE_SHA))
    checked(doc["control_array"] == "849453" and doc["control_report_sha256"] == CONTROL_REPORT
            and doc["paired_comparison_sha256"] == PAIRED_SHA and set(doc["controls"]) == set(map(str, CONTROL_IDS)),
            "Incorrect CML CONDUCT evidence")
    return doc["controls"]


def verify_evidence(report_path, paired_path=None):
    p = Path(report_path)
    report = json.loads(sealed(p, CONTROL_REPORT))
    paired = json.loads(sealed(paired_path or os.environ.get("PAM4_CONDUCT_COMPARISON",p.with_name("paired_comparison.json")), PAIRED_SHA))
    native, pins = _parent()
    checked(report["status"] == "complete" and report["planned_cases"] == report["completed_cases"] == 24
            and report["accepted_arrays"] == {"A":"849453"} and report["manifest_sha256"] == CONDUCT_MANIFEST
            and report["authorization_sha256"] == CONDUCT_AUTH and paired["trial_array"] == "849453"
            and paired["trial_sha256"] == CONTROL_REPORT and paired["control_array"] == "848970"
            and paired["matched_conversions"] == 288 and paired["fully_comparable_apertures"] == 576,
            "Incomplete measured CONDUCT predecessor")
    for index in CONTROL_IDS:
        c, entry = report["cases"][index], evidence()[str(index)]
        spec = native.case_spec(index)
        checked(c["case_index"] == index and c["design"] == spec and c["state"] == "measured"
                and c["portable_sha256"] == pins[str(index)]
                and all(entry[k] == c[k] for k in ("portable_sha256","measurements_sha256","phase_sha256","retirement_sha256"))
                and entry["slots"] == native.evidence()[str(spec["control_case_index"])]["slots"]
                and all(entry[k] == spec[k] for k in ("rc_control_case_index","scale_control_case_index")),
                "Mismatched native control evidence")
        checked(c["stage_case_pass"] is False and spec["study_mode"] == "CROSS" and spec["group_index"] == (index-12)//3
                and spec["degeneration_ohm"] == 125 and len(c["rows"]) == 12
                and not report["diagnostic_groups_meeting_original_gates"],
                "Expected measured CROSS controls")
        for slot, row, master in zip(entry["slots"], c["rows"], entry["master_diff_V"], strict=True):
            checked(row["primary_hold_at_master"]["diff_V"] == master and -0.1 < master < 0.1,
                    "Wrong CONDUCT master differential")
            checked(row["conversion"] == slot["conversion"] and row["target_code"] == slot["target_code"]
                    and row["target_diff_V"] == slot["target_diff_V"] and type(row["handoff_diff_pass"]) is bool,
                    "Changed paired CML stimulus")
    return evidence()


def case_ids():
    return CASE_IDS


def case_spec(index):
    checked(type(index) is int and index in CASE_IDS, "Invalid local case")
    j = CONTROL_IDS[index]
    native = _parent()[0].case_spec(j)
    checked(native["index"] == j and native["study_mode"] == "CROSS"
            and native["study_account"] == "first" and native["group_index"] == index//3
            and native["primary_tg_parallel"] == native["cross_replica_units"] == 3
            and native["parallel_cells"] == 4 and native["hold_fF"] == (2.5 if index<3 else 5.)
            and native["stimulus"] == STIMULI[index%3] and native["track_assist_ohm"] == 10.
            and native["mask_dc_V"] == 0. and native["zero_window_ps"] == []
            and native["reference_span_scale"] == 1.02 and native["reference_common_V"] == .45
            and native["zero_lane"] == 0 and native["assist_advance_ps"] == 6
            and native["output_isolated"] is True
            and all(native[k] == v for k,v in clear_spec().items()), "Changed measured CROSS control")
    kept = 3 if MODES[0]=="PARK" else 0
    return dict(native, index=index, study_mode=MODES[0], study_account=ACCOUNT,
                control_case_index=j, control_local_index=j, control_global_index=j,
                hardware_group=native["hardware_group"]+"_"+MODES[0], control_hardware_group=native["hardware_group"],
                intervention_bank=0, active_bank_clocked_tg_units=0, active_bank_parked_tg_units=kept,
                active_bank_replica_units=kept, unchanged_banks=list(range(1,8)))


def command_points(slots, mode):
    checked(mode in MODES, "Wrong mode")
    points = _parent()[0].command_points(slots,"CROSS")
    checked(all(v==0 for seq in points for t,v in seq), "Unexpected gate forcing")
    return points


import re


def switch_delta(data, spec):
    """Change only the native / replica devices tied to the two bank-zero hold nodes."""
    j = spec["control_case_index"]
    checked(spec == case_spec(spec["index"]) and sha256(data).hexdigest() == evidence()[str(j)]["portable_sha256"],
            "Unbound input or intervention")
    kind = spec["study_mode"]
    found, out = set(), []
    for line in data.splitlines(keepends=True):
        if line.startswith(b"MTI") and (b"(ti_h1p0 " in line or b"(ti_h1n0 " in line):
            ident, sep, rest = line.partition(b" (")
            nodes, end, tail = rest.partition(b") ")
            terminals = nodes.split()
            checked(sep and end and len(terminals)==4 and ident not in found, "Malformed primary device")
            found.add(ident)
            hold, gate, bus, well = terminals
            side = hold[-2:-1]
            replica = ident.startswith(b"MTIreplica")
            prefix = b"MTIreplica" if replica else b"MTI1"
            polarity = ident[len(prefix):len(prefix)+1]
            inverse = b"n" if side==b"p" else b"p"
            rail = b"0" if polarity==b"N" else b"vdd"
            clk = b"ti_phi1_0" if polarity==b"N" else b"ti_phi1b_0"
            checked(polarity in (b"N",b"P") and gate==(rail if replica else clk) and well==rail
                    and bus==b"ti_bus"+(inverse if replica else side), "Unexpected switch connectivity")
            if kind=="BARE":
                continue
            if not replica:
                line=ident+sep+b" ".join((hold,rail,bus,well))+end+tail
        out.append(line)
    checked(len(found)==24 and sum(k.startswith(b"MTIreplica") for k in found)==12,
            "Expected twelve native and twelve replica devices")
    trial=b"".join(out)
    checked(trial.count(b"\nBTItrackG")==16 and trial.count(b"\nMTIreplica")== (96 if kind=="PARK" else 84)
            and len(re.findall(rb"^MTI1[NP]",trial,re.M))==(96 if kind=="PARK" else 84), "Device counts changed")
    return trial


@lru_cache(maxsize=6)
def _control(index):
    checked(type(index) is int and index in CONTROL_IDS, "Invalid measured 849453 index")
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
    trial, wave = switch_delta(raw, spec), dict(baseline["wave"])
    pin = sha256(trial).hexdigest()
    checked(pin not in prior_input_hashes(), "Duplicate historical input")
    diagnostic = dict(baseline["diagnostic"], case=spec, study_account=ACCOUNT, study_mode=spec["study_mode"], control_sha256=control_pin)
    return trial, dict(baseline, wave=wave, diagnostic=diagnostic, portable_sha256=pin)

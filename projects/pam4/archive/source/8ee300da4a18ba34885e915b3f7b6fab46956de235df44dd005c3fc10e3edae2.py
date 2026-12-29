"""Primary tracking and off-state coupling on the measured 848970 CML fixture."""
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
RELEASE_NAME = "PAM4_TI112_CML_RELEASE_ACCT1_TT_20261215"
RELEASE_MANIFEST = "0832ef1995a6b94ef676820cae924744357fcf522973ff839bbd6baad8d7cd3c"
RELEASE_AUTH = "e4069e256fd7cf9f56496fd52b65665a4b3edd36ada1bf8c7871b2eaf1439e75"
CONTROL_REPORT = "c5af425180728c3541159b7442165b1cafc3e4f62e0d1946f4b989770b0a274f"
PAIRED_SHA = "6d80ba6e3c7f852bcfda58fa29e590a31b130a635627db33456f86d9a06817fd"
EVIDENCE_SHA = "d12e1b4064d8d450df3946bdf0215d8701151f1da555e8256d865faaed0361eb"
INVENTORY_SHA = "75c0e781e7bbe69623fa44cda301efff6bfd76048ac8482c0e23cf0fd3cd76f7"
PRIOR_INPUT_COUNT = 3495
STAGE, ACCOUNT = "A", "first"
MODES = ("BOOST", "CROSS")
CONTROL_IDS = tuple(range(12))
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
    patch_spec = spec_from_file_location("_release_control_helper", folder/"zero_patch.py")
    helper = module_from_spec(patch_spec)
    patch_spec.loader.exec_module(helper)
    native.patch_midpoint = helper.patch_midpoint
    native.clear_spec = helper.clear_spec
    return native, json.loads(sealed(folder/"AUTHORIZATION.json", authorization))["portable_sha256"]


def _parent():
    return load_design("PAM4_RELEASE_PACKAGE", RELEASE_NAME, RELEASE_MANIFEST, RELEASE_AUTH)


@lru_cache(maxsize=1)
def prior_input_hashes():
    inventory = json.loads(sealed(HERE/"prior_pins.json", INVENTORY_SHA))
    prior = {pin for entry in inventory.values() for pin in entry["portable_sha256"]}
    native, pins = _parent()
    checked(inventory[RELEASE_NAME]["authorization_sha256"] == RELEASE_AUTH
            and set(inventory[RELEASE_NAME]["portable_sha256"]) == set(pins.values()), "Incomplete CML control pins")
    checked(_parent()[0].prior_input_hashes() <= prior and len(prior) == PRIOR_INPUT_COUNT,
            "Incorrect prior input inventory")
    return frozenset(prior)


@lru_cache(maxsize=1)
def evidence():
    doc = json.loads(sealed(HERE/"control_evidence.json", EVIDENCE_SHA))
    checked(doc["control_array"] == "848970" and doc["control_report_sha256"] == CONTROL_REPORT
            and doc["paired_comparison_sha256"] == PAIRED_SHA and set(doc["controls"]) == set(map(str, CONTROL_IDS)),
            "Incorrect CML RELEASE evidence")
    return doc["controls"]


def verify_evidence(report_path, paired_path=None):
    p = Path(report_path)
    report = json.loads(sealed(p, CONTROL_REPORT))
    paired = json.loads(sealed(paired_path or os.environ.get("PAM4_RELEASE_COMPARISON",p.with_name("paired_comparison.json")), PAIRED_SHA))
    native, pins = _parent()
    checked(report["status"] == "complete" and report["planned_cases"] == report["completed_cases"] == len(CASE_IDS)
            and report["accepted_arrays"] == {"A":"848970"} and report["manifest_sha256"] == RELEASE_MANIFEST
            and report["authorization_sha256"] == RELEASE_AUTH and paired["trial_array"] == "848970"
            and paired["trial_sha256"] == CONTROL_REPORT and paired["control_array"] == "848355"
            and paired["matched_conversions"] == 288 and paired["fully_comparable_apertures"] == 576,
            "Incomplete measured RELEASE predecessor")
    for index in CONTROL_IDS:
        c, entry = report["cases"][index], evidence()[str(index)]
        spec = native.case_spec(index)
        checked(c["case_index"] == index and c["design"] == spec and c["state"] == "measured"
                and c["portable_sha256"] == pins[str(index)]
                and all(entry[k] == c[k] for k in ("portable_sha256","measurements_sha256","phase_sha256","retirement_sha256"))
                and entry["slots"] == native.evidence()[str(spec["control_case_index"])]["slots"]
                and all(entry[k] == spec[k] for k in ("rc_control_case_index","scale_control_case_index")),
                "Mismatched native control evidence")
        checked(c["stage_case_pass"] is False and spec["study_mode"] == "FOLLOW" and spec["group_index"] == index//3
                and spec["degeneration_ohm"] == 125 and len(c["rows"]) == 12
                and not report["diagnostic_groups_meeting_original_gates"],
                "Expected measured FOLLOW controls")
        for slot, row, master in zip(entry["slots"], c["rows"], entry["master_diff_V"], strict=True):
            checked(row["primary_hold_at_master"]["diff_V"] == master and -0.1 < master < 0.1,
                    "Wrong RELEASE master differential")
            checked(row["conversion"] == slot["conversion"] and row["target_code"] == slot["target_code"]
                    and row["target_diff_V"] == slot["target_diff_V"] and type(row["handoff_diff_pass"]) is bool,
                    "Changed paired CML stimulus")
    return evidence()


def case_ids():
    return CASE_IDS


def case_spec(index):
    checked(type(index) is int and index in CASE_IDS, "Invalid paired case index")
    mode = MODES[index//12]
    trial_index, index = index, index % 12
    native = _parent()[0].case_spec(index)
    checked(native["index"] == native["control_case_index"] == index and native["study_mode"] == "FOLLOW"
            and native["zero_window_ps"] == [] and native["mask_dc_V"] == 0. and native["zero_lane"] == 0
            and native["reference_span_scale"] == 1.02 and native["reference_common_V"] == REF_CM == .45
            and native["reference_hi_V"] == CONTROL_HI and native["reference_lo_V"] == CONTROL_LO
            and all(native[k] == v for k,v in clear_spec().items())
            and native["trim_pq_aF"] == precharge_spec()["control_trim_pq_aF"] 
            and native["precharge_width_nm"] == 240
            and native["stimulus"] == STIMULI[index%3] and native["assist_parked"] is False
            and native["assist_advance_ps"] == 6 and native["secondary_main_parallel"] == 4
            and native["secondary_low_parallel"] == 1 and native["study_account"] == ACCOUNT
            and native["output_isolated"] is True and native["differential_scale"] == native["buffer_differential_gain"],
            "Unexpected direct CML control")
    return dict(native, index=trial_index, study_mode=mode, track_assist_ohm=10.,
                cross_replica_units=3 if mode=="CROSS" else 0, hardware_group=native["hardware_group"]+"_"+mode,
                control_hardware_group=native["hardware_group"], reference_span_scale=SPAN_SCALE,
                reference_hi_V=REF_HI, reference_lo_V=REF_LO, reference_common_V=REF_CM,
                actual_reference_span_V=REF_HI-REF_LO, **precharge_spec())


def command_points(slots, mode):
    checked(mode in MODES, "Unknown conductance test")
    points = _parent()[0].command_points(slots, "FOLLOW")
    checked(all(v == 0. for seq in points for t,v in seq), "No commanded differential allowed")
    return points


import re
# CROSS3 reuses the tested matched, permanently disabled replicas from 813885.
PRIMARY_UNIT = re.compile(
    rb"^MTI1([NP])([0-7])([pn])(_hold[23])? \(([^)\r\n]+)\) ([^\r\n]+)$", re.M)


def add_off_replicas(data, mode):
    """Preserve each native transistor and add its selected, permanently disabled replica."""
    if mode != "CROSS3" or b"MTIreplica" in data:
        raise ValueError("Unknown replica configuration or name collision")
    units = {}
    generated = []
    for m in PRIMARY_UNIT.finditer(data):
        kind, bank, side = m.group(1, 2, 3)
        number = m[4][-1:] if m[4] else b"1"
        key = kind, bank, side
        templates = units.setdefault(key, {})
        hold = b"ti_h1" + side + bank
        bus = b"ti_bus" + side
        gate = (b"ti_phi1_" if kind == b"N" else b"ti_phi1b_") + bank
        off = b"0" if kind == b"N" else b"vdd"
        if number in templates or m[5].split() != [hold, gate, bus, off]:
            raise ValueError("Unexpected native primary terminal wiring or duplicate unit")
        templates[number] = m[6]
        bus = b"ti_bus" + (b"n" if side == b"p" else b"p")
        name = b"MTIreplica" + kind + bank + side + b"_" + number
        # Gate and well are both held at the off rail. Keep the original
        # source/drain orientation and every intrinsic/geometry parameter.
        generated.append(name + b" (" + b" ".join((hold, off, bus, off)) + b") " + m[6])
    if (len(units) != 32 or len(re.findall(rb"^MTI1[NP]", data, re.M)) != 96
            or any(set(items) != {b"1", b"2", b"3"} or len(set(items.values())) != 1
                   for items in units.values())):
        raise ValueError("Incomplete or unmatched primary gate inventory")
    anchor = b"\nRTIload0p "
    if data.count(anchor) != 1:
        raise ValueError("Missing native insertion point")
    return data.replace(anchor, b"\n" + b"\n".join(generated) + anchor, 1)


def conduct(raw, spec):
    """Supplement the actual track path. Use the live bus and existing local clocks only."""
    j = spec["control_case_index"]
    checked(spec == case_spec(spec["index"]) and
            sha256(raw).hexdigest() == evidence()[str(j)]["portable_sha256"],
            "Unpinned FOLLOW input")
    checked(b"BTItrackG" not in raw and b"MTIreplica" not in raw, "Unexpected existing assist")
    replica = add_off_replicas(raw, "CROSS3")
    data = replica if spec["study_mode"] == "CROSS" else raw
    lines = []
    for bank in range(8):
        clk = f"ti_phi1_{bank}"
        u = f"(v({clk})/0.9)"
        for side in "pn":
            p, n = f"ti_h1{side}{bank}", f"ti_bus{side}"
            # Positive current from hold to bus for positive differential.
            # Smoothstep conductance vanishes at clock low, and reaches 100 mS at high.
            expr = f"(v({p},{n})*{u}*{u}*(3.0-2.0*{u})/10.0)"
            lines.append(f"BTItrackG{bank}{side} ({p} {n}) bsource i={expr}")
    anchor = b"\nRTIload0p "
    checked(data.count(anchor) == 1 and len(set(lines)) == 16, "Ambiguous insertion point")
    return data.replace(anchor,b"\n"+"\n".join(lines).encode("ascii")+anchor,1)


@lru_cache(maxsize=24)
def _control(index):
    checked(type(index) is int and index in CONTROL_IDS, "Invalid measured 848970 index")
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
    trial, wave = conduct(raw, spec), dict(baseline["wave"])
    pin = sha256(trial).hexdigest()
    checked(pin not in prior_input_hashes(), "Duplicate historical input")
    diagnostic = dict(baseline["diagnostic"], case=spec, study_mode=spec["study_mode"], control_sha256=control_pin)
    return trial, dict(baseline, wave=wave, diagnostic=diagnostic, portable_sha256=pin)

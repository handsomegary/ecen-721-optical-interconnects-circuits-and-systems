"""Delay the two leading edges of bit 1 on the measured EARLY_OFF input."""
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import math
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
ASSIST_NAME = "PAM4_TI112_MAIN_ASSIST_ACCT2_TT_20261208"
ASSIST_MANIFEST = "4f210e90fad373721926a80144c63e154efde7d90f0e66be8de8c925c7a1e28f"
ASSIST_AUTH = "9224494dc7585ef139db9d61e71b54255ea9350f64aee3d63157ffbbdd1bf7a5"
CONTROL_REPORT = "becae312d1acd52eaad6d6b5271c7e96c9cab39a9ad309deb165e70a0b7188e7"
PAIRED_SHA = "b223a2ffee2d5001921e214cd7b145d3d62612e2729a7e9efa1af4380cf78e68"
EVIDENCE_SHA = "b627a18917c2988c66f6e46ba679989a518b1c0cc6f5e7f91a524395e8704069"
INVENTORY_SHA = "0dbe86eacf51fd175051550b0d17c2037cab1ef8b5cdcc46d3664a18fa0791a9"
PRIOR_INPUT_COUNT = 2847
STAGE, ACCOUNT = "A", "second"
MODES = ("B1_SETUP4",)
EARLY_MODES = ()   # The ideal handoff command keeps its nominal opening.
CONTROL_TAU_PS = 8
CONTROL_NODES = ["ti_target_blend", "ti_target_command"]
ASSIST_NODES = ["ti_assist", "ti_assistb"]
CASE_IDS = tuple(range(24))
STIMULI = ("plateau","alternate","multilevel")
EARLY_INDICES = tuple(6*f+3+h for f in range(8) for h in range(3))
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
    folder = Path(os.environ.get("PAM4_ASSIST_PACKAGE", HERE.parent/ASSIST_NAME)).resolve(strict=True)
    for line in sealed(folder/"SHA256SUMS.txt", ASSIST_MANIFEST).decode("ascii").splitlines():
        pin, name = line.split("  ",1)
        checked(Path(name).name == name, "Unexpected native package entry")
        sealed(folder/name, pin)
    auth = json.loads(sealed(folder/"AUTHORIZATION.json", ASSIST_AUTH))
    spec = spec_from_file_location("_native_early_off_b1_control",folder/"study_design.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, auth["portable_sha256"]


@lru_cache(maxsize=1)
def prior_input_hashes():
    native, pins = _parent()
    inv = json.loads(sealed(HERE/"prior_pins.json", INVENTORY_SHA))
    prior = {h for record in inv.values() for h in record["portable_sha256"]}
    checked(len(prior)==PRIOR_INPUT_COUNT and inv[ASSIST_NAME]["authorization_sha256"]==ASSIST_AUTH
            and set(inv[ASSIST_NAME]["portable_sha256"])==set(pins.values())
            and native.prior_input_hashes() <= prior, "Incomplete historical input inventory")
    return frozenset(prior)


@lru_cache(maxsize=1)
def evidence():
    doc = json.loads(sealed(HERE/"control_evidence.json", EVIDENCE_SHA))
    checked(doc["control_array"]=="834006" and doc["control_report_sha256"]==CONTROL_REPORT
            and doc["paired_comparison_sha256"]==PAIRED_SHA
            and set(doc["controls"])==set(map(str,EARLY_INDICES)), "Invalid EARLY_OFF evidence")
    return doc["controls"]


def verify_evidence(report_path, paired_path=None):
    p = Path(report_path)
    report = json.loads(sealed(p, CONTROL_REPORT))
    paired = json.loads(sealed(paired_path or os.environ.get("PAM4_ASSIST_COMPARISON",p.with_name("paired_comparison.json")), PAIRED_SHA))
    native, pins = _parent()
    checked(report["status"]=="complete" and report["planned_cases"]==report["completed_cases"]==48
            and report["accepted_arrays"]=={"A":"834006"} and report["manifest_sha256"]==ASSIST_MANIFEST
            and report["authorization_sha256"]==ASSIST_AUTH and paired["trial_array"]=="834006"
            and paired["trial_report_sha256"]==CONTROL_REPORT and paired["fully_comparable_apertures"]==576,
            "Incomplete or mismatched EARLY_OFF predecessor")
    for j in EARLY_INDICES:
        c, entry = report["cases"][j], evidence()[str(j)]
        spec = native.case_spec(j)
        checked(c["case_index"]==j and c["state"]=="measured" and c["design"]==spec and spec["study_mode"]=="EARLY_OFF"
                and pins[str(j)]==c["portable_sha256"] and all(c[k]==entry[k] for k in ("portable_sha256","phase_sha256","measurements_sha256"))
                and entry["slots"]==native.evidence()[str(spec["control_case_index"])]["slots"], "Unmatched measured control")
    return evidence()


def case_ids():
    return CASE_IDS


def case_spec(index):
    checked(type(index) is int and index in CASE_IDS, "Unknown setup timing index")
    family, h = divmod(index,3)
    j = 6*family+3+h
    control = _parent()[0].case_spec(j)
    checked(control["study_mode"]=="EARLY_OFF" and control["stimulus"]==STIMULI[h]
            and control["assist_parked"] is False and control["assist_advance_ps"]==6
            and (control["secondary_main_parallel"],control["secondary_low_parallel"])==(4,1), "Invalid source arm")
    return dict(control,index=index,group_index=family,hardware_group=control["hardware_group"]+"_B1_SETUP4",
                study_mode=MODES[0],control_case_index=j,control_global_index=j,control_local_index=j,
                control_hardware_group=control["hardware_group"],b1_compare_delay_ps=4)


def command_points(slots, mode):
    checked(mode == MODES[0], "Unknown setup arm")
    return _parent()[0].command_points(slots,"EARLY_OFF")


@lru_cache(maxsize=24)
def _control(index):
    checked(type(index) is int and index in EARLY_INDICES, "Invalid EARLY_OFF index")
    native, pins = _parent()
    raw, meta = native.build(index)
    pin = sha256(raw).hexdigest()
    checked(pin == pins[str(index)] == meta["portable_sha256"] == evidence()[str(index)]["portable_sha256"]
            and meta["diagnostic"]["case"] == native.case_spec(index)
            and meta["diagnostic"]["target_slots"] == evidence()[str(index)]["slots"], "Wrong native circuit")
    return raw, meta, pin


def retime_clocks(raw):
    # Shortening each pulse by the delay leaves both falling edges and reset timing intact.
    for node, delay, width, new_delay, new_width in (
        ("clk1","4.53e-10","1.135e-10","4.57e-10","1.095e-10"),
        ("clk1_boost","4.63e-10","1.035e-10","4.67e-10","9.95e-11"),
    ):
        terminal = f"V_{node} ({node} 0) vsource type=pulse val0=0 val1=0.9 "
        original = (terminal + f"delay={delay} rise=1e-12 fall=1e-12 width={width} period=5.714285714285714e-10\n").encode("ascii")
        replacement = original.replace(("delay="+delay).encode(),("delay="+new_delay).encode()).replace(("width="+width).encode(),("width="+new_width).encode())
        checked(raw.count(("\nV_"+node+" ").encode())==1 and raw.count(original)==1, "Wrong b1 evaluate/boost pulse")
        raw = raw.replace(original,replacement)
    return raw


def retimed_wave(original):
    wave = deepcopy(original)
    checked(len(wave["conversions"])==12, "Expected full 12-code diagnostic")
    for i, cv in enumerate(wave["conversions"]):
        checked(cv["index"]==i and [t["bit"] for t in cv["trials"]]==list(range(6,-1,-1)), "Unexpected bit order")
        trial = cv["trials"][5]
        origin = i*wave["period_s"]
        expected = dict(launch_s=440.5,pre_s=453,compare_s=453.5,read_s=497.5,trial_release_s=499.5)
        checked(all(math.isclose(trial[k],origin+ps*PS,rel_tol=0,abs_tol=1e-19) for k,ps in expected.items()),"Unexpected original b1 schedule")
        trial["pre_s"] += 4*PS
        trial["compare_s"] += 4*PS
    return wave


def build(index):
    spec = case_spec(index)
    raw, control, control_pin = _control(spec["control_case_index"])
    trial = retime_clocks(raw)
    meta = dict(control,wave=retimed_wave(control["wave"]),diagnostic=dict(control["diagnostic"],
                case=spec,control_sha256=control_pin,study_mode=MODES[0]),portable_sha256=sha256(trial).hexdigest())
    checked(meta["portable_sha256"] not in prior_input_hashes(), "Duplicate previously registered input")
    return trial, meta

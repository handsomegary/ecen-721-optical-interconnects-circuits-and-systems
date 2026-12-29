"""Advance the secondary MAIN assist turn-off on the measured CML SCALE_MAIN4 fixture."""
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
import math
import re
from itertools import product
from pathlib import Path


HERE = Path(__file__).resolve().parent
MAIN_NAME = "PAM4_TI112_SCALE_MAIN_ACCT1_TT_20261208"
MAIN_MANIFEST = "30a32ccb928ec96401b50c7414a7712a79c16a645d50cdc84907648ae15870dd"
MAIN_AUTH = "bc50b148c661b96366fddba8a7c2968b448430c3848e6a6be9832bbbe4cd20dc"
CONTROL_REPORT = "0d779668825d6977d90e72d1de414baeda2d327454cb9373334b36e8a0f50cfd"
PAIRED_SHA = "57f40a45b676ef0a3ea83ebe30f0052217ea6e923acfc36ba4dc3edec3ba387b"
EVIDENCE_SHA = "2ffd17a8c14b37d79d096dbe4c43bb7cf94d8187e7af37847210c4dc20a8c2ad"
INVENTORY_SHA = "39b2d3cf13d50c65d46c43ec538ce6d590dae0a21bd9da1fab8057e03220cbf3"
PRIOR_INPUT_COUNT = 2871
STAGE, ACCOUNT = "A", "first"
MODES = ("SCALE_EARLY_OFF",)
EARLY_MODES = ()
CONTROL_TAU_PS = 4
PS = 1e-12
LSB_V = 0.00078125
CLOCK_RENDER_SHA = "35b13110d5bee6b24b71fb5ba0ae31c48d9e95524bdd591a13f1088e5cfcf705"
ASSIST_NODES = ["ti_assist","ti_assistb"]
ORIGINAL_CLOCK_NODES = ["track","trackb"]
EXTRA_SAVED = ["trackb", *ASSIST_NODES]
ASSIST_ADVANCE_S = 6e-12
CASE_IDS = tuple(range(24))
STIMULI = ("plateau", "alternate", "multilevel")
GATE_PAIR = ["ti_freeze_gp", "ti_freeze_gn"]
CONTROL_NODES = ["ti_freeze_blend", "ti_freeze_command"]
ISO_PAIR = ["ti_xfer_p0", "ti_xfer_n0"]


def checked(condition, message):
    if not condition:
        raise ValueError(message)


def sealed(path, pin):
    data = Path(path).read_bytes()
    checked(sha256(data).hexdigest() == pin, "Changed input: " + Path(path).name)
    return data


@lru_cache(maxsize=1)
def _parent():
    directory = Path(os.environ.get("PAM4_MAIN_PACKAGE", HERE.parent / MAIN_NAME)).resolve(strict=True)
    for line in sealed(directory/"SHA256SUMS.txt", MAIN_MANIFEST).decode("ascii").splitlines():
        pin, name = line.split("  ", 1)
        checked(Path(name).name == name, "Unexpected parent manifest path")
        sealed(directory/name, pin)
    authorization = json.loads(sealed(directory/"AUTHORIZATION.json", MAIN_AUTH))
    spec = spec_from_file_location("_native_main4_control", directory/"study_design.py")
    native = module_from_spec(spec)
    spec.loader.exec_module(native)
    return native, authorization["portable_sha256"]


@lru_cache(maxsize=1)
def prior_input_hashes():
    inventory = json.loads(sealed(HERE/"prior_pins.json", INVENTORY_SHA))
    native, pins = _parent()
    prior = {pin for record in inventory.values() for pin in record["portable_sha256"]}
    checked(inventory[MAIN_NAME]["authorization_sha256"] == MAIN_AUTH
            and set(inventory[MAIN_NAME]["portable_sha256"]) == set(pins.values())
            and native.prior_input_hashes() <= prior and len(prior) == PRIOR_INPUT_COUNT,
            "Incomplete prior-input inventory")
    return frozenset(prior)


@lru_cache(maxsize=1)
def evidence():
    record = json.loads(sealed(HERE/"control_evidence.json", EVIDENCE_SHA))
    checked(record["control_array"] == "834305" and record["control_report_sha256"] == CONTROL_REPORT
            and record["paired_comparison_sha256"] == PAIRED_SHA
            and set(record["controls"]) == set(map(str,CASE_IDS)), "Invalid SCALE_MAIN4 control evidence")
    return record["controls"]


def verify_evidence(report_path, paired_path=None):
    path = Path(report_path)
    report = json.loads(sealed(path, CONTROL_REPORT))
    paired = json.loads(sealed(paired_path or os.environ.get("PAM4_MAIN_COMPARISON", path.with_name("paired_comparison.json")), PAIRED_SHA))
    native, pins = _parent()
    checked(report["status"] == "complete" and report["planned_cases"] == report["completed_cases"] == 24
            and report["accepted_arrays"] == {"A":"834305"} and report["authorization_sha256"] == MAIN_AUTH
            and report["manifest_sha256"] == MAIN_MANIFEST and paired["trial_array"] == "834305"
            and paired["trial_sha256"] == CONTROL_REPORT and paired["fully_comparable_apertures"] == 576,
            "Incomplete or mismatched SCALE_MAIN4 predecessor")
    for j in CASE_IDS:
        c = report["cases"][j]
        spec = native.case_spec(j)
        e = evidence()[str(j)]
        checked(c["case_index"] == j and c["state"] == "measured" and c["design"] == spec
                and spec["study_mode"] == "SCALE_MAIN4" and c["portable_sha256"] == pins[str(j)]
                and all(c[k] == e[k] for k in ("portable_sha256","measurements_sha256","phase_sha256"))
                and e["slots"] == native.evidence()[str(spec["control_case_index"])]["slots"]
                and spec["rc_control_case_index"] == e["rc_control_case_index"]
                and spec["control_case_index"] == e["scale_control_case_index"], "Mismatched native control")
        for slot, row in zip(e["slots"], c["rows"], strict=True):
            checked(row["conversion"] == slot["conversion"] and row["target_code"] == slot["target_code"]
                    and row["target_diff_V"] == slot["target_diff_V"] and row["handoff_diff_pass"] is True,
                    "Unexpected measured SCALE condition")
    return evidence()


def case_ids():
    return CASE_IDS


def case_spec(index):
    checked(type(index) is int and index in CASE_IDS, "Unknown SCALE_EARLY_OFF case")
    family, history = divmod(index, 3)
    source = _parent()[0].case_spec(index)
    checked(source["study_mode"] == "SCALE_MAIN4" and source["stimulus"] == STIMULI[history]
            and (source["secondary_main_parallel"],source["secondary_low_parallel"]) == (4,1)
            and source["output_isolated"] and source["bypass_tau_ps"] == CONTROL_TAU_PS
            and source["shunt_ohm"] is None and source["control_case_index"] == 6*family+history,
            "Wrong measured SCALE_MAIN4 input")
    return dict(source, study_mode=MODES[0], hardware_group=source["hardware_group"]+"_EARLY_OFF",
                control_case_index=index, control_local_index=index, control_global_index=index,
                control_hardware_group=source["hardware_group"], scale_control_case_index=source["control_case_index"],
                assist_advance_ps=6, assist_parked=False)


def command_points(slots, mode):
    checked(mode == MODES[0], "Unexpected assist-clock mode")
    return _parent()[0].command_points(slots, "SCALE_MAIN4")


@lru_cache(maxsize=24)
def _control(index):
    checked(type(index) is int and index in CASE_IDS, "Invalid measured SCALE case")
    native, pins = _parent()
    raw, meta = native.build(index)
    pin = sha256(raw).hexdigest()
    checked(pin == pins[str(index)] == meta["portable_sha256"] == evidence()[str(index)]["portable_sha256"]
            and meta["diagnostic"]["case"] == native.case_spec(index)
            and meta["diagnostic"]["freeze_slots"] == evidence()[str(index)]["slots"],
            "Native SCALE_MAIN4 input or fixture mismatch")
    return raw, meta, pin


@lru_cache(maxsize=1)
def _clock_library():
    package = Path(os.environ.get("PAM4_TI112_PACKAGE", HERE.parent/"PAM4_TI112_FRONTEND_FIX_TT_20261126"))
    source = package/"ti_design.py"
    sealed(source, CLOCK_RENDER_SHA)
    spec = spec_from_file_location("_ti112_assist_native_clocks", source)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def assist_nodes(lane):
    return ASSIST_NODES if lane == 0 else [f"ti_assist_{lane}", f"ti_assistb_{lane}"]


@lru_cache(maxsize=4)
def clock_bank(mode, frame, stop, close):
    clocks = _clock_library()
    checked(mode in MODES and frame == clocks.FRAME and clocks.EDGE == 1e-12 and close == 65e-12
            and math.isfinite(stop) and stop > frame, "Unexpected native clock or frame")
    # Same operation order as the native pulse-to-PWL converter. Native MAIN has
    # a falling track edge at 65 ps and reopens just before the next frame.
    delay, rise, width, fall = 64.5e-12, 1e-12, 503e-12, 1e-12
    opened = delay + rise + width + fall/2 - frame
    sources, expected_native = [], {}
    for lane in range(64):
        start = opened + lane*clocks.UI
        native_nodes = ORIGINAL_CLOCK_NODES if lane == 0 else [f"ti_tm_{lane}", f"ti_tmb_{lane}"]
        base_points = clocks.clock_points(start, close-opened, frame, stop)
        points = clocks.clock_points(start, close-opened-ASSIST_ADVANCE_S, frame, stop)
        for i, (node, assist) in enumerate(zip(native_nodes, assist_nodes(lane))):
            old_name = ("V_" if lane == 0 else "V") + node
            if lane == 0:
                levels = "val0=0 val1=0.9" if i else "val0=0.9 val1=0"
                clock = (f"{old_name} ({node} 0) vsource type=pulse {levels} delay={delay} rise={rise} "
                         f"fall={fall} width={width} period={frame}")
            else:
                old_points = [(t, .9-v) for t,v in base_points] if i else base_points
                clock = clocks._pwl(old_name, node, old_points)
            expected_native[old_name] = clock
            new_points = [(t,.9-v) for t,v in points] if i else points
            sources.append(clocks._pwl("V"+assist, assist, new_points))
    return expected_native, sources


def change_clocks(data, mode, wave):
    checked(b"ti_assist" not in data and b"tm_assist" not in data, "Assist clock collision")
    expected, sources = clock_bank(mode, wave["period_s"], wave["stop_s"], wave["main_track_close_s"])
    text = data.decode("ascii")
    lines = text.splitlines()
    wrapped = [clock + "\n" for clock in expected.values()]
    checked(all("\n" + clock in text for clock in wrapped), "Native phase waveform differs")
    replace = {"subckt TIProxy (out tm tmb tl tlb supply refcm)":
               "subckt TIProxy (out tm tmb tl tlb supply refcm tm_assist tm_assistb)"}
    for name in ("XTIM3", "XTIM4"):
        old = f"{name} (m out tm tmb supply) SAR_TG"
        replace[old] = old.replace(" tm tmb ", " tm_assist tm_assistb ")
    for side, suffix in product(("p","n"), ("C","D")):
        old = f"XTrack{side}{suffix} (m{side} in{side} track trackb vdd) SAR_TG"
        replace[old] = old.replace(" track trackb ", " ti_assist ti_assistb ")
    counts = {k:0 for k in replace}
    proxy_ports = set()
    output, saves = [], 0
    for line in lines:
        if line in replace:
            counts[line] += 1
            output.append(replace[line])
        elif line.endswith(") TIProxy"):
            match = re.fullmatch(r"XTIproxy(\d+)([pn]) \(([^)]+)\) TIProxy", line)
            checked(match is not None, "Malformed proxy instance")
            lane, side = int(match[1]), match[2]
            fields = match[3].split()
            checked(1 <= lane <= 63 and (lane,side) not in proxy_ports and len(fields)==7
                    and fields[1:] == [f"ti_tm_{lane}", f"ti_tmb_{lane}", f"ti_tl_{lane}",
                                      f"ti_tlb_{lane}", "vdd", "rcm"], "Wrong proxy phase binding")
            proxy_ports.add((lane,side))
            output.append(line.replace(") TIProxy", " " + " ".join(assist_nodes(lane)) + ") TIProxy"))
        elif line.startswith("save "):
            saves += 1
            checked(set(EXTRA_SAVED).isdisjoint(line.split()) and "track" in line.split(),
                    "Assist probe collision or missing reference track")
            output.extend(sources)
            output.append(line+" "+" ".join(EXTRA_SAVED))
        else:
            output.append(line)
    checked(all(n == 1 for n in counts.values()) and saves == 1
            and proxy_ports == set(product(range(1,64), ("p","n"))), "Incomplete physical or proxy timing")
    return ("\n".join(output)+"\n").encode("ascii")


def build(index):
    spec = case_spec(index)
    source, original, pin = _control(spec["control_case_index"])
    meta = deepcopy(original)
    wave = meta["wave"]
    trial = change_clocks(source, spec["study_mode"], wave)
    wave["saved_signals"].extend(EXTRA_SAVED)
    meta["diagnostic"].update(case=spec, study_mode=spec["study_mode"], control_sha256=pin)
    meta["portable_sha256"] = sha256(trial).hexdigest()
    checked(meta["portable_sha256"] not in prior_input_hashes(), "Duplicate historical input")
    return trial, meta

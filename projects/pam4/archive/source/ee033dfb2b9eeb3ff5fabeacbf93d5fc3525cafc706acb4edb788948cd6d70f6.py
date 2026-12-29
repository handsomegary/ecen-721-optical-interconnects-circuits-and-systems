"""Compare parked and early-closing assist transmission gates with native MAIN_ONLY."""
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from itertools import product
import json
import math
import os
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent
STAGE, ACCOUNT = "A", "second"
CONTROL_TAU_PS = 8
MODES = ("PARKED", "EARLY_OFF")
EARLY_MODES = ()  # Both use the original timing of the handoff target command.
STIMULI = ("plateau", "alternate", "multilevel")
GROUPS = tuple(product((125, 250), (4, 6), (2.5, 5), MODES))
CASE_IDS = tuple(range(48))
CONTROL_NODES = ["ti_target_blend", "ti_target_command"]
ASSIST_NODES = ["ti_assist", "ti_assistb"]
ORIGINAL_CLOCK_NODES = ["track", "trackb"]
EXTRA_SAVED = ["trackb", *ASSIST_NODES]
SPLIT_NAME = "PAM4_TI112_SPLIT_SWITCH_ACCT2_TT_20261208"
TARGET_NAME = "PAM4_TI112_HANDOFF_TARGET_ACCT2_TT_20261204"
SPLIT_MANIFEST = "fd6db15464d1bb38a6742efb803096e257bb5b2b37f3cc241dd28f2d9ed83553"
SPLIT_AUTH = "506a1e3dd652796b636091c4e9cc67234d21c43a8290c799e6acbf80e22da376"
CONTROL_REPORT = "d70374ec8a6a53f36d8dc0ddfea34aa273d15d90a7493101b8a20156106773aa"
BOTH_REPORT = "e307bd78edf5eb332293258bc18be7e199b8523c202d6b9c5f3adb822c7027f3"
COMPARISON = "6d547d50a29d1d25caf1b6f35bb77742efd62e4eedf48df8147f92beb191515d"
EVIDENCE_SHA = "f8677f7d4883aca3366b4c93e98fdc2ef43ef62e97c8758003cd6541f4573493"
INVENTORY_SHA = "52fa5ddbc76c9e82e3482976687f0453eb76963f5fc87ca69526637a35365b99"
PRIOR_INPUT_COUNT = 2775
CLOCK_RENDER_SHA = "35b13110d5bee6b24b71fb5ba0ae31c48d9e95524bdd591a13f1088e5cfcf705"
ASSIST_ADVANCE_S = 6e-12


def checked(condition, message):
    if not condition:
        raise ValueError(message)


def sealed(path, pin):
    raw = Path(path).read_bytes()
    checked(sha256(raw).hexdigest() == pin, "Changed source: " + str(Path(path).name))
    return raw


def load_module(name, path):
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@lru_cache(maxsize=1)
def _parent():
    directory = Path(os.environ.get("PAM4_SPLIT_PACKAGE", HERE.parent/SPLIT_NAME)).resolve(strict=True)
    manifest = sealed(directory/"SHA256SUMS.txt", SPLIT_MANIFEST)
    for line in manifest.decode("ascii").splitlines():
        pin, name = line.split("  ", 1)
        checked(name == Path(name).name, "Invalid source manifest path")
        sealed(directory/name, pin)
    native = load_module("_ti112_native_main_split", directory/"study_design.py")
    auth = json.loads(sealed(directory/"AUTHORIZATION.json", SPLIT_AUTH))
    return native, auth["portable_sha256"]


@lru_cache(maxsize=1)
def _clock_library():
    package = Path(os.environ.get("PAM4_TI112_PACKAGE", HERE.parent/"PAM4_TI112_FRONTEND_FIX_TT_20261126"))
    source = package/"ti_design.py"
    sealed(source, CLOCK_RENDER_SHA)
    return load_module("_ti112_assist_native_clocks", source)


@lru_cache(maxsize=1)
def _fixture():
    doc = json.loads(sealed(HERE/"assist_evidence.json", EVIDENCE_SHA))
    checked(doc["split_report_sha256"] == CONTROL_REPORT and doc["both_report_sha256"] == BOTH_REPORT
            and doc["split_comparison_sha256"] == COMPARISON, "Incorrect clock-assist evidence")
    return doc


def evidence():
    return _fixture()["main"]


def both_evidence():
    return _fixture()["both"]


def verify_evidence(report_path, both_path=None):
    if both_path is None:
        default = HERE.parent/(TARGET_NAME+"_RESULTS")/"collect_817838"/"study_report.json"
        both_path = os.environ.get("PAM4_BOTH_REPORT", default)
    main = json.loads(sealed(report_path, CONTROL_REPORT))
    both = json.loads(sealed(both_path, BOTH_REPORT))
    split, pins = _parent()
    checked(main["status"] == both["status"] == "complete" and main["completed_cases"] == 48
            and both["completed_cases"] == 72 and main["accepted_arrays"] == {"A":"833681"}
            and both["accepted_arrays"] == {"A":"817838"}, "Incomplete native controls")
    for f, h in product(range(8), range(3)):
        j, k = 6*f+h, 9*f+6+h
        m, b = main["cases"][j], both["cases"][k]
        checked(m["design"] == split.case_spec(j) and m["design"]["study_mode"] == "MAIN_ONLY"
                and m["state"] == b["state"] == "measured" and b["design"] == split._parent()[0].case_spec(k)
                and m["control_case_index"] == k and b["design"]["study_mode"] == "BOTH"
                and m["portable_sha256"] == pins[str(j)] and m["control_phase_sha256"] == b["phase_sha256"]
                and m["control_measurements_sha256"] == b["measurements_sha256"]
                and m["control_sha256"] == b["portable_sha256"], "Wrong native clock-assist pairing")
        for c, idx, records in ((m, j, evidence()), (b, k, both_evidence())):
            entry = records[str(idx)]
            checked(all(c[key] == entry[key] for key in ("portable_sha256","measurements_sha256","phase_sha256"))
                    and entry["slots"] == split.evidence()[str(k)]["slots"], "Invalid capture data")
    return evidence()


@lru_cache(maxsize=1)
def prior_input_hashes():
    inventory = json.loads(sealed(HERE/"prior_pins.json", INVENTORY_SHA))
    result = {h for record in inventory.values() for h in record["portable_sha256"]}
    split, pins = _parent()
    checked(inventory[SPLIT_NAME]["authorization_sha256"] == SPLIT_AUTH
            and set(inventory[SPLIT_NAME]["portable_sha256"]) == set(pins.values())
            and len(result) == PRIOR_INPUT_COUNT and split.prior_input_hashes() <= result,
            "Incomplete input inventory")
    return frozenset(result)


def case_ids():
    return CASE_IDS


def case_spec(index):
    checked(type(index) is int and index in CASE_IDS, "Unknown MAIN assist case")
    group, h = divmod(index, 3)
    family, mode_index = divmod(group, 2)
    mode = MODES[mode_index]
    j, k = 6*family+h, 9*family+6+h
    split, _ = _parent()
    base = split.case_spec(j)
    checked(base["study_mode"] == "MAIN_ONLY" and base["stimulus"] == STIMULI[h]
            and base["control_case_index"] == k, "Unmatched main control")
    return dict(base, index=index, group_index=group, hardware_group=base["hardware_group"]+"_"+mode,
                study_mode=mode, control_case_index=j, control_local_index=j, control_global_index=j,
                control_hardware_group=base["hardware_group"], both_control_case_index=k,
                assist_parked=(mode == "PARKED"), assist_advance_ps=6 if mode == "EARLY_OFF" else 0)


@lru_cache(maxsize=24)
def _control(index):
    checked(type(index) is int and index in range(48) and index%6 < 3, "Invalid MAIN_ONLY control")
    split, pins = _parent()
    data, meta = split.build(index)
    pin = sha256(data).hexdigest()
    checked(pin == meta["portable_sha256"] == pins[str(index)] == evidence()[str(index)]["portable_sha256"]
            and meta["diagnostic"]["case"] == split.case_spec(index), "Wrong measured physical input")
    return data, meta, pin


def command_points(slots, mode):
    checked(mode in MODES, "Unknown clock assist mode")
    return _parent()[0].command_points(slots, "MAIN_ONLY")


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
        if mode == "EARLY_OFF":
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
            if mode == "PARKED":
                value = "0.9" if i else "0"
                sources.append(f"V{assist} ({assist} 0) vsource dc={value}")
            else:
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

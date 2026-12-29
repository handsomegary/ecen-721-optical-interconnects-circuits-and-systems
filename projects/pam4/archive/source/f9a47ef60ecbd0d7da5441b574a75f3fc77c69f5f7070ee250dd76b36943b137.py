"""Generate matched CML load-peaking and secondary track-window trials on the native RC8 controls."""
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
STAGE = {"PAM4_TI112_SETTLING_ACCT2_TT_20261202": "A", "PAM4_TI112_SECONDARY_TIMING_ACCT2_TT_20261202": "B"}[HERE.name]
ACCOUNT = "second"
CONTROL_TAU_PS = 8
RC_NAME = "PAM4_TI112_RC_DEGEN_TT_20261128"
RC_MANIFEST = "337800b3ee139453361524b910ca69872cb9e2a6464712303ac12de240712d63"
RC_AUTH = "9724d7ed1c76db656470a93374bb0c8452ffa61525e8796447bd6b0f7c8dc3e8"
INVENTORY_SHA = "7e62873fa11530f87b99fe7dd7ee5726ddbd0659a6378875ccb899684071b059"
STIMULI = ("plateau", "alternate", "multilevel")
PEAKING = {"L1ps": 1, "L3ps": 3, "L6ps": 6}
OPENINGS = {"OPEN8ps": 8, "OPEN24ps": 24, "OPEN40ps": 40}
MODES = tuple(PEAKING) if STAGE == "A" else tuple(OPENINGS)
GROUPS = tuple(product((125, 250), (4, 6), (2.5, 5), MODES))
CASE_IDS = tuple(range(len(GROUPS) * len(STIMULI)))
HISTORICAL = ("RC_DEGEN_TT_20261128", "PRIMARY_DUMMY_TT_20261129", "DIFF_SHUNT_TT_20261129",
              "CML_INPUT_ISOLATION_TT_20261129", "PRIMARY_PHASE_TT_20261129", "PRIMARY_EDGE_TT_20261129",
              "TRANSFER_ACCT1_TT_20261201", "TRANSFER_ACCT2_TT_20261201",
              "APERTURE_ACCT1_TT_20261201", "APERTURE_ACCT2_TT_20261201")


@lru_cache(maxsize=1)
def _parent():
    directory = Path(os.environ.get("PAM4_RC_PACKAGE", HERE.parent / RC_NAME)).resolve(strict=True)
    raw = (directory / "SHA256SUMS.txt").read_bytes()
    if sha256(raw).hexdigest() != RC_MANIFEST:
        raise ValueError("Wrong measured RC-control package")
    for line in raw.decode("ascii").splitlines():
        pin, name = line.split("  ", 1)
        if Path(name).name != name or sha256((directory / name).read_bytes()).hexdigest() != pin:
            raise ValueError("Changed native RC dependency: " + name)
    auth = (directory / "AUTHORIZATION.json").read_bytes()
    if sha256(auth).hexdigest() != RC_AUTH:
        raise ValueError("Wrong native RC authorization")
    spec = spec_from_file_location("_ti112_study_rc", directory / "rc_design.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, json.loads(auth)["portable_sha256"]


@lru_cache(maxsize=1)
def prior_input_hashes():
    parent, pins = _parent()
    raw = (HERE / "prior_pins.json").read_bytes()
    if sha256(raw).hexdigest() != INVENTORY_SHA:
        raise ValueError("Wrong previous physical-input inventory")
    records = json.loads(raw)
    if set(records) != {"PAM4_TI112_" + tail for tail in HISTORICAL}:
        raise ValueError("Missing historical campaign")
    if records[RC_NAME]["case_sha256_in_index_order"] != [pins[str(i)] for i in range(72)]:
        raise ValueError("Native RC control pin mismatch")
    result = set(parent.prior_input_hashes())
    for record in records.values():
        values = record["case_sha256_in_index_order"]
        if (len(set(values)) != 72 or len(values) != 72
                or not all(re.fullmatch(r"[0-9a-f]{64}", value) for value in values)):
            raise ValueError("Invalid physical-input SHA list")
        result.update(values)
    if len(result) != 1455:
        raise ValueError("Incomplete historical input coverage")
    return frozenset(result)


def case_ids():
    return CASE_IDS


def case_spec(index):
    if type(index) is not int or index not in CASE_IDS:
        raise ValueError("Unknown study case")
    group, h = divmod(index, 3)
    resistance, cells, hold, mode = GROUPS[group]
    parent, _ = _parent()
    j = 3 * parent.GROUPS.index((resistance, cells, hold, CONTROL_TAU_PS)) + h
    original = parent.case_spec(j)
    if (original["stage"], original["stimulus"], original["primary_tg_parallel"], original["diagnostic_only"],
            original["load_per_cell_ohm"], original["source_ohm"]) != ("A", STIMULI[h], 3, False, 1100, 1):
        raise ValueError("Incompatible baseline hardware or history")
    # Use the actual printed physical per-side resistance, including its output precision.
    load = float(format(original["load_per_cell_ohm"] / cells, "g"))
    return dict(original, index=index, group_index=group, hardware_group=original["hardware_group"] + "_" + mode,
                diagnostic_only=(STAGE == "A"), study_stage=STAGE, study_account=ACCOUNT, study_mode=mode,
                peaking_tau_ps=PEAKING.get(mode, 0), load_inductance_pH=load*PEAKING.get(mode, 0),
                secondary_open_delay_ps=OPENINGS.get(mode, 0), control_case_index=j, control_global_index=j,
                control_local_index=j, control_stage="A", control_hardware_group=original["hardware_group"])


@lru_cache(maxsize=24)
def _control(index):
    parent, pins = _parent()
    original, meta = parent.build(index)
    pin = sha256(original).hexdigest()
    if (pin != pins[str(index)] or pin != meta["portable_sha256"]
            or meta["diagnostic"]["case"] != parent.case_spec(index)):
        raise ValueError("Regenerated baseline differs from its measured physical input")
    return original, meta, pin


@lru_cache(maxsize=1)
def _clock_library():
    path = Path(os.environ.get("PAM4_TI112_PACKAGE", HERE.parent/"PAM4_TI112_FRONTEND_FIX_TT_20261126"))
    source = path/"ti_design.py"
    if sha256(source.read_bytes()).hexdigest() != "35b13110d5bee6b24b71fb5ba0ae31c48d9e95524bdd591a13f1088e5cfcf705":
        raise ValueError("Changed 112 GS/s waveform renderer")
    spec = spec_from_file_location("_settling_clock_library", source)
    native = module_from_spec(spec)
    spec.loader.exec_module(native)
    return native


def _peak(data, case):
    if b"LTIpeak" in data or b"ti_pk_" in data:
        raise ValueError("Existing peaking network")
    resistance = format(case["load_per_cell_ohm"]/case["parallel_cells"], "g")
    inductance = float(resistance)*PEAKING[case["study_mode"]]
    if inductance != case["load_inductance_pH"]:
        raise ValueError("Different commanded inductance")
    expected = set(product(range(8), "pn"))

    def insert(match):
        bank, side = int(match[1]), match[2].decode()
        other = "p" if side == "n" else "n"
        output = f"in{other}" if bank == 0 else f"ti_buf{other}{bank}"
        old = f"RTIload{bank}{side} (vdd {output}) resistor r={resistance}"
        if (bank, side) not in expected or match[0] != old.encode("ascii"):
            raise ValueError("Unknown, repeated or altered CML load")
        expected.remove((bank, side))
        node = f"ti_pk_{side}{bank}"
        inductor = f"LTIpeak{bank}{side} (vdd {node}) inductor l={inductance:.12g}e-12"
        return (inductor + "\n" + old.replace("(vdd ", "("+node+" ")).encode("ascii")

    result = re.sub(rb"^RTIload([0-7])([pn]) [^\r\n]+$", insert, data, flags=re.M)
    if expected:
        raise ValueError("Missing native load")
    return result


NATIVE_CLOCK = re.compile(
    rb"^(V_(?:low)?trackb?|Vti_t[ml]b?_[0-9]+) \([^\r\n)]+\) vsource type=(?:pulse [^\r\n]+|pwl wave=\[[^]]+\])$",
    re.M)


def _native_pulse(kind, inverse, frame):
    # These four exact pulses drive the active SAR. Their initially high true phase
    # opened in frame -1. Replace them with clipped PWL when the new open is after zero.
    node = ("lowtrack" if kind == "l" else "track") + ("b" if inverse else "")
    delay, width = (54.5e-12, 513e-12) if kind == "l" else (64.5e-12, 503e-12)
    levels = "val0=0 val1=0.9" if inverse else "val0=0.9 val1=0"
    source = (f"V_{node} ({node} 0) vsource type=pulse {levels} delay={delay} rise=1e-12 fall=1e-12 "
              f"width={width} period={frame}")
    # Use the same operation order as the original renderer's track_open().
    opened = delay + 1e-12 + width + 1e-12/2 - frame
    return node, opened, source.encode("ascii")


@lru_cache(maxsize=3)
def _clock_changes(shift, stop, period, main_close, low_close):
    native = _clock_library()
    if (shift not in OPENINGS.values() or period != native.FRAME or native.EDGE != 1e-12
            or (main_close, low_close) != (65e-12, 55e-12) or not math.isfinite(stop)):
        raise ValueError("Unexpected native aperture or delay")
    changes = {}
    for kind, close in (("m",main_close), ("l",low_close)):
        for lane, inverse in product(range(64), (False, True)):
            node0, opened, base_pulse = _native_pulse(kind, inverse, period)
            node = node0 if lane == 0 else f"ti_t{kind}{'b' if inverse else ''}_{lane}"
            name = ("V_" if lane == 0 else "V") + node

            def render(offset):
                points = native.clock_points(opened + lane*native.UI + offset, close-(opened+offset), period, stop)
                if inverse:
                    points = [(t,.9-v) for t,v in points]
                return native._pwl(name, node, points).encode("ascii")

            changes[name.encode("ascii")] = (base_pulse if lane == 0 else render(0.), render(shift*1e-12))
    return changes


def _delay_open(data, wave, case):
    changes = _clock_changes(case["secondary_open_delay_ps"], wave["stop_s"], wave["period_s"],
                             wave["main_track_close_s"], wave["low_track_close_s"])
    remaining = set(changes)

    def replace(match):
        name = match[1]
        if name not in remaining or match[0] != changes[name][0]:
            raise ValueError("Original secondary clock source differs or repeats: " + name.decode("ascii"))
        remaining.remove(name)
        return changes[name][1]

    result = NATIVE_CLOCK.sub(replace, data)
    if remaining:
        raise ValueError("Incomplete native secondary clock source set")
    return result


def build(index):
    case = case_spec(index)
    base, ctrl, control_pin = _control(case["control_case_index"])
    meta = deepcopy(ctrl)
    d, wave = meta["diagnostic"], meta["wave"]
    if (d["active_bank"] != 0 or d["active_branch"] != 0 or d["handoff_pair"] != ["inp", "inn"]
            or wave["dac_pair"] != ["mp", "mn"] or wave["low_pair"] != ["lp", "ln"]):
        raise ValueError("Unrecognized selected SAR or measured pair polarity")
    data = _peak(base, case) if STAGE == "A" else _delay_open(base, wave, case)
    pin = sha256(data).hexdigest()
    if pin in prior_input_hashes():
        raise ValueError("Duplicate physical input")
    main_open = _native_pulse("m", False, wave["period_s"])[1]
    low_open = _native_pulse("l", False, wave["period_s"])[1]
    shift = case["secondary_open_delay_ps"] * 1e-12
    d.update(case=case, control_sha256=control_pin, study_stage=STAGE, study_account=ACCOUNT,
             study_mode=case["study_mode"], cml_output_pair=list(d["handoff_pair"]),
             secondary_main_pair=list(wave["dac_pair"]), secondary_low_pair=list(wave["low_pair"]),
             secondary_main_open_s=main_open+shift, secondary_low_open_s=low_open+shift)
    meta["portable_sha256"] = pin
    return data, meta

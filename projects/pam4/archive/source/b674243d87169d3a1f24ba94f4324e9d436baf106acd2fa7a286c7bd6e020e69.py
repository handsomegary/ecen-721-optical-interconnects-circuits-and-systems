"""Generate matched primary sampler timing trials from the sealed 793925 controls."""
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
PRIMARY_NAME = "PAM4_TI112_PRIMARY_TRACK_TT_20261128"
PRIMARY_MANIFEST = "cd0f3b5cbb90da8d7cb49a4c7e186b11162c81ae64f865d88f3b8c5973cd717a"
PRIMARY_AUTH = "dfe88052e2c9899390733f8b040ceef9d3f12d3d5ff850dca0831fdd35c1b70b"
PRIOR_INVENTORY = "1c79714eab7413086d143e0bdd0d5260d3fa1a423a25e2bfb90d48eedfd2764b"
STIMULI = ("plateau", "alternate", "multilevel")
# Each trial commands (phase shift, full-scale falling-edge duration) in ps.
TIMINGS = ((-2.0, 1.0), (0.375, 1.0), (2.0, 1.0))
GROUPS = tuple(product((6, 10), (2, 4), (2.5, 5), TIMINGS))
CASE_IDS = tuple(range(72))
UI = 1 / 112e9
BANK = 8 * UI
APERTURE = 38e-12
OPEN_SLEW = 1e-12
CLOCK = re.compile(rb"^V(ti_phi1(b?)_([0-7])) \(\1 0\) vsource type=pwl wave=\[[^\[\]]+\]$", re.M)


@lru_cache(maxsize=1)
def _parent():
    path = Path(os.environ.get("PAM4_PRIMARY_PACKAGE", HERE.parent / PRIMARY_NAME)).resolve(strict=True)
    manifest = (path / "SHA256SUMS.txt").read_bytes()
    if sha256(manifest).hexdigest() != PRIMARY_MANIFEST:
        raise ValueError("Unexpected primary tracking package")
    for line in manifest.decode("ascii").splitlines():
        pin, name = line.split("  ", 1)
        if Path(name).name != name or sha256((path / name).read_bytes()).hexdigest() != pin:
            raise ValueError("Changed sealed primary dependency: " + name)
    auth = (path / "AUTHORIZATION.json").read_bytes()
    if sha256(auth).hexdigest() != PRIMARY_AUTH:
        raise ValueError("Unexpected primary tracking authorization")
    spec = spec_from_file_location("_acquisition_primary_design", path / "primary_design.py")
    parent = module_from_spec(spec)
    spec.loader.exec_module(parent)
    return parent, json.loads(auth)["portable_sha256"]


@lru_cache(maxsize=1)
def prior_input_hashes():
    parent, primary_pins = _parent()
    raw = (HERE / "prior_pins.json").read_bytes()
    if sha256(raw).hexdigest() != PRIOR_INVENTORY:
        raise ValueError("Changed prior portable input inventory")
    extra = json.loads(raw)
    if set(extra) != {"rc", "dummy", "shunt", "isolation"}:
        raise ValueError("Incomplete companion inventory")
    prior = parent.prior_input_hashes().union(primary_pins.values())
    for campaign in extra.values():
        pins = campaign["case_sha256_in_index_order"]
        if len(pins) != 72 or any(re.fullmatch("[0-9a-f]{64}", pin) is None for pin in pins):
            raise ValueError("Invalid previous campaign pins")
        prior = prior.union(pins)
    if len(prior) != 1023:
        raise ValueError("Incomplete prior input coverage")
    return frozenset(prior)


def case_ids():
    return CASE_IDS


def case_spec(index):
    if type(index) is not int or index not in CASE_IDS:
        raise ValueError("Unknown primary timing case")
    group, history = divmod(index, len(STIMULI))
    cells, p_count, cap, (shift, slew) = GROUPS[group]
    parent, _ = _parent()
    control = len(STIMULI) * parent.GROUPS.index((cells, p_count, cap)) + history
    base = parent.case_spec(control)
    if (base["primary_nmos_parallel"], base["load_per_cell_ohm"], base["degeneration_ohm"],
            base["source_ohm"], base["stage"], base["stimulus"]) != (2, 1100, 300, 1, "A", STIMULI[history]):
        raise ValueError("Unexpected primary control hardware or stimulus")
    label = f"_phase{shift:g}ps_fall{slew:g}ps".replace(".", "p").replace("-", "minus")
    return dict(base, index=index, group_index=group, hardware_group=base["hardware_group"] + label,
                primary_phase_shift_ps=shift, primary_turnoff_slew_ps=slew, timing_sensitivity_only=abs(shift) > .5,
                control_case_index=control, control_global_index=control, control_local_index=control,
                control_hardware_group=base["hardware_group"], control_stage=base["stage"])


@lru_cache(maxsize=24)
def _control(index):
    parent, pins = _parent()
    data, meta = parent.build(index)
    pin = sha256(data).hexdigest()
    if (pin != pins[str(index)] or pin != meta["portable_sha256"]
            or meta["diagnostic"]["case"] != parent.case_spec(index)):
        raise ValueError("Physical input differs from its sealed 793925 control")
    return data, meta, pin


@lru_cache(maxsize=128)
def _clock_block(bank, complementary, shift_ps, slew_ps, stop):
    """Render a full primary clock including the true voltage at the simulation start."""
    opened = APERTURE - BANK / 2 + bank * UI + shift_ps * 1e-12
    fall_slew = slew_ps * 1e-12
    events = []
    for cycle in range(-2, math.ceil(stop / BANK) + 2):
        rise = cycle * BANK + opened
        fall = rise + BANK / 2
        events.extend(((rise - OPEN_SLEW / 2, 0.), (rise + OPEN_SLEW / 2, .9),
                       (fall - fall_slew / 2, .9), (fall + fall_slew / 2, 0.)))
    first = next(i for i, (t, _) in enumerate(events) if t > 0)
    last = next(i for i, (t, _) in enumerate(events) if t >= stop)
    t0, v0 = events[first - 1]
    t1, v1 = events[first]
    points = [(0., v0 + (v1 - v0) * (-t0) / (t1 - t0)), *events[first:last + 1]]
    if complementary:
        points = [(t, .9 - v) for t, v in points]
    pairs = [f"{t:.16g} {v:.16g}" for t, v in points]
    continuation = " " + chr(92) + "\n  "
    wave = continuation.join(" ".join(pairs[i:i + 16]) for i in range(0, len(pairs), 16))
    node = f"ti_phi1{'b' if complementary else ''}_{bank}"
    return f"V{node} ({node} 0) vsource type=pwl wave=[{wave}]".encode("ascii")


def _set_clocks(data, shift, slew, stop):
    if (shift, slew) not in TIMINGS or not (math.isfinite(stop) and stop > 64 * UI):
        raise ValueError("Invalid primary timing prescription")
    remaining = set(product(range(8), (False, True)))

    def replace(match):
        bank, complementary = int(match[3]), bool(match[2])
        key = bank, complementary
        if key not in remaining or match[0] != _clock_block(bank, complementary, 0., 1., stop):
            raise ValueError("Missing, repeated or altered baseline primary clock")
        remaining.remove(key)
        return _clock_block(bank, complementary, shift, slew, stop)

    changed = CLOCK.sub(replace, data)
    if remaining:
        raise ValueError("Incomplete primary clock source inventory")
    return changed


def build(index):
    case = case_spec(index)
    original, old_meta, control_pin = _control(case["control_case_index"])
    shift, slew = case["primary_phase_shift_ps"], case["primary_turnoff_slew_ps"]
    portable = _set_clocks(original, shift, slew, old_meta["wave"]["stop_s"])
    pin = sha256(portable).hexdigest()
    if pin in prior_input_hashes():
        raise ValueError("Duplicate of a previously admitted physical input")
    meta = deepcopy(old_meta)
    meta["portable_sha256"] = pin
    # Keep aperture_s at the original symbol centers for absolute formal scoring.
    meta["diagnostic"].update(case=case, control_sha256=control_pin, primary_phase_shift_ps=shift,
                              primary_turnoff_slew_ps=slew, timing_sensitivity_only=case["timing_sensitivity_only"])
    return portable, meta

"""Add one passive differential bypass capacitor to each CML degeneration resistor."""
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from itertools import product
import json
import os
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent
GRID_NAME = "PAM4_TI112_LONG_TT_20261127"
GRID_MANIFEST = "0ceee3a635324f0ef2efac96b8a351a858ee5ef76a81239fedf094094a697701"
GRID_AUTH = "2c384454fb0489c3a4d93ae7cbc2ddf36f911c4c8c36184a5cb44b9d36c4c2b7"
INVENTORY_SHA = "1c019acb856dde4e9636dfc3a84f474e0140da5a6f6cb662ccf2e378abc6878c"
GROUPS = tuple(product((125, 250), (4, 6), (2.5, 5), (4, 8, 16)))
STIMULI = ("plateau", "alternate", "multilevel")
CASE_IDS = tuple(range(len(GROUPS) * len(STIMULI)))
RESISTORS = re.compile(rb"^RTIdeg(\d+)_(\d+) \(([^()\r\n]+)\) resistor r=(\d+)$", re.M)


@lru_cache(maxsize=1)
def _grid():
    path = Path(os.environ.get("PAM4_GRID_PACKAGE", HERE.parent / GRID_NAME)).resolve(strict=True)
    manifest = (path / "SHA256SUMS.txt").read_bytes()
    if sha256(manifest).hexdigest() != GRID_MANIFEST:
        raise ValueError("Unexpected first-account full-grid package")
    for row in manifest.decode("ascii").splitlines():
        pin, name = row.split("  ", 1)
        if Path(name).name != name or sha256((path / name).read_bytes()).hexdigest() != pin:
            raise ValueError("Changed grid dependency: " + name)
    auth = (path / "AUTHORIZATION.json").read_bytes()
    if sha256(auth).hexdigest() != GRID_AUTH:
        raise ValueError("Unexpected grid authorization")
    spec = spec_from_file_location("_rc_grid_design", path / "grid_design.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, json.loads(auth)["portable_sha256"]


@lru_cache(maxsize=1)
def prior_input_hashes():
    grid, pins = _grid()
    data = (HERE / "prior_pins.json").read_bytes()
    if sha256(data).hexdigest() != INVENTORY_SHA:
        raise ValueError("Changed historical input inventory")
    previous = set(grid.prior_input_hashes())
    previous.update(pins.values())
    for entry in json.loads(data).values():
        previous.update(entry["case_sha256_in_index_order"])
    if len(previous) != 735:
        raise ValueError("Incomplete historical input inventory")
    return frozenset(previous)


def case_ids():
    return CASE_IDS


def case_spec(index):
    if type(index) is not int or index not in CASE_IDS:
        raise ValueError("Unknown bypass case")
    group, history = divmod(index, len(STIMULI))
    resistance, cells, hold, tau = GROUPS[group]
    grid, _ = _grid()
    control = len(STIMULI) * grid.GROUPS_A.index((1100, resistance, cells, 3, hold)) + history
    original = grid.case_spec(control)
    if original["stage"] != "A" or original["stimulus"] != STIMULI[history]:
        raise ValueError("Unexpected full-load grid control")
    return dict(original, index=index, group_index=group,
                hardware_group=original["hardware_group"] + f"_RC{tau}ps",
                bypass_tau_ps=tau, bypass_fF=1000*tau // resistance,
                control_case_index=control, control_global_index=control, control_local_index=control,
                control_stage=original["stage"], control_hardware_group=original["hardware_group"])


@lru_cache(maxsize=24)
def _control(control):
    grid, pins = _grid()
    base, meta = grid.build(control)
    pin = sha256(base).hexdigest()
    if (pin != pins[str(control)] or pin != meta["portable_sha256"]
            or meta["diagnostic"]["case"] != grid.case_spec(control)):
        raise ValueError("Mismatch in sealed physical control")
    return base, meta, pin


def _bypass(data, case):
    resistance, cells = case["degeneration_ohm"], case["parallel_cells"]
    capacitance = case["bypass_fF"]
    if resistance*capacitance != 1000*case["bypass_tau_ps"]:
        raise ValueError("Invalid RC time constant")
    if b"CTIdegB" in data:
        raise ValueError("Bypass already present")
    expected = set(product(range(8), range(cells)))

    def insert(m):
        bank, cell = int(m[1]), int(m[2])
        pins = f"ti_emitp{bank}_{cell} ti_emitn{bank}_{cell}".encode("ascii")
        if (bank,cell) not in expected or m[3] != pins or int(m[4]) != resistance:
            raise ValueError("Unexpected CML source-to-source resistor")
        expected.remove((bank, cell))
        capacitor = f"CTIdegB{bank}_{cell} ({pins.decode('ascii')}) capacitor c={capacitance}e-15"
        return m[0] + b"\n" + capacitor.encode("ascii")

    changed = RESISTORS.sub(insert, data)
    if expected:
        raise ValueError("Incomplete CML resistor inventory")
    return changed


def build(index):
    case = case_spec(index)
    base, control_meta, control_sha = _control(case["control_case_index"])
    changed = _bypass(base, case)
    checksum = sha256(changed).hexdigest()
    if checksum in prior_input_hashes():
        raise ValueError("Duplicate of a previously admitted physical input")
    meta = deepcopy(control_meta)
    meta["portable_sha256"] = checksum
    meta["diagnostic"].update(case=case, control_sha256=control_sha)
    meta["diagnostic"]["cml"].update(bypass_fF=case["bypass_fF"], bypass_tau_ps=case["bypass_tau_ps"])
    return changed, meta

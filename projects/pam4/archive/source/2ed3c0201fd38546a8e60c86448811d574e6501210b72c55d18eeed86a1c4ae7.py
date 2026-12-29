"""Split each existing bank output into even and odd four-way secondary branches."""
from copy import deepcopy
from decimal import Decimal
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
OTHER_INVENTORY = "393ce9db73fd867fa7883d59878e0f0f98e0b3a0e1d546d47115a6145e33732b"
STIMULI = ("plateau", "alternate", "multilevel")
GROUPS = tuple(product((1060, 1100, 1140), (4, 6), (2, 3), (2.5, 7.5)))
CASE_IDS = tuple(range(72))
ODD_PROBES = ("ti_odd0p", "ti_odd0n")
CARDS = re.compile(rb"^(RTIload[0-7][pn]|MTIin[0-7][pn]_[0-9]+|XTIproxy[0-9]+[pn]) ([^\r\n]+)$", re.M)


@lru_cache(maxsize=1)
def _grid():
    default = os.environ.get("PAM4_GRID_PACKAGE", HERE.parent / GRID_NAME)
    package = Path(os.environ.get("PAM4_GRID1_PACKAGE", default)).resolve(strict=True)
    raw = (package / "SHA256SUMS.txt").read_bytes()
    if sha256(raw).hexdigest() != GRID_MANIFEST:
        raise ValueError("Wrong first-account full-grid package")
    for line in raw.decode("ascii").splitlines():
        pin, name = line.split("  ", 1)
        if Path(name).name != name or sha256((package / name).read_bytes()).hexdigest() != pin:
            raise ValueError("Changed full-grid dependency: " + name)
    auth = (package / "AUTHORIZATION.json").read_bytes()
    if sha256(auth).hexdigest() != GRID_AUTH:
        raise ValueError("Wrong first-account grid authorization")
    spec = spec_from_file_location("_fanout_grid", package / "grid_design.py")
    grid = module_from_spec(spec)
    spec.loader.exec_module(grid)
    return grid, json.loads(auth)["portable_sha256"]


@lru_cache(maxsize=1)
def prior_input_hashes():
    grid, grid_pins = _grid()
    raw = (HERE / "prior_pins.json").read_bytes()
    if sha256(raw).hexdigest() != OTHER_INVENTORY:
        raise ValueError("Wrong second-account input inventory")
    prior = set(grid.prior_input_hashes())
    prior.update(grid_pins.values())
    for record in json.loads(raw).values():
        prior.update(record["case_sha256_in_index_order"])
    if len(prior) != 591:
        raise ValueError("Incomplete historical input inventory")
    return frozenset(prior)


def case_ids():
    return CASE_IDS


def case_spec(index):
    if type(index) is not int or index not in CASE_IDS:
        raise ValueError("Unknown fanout case")
    group, h = divmod(index, 3)
    load, cells, tg, cap = GROUPS[group]
    grid, _ = _grid()
    control_index = 3 * grid.GROUPS.index((load, 250, cells, tg, cap)) + h
    control = grid.case_spec(control_index)
    return dict(index=index, group_index=group, stage="A", hardware_group=control["hardware_group"]+"_SPLIT",
                stimulus=STIMULI[h], source_ohm=1, hold_fF=cap, load_per_cell_ohm=load,
                degeneration_ohm=250, parallel_cells=cells, primary_tg_parallel=tg, diagnostic_only=False,
                control_case_index=control_index, control_local_index=control_index % 108,
                control_stage=control["stage"], control_hardware_group=control["hardware_group"],
                output_groups_per_bank=2, branches_per_output=4, cells_per_output=cells//2)


def _split_outputs(data, case):
    """Rewire only drains and secondary input ports. Split each original load equally."""
    cells = case["parallel_cells"]
    parent_resistance = format(case["load_per_cell_ohm"] / cells, "g")
    # Preserve the parent generator's emitted conductance even when a resistor was rounded.
    branch_resistance = format(2 * Decimal(parent_resistance), "f")
    connections = {}
    for g in range(8):
        for side, other in (("p","n"),("n","p")):
            out = "in"+other if g == 0 else f"ti_buf{other}{g}"
            odd = f"ti_odd{g}{other}"
            load = f"RTIload{g}{side}"
            old = f"(vdd {out}) resistor r={parent_resistance}"
            new = f"(vdd {out}) resistor r={branch_resistance}\nRTIoddload{g}{side} (vdd {odd}) resistor r={branch_resistance}"
            connections[load] = (old, new, False)
            for i in range(cells):
                drain = odd if i >= cells//2 else out
                tail = f" ti_h1{side}{g} ti_emit{side}{g}_{i} 0) "
                connections[f"MTIin{g}{side}_{i}"] = ("("+out+tail, "("+drain+tail, True)
            for branch in range(8):
                lane = 8*branch + g
                if lane == 0:
                    continue
                ports = f" ti_tm_{lane} ti_tmb_{lane} ti_tl_{lane} ti_tlb_{lane} vdd rcm) TIProxy"
                target = odd if branch % 2 else out
                connections[f"XTIproxy{lane}{other}"] = ("("+out+ports, "("+target+ports, False)
    if b"ti_odd" in data or b"RTIoddload" in data:
        raise ValueError("Split nodes already exist")

    def rewrite(match):
        name, body = (part.decode("ascii") for part in match.groups())
        if name not in connections:
            raise ValueError("Unknown or repeated output card: " + name)
        old, new, has_device = connections.pop(name)
        if not body.startswith(old) or bool(body[len(old):]) != has_device:
            raise ValueError("Changed original output connection: " + name)
        return (name + " " + new + body[len(old):]).encode("ascii")

    split = CARDS.sub(rewrite, data)
    if connections:
        raise ValueError("Incomplete bank outputs or proxy inputs")
    probe_list = " ".join(ODD_PROBES).encode("ascii")
    split, n = re.subn(rb"^save [^\r\n]+$", lambda m: m[0] + b" " + probe_list, split, flags=re.M)
    if n != 1:
        raise ValueError("No unique original save list")
    return split, float(branch_resistance)


def build(index):
    case = case_spec(index)
    grid, pins = _grid()
    base, original_meta = grid.build(case["control_case_index"])
    control_sha = sha256(base).hexdigest()
    if control_sha != pins[str(case["control_case_index"])] or control_sha != original_meta["portable_sha256"]:
        raise ValueError("First-account measured control input changed")
    data, resistance = _split_outputs(base, case)
    value = sha256(data).hexdigest()
    if value in prior_input_hashes():
        raise ValueError("Duplicate of an existing physical input")
    meta = deepcopy(original_meta)
    meta["portable_sha256"] = value
    diagnostic = meta["diagnostic"]
    diagnostic.update(case=case, control_sha256=control_sha, odd_handoff_pair=list(ODD_PROBES))
    diagnostic["cml"].update(load_per_output_ohm=resistance, pairs_per_output=case["cells_per_output"],
                             output_groups_per_bank=2)
    meta["wave"]["saved_signals"].extend(ODD_PROBES)
    return data, meta

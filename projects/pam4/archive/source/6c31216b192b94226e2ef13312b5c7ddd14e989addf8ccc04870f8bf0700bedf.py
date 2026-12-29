"""First-stage N2/P3, full-load second-account TT controls for CML drive and degeneration."""
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from itertools import product
import json
import os
from pathlib import Path


HERE = Path(__file__).resolve().parent
SKEW_NAME = "PAM4_TI112_SAMPLER_BALANCE_TT_20261127"
SKEW_MANIFEST = "970048658ad44477d93101295c5f25eaa7459e1e38fee7d8764fa722f4cbfe0b"
STIMULI = ("plateau", "alternate", "multilevel")
GROUPS = tuple(product((6, 8, 10), (300, 350, 400, 450), (2.5, 5)))
CASE_IDS = tuple(range(len(GROUPS) * len(STIMULI)))


@lru_cache(maxsize=1)
def _sealed_parent():
    path = Path(os.environ.get("PAM4_SKEW_PACKAGE", HERE.parent / SKEW_NAME)).resolve(strict=True)
    raw = (path / "SHA256SUMS.txt").read_bytes()
    if sha256(raw).hexdigest() != SKEW_MANIFEST:
        raise ValueError("Unexpected sampler-balance manifest")
    for line in raw.decode("ascii").splitlines():
        pin, name = line.split("  ", 1)
        if Path(name).name != name or sha256((path / name).read_bytes()).hexdigest() != pin:
            raise ValueError("Changed sampler-balance package member: " + name)
    module_spec = spec_from_file_location("_drive_degen_skew_design", path / "skew_design.py")
    module = module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    pins = json.loads((path / "AUTHORIZATION.json").read_bytes())["portable_sha256"]
    if set(pins) != {str(i) for i in module.case_ids()} or len(set(pins.values())) != 216:
        raise ValueError("Incomplete sampler-balance input inventory")
    return module, pins


@lru_cache(maxsize=1)
def prior_input_hashes():
    skew, pins = _sealed_parent()
    combined = frozenset(skew.prior_input_hashes()).union(pins.values())
    if len(combined) != 519:
        raise ValueError("Historical input inventories do not match")
    return combined


def case_ids():
    return CASE_IDS


def case_spec(index):
    if type(index) is not int or index not in CASE_IDS:
        raise ValueError("Unknown CML drive/degeneration case")
    group, history = divmod(index, len(STIMULI))
    cells, degeneration, cap = GROUPS[group]
    # 790932 local cases 99..104 (global 207..212) are the measured
    # N2/P3, X6, D250 controls at these two capacitors and three histories.
    control_local = (99 if cap == 2.5 else 102) + history
    name = f"L1100_D{degeneration}_X{cells}_N2P3_C{cap:g}".replace(".", "p")
    return dict(index=index, stage="A", group_index=group, hardware_group=name,
                stimulus=STIMULI[history], source_ohm=1, hold_fF=cap,
                load_per_cell_ohm=1100, degeneration_ohm=degeneration, parallel_cells=cells,
                primary_nmos_parallel=2, primary_pmos_parallel=3, diagnostic_only=False,
                control_case_index=108 + control_local, control_local_index=control_local)


def _render_frontend(skew, wave, settings):
    grid = skew.grid1_design()
    frontend = grid.drive_design().parent_design()
    base, _, original = frontend.parents()
    # Render full CML cells (input pair, both tails, degeneration) using the
    # validated frontend generator. Share the primary switch implementation
    # with the N2/P3 control so its geometry and diffusion remain identical.
    block = frontend._front_end(base, original, wave, settings).encode("ascii")
    return skew._remove_one_replica(grid._parallel_gates(block, 3), "N", 3)


@lru_cache(maxsize=6)
def _control(index):
    skew, pins = _sealed_parent()
    baseline, meta = skew.build(index)
    checksum = sha256(baseline).hexdigest()
    settings = meta["diagnostic"]["case"]
    if (checksum != pins[str(index)] or checksum != meta["portable_sha256"]
            or settings != skew.case_spec(index) or settings["stage"] != "B"
            or settings["load_per_cell_ohm"] != 1100 or settings["degeneration_ohm"] != 250
            or settings["parallel_cells"] != 6 or settings["source_ohm"] != 1
            or (settings["primary_nmos_parallel"], settings["primary_pmos_parallel"]) != (2, 3)):
        raise ValueError("Unexpected X6/D250 N2/P3 matched control")
    control_block = _render_frontend(skew, meta["wave"], settings)
    if baseline.count(control_block) != 1:
        raise ValueError("Could not locate the matched physical frontend")
    prefix, suffix = baseline.split(control_block)
    return prefix, suffix, meta, checksum


def build(index):
    settings = case_spec(index)
    prefix, suffix, old_meta, parent_sha = _control(settings["control_case_index"])
    control = old_meta["diagnostic"]["case"]
    if (settings["hold_fF"], settings["stimulus"]) != (control["hold_fF"], control["stimulus"]):
        raise ValueError("Control capacitor or input history differs")
    skew, _ = _sealed_parent()
    portable = prefix + _render_frontend(skew, old_meta["wave"], settings) + suffix
    checksum = sha256(portable).hexdigest()
    if checksum in prior_input_hashes():
        raise ValueError("Duplicate historical portable input")
    meta = deepcopy(old_meta)
    meta["portable_sha256"] = checksum
    diagnostic = meta["diagnostic"]
    diagnostic.update(case=settings, control_sha256=parent_sha)
    diagnostic["cml"].update(
        pairs_per_bank=settings["parallel_cells"],
        source_degeneration_per_pair_ohm=settings["degeneration_ohm"],
        load_per_output_ohm=float(format(1100 / settings["parallel_cells"], "g")))
    return portable, meta

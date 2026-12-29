"""Build matched static and complementary-clock dummy PMOS primary sampler trials."""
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
PRIMARY_NAME = "PAM4_TI112_PRIMARY_TRACK_TT_20261128"
PRIMARY_MANIFEST = "cd0f3b5cbb90da8d7cb49a4c7e186b11162c81ae64f865d88f3b8c5973cd717a"
PRIMARY_AUTH = "dfe88052e2c9899390733f8b040ceef9d3f12d3d5ff850dca0831fdd35c1b70b"
RC_INVENTORY = "e93943b89f298b09a93fa3e42b7eed9d270e9bc83a751900f4d8e22cedf2b8b4"
MODES = ("static", "clocked")
STIMULI = ("plateau", "alternate", "multilevel")
GROUPS = tuple(product((6, 8, 10), (4, 8), (4, 2), MODES))
CASE_IDS = tuple(range(len(GROUPS) * len(STIMULI)))
PRIMARY_DEVICE = re.compile(rb"^MTI1P([0-7])([pn]) \(([^()\r\n]+)\) ([^\r\n]+)$", re.M)


@lru_cache(maxsize=1)
def _parent():
    package = Path(os.environ.get("PAM4_PRIMARY_PACKAGE", HERE.parent / PRIMARY_NAME)).resolve(strict=True)
    raw = (package / "SHA256SUMS.txt").read_bytes()
    if sha256(raw).hexdigest() != PRIMARY_MANIFEST:
        raise ValueError("Unexpected primary sampler package")
    for line in raw.decode("ascii").splitlines():
        pin, name = line.split("  ", 1)
        if Path(name).name != name or sha256((package / name).read_bytes()).hexdigest() != pin:
            raise ValueError("Changed sealed primary sampler dependency: " + name)
    auth = (package / "AUTHORIZATION.json").read_bytes()
    if sha256(auth).hexdigest() != PRIMARY_AUTH:
        raise ValueError("Unexpected primary sampler authorization")
    spec = spec_from_file_location("_dummy_primary_design", package / "primary_design.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, json.loads(auth)["portable_sha256"]


@lru_cache(maxsize=1)
def prior_input_hashes():
    parent, pins = _parent()
    raw = (HERE / "rc_pins.json").read_bytes()
    if sha256(raw).hexdigest() != RC_INVENTORY:
        raise ValueError("Changed first-account RC input inventory")
    prior = parent.prior_input_hashes().union(pins.values(), json.loads(raw)["case_sha256_in_index_order"])
    if len(prior) != 807:
        raise ValueError("Incomplete historical input inventory")
    return prior


def case_ids():
    return CASE_IDS


def case_spec(index):
    if type(index) is not int or index not in CASE_IDS:
        raise ValueError("Unknown primary dummy case")
    group, history = divmod(index, len(STIMULI))
    cells, p_count, divisor, mode = GROUPS[group]
    count = p_count // divisor
    source, _ = _parent()
    ref = len(STIMULI) * source.GROUPS.index((cells, p_count, 5)) + history
    ctrl = source.case_spec(ref)
    if (ctrl["primary_nmos_parallel"], ctrl["degeneration_ohm"], ctrl["load_per_cell_ohm"],
            ctrl["stage"], ctrl["stimulus"]) != (2, 300, 1100, "A", STIMULI[history]):
        raise ValueError("Unexpected 793925 control factors")
    other = "clocked" if mode == "static" else "static"
    pair_index = len(STIMULI) * GROUPS.index((cells, p_count, divisor, other)) + history
    return dict(ctrl, index=index, group_index=group,
                hardware_group=f'{ctrl["hardware_group"]}_dummy{count}_{mode}', dummy_count=count,
                dummy_mode=mode, paired_case_index=pair_index, control_hardware_group=ctrl["hardware_group"],
                control_stage=ctrl["stage"], control_case_index=ref, control_global_index=ref, control_local_index=ref)


@lru_cache(maxsize=18)
def _control(index):
    parent, pins = _parent()
    data, meta = parent.build(index)
    pin = sha256(data).hexdigest()
    if (pin != meta["portable_sha256"] or pin != pins[str(index)]
            or meta["diagnostic"]["case"] != parent.case_spec(index)):
        raise ValueError("Mismatch in sealed 793925 control")
    return data, meta, pin


def _insert_dummies(data, case):
    count, mode = case["dummy_count"], case["dummy_mode"]
    p_count = case["primary_pmos_parallel"]
    if (p_count not in (4, 8) or type(count) is not int or count not in (p_count//4,p_count//2)
            or mode not in MODES or b"MTIdmy" in data):
        raise ValueError("Invalid dummy configuration or name collision")
    remaining = set(product(range(8), "pn"))

    def insert(match):
        bank, side = int(match[1]), match[2].decode("ascii")
        hold, bus = f"ti_h1{side}{bank}", f"ti_bus{side}"
        gate = f"ti_phi1_{bank}" if mode == "clocked" else "vdd"
        if ((bank,side) not in remaining or match[3].decode("ascii") != f"{hold} ti_phi1b_{bank} {bus} vdd"):
            raise ValueError("Changed primary PMOS connectivity")
        remaining.remove((bank,side))
        replicas = [match[0]]
        for unit in range(1,count+1):
            device = f"MTIdmy{bank}{side}_{unit} ({hold} {gate} {hold} vdd) ".encode("ascii")
            replicas.append(device + match[4])
        return b"\n".join(replicas)

    result = PRIMARY_DEVICE.sub(insert, data)
    if remaining:
        raise ValueError("Incomplete primary sampler device inventory")
    return result


def build(index):
    case = case_spec(index)
    control, source_meta, control_sha = _control(case["control_case_index"])
    portable = _insert_dummies(control, case)
    pin = sha256(portable).hexdigest()
    if pin in prior_input_hashes():
        raise ValueError("Duplicate of a previously admitted input")
    meta = deepcopy(source_meta)
    meta["portable_sha256"] = pin
    meta["diagnostic"].update(case=case, control_sha256=control_sha)
    return portable, meta

"""Generate first-stage PMOS branch variants from the measured 792686 inputs."""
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
DEGEN_NAME = "PAM4_TI112_DRIVE_DEGEN_TT_20261128"
DEGEN_MANIFEST = "b8f96f172dd53a93038f575378ee6e6fabbd6f047b2d7597e3f3ebec75fcb628"
DEGEN_AUTH = "8647cf609f9b718d0eab947d962890125ad7cbbeb488e76db68372bf4941c09c"
FANOUT_INVENTORY = "3a3b8d89c3e955902ffede5787eb081bd11005f51ad33cd2049fb62fabedd69a"
STIMULI = ("plateau", "alternate", "multilevel")
P_COUNTS = (2, 4, 6, 8)
GROUPS = tuple(product((6, 8, 10), P_COUNTS, (2.5, 5)))
CASE_IDS = tuple(range(72))
PMOS_NAMES = {f"MTI1P{bank}{side}".encode("ascii") for bank in range(8) for side in "pn"}
TRIPLET = re.compile(
    rb"^(?P<name>MTI1P[0-7][pn])(?P<body> [^\r\n]+)\n"
    rb"(?P=name)_hold2(?P=body)\n(?P=name)_hold3(?P=body)\n", re.MULTILINE)


@lru_cache(maxsize=1)
def _parent():
    path = Path(os.environ.get("PAM4_DEGEN_PACKAGE", HERE.parent / DEGEN_NAME)).resolve(strict=True)
    manifest = (path / "SHA256SUMS.txt").read_bytes()
    if sha256(manifest).hexdigest() != DEGEN_MANIFEST:
        raise ValueError("Unexpected drive/degeneration package")
    for row in manifest.decode("ascii").splitlines():
        checksum, name = row.split("  ", 1)
        if Path(name).name != name or sha256((path / name).read_bytes()).hexdigest() != checksum:
            raise ValueError("Changed historical dependency: " + name)
    raw = (path / "AUTHORIZATION.json").read_bytes()
    if sha256(raw).hexdigest() != DEGEN_AUTH:
        raise ValueError("Unexpected drive/degeneration authorization")
    spec = spec_from_file_location("_primary_degen_design", path / "drive_degen_design.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, json.loads(raw)["portable_sha256"]


@lru_cache(maxsize=1)
def prior_input_hashes():
    parent, degen_pins = _parent()
    raw = (HERE / "fanout_pins.json").read_bytes()
    if sha256(raw).hexdigest() != FANOUT_INVENTORY:
        raise ValueError("Unexpected first-account fanout inventory")
    previous = parent.prior_input_hashes().union(degen_pins.values(), json.loads(raw)["case_sha256_in_index_order"])
    if len(previous) != 663:
        raise ValueError("Incomplete historical input inventory")
    return previous


def case_ids():
    return CASE_IDS


def case_spec(index):
    if type(index) is not int or index not in CASE_IDS:
        raise ValueError("Unknown primary sampling case")
    group, history = divmod(index, len(STIMULI))
    cells, p_count, cap = GROUPS[group]
    parent, _ = _parent()
    reference = len(STIMULI) * parent.GROUPS.index((cells, 300, cap)) + history
    base = parent.case_spec(reference)
    if (base["primary_nmos_parallel"], base["primary_pmos_parallel"], base["stimulus"]) != (2, 3, STIMULI[history]):
        raise ValueError("Invalid primary switch control")
    name = f"L1100_D300_X{cells}_N2P{p_count}_C{cap:g}".replace(".", "p")
    return dict(base, index=index, group_index=group, hardware_group=name, primary_pmos_parallel=p_count,
                control_case_index=reference, control_global_index=reference, control_local_index=reference,
                control_hardware_group=base["hardware_group"], control_stage=base["stage"])


def _change_p_count(portable, p_count):
    if p_count not in P_COUNTS:
        raise ValueError("Unexpected number of PMOS branches")
    originals = re.findall(rb"^(MTI1P[0-7][pn])(?:_hold(\d+))? ", portable, re.MULTILINE)
    expected = {(name, suffix) for name in PMOS_NAMES for suffix in (b"", b"2", b"3")}
    if len(originals) != len(expected) or set(originals) != expected:
        raise ValueError("Unexpected primary PMOS instance inventory")

    def resize(match):
        name, body = match.group("name", "body")
        return b"".join([name + body + b"\n", *(name + b"_hold" + str(i).encode("ascii") + body + b"\n"
                                                for i in range(2, p_count + 1))])

    result, n = TRIPLET.subn(resize, portable)
    if n != len(PMOS_NAMES):
        raise ValueError("Primary PMOS branches differ in terminal order, geometry or placement")
    return result


@lru_cache(maxsize=18)
def _control(index):
    source, pins = _parent()
    data, meta = source.build(index)
    if (sha256(data).hexdigest() != pins[str(index)] or meta["portable_sha256"] != pins[str(index)]
            or meta["diagnostic"]["case"] != source.case_spec(index)):
        raise ValueError("Original physical input does not match the sealed 792686 control")
    return data, meta, pins[str(index)]


def build(index):
    case = case_spec(index)
    baseline, source_meta, pin = _control(case["control_case_index"])
    data = _change_p_count(baseline, case["primary_pmos_parallel"])
    checksum = sha256(data).hexdigest()
    if checksum in prior_input_hashes():
        raise ValueError("Duplicate of a previously admitted physical input")
    meta = deepcopy(source_meta)
    meta["portable_sha256"] = checksum
    meta["diagnostic"].update(case=case, control_sha256=pin)
    return data, meta


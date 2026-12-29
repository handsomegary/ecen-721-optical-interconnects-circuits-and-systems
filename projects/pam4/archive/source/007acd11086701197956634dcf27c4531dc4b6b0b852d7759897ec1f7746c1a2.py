"""Bridge each loaded CML output pair in an otherwise identical 794080 RC4ps deck."""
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
RC_NAME = "PAM4_TI112_RC_DEGEN_TT_20261128"
RC_MANIFEST = "337800b3ee139453361524b910ca69872cb9e2a6464712303ac12de240712d63"
RC_AUTH = "9724d7ed1c76db656470a93374bb0c8452ffa61525e8796447bd6b0f7c8dc3e8"
INVENTORY_SHA = "f4001badacd7b0352dacd3ea5658f6fc33a335ead8d89a9e00f0a4685a67af87"
DUMMY_NAME = "PAM4_TI112_PRIMARY_DUMMY_TT_20261129"
RATIOS = (6, 10, 18)
STIMULI = ("plateau", "alternate", "multilevel")
GROUPS = tuple(product((125, 250), (4, 6), (2.5, 5), RATIOS))
CASE_IDS = tuple(range(len(GROUPS) * len(STIMULI)))
LOAD = re.compile(rb"^RTIload([0-7])([pn]) \(vdd ([^()\s]+)\) resistor r=([0-9]+(?:\.[0-9]+)?)$", re.M)


@lru_cache(maxsize=1)
def _parent():
    package = Path(os.environ.get("PAM4_RC_PACKAGE", HERE.parent / RC_NAME)).resolve(strict=True)
    manifest = (package / "SHA256SUMS.txt").read_bytes()
    if sha256(manifest).hexdigest() != RC_MANIFEST:
        raise ValueError("Unexpected 794080 package manifest")
    entries = manifest.decode("ascii").splitlines()
    if len(entries) != 14:
        raise ValueError("Incomplete 794080 package manifest")
    for line in entries:
        pin, name = line.split("  ", 1)
        if Path(name).name != name or sha256((package / name).read_bytes()).hexdigest() != pin:
            raise ValueError("Changed 794080 dependency: " + name)
    auth = (package / "AUTHORIZATION.json").read_bytes()
    if sha256(auth).hexdigest() != RC_AUTH:
        raise ValueError("Unexpected 794080 authorization")
    spec = spec_from_file_location("_shunt_rc_design", package / "rc_design.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, json.loads(auth)["portable_sha256"]


@lru_cache(maxsize=1)
def prior_input_hashes():
    parent, pins = _parent()
    raw = (HERE / "prior_pins.json").read_bytes()
    if sha256(raw).hexdigest() != INVENTORY_SHA:
        raise ValueError("Changed prior input inventory")
    inventory = json.loads(raw)
    rc_pins = inventory[RC_NAME]["case_sha256_in_index_order"]
    if rc_pins != [pins[str(i)] for i in range(72)]:
        raise ValueError("Stored RC inputs disagree with the 794080 authorization")
    prior = parent.prior_input_hashes().union(rc_pins, inventory[DUMMY_NAME]["case_sha256_in_index_order"])
    if len(prior) != 879:
        raise ValueError("Incomplete historical input inventory")
    return prior


def case_ids():
    return CASE_IDS


def _output_node(bank, side):
    return (f"in{side}" if bank == 0 else f"ti_buf{side}{bank}").encode("ascii")


def _side_load(data):
    loads = set()
    values = set()
    for match in LOAD.finditer(data):
        bank, side = int(match[1]), match[2]
        expected_node = _output_node(bank, "n" if side == b"p" else "p")
        if (bank, side) in loads or match[3] != expected_node:
            raise ValueError("Duplicate or misconnected CML load")
        loads.add((bank, side))
        values.add(Decimal(match[4].decode("ascii")))
    if len(loads) != 16 or len(values) != 1 or data.count(b"\nRTIload") != 16:
        raise ValueError("Expected sixteen matched physical CML loads")
    value = values.pop()
    if value <= 0:
        raise ValueError("Invalid physical CML side load")
    return value


@lru_cache(maxsize=24)
def _control(index):
    parent, pins = _parent()
    data, meta = parent.build(index)
    pin = sha256(data).hexdigest()
    if (pin != pins[str(index)] or pin != meta["portable_sha256"]
            or meta["diagnostic"]["case"] != parent.case_spec(index)):
        raise ValueError("Mismatch in sealed 794080 physical control")
    side_load = _side_load(data)
    if side_load != Decimal(str(meta["diagnostic"]["cml"]["load_per_output_ohm"])):
        raise ValueError("CML side load differs from the physical control metadata")
    return data, meta, pin, side_load


def case_spec(index):
    if type(index) is not int or index not in CASE_IDS:
        raise ValueError("Unknown differential shunt case")
    group, history = divmod(index, len(STIMULI))
    resistance, cells, hold, ratio = GROUPS[group]
    parent, _ = _parent()
    ref = len(STIMULI) * parent.GROUPS.index((resistance, cells, hold, 4)) + history
    _, meta, _, side_load = _control(ref)
    ctrl = meta["diagnostic"]["case"]
    if (ctrl["stage"], ctrl["load_per_cell_ohm"], ctrl["primary_tg_parallel"], ctrl["source_ohm"],
            ctrl["bypass_tau_ps"], ctrl["stimulus"]) != ("A", 1100, 3, 1, 4, STIMULI[history]):
        raise ValueError("Unexpected 794080 control configuration")
    # Multiply the side load as written in the control, including 183.333 ohm for X6.
    return dict(ctrl, index=index, group_index=group, hardware_group=ctrl["hardware_group"] + f"_SH{ratio}",
                shunt_ratio=ratio, shunt_ohm=float(side_load * ratio), nominal_diff_fraction=ratio / (ratio + 2),
                control_case_index=ref, control_local_index=ref, control_global_index=ref,
                control_stage=ctrl["stage"], control_hardware_group=ctrl["hardware_group"])


def _shunt(data, case):
    ratio = case["shunt_ratio"]
    if type(ratio) is not int or ratio not in RATIOS or b"RTIshunt" in data:
        raise ValueError("Invalid shunt ratio or existing shunt")
    resistance = _side_load(data) * ratio
    if (resistance != Decimal(str(case["shunt_ohm"]))
            or case["nominal_diff_fraction"] != ratio / (ratio + 2)):
        raise ValueError("Shunt sizing differs from the physical load ratio")

    def insert(match):
        if match[2] == b"p":
            return match[0]
        bank = int(match[1])
        p, n = _output_node(bank, "p"), _output_node(bank, "n")
        bridge = b"RTIshunt%d (%s %s) resistor r=%s" % (bank, p, n, format(resistance, "f").encode("ascii"))
        return match[0] + b"\n" + bridge

    return LOAD.sub(insert, data)


def build(index):
    case = case_spec(index)
    control, original_meta, control_pin, _ = _control(case["control_case_index"])
    data = _shunt(control, case)
    pin = sha256(data).hexdigest()
    if pin in prior_input_hashes():
        raise ValueError("Duplicate of an already admitted physical input")
    meta = deepcopy(original_meta)
    meta["portable_sha256"] = pin
    meta["diagnostic"].update(case=case, control_sha256=control_pin)
    meta["diagnostic"]["cml"].update({k: case[k] for k in ("shunt_ratio", "shunt_ohm", "nominal_diff_fraction")})
    return data, meta

"""Physical RC8 CML-to-slice drive with secondary 4/2 switches and optional parked or opposing dummies."""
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
STAGE = "B"
ACCOUNT = "second"
CONTROL_TAU_PS = 8
RC_NAME = "PAM4_TI112_RC_DEGEN_TT_20261128"
RC_MANIFEST = "337800b3ee139453361524b910ca69872cb9e2a6464712303ac12de240712d63"
RC_AUTH = "9724d7ed1c76db656470a93374bb0c8452ffa61525e8796447bd6b0f7c8dc3e8"
INVENTORY_SHA = "25fc314507ecaa1a2c059763f4ecec28cfee9fb7c9baba3c02db292955e7234f"
DUMMY_NAME = "PAM4_TI112_SECONDARY_DUMMY_ACCT2_TT_20261207"
DUMMY_SEAL = "222359b2cc64a9dc54ef1eedacac3c367ca2c3c799d0a042d02dca48e045ae26"
STIMULI = ("plateau", "alternate", "multilevel")
MODES = ("STRONG", "PARK", "ANTI")
GROUPS = tuple(product((125, 250), (4, 6), (2.5, 5), MODES))
CASE_IDS = tuple(range(len(GROUPS) * len(STIMULI)))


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
    mod, pins = dummy_package()
    raw = (HERE/"prior_pins.json").read_bytes()
    if sha256(raw).hexdigest() != INVENTORY_SHA:
        raise ValueError("Changed latest sibling inputs")
    inventory = json.loads(raw)
    if inventory[mod.HERE.name] != [pins[str(i)] for i in CASE_IDS]:
        raise ValueError("Wrong accepted precursor inputs")
    history = set(mod.prior_input_hashes())
    for values in inventory.values():
        history.update(values)
    if len(history) != 2535:
        raise ValueError("Missing prior input fingerprints")
    return frozenset(history)


@lru_cache(maxsize=1)
def dummy_package():
    directory = Path(os.environ.get("PAM4_DUMMY_PACKAGE", HERE.parent/DUMMY_NAME)).resolve(strict=True)
    raw = (directory/"SHA256SUMS.txt").read_bytes()
    if directory.name != DUMMY_NAME or sha256(raw).hexdigest() != DUMMY_SEAL:
        raise ValueError("Wrong predecessor package")
    for line in raw.decode("ascii").splitlines():
        pin, name = line.split("  ", 1)
        if Path(name).name != name or sha256((directory/name).read_bytes()).hexdigest() != pin:
            raise ValueError("Modified parent file " + name)
    spec = spec_from_file_location("_ti112_native_dummy", directory/"study_design.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, json.loads((directory/"AUTHORIZATION.json").read_bytes())["portable_sha256"]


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
    return dict(original, index=index, group_index=group, hardware_group=original["hardware_group"] + "_SECONDARY_" + mode,
                diagnostic_only=False, study_stage=STAGE, study_account=ACCOUNT, study_mode=mode,
                secondary_main_parallel=4, secondary_low_parallel=2,
                control_case_index=j, control_global_index=j,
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


CONTROL_REPORT = "603dfea3d908d79d042719dc7a77bce36da03a602c029978a927069808c627a3"

def build(index):
    case = case_spec(index)
    base, native, pin = _control(case["control_case_index"])
    dummy, _ = dummy_package()
    acquisition, _ = dummy._parent()
    data = acquisition.resize_secondary(base)
    if case["study_mode"] != "STRONG":
        data = dummy.add_dummies(data, case["study_mode"])
    result = sha256(data).hexdigest()
    if result in prior_input_hashes():
        raise ValueError("Duplicate physical input")
    meta = deepcopy(native)
    diag, wave = meta["diagnostic"], meta["wave"]
    if diag["active_bank"] != 0 or diag["handoff_pair"] != ["inp","inn"] or case["diagnostic_only"]:
        raise ValueError("Unexpected physical CML-to-SAR path")
    diag.update(case=case, control_sha256=pin, study_stage=STAGE, study_account=ACCOUNT,
                study_mode=case["study_mode"], cml_output_pair=list(diag["handoff_pair"]),
                secondary_main_pair=list(wave["dac_pair"]), secondary_low_pair=list(wave["low_pair"]))
    meta["portable_sha256"] = result
    return data, meta

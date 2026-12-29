"""Combine two independently measured physical circuit factors on the same RC8 baseline."""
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
STAGE, ACCOUNT, CONTROL_TAU_PS = "B", "second", 8
RC_NAME = "PAM4_TI112_RC_DEGEN_TT_20261128"
RC_MANIFEST = "337800b3ee139453361524b910ca69872cb9e2a6464712303ac12de240712d63"
RC_AUTH = "9724d7ed1c76db656470a93374bb0c8452ffa61525e8796447bd6b0f7c8dc3e8"
INVENTORY_SHA = "25fded2f1b950a7082a54382a9b098b9d0e3fc43ba002864774a1660a62c3b27"
VARIABLE = ("PAM4_TI112_SECONDARY_TIMING_ACCT2_TT_20261202", "PAM4_TIMING_PACKAGE",
            "796753e24df6e9b41a2dd9278050dafdcdef4c8a1e7385af40f75bf024c64908")
FIXED = ("PAM4_TI112_APERTURE_ACCT2_TT_20261201", "PAM4_DEC1_APERTURE_PACKAGE",
         "7d1efd6f557524c63e27c5ed16d1d6e7e17c2b0b3424fb52fb64a765ab0f882a")
MODES = ("OPEN8ps", "OPEN24ps", "OPEN40ps")
FIXED_MODE = "M1L1"
STIMULI = ("plateau", "alternate", "multilevel")
GROUPS = tuple(product((125, 250), (4, 6), (2.5, 5), MODES))
CASE_IDS = tuple(range(len(GROUPS) * len(STIMULI)))


@lru_cache(maxsize=2)
def source(description):
    name, env, seal = description
    path = Path(os.environ.get(env, HERE.parent/name)).resolve(strict=True)
    manifest = (path/"SHA256SUMS.txt").read_bytes()
    if path.name != name or sha256(manifest).hexdigest() != seal:
        raise ValueError("Wrong physical factor package: " + name)
    for line in manifest.decode("ascii").splitlines():
        pin, filename = line.split("  ", 1)
        if Path(filename).name != filename or sha256((path/filename).read_bytes()).hexdigest() != pin:
            raise ValueError("Changed factor package member: " + filename)
    auth = json.loads((path/"AUTHORIZATION.json").read_bytes())
    spec = spec_from_file_location("_interaction_"+name.lower(), path/"study_design.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    if (module.STAGE, module.ACCOUNT, module.CONTROL_TAU_PS) != (STAGE, ACCOUNT, CONTROL_TAU_PS):
        raise ValueError("Wrong account, clock or physical source stage")
    return module, auth["portable_sha256"]


def _parent():
    return source(VARIABLE)[0]._parent()


def _control(index):
    return source(VARIABLE)[0]._control(index)


@lru_cache(maxsize=1)
def prior_input_hashes():
    raw = (HERE/"prior_pins.json").read_bytes()
    if sha256(raw).hexdigest() != INVENTORY_SHA:
        raise ValueError("Wrong previous physical-input inventory")
    records = json.loads(raw)
    parent, rc_pins = _parent()
    for name, expected in ((RC_NAME, rc_pins), (VARIABLE[0], source(VARIABLE)[1]), (FIXED[0], source(FIXED)[1])):
        if records[name]["case_sha256_in_index_order"] != [expected[str(i)] for i in CASE_IDS]:
            raise ValueError("Factor or native control inputs do not match their measured inventory")
    pins = set(parent.prior_input_hashes())
    for record in records.values():
        values = record["case_sha256_in_index_order"]
        if len(values) != 72 or len(set(values)) != 72 or any(not re.fullmatch("[0-9a-f]{64}", v) for v in values):
            raise ValueError("Invalid historical campaign inventory")
        pins.update(values)
    if len(pins) != 1743:
        raise ValueError("Incomplete historical input coverage")
    return frozenset(pins)


def case_ids():
    return CASE_IDS


def case_spec(index):
    if type(index) is not int or index not in CASE_IDS:
        raise ValueError("Unknown interaction case")
    (degeneration, cells, hold, mode), h = GROUPS[index//3], index%3
    variable, vpins = source(VARIABLE)
    fixed, fpins = source(FIXED)
    v = variable.case_spec(index)
    j = fixed.GROUPS.index((degeneration, cells, hold, FIXED_MODE))*3 + h
    f = fixed.case_spec(j)
    same = ("control_hardware_group", "control_case_index", "stimulus", "parallel_cells", "hold_fF",
            "degeneration_ohm", "bypass_tau_ps", "source_ohm", "primary_tg_parallel")
    if (any(v[k] != f[k] for k in same) or v["study_mode"] != mode or f["study_mode"] != FIXED_MODE
            or v["stimulus"] != STIMULI[h] or v["diagnostic_only"] or f["diagnostic_only"]):
        raise ValueError("Factors do not share the measured physical control and input history")
    return dict(v, hardware_group=v["control_hardware_group"]+"_"+FIXED_MODE+"_"+mode, fixed_mode=FIXED_MODE,
                variable_case_index=index, fixed_case_index=j,
                variable_portable_sha256=vpins[str(index)], fixed_portable_sha256=fpins[str(j)],
                secondary_main_parallel=f["secondary_main_parallel"], secondary_low_parallel=f["secondary_low_parallel"])


@lru_cache(maxsize=24)
def fixed_arm(index):
    fixed, pins = source(FIXED)
    data, meta = fixed.build(index)
    if sha256(data).hexdigest() != pins[str(index)] or meta["portable_sha256"] != pins[str(index)]:
        raise ValueError("Fixed factor input differs from accepted case")
    return data, meta


def build(index):
    case = case_spec(index)
    variable, vpins = source(VARIABLE)
    variable_bytes, variable_meta = variable.build(index)
    if sha256(variable_bytes).hexdigest() != vpins[str(index)] or variable_meta["portable_sha256"] != vpins[str(index)]:
        raise ValueError("Variable factor input differs from accepted case")
    fixed_bytes, fixed_meta = fixed_arm(case["fixed_case_index"])
    if fixed_meta["diagnostic"]["control_sha256"] != variable_meta["diagnostic"]["control_sha256"]:
        raise ValueError("Factor input hashes refer to different native controls")

    # Start from the accepted fixed-factor topology, then apply exactly the accepted variable change.
    data = variable._delay_open(fixed_bytes, fixed_meta["wave"], case)
    pin = sha256(data).hexdigest()
    if pin in prior_input_hashes():
        raise ValueError("Interaction duplicates an existing physical input")
    meta = deepcopy(variable_meta)
    meta["diagnostic"].update(case=case, study_mode=case["study_mode"], fixed_mode=FIXED_MODE)
    meta["portable_sha256"] = pin
    return data, meta

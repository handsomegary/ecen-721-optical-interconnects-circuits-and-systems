"""Generate loaded physical CML drain-resistance and tail-bias trials on the measured RC4 controls."""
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
ACCOUNT = "first"
CONTROL_TAU_PS = 4
RC_NAME = "PAM4_TI112_RC_DEGEN_TT_20261128"
RC_MANIFEST = "337800b3ee139453361524b910ca69872cb9e2a6464712303ac12de240712d63"
RC_AUTH = "9724d7ed1c76db656470a93374bb0c8452ffa61525e8796447bd6b0f7c8dc3e8"
INVENTORY_SHA = "2c05ad85913ab222de4825b2c6648a5c232fdd36d7f55ffc33b25eb01d074646"
STIMULI = ("plateau", "alternate", "multilevel")
# Parameters are the per-cell drain load in ohms and the shared tail-gate bias in volts.
# The measured RC4 controls supply the fourth (1100 ohm, 0.500 V) combination.
SETTINGS = {"RD80": (880, 0.5), "BIAS520": (1100, 0.52), "RD80_BIAS520": (880, 0.52)}
MODES = tuple(SETTINGS)
GROUPS = tuple(product((125, 250), (4, 6), (2.5, 5), MODES))
CASE_IDS = tuple(range(len(GROUPS) * len(STIMULI)))
HISTORICAL = ("RC_DEGEN_TT_20261128", "PRIMARY_DUMMY_TT_20261129", "DIFF_SHUNT_TT_20261129",
              "CML_INPUT_ISOLATION_TT_20261129", "PRIMARY_PHASE_TT_20261129", "PRIMARY_EDGE_TT_20261129",
              "TRANSFER_ACCT1_TT_20261201", "TRANSFER_ACCT2_TT_20261201",
              "APERTURE_ACCT1_TT_20261201", "APERTURE_ACCT2_TT_20261201",
              "SETTLING_ACCT2_TT_20261202", "SECONDARY_TIMING_ACCT2_TT_20261202")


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
    if len(result) != 1599:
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
    load, bias = SETTINGS[mode]
    return dict(original, index=index, group_index=group, hardware_group=original["hardware_group"] + "_" + mode,
                diagnostic_only=False, study_stage=STAGE, study_account=ACCOUNT, study_mode=mode,
                trial_load_per_cell_ohm=load, trial_load_per_output_ohm=float(format(load/cells, "g")),
                trial_tail_gate_bias_V=bias, control_case_index=j, control_global_index=j,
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


LOAD_CARD = re.compile(rb"^RTIload[^ \r\n]+ [^\r\n]+$", re.M)
BIAS_DRIVER = b"VTIbias (ti_nb 0) vsource dc=0.5"
BIAS_USERS = re.compile(rb"^[^\r\n]*\bti_nb\b[^\r\n]*$", re.M)
TAIL_GATE = re.compile(rb"MTItail([0-7])([pn])_(\d+) \(([^)]+)\) [^\r\n]+")


def _change_load_and_bias(data, case):
    cells = case["parallel_cells"]
    load, bias = SETTINGS[case["study_mode"]]
    target_r = format(load/cells, "g")
    native_r = format(case["load_per_cell_ohm"]/cells, "g")
    if (case["trial_load_per_cell_ohm"], case["trial_load_per_output_ohm"],
            case["trial_tail_gate_bias_V"]) != (load, float(target_r), bias):
        raise ValueError("Gain-trial prescription disagrees with its case")

    # Restrict the bias change to the verified gate net of exactly the CML tail devices.
    tails = set(product(range(8), "pn", range(cells)))
    bias_users = BIAS_USERS.findall(data)
    if bias_users.count(BIAS_DRIVER) != 1 or len(bias_users) != len(tails) + 1:
        raise ValueError("Unexpected CML tail-gate bias driver or fanout")
    for line in bias_users:
        if line == BIAS_DRIVER:
            continue
        match = TAIL_GATE.fullmatch(line)
        if match is None:
            raise ValueError("Unexpected consumer of the CML tail bias")
        bank, side, cell = int(match[1]), match[2].decode("ascii"), int(match[3])
        pins = f"ti_emit{side}{bank}_{cell} ti_nb 0 0".encode("ascii")
        if (bank, side, cell) not in tails or match[4] != pins:
            raise ValueError("Missing, repeated or rewired CML tail")
        tails.remove((bank, side, cell))

    loads = {}
    for bank, side in product(range(8), "pn"):
        other = "p" if side == "n" else "n"
        output = f"in{other}" if bank == 0 else f"ti_buf{other}{bank}"
        prefix = f"RTIload{bank}{side} (vdd {output}) resistor r="
        loads[(prefix + native_r).encode("ascii")] = (prefix + target_r).encode("ascii")

    def replace_load(match):
        if match[0] not in loads:
            raise ValueError("Unexpected or duplicate CML output load")
        return loads.pop(match[0])

    changed = LOAD_CARD.sub(replace_load, data)
    if loads or tails:
        raise ValueError("Incomplete native CML bank")
    return changed.replace(b"\n" + BIAS_DRIVER + b"\n",
                           f"\nVTIbias (ti_nb 0) vsource dc={bias:g}\n".encode("ascii"), 1)


def build(index):
    case = case_spec(index)
    base, native, control_pin = _control(case["control_case_index"])
    meta = deepcopy(native)
    diag, wave = meta["diagnostic"], meta["wave"]
    if (diag["active_bank"] != 0 or diag["active_branch"] != 0 or diag["handoff_pair"] != ["inp", "inn"]
            or wave["dac_pair"] != ["mp", "mn"] or wave["low_pair"] != ["lp", "ln"]
            or diag["cml"]["tail_gate_bias_V"] != 0.5
            or diag["cml"]["load_per_output_ohm"] != float(format(1100/case["parallel_cells"], "g"))):
        raise ValueError("Unexpected native CML setup or selected SAR")
    data = _change_load_and_bias(base, case)
    pin = sha256(data).hexdigest()
    if pin in prior_input_hashes():
        raise ValueError("Duplicate physical input")
    diag["cml"].update(tail_gate_bias_V=case["trial_tail_gate_bias_V"],
                       load_per_output_ohm=case["trial_load_per_output_ohm"])
    diag.update(case=case, control_sha256=control_pin, study_stage=STAGE, study_account=ACCOUNT,
                study_mode=case["study_mode"], cml_output_pair=list(diag["handoff_pair"]),
                secondary_main_pair=list(wave["dac_pair"]), secondary_low_pair=list(wave["low_pair"]))
    meta["portable_sha256"] = pin
    return data, meta

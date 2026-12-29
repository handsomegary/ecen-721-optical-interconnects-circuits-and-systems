"""Construct equal-capacitance and cross-coupled CML trials on the measured RC4 controls."""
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
INVENTORY_SHA = "89c4c98492421780c7065c892c66fac44df639b7b97869cf6a7531515e8c7add"
STIMULI = ("plateau", "alternate", "multilevel")
MODES = ("IN", "DIAG", "NEUT")
GROUPS = tuple(product((125, 250), (4, 6), (2.5, 5), MODES))
CASE_IDS = tuple(range(len(GROUPS) * len(STIMULI)))
HISTORICAL = ("RC_DEGEN_TT_20261128", "PRIMARY_DUMMY_TT_20261129", "DIFF_SHUNT_TT_20261129",
              "CML_INPUT_ISOLATION_TT_20261129", "PRIMARY_PHASE_TT_20261129", "PRIMARY_EDGE_TT_20261129",
              "TRANSFER_ACCT1_TT_20261201", "TRANSFER_ACCT2_TT_20261201",
              "APERTURE_ACCT1_TT_20261201", "APERTURE_ACCT2_TT_20261201",
              "SETTLING_ACCT2_TT_20261202", "SECONDARY_TIMING_ACCT2_TT_20261202",
              "GAIN_ACCT1_TT_20261202")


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
    if len(result) != 1671:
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
    return dict(original, index=index, group_index=group, hardware_group=original["hardware_group"] + "_" + mode,
                diagnostic_only=False, study_stage=STAGE, study_account=ACCOUNT, study_mode=mode,
                capacitance_per_input_cell_aF=50, branch_capacitance_fF=50*cells/1000,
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


INPUT_CARD = re.compile(rb"^(MTIin\w+) \(([^()\r\n]+)\) [^\r\n]+$", re.M)
LOAD_CARD = re.compile(rb"^(RTIload\w+) \(([^()\r\n]+)\) resistor r=([^ \r\n]+)$", re.M)


def _add_capacitance(data, case):
    cells = case["parallel_cells"]
    mode = case["study_mode"]
    cap = case["branch_capacitance_fF"]
    if mode not in MODES or cells not in (4, 6) or (case["capacitance_per_input_cell_aF"], cap) != (50, cells/20):
        raise ValueError("Unexpected CML capacitance prescription")
    if b"CTINeu" in data:
        raise ValueError("CML test capacitor name already in use")

    # The stage is non-inverting end-to-end: the p gate device drives the n output.
    # Determine both gate-drain pairs from the input devices and verify all parallel
    # cells, the drain loads and the native bank polarity before adding any branch.
    inputs = INPUT_CARD.findall(data)
    loads = LOAD_CARD.findall(data)
    if (len(inputs) != 16*cells or len(loads) != 16
            or len(re.findall(rb"^MTIin", data, re.M)) != len(inputs)
            or len(re.findall(rb"^RTIload", data, re.M)) != len(loads)):
        raise ValueError("Incorrect native input-device or output-load inventory")
    device_ports = {n.decode("ascii"): ports.decode("ascii").split() for n, ports in inputs}
    load_ports = {n.decode("ascii"): (ports.decode("ascii"), r.decode("ascii")) for n, ports, r in loads}
    caps = []
    for bank in range(8):
        gates, drains = {}, {}
        for side, other in (("p", "n"), ("n", "p")):
            gate = f"ti_h1{side}{bank}"
            output = f"in{other}" if bank == 0 else f"ti_buf{other}{bank}"
            r = format(case["load_per_cell_ohm"]/cells, "g")
            if load_ports.get(f"RTIload{bank}{side}") != ("vdd " + output, r):
                raise ValueError("Unexpected native drain load")
            for cell in range(cells):
                ports = device_ports.get(f"MTIin{bank}{side}_{cell}")
                if ports != [output, gate, f"ti_emit{side}{bank}_{cell}", "0"]:
                    raise ValueError("Missing, duplicated or rewired CML input device")
            drains[side], gates[side] = output, gate

        for side, other in (("p", "n"), ("n", "p")):
            target = drains[other] if mode == "NEUT" else "0"
            caps.append(f"CTINeuG{bank}{side} ({gates[side]} {target}) capacitor c={cap:g}f")
            if mode == "DIAG":
                caps.append(f"CTINeuD{bank}{side} ({drains[side]} 0) capacitor c={cap:g}f")
    anchor = b"\nRTIload0p "
    if data.count(anchor) != 1:
        raise ValueError("Missing bank-zero insertion point")
    return data.replace(anchor, b"\n" + "\n".join(caps).encode("ascii") + anchor, 1)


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
    data = _add_capacitance(base, case)
    pin = sha256(data).hexdigest()
    if pin in prior_input_hashes():
        raise ValueError("Duplicate physical input")
    diag.update(case=case, control_sha256=control_pin, study_stage=STAGE, study_account=ACCOUNT,
                study_mode=case["study_mode"], cml_output_pair=list(diag["handoff_pair"]),
                secondary_main_pair=list(wave["dac_pair"]), secondary_low_pair=list(wave["low_pair"]))
    meta["portable_sha256"] = pin
    return data, meta

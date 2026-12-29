"""Compare matched capacitive loading and signed coupling across the primary sampling switches."""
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
INVENTORY_SHA = "21975cb792a7c967c62719629db032a471c20fa9ab08410d7bdfa24562f9af76"
STIMULI = ("plateau", "alternate", "multilevel")
MODES = ("DIAG", "SAME", "CROSS")
GROUPS = tuple(product((125, 250), (4, 6), (2.5, 5), MODES))
CASE_IDS = tuple(range(len(GROUPS) * len(STIMULI)))
HISTORICAL = ('APERTURE_ACCT1_TT_20261201', 'APERTURE_ACCT2_TT_20261201', 'CML_INPUT_ISOLATION_TT_20261129', 'DIFF_SHUNT_TT_20261129', 'GAIN_ACCT1_TT_20261202', 'GAIN_NEUT_ACCT1_TT_20261203', 'NEUTRALIZATION_ACCT1_TT_20261202', 'PRIMARY_DUMMY_TT_20261129', 'PRIMARY_EDGE_TT_20261129', 'PRIMARY_ISOLATION_ACCT2_TT_20261203', 'PRIMARY_PHASE_TT_20261129', 'RC_DEGEN_TT_20261128', 'SECONDARY_TIMING_ACCT2_TT_20261202', 'SETTLING_ACCT2_TT_20261202', 'SWITCH_TIMING_ACCT2_TT_20261203', 'TRANSFER_ACCT1_TT_20261201', 'TRANSFER_ACCT2_TT_20261201')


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
    if len(result) != 1959:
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
    return dict(original, index=index, group_index=group, hardware_group=original["hardware_group"] + "_PRIMARY_" + mode,
                diagnostic_only=False, study_stage=STAGE, study_account=ACCOUNT, study_mode=mode,
                cancel_cap_fF=0.15,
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


PRIMARY_UNIT = re.compile(
    rb"^MTI1([NP])([0-7])([pn])(_hold[23])? \(([^)\r\n]+)\) [^\r\n]+$", re.M)


def add_primary_caps(data, mode):
    """Change only the passive capacitance matrix across the existing primary switches."""
    if mode not in MODES or b"CTIcancel" in data:
        raise ValueError("Unknown wiring or occupied primary capacitor names")
    units = set()
    for match in PRIMARY_UNIT.finditer(data):
        kind, bank, side = [s.decode("ascii") for s in match.group(1, 2, 3)]
        suffix = match[4] or b""
        unit = (kind, bank, side, suffix)
        hold, bus = "ti_h1"+side+bank, "ti_bus"+side
        gate = ("ti_phi1_" if kind == "N" else "ti_phi1b_") + bank
        body = "0" if kind == "N" else "vdd"
        if unit in units or match[5].decode("ascii").split() != [hold, gate, bus, body]:
            raise ValueError("Unknown primary switch wiring or repeated unit")
        units.add(unit)
    if len(units) != 96 or len(re.findall(rb"^MTI1[NP]", data, re.M)) != 96:
        raise ValueError("Incorrect native primary transmission gate inventory")
    added = []
    for bank in range(8):
        for side, other in (("p", "n"), ("n", "p")):
            hold = f"ti_h1{side}{bank}"
            bus = "ti_bus"+side
            if mode == "DIAG":
                # The bus is shared; each of eight banks contributes here.
                added.append(f"CTIcancelB{bank}{side} ({bus} 0) capacitor c=0.15f")
                target = "0"
            else:
                target = bus if mode == "SAME" else "ti_bus"+other
            added.append(f"CTIcancelH{bank}{side} ({hold} {target}) capacitor c=0.15f")
    anchor = b"\nRTIload0p "
    if data.count(anchor) != 1:
        raise ValueError("Missing native insertion point")
    return data.replace(anchor, b"\n" + "\n".join(added).encode("ascii") + anchor, 1)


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
    data = add_primary_caps(base, case["study_mode"])
    pin = sha256(data).hexdigest()
    if pin in prior_input_hashes():
        raise ValueError("Duplicate physical input")
    diag.update(case=case, control_sha256=control_pin, study_stage=STAGE, study_account=ACCOUNT,
                study_mode=case["study_mode"], cml_output_pair=list(diag["handoff_pair"]),
                secondary_main_pair=list(wave["dac_pair"]), secondary_low_pair=list(wave["low_pair"]))
    meta["portable_sha256"] = pin
    return data, meta

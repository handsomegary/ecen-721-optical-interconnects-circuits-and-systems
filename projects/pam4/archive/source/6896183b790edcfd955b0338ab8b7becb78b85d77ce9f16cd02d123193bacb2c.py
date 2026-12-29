"""Matched passive CML load branches on measured RC4 hardware."""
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
INVENTORY_SHA = "72eec9885a9ecfeb9f7daee7d8798636530c1cc76299f3d5ab344229dbd59426"
STIMULI = ("plateau", "alternate", "multilevel")
MODES = ("CAP", "PEAK3", "PEAK6")
GROUPS = tuple(product((125, 250), (4, 6), (2.5, 5), MODES))
CASE_IDS = tuple(range(len(GROUPS) * len(STIMULI)))
HISTORICAL = ('ACQUISITION_FREEZE_ACCT1_TT_20261203', 'APERTURE_ACCT1_TT_20261201', 'APERTURE_ACCT2_TT_20261201', 'CML_INPUT_ISOLATION_TT_20261129', 'DIFF_SHUNT_TT_20261129', 'DRAIN_EQUALIZATION_ACCT1_TT_20261207', 'GAIN_ACCT1_TT_20261202', 'GAIN_NEUT_ACCT1_TT_20261203', 'HANDOFF_TARGET_ACCT2_TT_20261204', 'NEUTRALIZATION_ACCT1_TT_20261202', 'PRIMARY_CANCELLATION_ACCT1_TT_20261203', 'PRIMARY_DUMMY_TT_20261129', 'PRIMARY_EDGE_TT_20261129', 'PRIMARY_ISOLATION_ACCT2_TT_20261203', 'PRIMARY_PHASE_TT_20261129', 'PRIMARY_REPLICA_ACCT2_TT_20261203', 'RC_DEGEN_TT_20261128', 'SECONDARY_ACQUISITION_ACCT2_TT_20261207', 'SECONDARY_TIMING_ACCT2_TT_20261202', 'SETTLING_ACCT2_TT_20261202', 'SWITCH_TIMING_ACCT2_TT_20261203', 'TRANSFER_ACCT1_TT_20261201', 'TRANSFER_ACCT2_TT_20261201')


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
    if len(result) != 2391:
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
    return dict(original, index=index, group_index=group, hardware_group=original["hardware_group"] + "_SHUNT_" + mode,
                diagnostic_only=False, study_stage=STAGE, study_account=ACCOUNT, study_mode=mode,
                series_loss_ohm=10, shunt_cap_fF=2, inductive_time_ps={"CAP": 0, "PEAK3": 3, "PEAK6": 6}[mode],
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

LOAD = re.compile(rb"^RTIload([0-7])([pn]) \(vdd (\w+)\) resistor r=([0-9.]+)$", re.M)


def add_peaking(data, case):
    """Split each resistor's unchanged DC value and add the test branch on the same drain."""
    if b"TIpk" in data or b"ti_pk" in data:
        raise ValueError("Peaking branch name collision")
    seen = set()
    def change(match):
        bank, side, drain, r_text = (part.decode("ascii") for part in match.groups())
        expected = ("inn" if side == "p" else "inp") if bank == "0" else (
            "ti_buf" + ("n" if side == "p" else "p") + bank)
        total = float(r_text)
        if drain != expected or (bank, side) in seen or total != float(format(1100/case["parallel_cells"], "g")):
            raise ValueError("Wrong native CML drain wiring or load resistance")
        seen.add((bank, side))
        suffix = bank + side
        winding = "ti_pkw" + suffix
        junction = "ti_pkj" + suffix
        delay = case["inductive_time_ps"]
        loss = case["series_loss_ohm"]
        # Rext + Rwire = the published native DC load. The same extra drain capacitance
        # is present in CAP and both inductive cases; there is no clock or ideal driver.
        lines = [f"RTIload{suffix} ({junction} {drain}) resistor r={total-loss:.8g}",
                 f"RTIpkWire{suffix} (vdd {winding if delay else junction}) resistor r={loss}",
                 f"CTIpk{suffix} ({drain} 0) capacitor c={case['shunt_cap_fF']}f"]
        if delay:
            lines.append(f"LTIpk{suffix} ({winding} {junction}) inductor l={total*delay:.9g}p")
        return "\n".join(lines).encode("ascii")
    result = LOAD.sub(change, data)
    if len(seen) != 16 or len(re.findall(rb"^RTIload", data, re.M)) != 16:
        raise ValueError("Expected sixteen matched differential load branches")
    return result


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
    data = add_peaking(base, case)
    pin = sha256(data).hexdigest()
    if pin in prior_input_hashes():
        raise ValueError("Duplicate physical input")
    diag.update(case=case, control_sha256=control_pin, study_stage=STAGE, study_account=ACCOUNT,
                study_mode=case["study_mode"], cml_output_pair=list(diag["handoff_pair"]),
                secondary_main_pair=list(wave["dac_pair"]), secondary_low_pair=list(wave["low_pair"]))
    meta["portable_sha256"] = pin
    return data, meta

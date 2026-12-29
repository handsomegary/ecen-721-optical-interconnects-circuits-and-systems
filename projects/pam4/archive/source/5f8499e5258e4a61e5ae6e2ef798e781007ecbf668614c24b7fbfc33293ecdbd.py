"""Perturb acquisition lead and downstream feedback independently on measured TARGET inputs."""
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from itertools import product
import json
from pathlib import Path
import os
import re


HERE = Path(__file__).resolve().parent
STAGE, ACCOUNT = "A", "first"
FREEZE_NAME = "PAM4_TI112_ACQUISITION_FREEZE_ACCT1_TT_20261203"
FREEZE_MANIFEST = "62fe8a63b95832124f90d07a16e87265599b73eb98c86721d0e15f07d33b4427"
FREEZE_AUTH = "cd2280da6fb9d2e34e86b938ad230a84f1236c32ce00a9afac9c9669fca44874"
CONTROL_REPORT = "805234b5ef4f061ab64ec981c3ea9695bf0f28be644a100a3ff1910f89415321"
INVENTORY_SHA = "b33c4cf4c8b3f3002e540fddbedfd2dd40bbeafa59b5d1345545c3015b209aee"
CAPTURE_SHA = "d98275cfc142b361729da03e45b769dfac772a087f2ad644c5f4ecb1aea5752f"
PRIOR_INPUT_COUNT = 2607
CONTROL_TAU_PS = 4
EARLY_LEAD_PS = 16
PS = 1e-12
MODES = ("EARLY", "ISO", "EARLY_ISO")
STIMULI = ("plateau", "alternate", "multilevel")
GROUPS = tuple(product((125, 250), (4, 6), (2.5, 5), MODES))
CASE_IDS = tuple(range(len(GROUPS) * len(STIMULI)))
GATE_PAIR = ["ti_freeze_gp", "ti_freeze_gn"]
CONTROL_NODES = ["ti_freeze_blend", "ti_freeze_command"]
ISO_PAIR = ["ti_xfer_p0", "ti_xfer_n0"]


def checked(ok, message):
    if not ok:
        raise ValueError(message)


def sealed_item(path, pin):
    data = path.read_bytes()
    checked(sha256(data).hexdigest() == pin, "Changed dependency: " + path.name)
    return data


@lru_cache(maxsize=1)
def _parent():
    directory = Path(os.environ.get("PAM4_FREEZE_PACKAGE", HERE.parent / FREEZE_NAME)).resolve(strict=True)
    for line in sealed_item(directory / "SHA256SUMS.txt", FREEZE_MANIFEST).decode("ascii").splitlines():
        pin, name = line.split("  ", 1)
        checked(Path(name).name == name, "Invalid native manifest member")
        sealed_item(directory / name, pin)
    auth = json.loads(sealed_item(directory / "AUTHORIZATION.json", FREEZE_AUTH))
    spec = spec_from_file_location("_ti112_measured_freeze", directory / "study_design.py")
    original = module_from_spec(spec)
    spec.loader.exec_module(original)
    return original, auth["portable_sha256"]


@lru_cache(maxsize=1)
def prior_input_hashes():
    records = json.loads(sealed_item(HERE / "prior_pins.json", INVENTORY_SHA))
    original, native_pins = _parent()
    checked(records[FREEZE_NAME]["authorization_sha256"] == FREEZE_AUTH and
            set(records[FREEZE_NAME]["portable_sha256"]) == set(native_pins.values()),
            "Native TARGET inventory mismatch")
    hashes = set(original.prior_input_hashes())
    for record in records.values():
        values = record["portable_sha256"]
        checked(values and all(re.fullmatch(r"[a-f0-9]{64}", v) for v in values), "Invalid prior input")
        hashes.update(values)
    checked(len(hashes) == PRIOR_INPUT_COUNT, "Incomplete prior input inventory")
    return frozenset(hashes)


@lru_cache(maxsize=1)
def evidence():
    fixture = json.loads(sealed_item(HERE / "capture_evidence.json", CAPTURE_SHA))
    checks = fixture["controls"]
    checked(fixture["native_report_sha256"] == CONTROL_REPORT and fixture["native_array"] == "815288"
            and set(checks) == {str(9*f+6+h) for f in range(8) for h in range(3)}, "Incomplete TARGET evidence")
    return checks


def verify_evidence(report_path):
    report = json.loads(sealed_item(Path(report_path), CONTROL_REPORT))
    checked(report["status"] == "complete" and report["accepted_arrays"] == {"A": "815288"}
            and report["completed_cases"] == len(report["cases"]) == 72, "Wrong native acquisition report")
    original, _ = _parent()
    targets = {}
    for c in report["cases"]:
        if c["design"]["study_mode"] != "TARGET":
            continue
        i = c["case_index"]
        r = c["control_case_index"]
        source = original.evidence()[str(r)]
        checked(c["state"] == "measured" and c["design"] == original.case_spec(i)
                and source["portable_sha256"] == c["control_sha256"] and c["array_id"] == "815288",
                "Wrong native TARGET identity")
        slots = source["slots"]
        checked(len(slots) == len(c["rows"]) == 12, "Incomplete native TARGET apertures")
        for slot, row in zip(slots, c["rows"]):
            checked(row["conversion"] == slot["conversion"] and row["target_code"] == slot["target_code"]
                    and row["target_diff_V"] == slot["target_diff_V"]
                    and len(row["measured_edges_s"]) == 3
                    and all(abs(row["measured_edges_s"][j]-slot[k]) < 0.25*PS
                            for j,k in enumerate(("master_s","low_s","main_s"))), "Native TARGET timing differs")
        targets[str(i)] = dict(portable_sha256=c["portable_sha256"], phase_sha256=c["phase_sha256"],
                               measurements_sha256=c["measurements_sha256"], rc_control_case_index=r, slots=slots)
    checked(targets == evidence(), "TARGET fixture differs from original receipts")
    return targets


def case_ids():
    return CASE_IDS


def case_spec(index):
    checked(type(index) is int and index in CASE_IDS, "Unknown track-settling case")
    group, h = divmod(index, 3)
    resistance, cells, hold, mode = GROUPS[group]
    original, _ = _parent()
    j = 9*(index//9) + 6+h
    baseline = original.case_spec(j)
    checked((baseline["study_mode"], baseline["stimulus"], baseline["degeneration_ohm"],
             baseline["parallel_cells"], baseline["hold_fF"], baseline["bypass_tau_ps"]) ==
            ("TARGET", STIMULI[h], resistance, cells, hold, 4), "Native TARGET configuration mismatch")
    return dict(baseline, index=index, group_index=group, hardware_group=baseline["hardware_group"]+"_TRACK_"+mode,
                diagnostic_only=True, study_stage=STAGE, study_account=ACCOUNT, study_mode=mode,
                rc_control_case_index=baseline["control_case_index"], control_case_index=j, control_global_index=j,
                control_local_index=j, control_stage="A", control_hardware_group=baseline["hardware_group"],
                acquisition_lead_ps=EARLY_LEAD_PS if mode != "ISO" else 0, output_isolated=mode != "EARLY")


@lru_cache(maxsize=24)
def _control(index):
    original, pins = _parent()
    raw, meta = original.build(index)
    state = meta["diagnostic"]
    pin = sha256(raw).hexdigest()
    checked(str(index) in evidence() and pin == pins[str(index)] == meta["portable_sha256"]
            == evidence()[str(index)]["portable_sha256"] and state["case"] == original.case_spec(index)
            and state["case"]["study_mode"] == "TARGET" and state["freeze_slots"] == evidence()[str(index)]["slots"],
            "Rebuilt native TARGET input differs from the measured control")
    return raw, meta, pin


def command_points(slots, mode):
    checked(mode in MODES and len(slots) == 12, "Unknown diagnostic mode or conversion count")
    original, _ = _parent()
    if mode == "ISO":
        return original.command_points(slots, "TARGET")
    first = slots[0]["target_diff_V"]
    blend, command = [(0.0,0.0)], [(0.0,first)]
    for i, slot in enumerate(slots):
        master = slot["master_s"]
        start = master - EARLY_LEAD_PS*PS
        end = master + 33*PS
        checked(blend[-1][0] < start-2*PS and start+PS < master < slot["low_s"] < slot["main_s"] < end-PS,
                "Acquisition window would overlap a prior conversion or miss a readout")
        blend.extend([(start,0.0),(start+PS,1.0),(master+32*PS,1.0),(end,0.0)])
        if i:
            command.append((start-2*PS,slot["target_diff_V"]))
        command.append((end,slot["target_diff_V"]))
    return blend, command


def advance_target(raw, slots):
    original, _ = _parent()
    for name, node, expected, new in zip(("VTIfreezeBlend", "VTIfreezeCommand"), CONTROL_NODES,
                                        original.command_points(slots, "TARGET"), command_points(slots, "EARLY")):
        old_line = (original.pwl(name, node, expected)+"\n").encode("ascii")
        new_line = (original.pwl(name, node, new)+"\n").encode("ascii")
        checked(raw.count(old_line) == 1, "Native acquisition drive has changed")
        raw = raw.replace(old_line, new_line)
    return raw


def isolate_output(raw, case, saved):
    """Move bank zero's load and CML transistor drains together, buffer each native output independently."""
    checked(not any(x in raw for x in (b"ETIXfer",b"ti_xfer_",b"RTIXfer")), "Isolation name collision")
    load = format(case["load_per_cell_ohm"] / case["parallel_cells"], "g")
    drivers = []
    for side, opposite in (("p","n"), ("n","p")):
        out,drain = "in"+side, "ti_xfer_"+side+"0"
        from_load = f"RTIload0{opposite} (vdd {out}) resistor r={load}\n".encode()
        checked(raw.count(from_load) == 1, "Changed original drain resistance")
        raw = raw.replace(from_load, from_load.replace((" "+out+")").encode(),(" "+drain+")").encode()))
        for cell in range(case["parallel_cells"]):
            card = f"MTIin0{opposite}_{cell} ({out} ti_freeze_g{opposite} ti_emit{opposite}0_{cell} 0) ".encode()
            checked(raw.count(card) == 1, "Changed native differential input device")
            raw = raw.replace(card,card.replace(("("+out+" ").encode(),("("+drain+" ").encode()))
        drivers.append(f"ETIXfer0{side} ({out} 0 {drain} 0) vcvs gain=1")
    anchor = b"\nRTIload0p "
    line = ("save "+" ".join(saved)+"\n").encode()
    checked(raw.count(anchor) == raw.count(line) == 1, "Unexpected probe or circuit layout")
    return raw.replace(anchor,b"\n"+"\n".join(drivers).encode()+anchor).replace(
        line,line[:-1]+b" "+" ".join(ISO_PAIR).encode()+b"\n")


def build(index):
    case = case_spec(index)
    raw, base, control_pin = _control(case["control_case_index"])
    meta = deepcopy(base)
    diag,wave = meta["diagnostic"],meta["wave"]
    checked(diag["active_bank"] == diag["active_branch"] == 0 and diag["cml_input_pair"] == GATE_PAIR
            and diag["handoff_pair"] == ["inp","inn"] and wave["dac_pair"] == ["mp","mn"]
            and wave["low_pair"] == ["lp","ln"], "Unexpected physical bank, differential pair, or SAR")
    if case["acquisition_lead_ps"]:
        raw = advance_target(raw,diag["freeze_slots"])
    if case["output_isolated"]:
        raw = isolate_output(raw,case,wave["saved_signals"])
        wave["saved_signals"].extend(ISO_PAIR)
    diag.update(case=case, control_sha256=control_pin, study_mode=case["study_mode"],
                cml_output_pair=list(ISO_PAIR if case["output_isolated"] else diag["handoff_pair"]))
    pin = sha256(raw).hexdigest()
    checked(pin not in prior_input_hashes(), "Duplicate prior physical input")
    meta["portable_sha256"] = pin
    return raw, meta

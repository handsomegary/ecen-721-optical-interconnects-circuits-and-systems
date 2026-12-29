"""Reconstruct nominal isolated controls and test a fixed differential scale or a drain shunt."""
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import math
import os
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent
TRACK_NAME = "PAM4_TI112_CML_TRACK_SETTLING_ACCT1_TT_20261207"
TRACK_MANIFEST = "e7f3d2794778bb4b47c948daa40be207d4f43277b2d8ee839e9be9302f3ab524"
TRACK_AUTH = "0b27e6841cf68b1eea1fa342f67d9153ad2bd1ab9cd3360e64801a0e7f19f4ab"
CONTROL_REPORT = "f0e6cbf175fa91aaabe093b2a9b35767a021db3cdf25a745d304c3cd2cc08730"
PAIRED_SHA = "cfe491e011f98bf73e883d458e8dcbdd4b3ad2c6c0b70a8431dcdad36b918734"
INVENTORY_SHA = "b93ba01df93bb7b5b19fff9b7d65e8e2b673363e7f31badd52994ef655e8d048"
CALIBRATION_SHA = "902fe90f5fea7a75bccb6837641e3b4d2791952b570735d1afac42543864f6cd"
PRIOR_INPUT_COUNT = 2727
STAGE, ACCOUNT = "A", "first"
CONTROL_TAU_PS = 4
PS = 1e-12
LSB_V = 0.00078125
MODES = ("SCALE", "SHUNT")
STIMULI = ("plateau", "alternate", "multilevel")
CASE_IDS = tuple(range(48))
ISO_INDICES = tuple(9*f + 3 + h for f in range(8) for h in range(3))
GATE_PAIR = ["ti_freeze_gp", "ti_freeze_gn"]
CONTROL_NODES = ["ti_freeze_blend", "ti_freeze_command"]
ISO_PAIR = ["ti_xfer_p0", "ti_xfer_n0"]


def checked(condition, message):
    if not condition:
        raise ValueError(message)


def sealed(path, expected):
    data = path.read_bytes()
    checked(sha256(data).hexdigest() == expected, "Changed sealed input: " + path.name)
    return data


@lru_cache(maxsize=1)
def _parent():
    directory = Path(os.environ.get("PAM4_TRACK_PACKAGE", HERE.parent / TRACK_NAME)).resolve(strict=True)
    manifest = sealed(directory / "SHA256SUMS.txt", TRACK_MANIFEST)
    for line in manifest.decode("ascii").splitlines():
        pin, name = line.split("  ", 1)
        checked(name == Path(name).name, "Invalid parent manifest path")
        sealed(directory / name, pin)
    auth = json.loads(sealed(directory / "AUTHORIZATION.json", TRACK_AUTH))
    spec = spec_from_file_location("_ti112_native_track_inputs", directory / "study_design.py")
    native = module_from_spec(spec)
    spec.loader.exec_module(native)
    return native, auth["portable_sha256"]


@lru_cache(maxsize=1)
def prior_input_hashes():
    prior = json.loads(sealed(HERE / "prior_pins.json", INVENTORY_SHA))
    hashes = {pin for parent in prior.values() for pin in parent["portable_sha256"]}
    native, pins = _parent()
    checked(prior[TRACK_NAME]["authorization_sha256"] == TRACK_AUTH
            and set(prior[TRACK_NAME]["portable_sha256"]) == set(pins.values())
            and len(hashes) == PRIOR_INPUT_COUNT and native.prior_input_hashes() <= hashes
            and all(re.fullmatch("[0-9a-f]{64}", pin) for pin in hashes),
            "Incomplete prior native input inventory")
    return frozenset(hashes)


def derive_calibration(report, paired):
    native, pins = _parent()
    checked(report["accepted_arrays"] == {"A": "832632"} and report["status"] == "complete"
            and report["completed_cases"] == len(report["cases"]) == 72
            and paired["array_id"] == "832632" and paired["trial_sha256"] == CONTROL_REPORT,
            "Missing native track measurements")
    pairs = {}
    for row in paired["paired_apertures"]:
        key = row["family"], row["history"], row["conversion"], row["edge"]
        checked(key not in pairs, "Duplicate paired observation")
        pairs[key] = row
    checked(len(pairs) == 576, "Incomplete matched native apertures")
    controls = {}
    training = {125: [], 250: []}
    for j in ISO_INDICES:
        case = report["cases"][j]
        spec = native.case_spec(j)
        i = spec["control_case_index"]
        source = native.evidence()[str(i)]
        checked(case["case_index"] == j and case["state"] == "measured" and case["array_id"] == "832632"
                and case["design"] == spec and spec["study_mode"] == "ISO"
                and case["portable_sha256"] == pins[str(j)] and case["control_sha256"] == source["portable_sha256"]
                and len(case["rows"]) == len(source["slots"]) == 12, "Invalid native ISO control")
        controls[str(j)] = dict(portable_sha256=pins[str(j)], phase_sha256=case["phase_sha256"],
                                measurements_sha256=case["measurements_sha256"],
                                rc_control_case_index=spec["rc_control_case_index"], slots=source["slots"])
        family = spec["control_hardware_group"].removesuffix("_FREEZE_TARGET")
        for slot, row in zip(source["slots"], case["rows"]):
            t, code = row["conversion"], row["target_code"]
            checked(t == slot["conversion"] and code == slot["target_code"]
                    and row["target_diff_V"] == slot["target_diff_V"], "Native slot mismatch")
            for edge in ("low", "main"):
                paired_row = pairs[family, spec["stimulus"], t, edge]
                arm = paired_row["arms"]["ISO"]
                seen = row["handoff_at_"+edge]
                x, error = row["target_diff_V"]/LSB_V, seen["target_error_lsb"]
                y = x + error
                checked(paired_row["target_code"] == code and arm["target_diff_V"] == row["target_diff_V"]
                        and arm["signed_error_lsb"] == error and math.isclose(y, seen["diff_V"]/LSB_V, abs_tol=1e-10),
                        "Native and paired transfer measurements differ")
                if spec["stimulus"] == "plateau" and code in (0,127):
                    training[spec["degeneration_ohm"]].append(dict(case_index=j, conversion=t,
                          edge=edge, target_code=code, target_lsb=x, measured_lsb=y))
    by_d = {}
    for d, observations in training.items():
        checked(len(observations) == 16, "Training requires two codes, two edges and four families per degeneration")
        xy = math.fsum(r["target_lsb"] * r["measured_lsb"] for r in observations)
        yy = math.fsum(r["measured_lsb"] * r["measured_lsb"] for r in observations)
        gain = xy / yy
        checked(0 < gain < 1, "Calibration must attenuate the measured differential swing")
        by_d[str(d)] = dict(scale=gain, observations=observations)
    return dict(schema="ti112_cml_iso_endpoint_calibration_v1", control_array="832632",
                native_report_sha256=CONTROL_REPORT, paired_comparison_sha256=PAIRED_SHA, lsb_V=LSB_V,
                fit="sum(target_lsb * measured_lsb) / sum(measured_lsb ** 2); zero intercept",
                by_degeneration=by_d, controls=controls)


@lru_cache(maxsize=1)
def calibration():
    return json.loads(sealed(HERE / "calibration.json", CALIBRATION_SHA))


def evidence():
    return calibration()["controls"]


def verify_evidence(report_path, paired_path=None):
    report_path = Path(report_path)
    if paired_path is None:
        paired_path = os.environ.get("PAM4_TRACK_COMPARISON", report_path.with_name("paired_comparison.json"))
    measured = derive_calibration(json.loads(sealed(report_path, CONTROL_REPORT)), json.loads(sealed(Path(paired_path), PAIRED_SHA)))
    checked(measured == calibration(), "Control receipts or rederived calibration changed")
    return measured["controls"]


def case_ids():
    return CASE_IDS


def case_spec(index):
    checked(type(index) is int and index in CASE_IDS, "Unknown split differential-scale case")
    group, h = divmod(index, 3)
    f, m = divmod(group, 2)
    j = 9*f + 3 + h
    native, _ = _parent()
    control = native.case_spec(j)
    mode = MODES[m]
    scale = calibration()["by_degeneration"][str(control["degeneration_ohm"])]["scale"]
    resistance = 2*(control["load_per_cell_ohm"]/control["parallel_cells"])*scale/(1-scale)
    checked(control["stimulus"] == STIMULI[h] and control["study_mode"] == "ISO"
            and control["output_isolated"] and control["acquisition_lead_ps"] == 0, "Incorrect timing or load")
    return dict(control, index=index, group_index=group, hardware_group=control["hardware_group"]+"_"+mode,
                control_case_index=j, control_global_index=j, control_local_index=j, control_stage="A",
                control_hardware_group=control["hardware_group"], study_mode=mode,
                differential_scale=scale, buffer_differential_gain=scale if mode=="SCALE" else 1.0,
                shunt_ohm=resistance if mode=="SHUNT" else None)


def command_points(slots, mode):
    checked(mode in MODES, "Unknown trial mode")
    return _parent()[0].command_points(slots, "ISO")


@lru_cache(maxsize=24)
def _control(index):
    checked(type(index) is int and index in ISO_INDICES, "Wrong nominal ISO input index")
    native, pins = _parent()
    raw, meta = native.build(index)
    pin = sha256(raw).hexdigest()
    checked(meta["diagnostic"]["case"] == native.case_spec(index) and meta["diagnostic"]["cml_output_pair"] == ISO_PAIR
            and meta["diagnostic"]["handoff_pair"] == ["inp","inn"] and pin == meta["portable_sha256"]
            == evidence()[str(index)]["portable_sha256"] == pins[str(index)], "Native ISO control differs")
    return raw, meta, pin


def change_transfer(raw, case):
    # The sealed ISO pair already drives the secondary switches without loading the native drains.
    p = b"ETIXfer0p (inp 0 ti_xfer_p0 0) vcvs gain=1\n"
    n = b"ETIXfer0n (inn 0 ti_xfer_n0 0) vcvs gain=1\n"
    drivers = p+n
    checked(raw.count(drivers)==1 and b"ti_scale_adj" not in raw and b"RTIScale" not in raw,
            "Missing ISO drivers or transfer element name collision")
    if case["study_mode"] == "SHUNT":
        r = case["shunt_ohm"]
        checked(math.isfinite(r) and r > 0, "Invalid differential drain resistor")
        shunt = f"RTIScaleShunt (ti_xfer_p0 ti_xfer_n0) resistor r={r:.17g}\n".encode("ascii")
        return raw.replace(drivers, shunt+drivers)
    a = case["buffer_differential_gain"]
    checked(case["study_mode"] == "SCALE" and 0 < a < 1, "Invalid differential attenuation")
    # Opposite control polarities add equal and opposite voltages to the original unity followers.
    g = format((1-a)/2, ".17g")
    attenuated = p.replace(b"(inp 0", b"(inp ti_scale_adj_p") + n.replace(b"(inn 0", b"(inn ti_scale_adj_n")
    trims = (f"ETIScaleP (ti_scale_adj_p 0 ti_xfer_n0 ti_xfer_p0) vcvs gain={g}\n"
             f"ETIScaleN (ti_scale_adj_n 0 ti_xfer_p0 ti_xfer_n0) vcvs gain={g}\n").encode("ascii")
    return raw.replace(drivers, attenuated+trims)


def build(index):
    case = case_spec(index)
    raw, base, pin = _control(case["control_case_index"])
    trial = change_transfer(raw, case)
    meta = deepcopy(base)
    meta["diagnostic"].update(case=case, control_sha256=pin, study_mode=case["study_mode"])
    meta["portable_sha256"] = sha256(trial).hexdigest()
    checked(meta["portable_sha256"] not in prior_input_hashes(), "Duplicate previously authorized input")
    return trial, meta

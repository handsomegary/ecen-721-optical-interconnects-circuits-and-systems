"""Complete a two-factor secondary TG strength comparison on measured R0 BOTH inputs."""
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
STAGE, ACCOUNT = "A", "second"
CONTROL_TAU_PS = 8
STIMULI = ("plateau", "alternate", "multilevel")
MODES = ("MAIN_ONLY", "LOW_ONLY")
ARM_PARALLEL = {"MAIN_ONLY": (4, 1), "LOW_ONLY": (2, 2)}
EARLY_MODES = ()
GROUPS = tuple(product((125, 250), (4, 6), (2.5, 5), MODES))
CASE_IDS = tuple(range(len(GROUPS) * len(STIMULI)))
CONTROL_NODES = ["ti_target_blend", "ti_target_command"]
TARGET_NAME = "PAM4_TI112_HANDOFF_TARGET_ACCT2_TT_20261204"
TARGET_MANIFEST = "1e8de7b556ea2690a0bc0efe8393175dcf95cfec120a5446865c8457c5d036bb"
TARGET_AUTH = "c1983ba8b69ff8b461c874e526040c869400d496a1ddb3f4400e0c342d4d55e9"
CONTROL_REPORT = "e307bd78edf5eb332293258bc18be7e199b8523c202d6b9c5f3adb822c7027f3"
ACQUISITION_NAME = "PAM4_TI112_SECONDARY_ACQUISITION_ACCT2_TT_20261207"
ACQUISITION_MANIFEST = "24c85f69753bf8f23a220d87e9d79a248e9aeead4af9dde2b6c35b873a1ff5b3"
ACQUISITION_AUTH = "4996b9dfbba9af97326881eca219cc9d6d68dc5fd600f2545bba2903ab859ef3"
STRONG_REPORT = "e362433f4c3fedd220ed8f34cae72aa5308c31ca3306b5b6a67bd8a8b8137058"
EVIDENCE_SHA = "882422421f35a4557b064f79a2e682b6a86c5f6fc9dc482d4a673f8e9a90e00b"
INVENTORY_SHA = "b707ed7968df3520a338d22266a114711ecc046a63f08173167eb4d3b51f7e90"
PRIOR_INPUT_COUNT = 2679


def checked(condition, message):
    if not condition:
        raise ValueError(message)


def sealed(path, digest):
    data = Path(path).read_bytes()
    checked(sha256(data).hexdigest() == digest, "Changed sealed evidence: " + Path(path).name)
    return data


@lru_cache(maxsize=1)
def _acquisition():
    directory = Path(os.environ.get("PAM4_ACQUISITION_PACKAGE", HERE.parent / ACQUISITION_NAME))
    for line in sealed(directory / "SHA256SUMS.txt", ACQUISITION_MANIFEST).decode("ascii").splitlines():
        pin, name = line.split("  ", 1)
        checked(Path(name).name == name, "Invalid native package member")
        sealed(directory / name, pin)
    auth = json.loads(sealed(directory / "AUTHORIZATION.json", ACQUISITION_AUTH))
    spec = spec_from_file_location("_ti112_measured_secondary", directory / "study_design.py")
    native = module_from_spec(spec)
    spec.loader.exec_module(native)
    checked((native.TARGET_NAME, native.TARGET_MANIFEST, native.TARGET_AUTH, native.CONTROL_REPORT) ==
            (TARGET_NAME, TARGET_MANIFEST, TARGET_AUTH, CONTROL_REPORT), "Unbound native target package")
    return native, auth["portable_sha256"]


def _parent():
    return _acquisition()[0]._parent()


def _control(index):
    return _acquisition()[0]._control(index)


@lru_cache(maxsize=1)
def prior_input_hashes():
    records = json.loads(sealed(HERE / "prior_pins.json", INVENTORY_SHA))
    result = set()
    for record in records.values():
        pins = record["portable_sha256"]
        checked(pins and all(re.fullmatch(r"[a-f0-9]{64}", pin) for pin in pins)
                and re.fullmatch(r"[a-f0-9]{64}", record["authorization_sha256"]), "Invalid prior inventory")
        result.update(pins)
    for name, auth, pins in [(ACQUISITION_NAME, ACQUISITION_AUTH, _acquisition()[1]),
                             (TARGET_NAME, TARGET_AUTH, _parent()[1])]:
        checked(records[name]["authorization_sha256"] == auth
                and set(records[name]["portable_sha256"]) == set(pins.values()), "Changed endpoint pins")
    checked(len(result) == PRIOR_INPUT_COUNT and _acquisition()[0].prior_input_hashes() <= result,
            "Incomplete previous physical inputs")
    return frozenset(result)


@lru_cache(maxsize=1)
def _fixture():
    fixture = json.loads(sealed(HERE / "capture_evidence.json", EVIDENCE_SHA))
    nominal = {str(9*f+6+h) for f in range(8) for h in range(3)}
    strong = {str(9*f+3+h) for f in range(8) for h in range(3)}
    checked((fixture["native_array"], fixture["native_report_sha256"], fixture["strong_array"],
             fixture["strong_report_sha256"]) == ("817838", CONTROL_REPORT, "827610", STRONG_REPORT)
            and set(fixture["controls"]) == nominal and set(fixture["strong_controls"]) == strong,
            "Incorrect endpoint capture fixture")
    return fixture


def evidence():
    return _fixture()["controls"]


def strong_evidence():
    return _fixture()["strong_controls"]


def verify_evidence(report_path, strong_path=None):
    native, pins = _acquisition()
    checked(native.verify_evidence(report_path) == evidence(), "Changed native BOTH captures")
    if strong_path is None:
        default = HERE.parent / (ACQUISITION_NAME + "_RESULTS") / "collect_827610" / "study_report.json"
        strong_path = os.environ.get("PAM4_STRONG_REPORT", default)
    report = json.loads(sealed(strong_path, STRONG_REPORT))
    checked(report["status"] == "complete" and report["completed_cases"] == 72
            and report["accepted_arrays"] == {"A": "827610"}, "Incomplete native STRONG report")
    actual = {}
    for case in report["cases"]:
        k = case["case_index"]
        if case["design"]["study_mode"] != "STRONG":
            continue
        spec = native.case_spec(k)
        j = spec["control_case_index"]
        checked(str(k) not in actual and case["design"] == spec and case["state"] == "measured"
                and case["array_id"] == "827610" and case["portable_sha256"] == pins[str(k)]
                and case["control_sha256"] == evidence()[str(j)]["portable_sha256"]
                and case["control_phase_sha256"] == evidence()[str(j)]["phase_sha256"]
                and case["control_measurements_sha256"] == evidence()[str(j)]["measurements_sha256"]
                and len(case["rows"]) == len(case["raw_decisions"]) == 12,
                "Wrong measured nominal-to-STRONG pairing")
        actual[str(k)] = {key: case[key] for key in ("portable_sha256", "phase_sha256", "measurements_sha256")}
    checked(actual == strong_evidence(), "Incomplete STRONG pins and measurements")
    return evidence()


def case_ids():
    return CASE_IDS


def case_spec(index):
    checked(type(index) is int and index in CASE_IDS, "Unknown split-switch trial")
    group, h = divmod(index, len(STIMULI))
    resistance, cells, hold, mode = GROUPS[group]
    native, _ = _acquisition()
    k = len(STIMULI) * native.GROUPS.index((resistance, cells, hold, "STRONG")) + h
    strong = native.case_spec(k)
    j = strong["control_case_index"]
    nominal = _parent()[0].case_spec(j)
    checked((strong["study_mode"], strong["stimulus"], strong["secondary_main_parallel"],
             strong["secondary_low_parallel"], nominal["study_mode"], nominal["stimulus"]) ==
            ("STRONG", STIMULI[h], 4, 2, "BOTH", STIMULI[h]), "Unmatched family, history or endpoint")
    main, low = ARM_PARALLEL[mode]
    return dict(strong, index=index, group_index=group, study_mode=mode,
                hardware_group=nominal["hardware_group"] + "_SPLIT_" + mode,
                secondary_main_parallel=main, secondary_low_parallel=low, strong_control_case_index=k)


def command_points(slots, mode):
    checked(mode in MODES, "Unknown split-switch mode")
    return _acquisition()[0].command_points(slots, "STRONG")


def split_input(nominal, strong, mode):
    """Select the measured MAIN or LOW increment from the native simultaneous resize."""
    checked(mode in MODES, "Unknown split-switch mode")
    base = iter(nominal.splitlines(keepends=True))
    original = next(base, None)
    added = {"MAIN_ONLY": [], "LOW_ONLY": []}
    selected = []
    main_names = {b"XTIM3", b"XTIM4", b"XTrackpC", b"XTrackpD", b"XTracknC", b"XTracknD"}
    low_names = {b"XTIL_2", b"XLowTrackp_2", b"XLowTrackn_2"}
    for line in strong.splitlines(keepends=True):
        if line == original:
            selected.append(line)
            original = next(base, None)
            continue
        name = line.split(None, 1)[0] if line.strip() else b""
        checked(name in main_names | low_names and line.endswith(b") SAR_TG\n"),
                "Native endpoint includes another electrical change")
        bank = "MAIN_ONLY" if name in main_names else "LOW_ONLY"
        added[bank].append(name)
        if bank == mode:
            selected.append(line)
    checked(original is None and sorted(added["MAIN_ONLY"]) == sorted(main_names)
            and sorted(added["LOW_ONLY"]) == sorted(low_names),
            "Incomplete main/low physical P/N and proxy switch increments")
    return b"".join(selected)


@lru_cache(maxsize=24)
def _endpoints(j, k):
    native, pins = _acquisition()
    data, meta, pin = _control(j)
    checked(evidence()[str(j)]["portable_sha256"] == pin and native.case_spec(k)["control_case_index"] == j,
            "Wrong nominal physical control")
    strong, strong_meta = native.build(k)
    checked(sha256(strong).hexdigest() == pins[str(k)] == strong_evidence()[str(k)]["portable_sha256"]
            and strong_meta["diagnostic"]["case"]["study_mode"] == "STRONG",
            "Wrong native STRONG physical input")
    return data, meta, pin, strong


def build(index):
    spec = case_spec(index)
    j, k = spec["control_case_index"], spec["strong_control_case_index"]
    base, nominal, pin, strong = _endpoints(j, k)
    data = split_input(base, strong, spec["study_mode"])
    meta = deepcopy(nominal)
    slots = _acquisition()[0].capture_slots(j, nominal, pin)
    checked(evidence()[str(j)]["slots"] == slots, "Wrong native capture time base")
    meta["diagnostic"].update(case=spec, control_sha256=pin, study_mode=spec["study_mode"], target_slots=deepcopy(slots))
    meta["portable_sha256"] = sha256(data).hexdigest()
    checked(meta["portable_sha256"] not in prior_input_hashes(), "Duplicate historical physical input")
    return data, meta

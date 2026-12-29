"""Test four parallel main transmission gates on the measured SCALE fixture."""
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path


HERE = Path(__file__).resolve().parent
SCALE_NAME = "PAM4_TI112_CML_DIFF_SCALE_ACCT1_TT_20261208"
SCALE_MANIFEST = "5c5d0ee626ac318b42f64ce2dc8d90639f7613e1fdf674709a824fd01ac7f771"
SCALE_AUTH = "58c5fbc2781ac77ad973daf883c55b7a336d91ee91187e350fad2e431dc22db2"
CONTROL_REPORT = "3e8f94920fcb0bcb9e20db85fe24e0eadd432c2c73219b8fb75db9a5663ae6b3"
PAIRED_SHA = "952d44405083c893f7f1e4fc28686b25a6416a0004e07aeb1175e4e7b79c00d4"
EVIDENCE_SHA = "99ec676bf6a8550ef62ef152dca30f58a430a072dae5c6857c04989e9d218d1a"
INVENTORY_SHA = "3a980707d178e00d57e80f109f2e31b2482e32c9f8a9de627e2dae8c74bdf572"
PRIOR_INPUT_COUNT = 2823
STAGE, ACCOUNT = "A", "first"
MODES = ("SCALE_MAIN4",)
EARLY_MODES = ()
CONTROL_TAU_PS = 4
PS = 1e-12
LSB_V = 0.00078125
CASE_IDS = tuple(range(24))
STIMULI = ("plateau", "alternate", "multilevel")
SCALE_INDICES = tuple(6*f+h for f in range(8) for h in range(3))
GATE_PAIR = ["ti_freeze_gp", "ti_freeze_gn"]
CONTROL_NODES = ["ti_freeze_blend", "ti_freeze_command"]
ISO_PAIR = ["ti_xfer_p0", "ti_xfer_n0"]


def checked(condition, message):
    if not condition:
        raise ValueError(message)


def sealed(path, pin):
    data = Path(path).read_bytes()
    checked(sha256(data).hexdigest() == pin, "Changed input: " + Path(path).name)
    return data


@lru_cache(maxsize=1)
def _parent():
    directory = Path(os.environ.get("PAM4_SCALE_PACKAGE", HERE.parent / SCALE_NAME)).resolve(strict=True)
    for line in sealed(directory/"SHA256SUMS.txt", SCALE_MANIFEST).decode("ascii").splitlines():
        pin, name = line.split("  ", 1)
        checked(Path(name).name == name, "Unexpected parent manifest path")
        sealed(directory/name, pin)
    authorization = json.loads(sealed(directory/"AUTHORIZATION.json", SCALE_AUTH))
    spec = spec_from_file_location("_native_scale_r1_main4_control", directory/"study_design.py")
    native = module_from_spec(spec)
    spec.loader.exec_module(native)
    return native, authorization["portable_sha256"]


@lru_cache(maxsize=1)
def prior_input_hashes():
    inventory = json.loads(sealed(HERE/"prior_pins.json", INVENTORY_SHA))
    native, pins = _parent()
    prior = {pin for record in inventory.values() for pin in record["portable_sha256"]}
    checked(inventory[SCALE_NAME]["authorization_sha256"] == SCALE_AUTH
            and set(inventory[SCALE_NAME]["portable_sha256"]) == set(pins.values())
            and native.prior_input_hashes() <= prior and len(prior) == PRIOR_INPUT_COUNT,
            "Incomplete prior-input inventory")
    return frozenset(prior)


@lru_cache(maxsize=1)
def evidence():
    record = json.loads(sealed(HERE/"control_evidence.json", EVIDENCE_SHA))
    checked(record["control_array"] == "833918" and record["control_report_sha256"] == CONTROL_REPORT
            and record["paired_comparison_sha256"] == PAIRED_SHA
            and set(record["controls"]) == set(map(str,SCALE_INDICES)), "Invalid SCALE control evidence")
    return record["controls"]


def verify_evidence(report_path, paired_path=None):
    path = Path(report_path)
    report = json.loads(sealed(path, CONTROL_REPORT))
    paired = json.loads(sealed(paired_path or os.environ.get("PAM4_SCALE_COMPARISON", path.with_name("paired_comparison.json")), PAIRED_SHA))
    native, pins = _parent()
    checked(report["status"] == "complete" and report["planned_cases"] == report["completed_cases"] == 48
            and report["accepted_arrays"] == {"A":"833918"} and report["authorization_sha256"] == SCALE_AUTH
            and report["manifest_sha256"] == SCALE_MANIFEST and paired["trial_array"] == "833918"
            and paired["trial_sha256"] == CONTROL_REPORT and paired["fully_comparable_apertures"] == 576,
            "Incomplete or mismatched SCALE predecessor")
    for j in SCALE_INDICES:
        c = report["cases"][j]
        spec = native.case_spec(j)
        e = evidence()[str(j)]
        checked(c["case_index"] == j and c["state"] == "measured" and c["design"] == spec
                and spec["study_mode"] == "SCALE" and c["portable_sha256"] == pins[str(j)]
                and all(c[k] == e[k] for k in ("portable_sha256","measurements_sha256","phase_sha256"))
                and e["slots"] == native.evidence()[str(spec["control_case_index"])]["slots"]
                and spec["rc_control_case_index"] == e["rc_control_case_index"], "Mismatched native control")
        for slot, row in zip(e["slots"], c["rows"], strict=True):
            checked(row["conversion"] == slot["conversion"] and row["target_code"] == slot["target_code"]
                    and row["target_diff_V"] == slot["target_diff_V"] and row["handoff_diff_pass"] is True,
                    "Unexpected measured SCALE condition")
    return evidence()


def case_ids():
    return CASE_IDS


def case_spec(index):
    checked(type(index) is int and index in CASE_IDS, "Unknown SCALE_MAIN4 case")
    f, h = divmod(index, 3)
    j = 6*f+h
    source = _parent()[0].case_spec(j)
    checked(source["study_mode"] == "SCALE" and source["stimulus"] == STIMULI[h]
            and source["output_isolated"] and source["shunt_ohm"] is None and source["bypass_tau_ps"] == 4,
            "Wrong source SCALE design")
    return dict(source, index=index, group_index=f, study_mode=MODES[0],
                hardware_group=source["hardware_group"]+"_MAIN4", control_case_index=j,
                control_local_index=j, control_global_index=j, control_hardware_group=source["hardware_group"],
                secondary_main_parallel=4, secondary_low_parallel=1)


def command_points(slots, mode):
    checked(mode == MODES[0], "Unexpected main-switch mode")
    return _parent()[0].command_points(slots, "SCALE")


@lru_cache(maxsize=24)
def _control(index):
    checked(type(index) is int and index in SCALE_INDICES, "Invalid measured SCALE case")
    native, pins = _parent()
    raw, meta = native.build(index)
    pin = sha256(raw).hexdigest()
    checked(pin == pins[str(index)] == meta["portable_sha256"] == evidence()[str(index)]["portable_sha256"]
            and meta["diagnostic"]["case"] == native.case_spec(index)
            and meta["diagnostic"]["freeze_slots"] == evidence()[str(index)]["slots"],
            "Native SCALE input or fixture mismatch")
    return raw, meta, pin


def strengthen_main(raw):
    lines = raw.decode("ascii").splitlines(keepends=True)
    names = [line.split(maxsplit=1)[0] for line in lines if line.strip()]
    # One definition supplies the same physical loading to both polarities on the 63 proxy lanes.
    proxies = []
    for lane in range(1,64):
        for side in "pn":
            bus = f"ti_buf{side}{lane%8}" if lane%8 else "in"+side
            proxies.append(f"XTIproxy{lane}{side} ({bus} ti_tm_{lane} ti_tmb_{lane} ti_tl_{lane} ti_tlb_{lane} vdd rcm) TIProxy\n")
    checked(sorted(line for line in lines if line.endswith(") TIProxy\n")) == sorted(proxies)
            and lines.count("subckt TIProxy (out tm tmb tl tlb supply refcm)\n") == 1, "Proxy bank or phase mismatch")
    low_units = {"XTIL": "(l out tl tlb supply) SAR_TG"}
    main_units = [("XTIM", "1234", "(m out tm tmb supply) SAR_TG")]
    for side in "pn":
        main_units.append(("XTrack"+side, "ABCD", f"(m{side} in{side} track trackb vdd) SAR_TG"))
        low_units["XLowTrack"+side] = f"(l{side} in{side} lowtrack lowtrackb vdd) SAR_TG"
    for name, terminals in low_units.items():
        checked(names.count(name) == 1 and lines.count(f"{name} {terminals}\n") == 1
                and not any(n.startswith(name+"_") for n in names), "Unexpected LOW unit or extra copy")
    for prefix, labels, terminals in main_units:
        cards = [f"{prefix}{suffix} {terminals}\n" for suffix in labels]
        checked(all(names.count(prefix+suffix) == 1 for suffix in labels[:2])
                and all(lines.count(card) == 1 for card in cards[:2])
                and not any(prefix+suffix in names for suffix in labels[2:]), "Unexpected MAIN unit count or wiring")
        lines[lines.index(cards[1])+1:lines.index(cards[1])+1] = cards[2:]
    return "".join(lines).encode("ascii")


def build(index):
    trial = case_spec(index)
    raw, base, pin = _control(trial["control_case_index"])
    data = strengthen_main(raw)
    meta = deepcopy(base)
    meta["diagnostic"].update(case=trial, study_mode=MODES[0], control_sha256=pin)
    meta["portable_sha256"] = sha256(data).hexdigest()
    checked(meta["portable_sha256"] not in prior_input_hashes(), "Duplicate earlier circuit input")
    return data, meta

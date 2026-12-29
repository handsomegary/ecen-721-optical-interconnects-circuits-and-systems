"""Place identically sized dummy TGs on the measured secondary plates and vary their clock polarity."""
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
TARGET_NAME = "PAM4_TI112_SECONDARY_ACQUISITION_ACCT2_TT_20261207"
TARGET_MANIFEST = "24c85f69753bf8f23a220d87e9d79a248e9aeead4af9dde2b6c35b873a1ff5b3"
TARGET_AUTH = "4996b9dfbba9af97326881eca219cc9d6d68dc5fd600f2545bba2903ab859ef3"
CONTROL_REPORT = "e362433f4c3fedd220ed8f34cae72aa5308c31ca3306b5b6a67bd8a8b8137058"
EVIDENCE_SHA = "55994fb3e3b20010f6349d5bdeb3b5d91a19597fc84ef64fa3ec652be3abb04b"
INVENTORY_SHA = "ae1c75da72a1aae06e8edb28779c0e75f0739e0910ed4ed9941a54ed0f1f758e"
STIMULI = ("plateau", "alternate", "multilevel")
MODES = ("PARK", "ANTI", "SYNC")
EARLY_MODES = ()
CONTROL_NODES = ["ti_target_blend", "ti_target_command"]
GROUPS = tuple(product((125, 250), (4, 6), (2.5, 5), MODES))
CASE_IDS = tuple(range(72))
PRIOR_COUNT = 2391


def case_ids():
    return CASE_IDS


@lru_cache(maxsize=1)
def _parent():
    directory = Path(os.environ.get("PAM4_ACQUISITION_PACKAGE", HERE.parent / TARGET_NAME)).resolve(strict=True)
    manifest = (directory / "SHA256SUMS.txt").read_bytes()
    if sha256(manifest).hexdigest() != TARGET_MANIFEST:
        raise ValueError("Incorrect 827610 parent package")
    for line in manifest.decode("ascii").splitlines():
        pin, name = line.split("  ", 1)
        if Path(name).name != name or sha256((directory / name).read_bytes()).hexdigest() != pin:
            raise ValueError("Incorrect acquisition package member " + name)
    auth = (directory / "AUTHORIZATION.json").read_bytes()
    if sha256(auth).hexdigest() != TARGET_AUTH:
        raise ValueError("Wrong acquisition authorization")
    spec = spec_from_file_location("_ti112_secondary_acquisition_parent", directory / "study_design.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, json.loads(auth)["portable_sha256"]


@lru_cache(maxsize=1)
def prior_input_hashes():
    parent, pins = _parent()
    data = (HERE / "prior_pins.json").read_bytes()
    if sha256(data).hexdigest() != INVENTORY_SHA:
        raise ValueError("Changed December 7 inventory")
    inventory = json.loads(data)
    if set(inventory) != {"827604","827610"} or inventory["827610"] != [pins[str(i)] for i in CASE_IDS]:
        raise ValueError("Changed sibling or parent pins")
    result = set(parent.prior_input_hashes())
    for record in inventory.values():
        if len(record) != 72 or len(set(record)) != 72 or not all(re.fullmatch("[a-f0-9]{64}", x) for x in record):
            raise ValueError("Invalid physical-input pins")
        result.update(record)
    if len(result) != PRIOR_COUNT:
        raise ValueError("Incomplete previous input inventory")
    return frozenset(result)


def case_spec(index):
    if type(index) is not int or index not in CASE_IDS:
        raise ValueError("Unknown dummy-switch case")
    g, h = divmod(index, 3)
    r, cells, hold, mode = GROUPS[g]
    parent, _ = _parent()
    j = 3 * parent.GROUPS.index((r, cells, hold, "STRONG")) + h
    original = parent.case_spec(j)
    if (original["study_mode"], original["diagnostic_only"], original["stimulus"],
            original["secondary_main_parallel"], original["secondary_low_parallel"]) != ("STRONG",True,STIMULI[h],4,2):
        raise ValueError("Unmatched native STRONG case")
    return dict(original, index=index, group_index=g, hardware_group=original["hardware_group"]+"_DUMMY_"+mode,
                study_stage=STAGE, study_account=ACCOUNT, study_mode=mode, control_hardware_group=original["hardware_group"],
                control_global_index=j, control_local_index=j, control_case_index=j, control_stage="A",
                dummy_main_units=2, dummy_low_units=1)


@lru_cache(maxsize=24)
def _control(index):
    parent, pins = _parent()
    data, meta = parent.build(index)
    if sha256(data).hexdigest() != pins[str(index)] or meta["portable_sha256"] != pins[str(index)]:
        raise ValueError("Regenerated STRONG input differs from native campaign")
    return data, meta, pins[str(index)]


@lru_cache(maxsize=1)
def evidence():
    raw = (HERE / "target_evidence.json").read_bytes()
    if sha256(raw).hexdigest() != EVIDENCE_SHA:
        raise ValueError("Changed control observation inventory")
    return json.loads(raw)


def verify_evidence(path):
    raw = Path(path).read_bytes()
    if sha256(raw).hexdigest() != CONTROL_REPORT:
        raise ValueError("Wrong 827610 report")
    report = json.loads(raw)
    if report["status"] != "complete" or report["completed_cases"] != 72 or report["accepted_arrays"] != {"A":"827610"}:
        raise ValueError("Incomplete acquisition control")
    parent, _ = _parent()
    controls = {str(c["case_index"]):parent.extract_control(c) for c in report["cases"] if c["design"]["study_mode"]=="STRONG"}
    if len(controls) != 24 or controls != evidence():
        raise ValueError("Native STRONG observations differ")
    return controls


def command_points(slots, mode):
    if mode not in MODES:
        raise ValueError("Unknown clock mode")
    return _parent()[0].command_points(slots, "STRONG")


def add_dummies(data, mode):
    if mode not in MODES:
        raise ValueError("Unknown dummy clock configuration")
    lines = data.decode("ascii").splitlines(keepends=True)
    if sum(line.rstrip().endswith(") TIProxy") for line in lines) != 126:
        raise ValueError("Missing one of the 63 loaded differential branches")
    # Anchor each addition to the last native TG on its plate. The subcircuit
    # and per-branch clocks are shared by all 63 differential proxy branches.
    anchors = [("XTIM4", "m", "out", "tm", "tmb", "supply", 2),
               ("XTIL_2", "l", "out", "tl", "tlb", "supply", 1)]
    for side in "pn":
        anchors += [("XTrack"+side+"D", "m"+side, "in"+side, "track", "trackb", "vdd", 2),
                    ("XLowTrack"+side+"_2", "l"+side, "in"+side, "lowtrack", "lowtrackb", "vdd", 1)]
    additions = {}
    instances = {line.split(None,1)[0] for line in lines if line.strip()}
    for instance, plate, upstream, clk, clkb, supply, count in anchors:
        anchor = f"{instance} ({plate} {upstream} {clk} {clkb} {supply}) SAR_TG\n"
        if lines.count(anchor) != 1:
            raise ValueError("Unrecognized secondary switch or port mapping: "+instance)
        gates = {"PARK":("0",supply), "ANTI":(clkb,clk), "SYNC":(clk,clkb)}[mode]
        extra = []
        for k in range(count):
            name = f"XSecDummy_{instance}_{k+1}"
            if name in instances:
                raise ValueError("Duplicate dummy instance")
            extra.append(f"{name} ({plate} {plate} {gates[0]} {gates[1]} {supply}) SAR_TG\n")
        additions[anchor] = "".join(extra)
    return "".join(line + additions.get(line,"") for line in lines).encode("ascii")


def build(index):
    case = case_spec(index)
    j = case["control_case_index"]
    base, native, pin = _control(j)
    entry = evidence()[str(j)]
    if entry["portable_sha256"] != pin or native["diagnostic"]["target_slots"] != entry["slots"]:
        raise ValueError("Native indices or aperture evidence differ")
    result = add_dummies(base, case["study_mode"])
    meta = deepcopy(native)
    meta["diagnostic"].update(case=case, control_sha256=pin, study_mode=case["study_mode"])
    meta["portable_sha256"] = sha256(result).hexdigest()
    if meta["portable_sha256"] in prior_input_hashes():
        raise ValueError("Duplicate previously authorized input")
    return result, meta

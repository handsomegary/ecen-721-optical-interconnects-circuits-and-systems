"""Build unilateral CML gate-drive diagnostics on sealed full-load RC4ps controls."""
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
RC_NAME = "PAM4_TI112_RC_DEGEN_TT_20261128"
RC_MANIFEST = "337800b3ee139453361524b910ca69872cb9e2a6464712303ac12de240712d63"
RC_AUTH = "9724d7ed1c76db656470a93374bb0c8452ffa61525e8796447bd6b0f7c8dc3e8"
INVENTORY_SHA = "c00f12dacb59a267d033f62de643d5feee55385464cd2e25acb9e790ee8cddd6"
MODES = ("follow", "nominal", "high")
STIMULI = ("plateau", "alternate", "multilevel")
GROUPS = tuple(product((125, 250), (4, 6), (2.5, 5), MODES))
CASE_IDS = tuple(range(len(GROUPS) * len(STIMULI)))
# Capture only the instance and terminals; leave all device parameters verbatim.
INPUT = re.compile(rb"^MTIin([0-7])([pn])_(\d+) \((\w+) (\w+) (\w+) (\w+)\) ", re.M)


@lru_cache(maxsize=1)
def _parent():
    path = Path(os.environ.get("PAM4_RC_PACKAGE", HERE.parent / RC_NAME)).resolve(strict=True)
    manifest = (path / "SHA256SUMS.txt").read_bytes()
    if sha256(manifest).hexdigest() != RC_MANIFEST:
        raise ValueError("Unexpected 794080 package manifest")
    for line in manifest.decode("ascii").splitlines():
        pin, name = line.split("  ", 1)
        if Path(name).name != name or sha256((path / name).read_bytes()).hexdigest() != pin:
            raise ValueError("Changed 794080 dependency: " + name)
    auth = (path / "AUTHORIZATION.json").read_bytes()
    if sha256(auth).hexdigest() != RC_AUTH:
        raise ValueError("Unexpected 794080 authorization")
    spec = spec_from_file_location("_iso_rc_design", path / "rc_design.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, json.loads(auth)["portable_sha256"]


@lru_cache(maxsize=1)
def prior_input_hashes():
    rc, pins = _parent()
    raw = (HERE / "prior_pins.json").read_bytes()
    if sha256(raw).hexdigest() != INVENTORY_SHA:
        raise ValueError("Changed historical input inventory")
    inventory = json.loads(raw)
    if inventory[RC_NAME]["case_sha256_in_index_order"] != [pins[str(i)] for i in range(72)]:
        raise ValueError("RC pins disagree with the original authorization")
    historical = set(rc.prior_input_hashes())
    for entry in inventory.values():
        historical.update(entry["case_sha256_in_index_order"])
    if len(historical) != 951:
        raise ValueError("Incomplete historical input inventory")
    return frozenset(historical)


@lru_cache(maxsize=24)
def _control(index):
    rc, pins = _parent()
    data, meta = rc.build(index)
    pin = sha256(data).hexdigest()
    if (pin != pins[str(index)] or pin != meta["portable_sha256"]
            or meta["diagnostic"]["case"] != rc.case_spec(index)):
        raise ValueError("Mismatch in sealed 794080 control")
    return data, meta, pin


def case_ids():
    return CASE_IDS


def case_spec(index):
    if type(index) is not int or index not in CASE_IDS:
        raise ValueError("Unknown CML isolation case")
    group, history = divmod(index, len(STIMULI))
    resistance, cells, hold, mode = GROUPS[group]
    rc, _ = _parent()
    ref = len(STIMULI) * rc.GROUPS.index((resistance, cells, hold, 4)) + history
    _, meta, _ = _control(ref)
    diagnostic = meta["diagnostic"]
    ctrl = diagnostic["case"]
    if (ctrl["stage"], ctrl["load_per_cell_ohm"], ctrl["primary_tg_parallel"], ctrl["source_ohm"],
            ctrl["bypass_tau_ps"], ctrl["stimulus"]) != ("A", 1100, 3, 1, 4, STIMULI[history]):
        raise ValueError("Unexpected RC4ps control configuration")
    cm = {"follow": None, "nominal": diagnostic["cml"]["target_common_mode_V"], "high": 0.815}[mode]
    return dict(ctrl, index=index, group_index=group, hardware_group=ctrl["hardware_group"] + "_ISO_" + mode,
                diagnostic_only=True, isolation_mode=mode, cml_input_cm_V=cm, control_case_index=ref,
                control_global_index=ref, control_local_index=ref, control_stage=ctrl["stage"],
                control_hardware_group=ctrl["hardware_group"])


def _isolate(data, case):
    if any(token in data.lower() for token in (b"ti_iso_", b"etiiso", b"vtiiso")):
        raise ValueError("Isolation node or instance name collides with control")
    mode, cm = case["isolation_mode"], case["cml_input_cm_V"]
    if mode not in MODES or (cm is None) != (mode == "follow"):
        raise ValueError("Invalid CML gate-drive specification")
    cells = case["parallel_cells"]
    expected = set(product(range(8), ("p", "n"), range(cells)))
    if len(re.findall(rb"^MTIin", data, re.M)) != len(expected):
        raise ValueError("Unexpected CML input transistor count")

    def isolate_gate(match):
        bank, side, cell = int(match[1]), match[2].decode("ascii"), int(match[3])
        opposite = "n" if side == "p" else "p"
        drain = f"in{opposite}" if bank == 0 else f"ti_buf{opposite}{bank}"
        gate, source = f"ti_h1{side}{bank}", f"ti_emit{side}{bank}_{cell}"
        if ((bank, side, cell) not in expected
                or match.groups()[3:] != (drain.encode(), gate.encode(), source.encode(), b"0")):
            raise ValueError("Unexpected CML transistor identity or connection")
        expected.remove((bank, side, cell))
        return match[0].replace(b" " + gate.encode() + b" ", f" ti_iso_g{side}{bank} ".encode())

    isolated = INPUT.sub(isolate_gate, data)
    if expected:
        raise ValueError("Incomplete CML gate isolation")

    sources = []
    if mode != "follow":
        sources.append(f"VTIisoCM (ti_iso_cm 0) vsource dc={cm}")
    for bank in range(8):
        for side, opposite in (("p", "n"), ("n", "p")):
            hold = f"ti_h1{side}{bank}"
            if mode == "follow":
                reference, control_minus, gain = "0", "0", "1"
            else:
                reference, control_minus, gain = "ti_iso_cm", f"ti_h1{opposite}{bank}", "0.5"
            sources.append(f"ETIiso{bank}{side} (ti_iso_g{side}{bank} {reference} {hold} {control_minus}) "
                           f"vcvs gain={gain}")
    # Place the drivers at the same circuit level as the transistors.
    anchor = b"\nMTIin0p_0 "
    if isolated.count(anchor) != 1:
        raise ValueError("Missing or ambiguous CML bank-zero anchor")
    return isolated.replace(anchor, b"\n" + "\n".join(sources).encode("ascii") + anchor)


def build(index):
    case = case_spec(index)
    control, original, control_pin = _control(case["control_case_index"])
    data = _isolate(control, case)
    meta = deepcopy(original)
    diagnostic = meta["diagnostic"]
    bank = diagnostic["active_bank"]
    if type(bank) is not int or bank not in range(8):
        raise ValueError("Invalid recorded active bank")
    pair = [f"ti_iso_g{side}{bank}" for side in "pn"]
    saved = meta["wave"]["saved_signals"]
    save_line = ("save " + " ".join(saved)).encode() + b"\n"
    if len(re.findall(rb"^save ", data, re.M)) != 1 or data.count(save_line) != 1:
        raise ValueError("Control save line differs from recorded signals")
    data = data.replace(save_line, save_line[:-1] + b" " + " ".join(pair).encode() + b"\n")
    saved.extend(pair)
    pin = sha256(data).hexdigest()
    if pin in prior_input_hashes():
        raise ValueError("Duplicate of an admitted input")
    meta["portable_sha256"] = pin
    diagnostic.update(case=case, control_sha256=control_pin, cml_input_pair=pair)
    diagnostic["cml"].update(isolation_mode=case["isolation_mode"], cml_input_cm_V=case["cml_input_cm_V"])
    return data, meta

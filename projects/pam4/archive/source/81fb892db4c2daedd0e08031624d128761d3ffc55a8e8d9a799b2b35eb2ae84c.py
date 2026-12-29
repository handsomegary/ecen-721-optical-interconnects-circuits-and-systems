"""Construct matched TT output-transfer and secondary acquisition trials on measured RC controls."""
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
RUNS = {
    f"PAM4_TI112_{topic}_ACCT{num}_TT_20261201": (stage, account, tau)
    for topic, stage in (("TRANSFER", "A"), ("APERTURE", "B"))
    for num, account, tau in ((1, "first", 4), (2, "second", 8))
}
STAGE, ACCOUNT, CONTROL_TAU_PS = RUNS[HERE.name]
RC_NAME = "PAM4_TI112_RC_DEGEN_TT_20261128"
RC_MANIFEST = "337800b3ee139453361524b910ca69872cb9e2a6464712303ac12de240712d63"
RC_AUTH = "9724d7ed1c76db656470a93374bb0c8452ffa61525e8796447bd6b0f7c8dc3e8"
INVENTORY_SHA = "004cbd3190bca4c9e30b16cef5acae0a3440b882f9ea2f0cc0b7ef36b684e33f"
STIMULI = ("plateau", "alternate", "multilevel")
OUTPUT_RATIOS = {"R0": 0.0, "Rhalf": 0.5, "Rload": 1.0}
TG_COUNTS = {"M1L1": (1, 1), "M3L1": (3, 1), "M2L2": (2, 2)}
MODES = tuple(OUTPUT_RATIOS) if STAGE == "A" else tuple(TG_COUNTS)
GROUPS = tuple(product((125, 250), (4, 6), (2.5, 5), MODES))
CASE_IDS = tuple(range(len(GROUPS) * len(STIMULI)))
HISTORICAL = ("RC_DEGEN_TT_20261128", "PRIMARY_DUMMY_TT_20261129", "DIFF_SHUNT_TT_20261129",
              "CML_INPUT_ISOLATION_TT_20261129", "PRIMARY_PHASE_TT_20261129", "PRIMARY_EDGE_TT_20261129")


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
    if len(result) != 1167:
        raise ValueError("Incomplete historical input coverage")
    return frozenset(result)


def case_ids():
    return CASE_IDS


def case_spec(index):
    if type(index) is not int or index not in CASE_IDS:
        raise ValueError("Unknown TT study case")
    group, h = divmod(index, 3)
    resistance, cells, hold, mode = GROUPS[group]
    parent, _ = _parent()
    j = 3 * parent.GROUPS.index((resistance, cells, hold, CONTROL_TAU_PS)) + h
    original = parent.case_spec(j)
    if (original["stage"], original["stimulus"], original["primary_tg_parallel"], original["diagnostic_only"],
            original["load_per_cell_ohm"], original["source_ohm"]) != ("A", STIMULI[h], 3, False, 1100, 1):
        raise ValueError("Incompatible baseline hardware or history")
    main, low = TG_COUNTS.get(mode, (2, 1))
    ratio = OUTPUT_RATIOS.get(mode)
    load = float(format(original["load_per_cell_ohm"] / cells, "g"))
    return dict(original, index=index, group_index=group, hardware_group=original["hardware_group"] + "_" + mode,
                diagnostic_only=STAGE == "A", study_stage=STAGE, study_account=ACCOUNT, study_mode=mode,
                secondary_main_parallel=main, secondary_low_parallel=low, output_resistance_ratio=ratio,
                output_resistance_ohm=None if ratio is None else ratio * load,
                control_case_index=j, control_global_index=j, control_local_index=j, control_stage="A",
                control_hardware_group=original["hardware_group"])


@lru_cache(maxsize=24)
def _control(index):
    parent, pins = _parent()
    original, meta = parent.build(index)
    pin = sha256(original).hexdigest()
    if (pin != pins[str(index)] or pin != meta["portable_sha256"]
            or meta["diagnostic"]["case"] != parent.case_spec(index)):
        raise ValueError("Regenerated baseline differs from its measured physical input")
    return original, meta, pin


# Retain all original device attributes; only the named load and input-pair drains move.
CML_CARD = re.compile(rb"^(RTIload[0-7][pn]|MTIin[0-7][pn]_[0-9]+) \(([^()\r\n]+)\)( [^\r\n]+)$", re.M)


def _isolate(data, case):
    if any(value in data for value in (b"ti_xfer_", b"ti_xdrv_", b"ETIXfer", b"RTIXfer")):
        raise ValueError("Output isolation node or instance already in use")
    load = format(case["load_per_cell_ohm"] / case["parallel_cells"], "g")
    if case["output_resistance_ohm"] != OUTPUT_RATIOS[case["study_mode"]] * float(load):
        raise ValueError("Unexpected output resistance")
    connections = {}
    drivers = []
    for bank in range(8):
        for side, other in (("p", "n"), ("n", "p")):
            # Native differential pair is cross connected; name internal nodes by output polarity.
            output = f"in{side}" if bank == 0 else f"ti_buf{side}{bank}"
            drain = f"ti_xfer_{side}{bank}"
            connections[f"RTIload{bank}{other}"] = (f"vdd {output}", f"vdd {drain}", f" resistor r={load}")
            for cell in range(case["parallel_cells"]):
                suffix = f" ti_h1{other}{bank} ti_emit{other}{bank}_{cell} 0"
                connections[f"MTIin{bank}{other}_{cell}"] = (output + suffix, drain + suffix, None)
            r = case["output_resistance_ohm"]
            driven = f"ti_xdrv_{side}{bank}" if r else output
            drivers.append(f"ETIXfer{bank}{side} ({driven} 0 {drain} 0) vcvs gain=1")
            if r:
                drivers.append(f"RTIXfer{bank}{side} ({driven} {output}) resistor r={r:.12g}")

    def move_card(match):
        name = match[1].decode("ascii")
        if name not in connections:
            raise ValueError("Repeated or unexpected CML drain: " + name)
        source, target, attrs = connections.pop(name)
        if match[2] != source.encode("ascii") or (attrs is not None and match[3] != attrs.encode("ascii")):
            raise ValueError("Unexpected CML drain connectivity or load value: " + name)
        return match[1] + b" (" + target.encode("ascii") + b")" + match[3]

    changed = CML_CARD.sub(move_card, data)
    anchor = b"\nRTIload0p "
    if connections or changed.count(anchor) != 1:
        raise ValueError("Incomplete CML drain inventory")
    return changed.replace(anchor, b"\n" + "\n".join(drivers).encode("ascii") + anchor)


def _secondary(data, case):
    """Change the same main/low SAR_TG multiplicity in the physical slice and the proxy definition."""
    if case["study_mode"] not in TG_COUNTS:
        raise ValueError("Wrong secondary switch prescription")
    main, low = TG_COUNTS[case["study_mode"]]
    if (main, low) != (case["secondary_main_parallel"], case["secondary_low_parallel"]):
        raise ValueError("Unexpected secondary count")
    # Each entry has the common terminals for the single-unit SAR switch being replicated.
    banks = [("XTIM", "XTIL", ("1", "2", "3"), " (m out tm tmb supply) SAR_TG", " (l out tl tlb supply) SAR_TG")]
    banks += [(f"XTrack{s}", f"XLowTrack{s}", ("A", "B", "C"), f" (m{s} in{s} track trackb vdd) SAR_TG",
               f" (l{s} in{s} lowtrack lowtrackb vdd) SAR_TG") for s in "pn"]
    for prefix, lowname, labels, mainbody, lowbody in banks:
        a, b, c = labels
        original = [prefix + a + mainbody, prefix + b + mainbody, lowname + lowbody]
        # Verify occurrences by exact instance name as well as exact original card.
        for card in original:
            if len(re.findall(rb"^" + card.split()[0].encode() + rb" ", data, re.M)) != 1 or data.count(("\n" + card + "\n").encode()) != 1:
                raise ValueError("Missing or duplicate original secondary gate")
        for new in (prefix + c, lowname + "_2"):
            if re.search(rb"^" + new.encode() + rb" ", data, re.M):
                raise ValueError("Secondary TG instance name collides")
        if main == 1:
            data = data.replace((original[1] + "\n").encode(), b"")
        elif main == 3:
            data = data.replace((original[1] + "\n").encode(), (original[1] + "\n" + prefix + c + mainbody + "\n").encode())
        if low == 2:
            data = data.replace((original[2] + "\n").encode(), (original[2] + "\n" + lowname + "_2" + lowbody + "\n").encode())
    return data


def build(index):
    case = case_spec(index)
    base, ctrl, control_pin = _control(case["control_case_index"])
    meta = deepcopy(ctrl)
    d, wave = meta["diagnostic"], meta["wave"]
    if (d["active_bank"] != 0 or d["active_branch"] != 0 or d["handoff_pair"] != ["inp", "inn"]
            or wave["dac_pair"] != ["mp", "mn"] or wave["low_pair"] != ["lp", "ln"]):
        raise ValueError("Unrecognized active SAR, handoff or sampled-top-plate polarity")
    if STAGE == "A":
        data = _isolate(base, case)
        pair = ["ti_xfer_p0", "ti_xfer_n0"]
        saved = wave["saved_signals"]
        line = ("save " + " ".join(saved)).encode("ascii")
        if data.count(b"\n" + line + b"\n") != 1 or len(re.findall(rb"^save ", data, re.M)) != 1:
            raise ValueError("Unrecognized save statement")
        data = data.replace(b"\n" + line + b"\n", b"\n" + line + b" " + " ".join(pair).encode("ascii") + b"\n")
        saved.extend(pair)
    else:
        data = _secondary(base, case)
        pair = list(d["handoff_pair"])
    pin = sha256(data).hexdigest()
    if pin in prior_input_hashes():
        raise ValueError("Duplicate physical input")
    d.update(case=case, control_sha256=control_pin, cml_output_pair=pair, secondary_main_pair=list(wave["dac_pair"]),
             secondary_low_pair=list(wave["low_pair"]), study_stage=STAGE, study_account=ACCOUNT, study_mode=case["study_mode"])
    meta["portable_sha256"] = pin
    return data, meta


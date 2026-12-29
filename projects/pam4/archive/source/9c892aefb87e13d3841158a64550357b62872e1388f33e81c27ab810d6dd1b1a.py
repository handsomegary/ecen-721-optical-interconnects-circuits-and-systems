"""Compare target availability and secondary switch strength on measured dual-aperture controls."""
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from itertools import product
import json
import math
import os
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent
STAGE = "A"
ACCOUNT = "second"
CONTROL_TAU_PS = 8
RC_NAME = "PAM4_TI112_RC_DEGEN_TT_20261128"
RC_MANIFEST = "337800b3ee139453361524b910ca69872cb9e2a6464712303ac12de240712d63"
RC_AUTH = "9724d7ed1c76db656470a93374bb0c8452ffa61525e8796447bd6b0f7c8dc3e8"
INVENTORY_SHA = "2374d0eae87d2faff3debd2e37c239136c786778ce54f9e96e679c5cbe027863"
TARGET_NAME = "PAM4_TI112_HANDOFF_TARGET_ACCT2_TT_20261204"
TARGET_MANIFEST = "1e8de7b556ea2690a0bc0efe8393175dcf95cfec120a5446865c8457c5d036bb"
TARGET_AUTH = "c1983ba8b69ff8b461c874e526040c869400d496a1ddb3f4400e0c342d4d55e9"
STIMULI = ("plateau", "alternate", "multilevel")
MODES = ("EARLY", "STRONG", "EARLY_STRONG")
STRONG_MODES = ("STRONG", "EARLY_STRONG")
EARLY_MODES = ("EARLY", "EARLY_STRONG")
GROUPS = tuple(product((125, 250), (4, 6), (2.5, 5), MODES))
CASE_IDS = tuple(range(len(GROUPS) * len(STIMULI)))
HISTORICAL = ('HANDOFF_TARGET_ACCT2_TT_20261204', 'ACQUISITION_FREEZE_ACCT1_TT_20261203', 'APERTURE_ACCT1_TT_20261201', 'APERTURE_ACCT2_TT_20261201', 'CML_INPUT_ISOLATION_TT_20261129', 'DIFF_SHUNT_TT_20261129', 'GAIN_ACCT1_TT_20261202', 'GAIN_NEUT_ACCT1_TT_20261203', 'NEUTRALIZATION_ACCT1_TT_20261202', 'PRIMARY_CANCELLATION_ACCT1_TT_20261203', 'PRIMARY_DUMMY_TT_20261129', 'PRIMARY_EDGE_TT_20261129', 'PRIMARY_ISOLATION_ACCT2_TT_20261203', 'PRIMARY_PHASE_TT_20261129', 'PRIMARY_REPLICA_ACCT2_TT_20261203', 'RC_DEGEN_TT_20261128', 'SECONDARY_TIMING_ACCT2_TT_20261202', 'SETTLING_ACCT2_TT_20261202', 'SWITCH_TIMING_ACCT2_TT_20261203', 'TRANSFER_ACCT1_TT_20261201', 'TRANSFER_ACCT2_TT_20261201')


@lru_cache(maxsize=1)
def _parent():
    directory = Path(os.environ.get("PAM4_TARGET_PACKAGE", HERE.parent / TARGET_NAME)).resolve(strict=True)
    raw = (directory / "SHA256SUMS.txt").read_bytes()
    if sha256(raw).hexdigest() != TARGET_MANIFEST:
        raise ValueError("Wrong measured BOTH package")
    for line in raw.decode("ascii").splitlines():
        pin, name = line.split("  ", 1)
        if Path(name).name != name or sha256((directory / name).read_bytes()).hexdigest() != pin:
            raise ValueError("Changed BOTH package member: " + name)
    auth = (directory / "AUTHORIZATION.json").read_bytes()
    if sha256(auth).hexdigest() != TARGET_AUTH:
        raise ValueError("Wrong BOTH authorization")
    spec = spec_from_file_location("_ti112_target_r0", directory / "study_design.py")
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
    if records[TARGET_NAME]["case_sha256_in_index_order"] != [pins[str(i)] for i in range(72)]:
        raise ValueError("Native BOTH control pin mismatch")
    result = set(parent.prior_input_hashes())
    for record in records.values():
        values = record["case_sha256_in_index_order"]
        if (len(set(values)) != 72 or len(values) != 72
                or not all(re.fullmatch(r"[0-9a-f]{64}", value) for value in values)):
            raise ValueError("Invalid physical-input SHA list")
        result.update(values)
    if len(result) != 2247:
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
    j = 3 * parent.GROUPS.index((resistance, cells, hold, "BOTH")) + h
    original = parent.case_spec(j)
    if (original["study_mode"], original["bypass_tau_ps"], original["output_resistance_ohm"],
            original["diagnostic_only"], original["stimulus"]) != ("BOTH", 8, 0.0, True, STIMULI[h]):
        raise ValueError("Unmatched BOTH control family or history")
    return dict(original, index=index, group_index=group, hardware_group=original["hardware_group"] + "_ACQ_" + mode,
                diagnostic_only=True, study_stage=STAGE, study_account=ACCOUNT, study_mode=mode,

                secondary_main_parallel=4 if mode in STRONG_MODES else 2,
                secondary_low_parallel=2 if mode in STRONG_MODES else 1,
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


CONTROL_REPORT = "e307bd78edf5eb332293258bc18be7e199b8523c202d6b9c5f3adb822c7027f3"
EVIDENCE_SHA = "7311670b4157bf0bd64701b6b159a4ecea7c00bc4d30ba82cc783fea0068ebdd"
CONTROL_NODES = ["ti_target_blend", "ti_target_command"]
PS = 1e-12


@lru_cache(maxsize=1)
def evidence():
    path = HERE / "target_evidence.json"
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != EVIDENCE_SHA:
        raise ValueError("Changed native capture fixture")
    data = json.loads(raw)
    if (data["native_array"] != "817838" or data["native_report_sha256"] != CONTROL_REPORT
            or len(data["controls"]) != 24):
        raise ValueError("Incomplete BOTH target inventory")
    return data["controls"]


def extract_control(case):
    return dict(portable_sha256=case["portable_sha256"], phase_sha256=case["phase_sha256"],
                measurements_sha256=case["measurements_sha256"],
                slots=[dict(conversion=x["conversion"], target_code=x["target_code"], target_diff_V=x["target_diff_V"],
                            master_s=x["measured_edges_s"][0],
                            low_s=x["measured_edges_s"][1], main_s=x["measured_edges_s"][2]) for x in case["rows"]])


def verify_evidence(report_path):
    raw = Path(report_path).read_bytes()
    if sha256(raw).hexdigest() != CONTROL_REPORT:
        raise ValueError("Wrong 817838 BOTH report")
    r = json.loads(raw)
    if (r["status"] != "complete" or r["completed_cases"] != 72 or r["accepted_arrays"] != {"A":"817838"}):
        raise ValueError("BOTH report incomplete")
    actual = {str(c["case_index"]):extract_control(c) for c in r["cases"] if c["design"]["study_mode"] == "BOTH"}
    if actual != evidence():
        raise ValueError("Capture values or pins differ from native RC report")
    return actual


def capture_slots(index, meta, control_pin):
    entry = evidence()[str(index)]
    slots = entry["slots"]
    diag, wave = meta["diagnostic"], meta["wave"]
    if len(slots) != len(wave["conversions"]) or len(slots) != 12 or entry["portable_sha256"] != control_pin:
        raise ValueError("Unbound acquisition evidence")
    for i, (slot, cv) in enumerate(zip(slots, wave["conversions"])):
        times = [slot[key] for key in ("master_s", "low_s", "main_s")]
        nominal = [diag[key][i] for key in ("aperture_s", "low_track_close_s", "track_close_s")]
        if (slot["conversion"] != cv["index"] or slot["conversion"] != i
                or slot["target_code"] != cv["expected_code"] or slot["target_diff_V"] != cv["source_diff_V"]
                or slot["target_diff_V"] != diag["source_targets_V"][i]
                or not all(math.isfinite(v) for v in (*times,slot["target_diff_V"]))
                or not all(abs(t-n) <= wave["strobe_s"] for t,n in zip(times,nominal))
                or not 0 < times[0] + 2*PS < times[1] < times[1]+2*PS < times[2] < times[2]+2*PS < wave["stop_s"]):
            raise ValueError("Capture, target or aperture disagrees with the native time base")
    return slots


def command_points(slots, mode):
    """Advance the 1-ps target ramp to frame +1 ps in the EARLY arms."""
    if mode not in MODES:
        raise ValueError("Unknown acquisition mode")
    early = mode in EARLY_MODES
    blend = [(0.0, 0.0)]
    command = [(0.0, slots[0]["target_diff_V"])]
    for i, slot in enumerate(slots):
        master, main = slot["master_s"], slot["main_s"]
        start = master - 38*PS if early else master
        blend.extend([(start+PS, 0.0), (start+2*PS, 1.0), (main+PS, 1.0), (main+2*PS, 0.0)])
        if i:
            command.append((start-2*PS, slot["target_diff_V"]))
        command.append((main+4*PS, slot["target_diff_V"]))
    return blend, command


def resize_secondary(data):
    """Double identical unit TGs on the physical P/N and all differential proxy loads."""
    if sum(line.endswith(b") TIProxy") for line in data.splitlines()) != 126:
        raise ValueError("Expected two legs on each of 63 proxy branches")
    groups = [("XTIM", ("1","2","3","4"), "XTIL",
               " (m out tm tmb supply) SAR_TG", " (l out tl tlb supply) SAR_TG")]
    for side in "pn":
        groups.append(("XTrack"+side, ("A","B","C","D"), "XLowTrack"+side,
                       f" (m{side} in{side} track trackb vdd) SAR_TG",
                       f" (l{side} in{side} lowtrack lowtrackb vdd) SAR_TG"))
    lines = data.decode("ascii").splitlines(keepends=True)
    # Model names and individual device dimensions stay in the original shared TG definition.
    result = []
    additions = {}
    required = set()
    for main, labels, low, main_terms, low_terms in groups:
        first, second, third, fourth = [main + x for x in labels]
        required.update((first+main_terms, second+main_terms, low+low_terms))
        additions[second+main_terms] = [third+main_terms, fourth+main_terms]
        additions[low+low_terms] = [low+"_2"+low_terms]
    existing = [line.split(None,1)[0] for line in lines if line.strip()]
    for card in required:
        if lines.count(card+"\n") != 1 or existing.count(card.split()[0]) != 1:
            raise ValueError("Wrong count, topology or base secondary TG")
    for group in additions.values():
        if any(card.split()[0] in existing for card in group):
            raise ValueError("Duplicate secondary unit instance")
    for line in lines:
        result.append(line)
        result.extend(card+"\n" for card in additions.get(line.rstrip("\n"), ()))
    return "".join(result).encode("ascii")


def build(index):
    case = case_spec(index)
    base, ctrl, pin = _control(case["control_case_index"])
    mode = case["study_mode"]
    meta = deepcopy(ctrl)
    d, wave = meta["diagnostic"], meta["wave"]
    if (d["active_bank"] != 0 or d["active_branch"] != 0 or d["handoff_pair"] != ["inp","inn"]
            or d["cml_output_pair"] != ["ti_xfer_p0","ti_xfer_n0"] or d["study_mode"]!="BOTH"):
        raise ValueError("Unexpected original driver or measurement point")
    slots = capture_slots(case["control_case_index"],ctrl,pin)
    data = base
    if mode in EARLY_MODES:
        target, _ = _parent()
        old_curves = target.command_points(d["target_slots"], "BOTH")
        new_curves = command_points(slots, mode)
        for label, node, old, new in zip(("VTITargetBlend","VTITargetCommand"),CONTROL_NODES,old_curves,new_curves):
            card = (target.pwl(label,node,old)+"\n").encode("ascii")
            if data.count(card)!=1:
                raise ValueError("Unrecognized measured BOTH source")
            data = data.replace(card,(target.pwl(label,node,new)+"\n").encode("ascii"))
    if mode in STRONG_MODES:
        data = resize_secondary(data)
    d.update(case=case, control_sha256=pin, study_mode=mode, target_slots=deepcopy(slots))
    meta["portable_sha256"] = sha256(data).hexdigest()
    if meta["portable_sha256"] in prior_input_hashes():
        raise ValueError("Duplicate historical input")
    return data, meta

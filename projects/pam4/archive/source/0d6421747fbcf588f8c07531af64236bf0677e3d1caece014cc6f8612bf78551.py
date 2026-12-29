"""Generate bank-0 secondary-aperture target diagnostics from measured R0 controls."""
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
INVENTORY_SHA = "4406f53c2fd9a34bce8bbb896723c615f87633d3465a4b7572dbceda5c46596d"
R0_NAME = "PAM4_TI112_TRANSFER_ACCT2_TT_20261201"
R0_MANIFEST = "02af4f26117e402c582cf1409b2a5579dce4eb58b146ce997c61b570a24ef22f"
R0_AUTH = "063101657c0e7fdc6c98965600960868d0e540da5ca151174f76dba2127a3174"
STIMULI = ("plateau", "alternate", "multilevel")
MODES = ("LOW", "MAIN", "BOTH")
GROUPS = tuple(product((125, 250), (4, 6), (2.5, 5), MODES))
CASE_IDS = tuple(range(len(GROUPS) * len(STIMULI)))
HISTORICAL = ('ACQUISITION_FREEZE_ACCT1_TT_20261203', 'APERTURE_ACCT1_TT_20261201', 'APERTURE_ACCT2_TT_20261201', 'CML_INPUT_ISOLATION_TT_20261129', 'DIFF_SHUNT_TT_20261129', 'GAIN_ACCT1_TT_20261202', 'GAIN_NEUT_ACCT1_TT_20261203', 'NEUTRALIZATION_ACCT1_TT_20261202', 'PRIMARY_CANCELLATION_ACCT1_TT_20261203', 'PRIMARY_DUMMY_TT_20261129', 'PRIMARY_EDGE_TT_20261129', 'PRIMARY_ISOLATION_ACCT2_TT_20261203', 'PRIMARY_PHASE_TT_20261129', 'PRIMARY_REPLICA_ACCT2_TT_20261203', 'RC_DEGEN_TT_20261128', 'SECONDARY_TIMING_ACCT2_TT_20261202', 'SETTLING_ACCT2_TT_20261202', 'SWITCH_TIMING_ACCT2_TT_20261203', 'TRANSFER_ACCT1_TT_20261201', 'TRANSFER_ACCT2_TT_20261201')


@lru_cache(maxsize=1)
def _parent():
    directory = Path(os.environ.get("PAM4_R0_PACKAGE", HERE.parent / R0_NAME)).resolve(strict=True)
    raw = (directory / "SHA256SUMS.txt").read_bytes()
    if sha256(raw).hexdigest() != R0_MANIFEST:
        raise ValueError("Wrong measured R0 package")
    for line in raw.decode("ascii").splitlines():
        pin, name = line.split("  ", 1)
        if Path(name).name != name or sha256((directory / name).read_bytes()).hexdigest() != pin:
            raise ValueError("Changed R0 package member: " + name)
    auth = (directory / "AUTHORIZATION.json").read_bytes()
    if sha256(auth).hexdigest() != R0_AUTH:
        raise ValueError("Wrong R0 authorization")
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
    if records[R0_NAME]["case_sha256_in_index_order"] != [pins[str(i)] for i in range(72)]:
        raise ValueError("Native R0 control pin mismatch")
    result = set(parent.prior_input_hashes())
    for record in records.values():
        values = record["case_sha256_in_index_order"]
        if (len(set(values)) != 72 or len(values) != 72
                or not all(re.fullmatch(r"[0-9a-f]{64}", value) for value in values)):
            raise ValueError("Invalid physical-input SHA list")
        result.update(values)
    if len(result) != 2175:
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
    j = 3 * parent.GROUPS.index((resistance, cells, hold, "R0")) + h
    original = parent.case_spec(j)
    if (original["study_mode"], original["bypass_tau_ps"], original["output_resistance_ohm"],
            original["diagnostic_only"], original["stimulus"]) != ("R0", 8, 0.0, True, STIMULI[h]):
        raise ValueError("Unmatched R0 control family or history")
    return dict(original, index=index, group_index=group, hardware_group=original["hardware_group"] + "_TARGET_" + mode,
                diagnostic_only=True, study_stage=STAGE, study_account=ACCOUNT, study_mode=mode,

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


CONTROL_REPORT = "229b4b0173d7eda4cf9a93aa25c9bb47bcc0ba65bfc0f199452e877c43670f76"
EVIDENCE_SHA = "4a5b0e4b7d8e1787739943dc36dd2f382d85c8240c1e3d7f3f89d8064f525a48"
CONTROL_NODES = ["ti_target_blend", "ti_target_command"]
PS = 1e-12


@lru_cache(maxsize=1)
def evidence():
    path = HERE / "target_evidence.json"
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != EVIDENCE_SHA:
        raise ValueError("Changed native capture fixture")
    data = json.loads(raw)
    if (data["native_array"] != "805029" or data["native_report_sha256"] != CONTROL_REPORT
            or len(data["controls"]) != 24):
        raise ValueError("Incomplete R0 target inventory")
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
        raise ValueError("Wrong 805029 R0 report")
    r = json.loads(raw)
    if (r["status"] != "complete" or r["completed_cases"] != 72 or r["accepted_arrays"] != {"A":"805029"}):
        raise ValueError("R0 report incomplete")
    actual = {str(c["case_index"]):extract_control(c) for c in r["cases"] if c["design"]["study_mode"] == "R0"}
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
    """Apply the exact differential in the selected sub-window, with 1 ps transitions."""
    if mode not in MODES:
        raise ValueError("Unknown target arm")
    blend = [(0.0, 0.0)]
    command = [(0.0, slots[0]["target_diff_V"])]
    for i, slot in enumerate(slots):
        master, low, main = (slot[key] for key in ("master_s", "low_s", "main_s"))
        start = low if mode == "MAIN" else master
        end = low if mode == "LOW" else main
        blend.extend([(start+PS, 0.0), (start+2*PS, 1.0), (end+PS, 1.0), (end+2*PS, 0.0)])
        if i:
            command.append((master-2*PS, slot["target_diff_V"]))
        command.append((main+4*PS, slot["target_diff_V"]))
    return blend, command


def pwl(name, node, points):
    if any(a[0] >= b[0] for a,b in zip(points, points[1:])):
        raise ValueError("Nonmonotonic fixture")
    body = " ".join(f"{t:.17g} {v:.17g}" for t,v in points)
    return f"{name} ({node} 0) vsource type=pwl wave=[{body}]"


def add_fixture(data, mode, slots, saved):
    if b"ti_target_" in data.lower() or b"btitarget" in data.lower() or b"vtitarget" in data.lower():
        raise ValueError("Target port or instance collision")
    if len(re.findall(rb"^ETIXfer[0-7][pn] ", data, re.M)) != 16:
        raise ValueError("Expected both unity-driver legs on all eight R0 banks")
    blend, command = command_points(slots, mode)
    waveforms = [pwl("VTITargetBlend", CONTROL_NODES[0], blend),
                 pwl("VTITargetCommand", CONTROL_NODES[1], command)]
    for side, sign in (("p", "+"), ("n", "-")):
        original = f"ETIXfer0{side} (in{side} 0 ti_xfer_{side}0 0) vcvs gain=1"
        drive = (f"BTITarget{side} (in{side} 0) bsource v=v(ti_xfer_{side}0)"
                 f"{sign}0.5*v(ti_target_blend)*(v(ti_target_command)-v(ti_xfer_p0,ti_xfer_n0))")
        old = ("\n" + original + "\n").encode("ascii")
        if data.count(old) != 1:
            raise ValueError("Expected the R0 unity driver on selected leg "+side)
        lines = (waveforms if side == "p" else []) + [drive]
        data = data.replace(old, ("\n" + "\n".join(lines) + "\n").encode("ascii"))
    line = ("save " + " ".join(saved) + "\n").encode("ascii")
    if data.count(line) != 1 or len(re.findall(rb"^save ",data,re.M)) != 1:
        raise ValueError("Wrong native probe inventory")
    return data.replace(line,line[:-1]+b" "+(" ".join(CONTROL_NODES)).encode("ascii")+b"\n")


def build(index):
    case = case_spec(index)
    base, ctrl, pin = _control(case["control_case_index"])
    meta = deepcopy(ctrl)
    d, wave = meta["diagnostic"], meta["wave"]
    if (d["active_bank"] != 0 or d["active_branch"] != 0 or d["handoff_pair"] != ["inp","inn"]
            or d["cml_output_pair"] != ["ti_xfer_p0","ti_xfer_n0"]):
        raise ValueError("Unexpected active SAR branch or R0 measurement point")
    slots = capture_slots(case["control_case_index"],ctrl,pin)
    data = add_fixture(base,case["study_mode"],slots,wave["saved_signals"])
    wave["saved_signals"].extend(CONTROL_NODES)
    d.update(case=case, control_sha256=pin, study_mode=case["study_mode"], target_slots=deepcopy(slots))
    meta["portable_sha256"] = sha256(data).hexdigest()
    if meta["portable_sha256"] in prior_input_hashes():
        raise ValueError("Duplicate prior trial input")
    return data, meta

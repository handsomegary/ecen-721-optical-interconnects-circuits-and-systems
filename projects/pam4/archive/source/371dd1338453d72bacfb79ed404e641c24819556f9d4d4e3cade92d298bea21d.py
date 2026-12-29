"""Test differential acquisition at the selected CML input against retained native measurements."""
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
ACCOUNT = "first"
CONTROL_TAU_PS = 4
RC_NAME = "PAM4_TI112_RC_DEGEN_TT_20261128"
RC_MANIFEST = "337800b3ee139453361524b910ca69872cb9e2a6464712303ac12de240712d63"
RC_AUTH = "9724d7ed1c76db656470a93374bb0c8452ffa61525e8796447bd6b0f7c8dc3e8"
INVENTORY_SHA = "3dcbc7bec0d59db5a35e9f6214e6125c52966eb9ffd8230a7f63ad87a2790afa"
STIMULI = ("plateau", "alternate", "multilevel")
MODES = ("FOLLOW", "CAPTURE", "TARGET")
GROUPS = tuple(product((125, 250), (4, 6), (2.5, 5), MODES))
CASE_IDS = tuple(range(len(GROUPS) * len(STIMULI)))
HISTORICAL = ('APERTURE_ACCT1_TT_20261201', 'APERTURE_ACCT2_TT_20261201', 'CML_INPUT_ISOLATION_TT_20261129', 'DIFF_SHUNT_TT_20261129', 'GAIN_ACCT1_TT_20261202', 'GAIN_NEUT_ACCT1_TT_20261203', 'NEUTRALIZATION_ACCT1_TT_20261202', 'PRIMARY_CANCELLATION_ACCT1_TT_20261203', 'PRIMARY_DUMMY_TT_20261129', 'PRIMARY_EDGE_TT_20261129', 'PRIMARY_ISOLATION_ACCT2_TT_20261203', 'PRIMARY_PHASE_TT_20261129', 'PRIMARY_REPLICA_ACCT2_TT_20261203', 'RC_DEGEN_TT_20261128', 'SECONDARY_TIMING_ACCT2_TT_20261202', 'SETTLING_ACCT2_TT_20261202', 'SWITCH_TIMING_ACCT2_TT_20261203', 'TRANSFER_ACCT1_TT_20261201', 'TRANSFER_ACCT2_TT_20261201')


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
    if len(result) != 2103:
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
    return dict(original, index=index, group_index=group, hardware_group=original["hardware_group"] + "_FREEZE_" + mode,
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


CONTROL_REPORT = "603dfea3d908d79d042719dc7a77bce36da03a602c029978a927069808c627a3"
CAPTURE_SHA = "19edf5eceeee9538d67fbfda29cbe8c6504ad8a3c2d1293483c9be6623eb5d7c"

INPUT = re.compile(rb"^MTIin([0-7])([pn])_(\d+) \((\w+) (\w+) (\w+) (\w+)\) ", re.M)
GATE_PAIR = ["ti_freeze_gp", "ti_freeze_gn"]
CONTROL_NODES = ["ti_freeze_blend", "ti_freeze_command"]
PS = 1e-12


@lru_cache(maxsize=1)
def evidence():
    path = HERE / "capture_evidence.json"
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != CAPTURE_SHA:
        raise ValueError("Changed native capture fixture")
    data = json.loads(raw)
    if (data["native_array"] != "794080" or data["native_report_sha256"] != CONTROL_REPORT
            or len(data["controls"]) != 24):
        raise ValueError("Incomplete RC4 capture inventory")
    return data["controls"]


def extract_control(case):
    return dict(portable_sha256=case["portable_sha256"], phase_sha256=case["phase_sha256"],
                measurements_sha256=case["measurements_sha256"],
                slots=[dict(conversion=x["conversion"], target_code=x["target_code"], target_diff_V=x["target_diff_V"],
                            capture_diff_V=x["primary_hold_at_master"]["diff_V"], master_s=x["measured_edges_s"][0],
                            low_s=x["measured_edges_s"][1], main_s=x["measured_edges_s"][2]) for x in case["rows"]])


def verify_evidence(report_path):
    raw = Path(report_path).read_bytes()
    if sha256(raw).hexdigest() != CONTROL_REPORT:
        raise ValueError("Wrong native RC report")
    r = json.loads(raw)
    if (r["status"] != "complete" or r["completed_cases"] != 72 or r["accepted_arrays"] != {"A":"794080"}):
        raise ValueError("Native RC report incomplete")
    actual = {str(c["case_index"]):extract_control(c) for c in r["cases"] if c["design"]["bypass_tau_ps"] == 4}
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
                or not all(math.isfinite(v) for v in (*times,slot["capture_diff_V"],slot["target_diff_V"]))
                or not all(abs(t-n) <= wave["strobe_s"] for t,n in zip(times,nominal))
                or not 0 < times[0] + PS < times[1] < times[2] < times[0] + 32*PS < wave["stop_s"]):
            raise ValueError("Capture, target or aperture disagrees with the native time base")
    return slots


def command_points(slots, mode):
    """The command slews between slots only when blend is zero."""
    if mode not in MODES:
        raise ValueError("Unknown acquisition arm")
    field = "target_diff_V" if mode == "TARGET" else "capture_diff_V"
    blend = [(0.0,0.0)]
    command = [(0.0, slots[0][field])]
    for i, slot in enumerate(slots):
        master = slot["master_s"]
        blend.extend([(master, 0.0), (master+PS, 1.0), (master+32*PS, 1.0), (master+33*PS, 0.0)])
        if i:
            command.append((master-2*PS, slot[field]))
        command.append((master+33*PS, slot[field]))
    return blend, command


def pwl(name, node, points):
    if any(a[0] >= b[0] for a,b in zip(points, points[1:])):
        raise ValueError("Nonmonotonic fixture")
    body = " ".join(f"{t:.17g} {v:.17g}" for t,v in points)
    return f"{name} ({node} 0) vsource type=pwl wave=[{body}]"


def add_fixture(data, case, slots, saved):
    mode, cells = case["study_mode"], case["parallel_cells"]
    if any(token in data.lower() for token in (b"ti_freeze_", b"btifreeze", b"vtifreeze")):
        raise ValueError("Fixture node or instance collision")
    remaining = set(product(range(8), "pn", range(cells)))
    if len(re.findall(rb"^MTIin", data, re.M)) != len(remaining):
        raise ValueError("Unexpected CML gate inventory")

    def connect(m):
        bank, side, cell = int(m[1]), m[2].decode(), int(m[3])
        opposite = "n" if side == "p" else "p"
        gate = f"ti_h1{side}{bank}"
        drain = f"in{opposite}" if bank == 0 else f"ti_buf{opposite}{bank}"
        if ((bank,side,cell) not in remaining or [v.decode() for v in m.groups()[3:]]
                != [drain,gate,f"ti_emit{side}{bank}_{cell}","0"]):
            raise ValueError("Unexpected input device wiring")
        remaining.remove((bank,side,cell))
        if bank:
            return m[0]
        return m[0].replace(b" "+gate.encode()+b" ", b" ti_freeze_g"+m[2]+b" ")

    data = INPUT.sub(connect, data)
    if remaining:
        raise ValueError("Missing native CML devices")
    blend, command = command_points(slots, mode)
    sources = [pwl("VTIfreezeBlend", CONTROL_NODES[0], blend), pwl("VTIfreezeCommand", CONTROL_NODES[1], command)]
    # Each voltage source returns its output current to the original same-side hold.
    for side, gain in (("p","0.5"), ("n","-0.5")):
        expr = "0" if mode == "FOLLOW" else gain+"*v(ti_freeze_blend)*(v(ti_freeze_command)-v(ti_h1p0,ti_h1n0))"
        sources.append(f"BTIfreeze{side} (ti_freeze_g{side} ti_h1{side}0) bsource v={expr}")
    anchor = b"\nMTIin0p_0 "
    line = ("save "+" ".join(saved)+"\n").encode()
    if data.count(anchor) != 1 or data.count(line) != 1 or len(re.findall(rb"^save ",data,re.M)) != 1:
        raise ValueError("Wrong fixture insertion point or probe inventory")
    return data.replace(anchor,b"\n"+"\n".join(sources).encode()+anchor).replace(
        line, line[:-1] + b" " + (" ".join(GATE_PAIR+CONTROL_NODES)).encode()+b"\n")


def build(index):
    case = case_spec(index)
    base, native, pin = _control(case["control_case_index"])
    meta = deepcopy(native)
    diag, wave = meta["diagnostic"], meta["wave"]
    if (diag["active_bank"] != 0 or diag["active_branch"] != 0 or diag["primary_hold_pair"] != ["ti_h1p0","ti_h1n0"]
            or diag["handoff_pair"] != ["inp","inn"] or wave["dac_pair"] != ["mp","mn"] or wave["low_pair"] != ["lp","ln"]):
        raise ValueError("Wrong active bank, branch or SAR")
    slots = capture_slots(case["control_case_index"],native,pin)
    data = add_fixture(base,case,slots,wave["saved_signals"])
    wave["saved_signals"].extend(GATE_PAIR+CONTROL_NODES)
    sha = sha256(data).hexdigest()
    if sha in prior_input_hashes():
        raise ValueError("Duplicate portable input")
    diag.update(case=case, control_sha256=pin, study_stage=STAGE, study_account=ACCOUNT,
                study_mode=case["study_mode"], freeze_slots=deepcopy(slots), cml_input_pair=list(GATE_PAIR),
                cml_output_pair=list(diag["handoff_pair"]), secondary_main_pair=list(wave["dac_pair"]),
                secondary_low_pair=list(wave["low_pair"]))
    meta["portable_sha256"] = sha
    return data, meta

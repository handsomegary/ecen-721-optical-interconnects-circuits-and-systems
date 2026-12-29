"""Real differential-drain equalization at each native bank phase."""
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
STAGE = "B"
ACCOUNT = "first"
CONTROL_TAU_PS = 4
RC_NAME = "PAM4_TI112_RC_DEGEN_TT_20261128"
RC_MANIFEST = "337800b3ee139453361524b910ca69872cb9e2a6464712303ac12de240712d63"
RC_AUTH = "9724d7ed1c76db656470a93374bb0c8452ffa61525e8796447bd6b0f7c8dc3e8"
INVENTORY_SHA = "b13697e94b7f400963248ebcca13d940c518c1ef033ad8874b7a347976938561"
STIMULI = ("plateau", "alternate", "multilevel")
MODES = ("OFF", "EARLY", "LATE")
GROUPS = tuple(product((125, 250), (4, 6), (2.5, 5), MODES))
CASE_IDS = tuple(range(len(GROUPS) * len(STIMULI)))
HISTORICAL = ('ACQUISITION_FREEZE_ACCT1_TT_20261203', 'APERTURE_ACCT1_TT_20261201', 'APERTURE_ACCT2_TT_20261201', 'CML_INPUT_ISOLATION_TT_20261129', 'DIFF_SHUNT_TT_20261129', 'GAIN_ACCT1_TT_20261202', 'GAIN_NEUT_ACCT1_TT_20261203', 'HANDOFF_TARGET_ACCT2_TT_20261204', 'NEUTRALIZATION_ACCT1_TT_20261202', 'PRIMARY_CANCELLATION_ACCT1_TT_20261203', 'PRIMARY_DUMMY_TT_20261129', 'PRIMARY_EDGE_TT_20261129', 'PRIMARY_ISOLATION_ACCT2_TT_20261203', 'PRIMARY_PHASE_TT_20261129', 'PRIMARY_REPLICA_ACCT2_TT_20261203', 'RC_DEGEN_TT_20261128', 'SECONDARY_TIMING_ACCT2_TT_20261202', 'SETTLING_ACCT2_TT_20261202', 'SWITCH_TIMING_ACCT2_TT_20261203', 'TRANSFER_ACCT1_TT_20261201', 'TRANSFER_ACCT2_TT_20261201')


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
    j = 3 * parent.GROUPS.index((resistance, cells, hold, CONTROL_TAU_PS)) + h
    original = parent.case_spec(j)
    if (original["stage"], original["stimulus"], original["primary_tg_parallel"], original["diagnostic_only"],
            original["load_per_cell_ohm"], original["source_ohm"]) != ("A", STIMULI[h], 3, False, 1100, 1):
        raise ValueError("Incompatible baseline hardware or history")
    return dict(original, index=index, group_index=group, hardware_group=original["hardware_group"] + "_DRAINEQ_" + mode,
                diagnostic_only=False, study_stage=STAGE, study_account=ACCOUNT, study_mode=mode,
                equalizer_parallel=2,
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



PS = 1e-12
EDGE = PS
VDD = 0.9
WINDOWS = {"EARLY": (-32,-20), "LATE": (-20,-8)}
CONTROL_REPORT = "603dfea3d908d79d042719dc7a77bce36da03a602c029978a927069808c627a3"


def gate_names(bank):
    return (f"ti_eq{bank}", f"ti_eqb{bank}")


def equalizer_nodes():
    return [name for bank in range(8) for name in gate_names(bank)]


def clock_points(mode, first_close, period, stop):
    if mode == "OFF":
        return [(0.0,0.0), (stop,0.0)]
    opening, closing = WINDOWS[mode]
    edges = []
    for i in range(-2, math.ceil(stop/period) + 2):
        base = first_close + i*period
        start, end = base + opening*PS, base + closing*PS
        edges.extend([(start-EDGE/2,0.), (start+EDGE/2,VDD), (end-EDGE/2,VDD), (end+EDGE/2,0.)])
    first = next(i for i,(t,_) in enumerate(edges) if t > 0)
    last = next(i for i,(t,_) in enumerate(edges) if t >= stop)
    (a,x),(b,y)=edges[first-1:first+1]
    return [(0., x + (y-x)*(-a)/(b-a)), *edges[first:last+1]]


def pwl(name, points):
    pairs = [f"{t:.17g} {v:.17g}" for t,v in points]
    blocks = [" ".join(pairs[i:i+8]) for i in range(0,len(pairs),8)]
    return f"V{name} ({name} 0) vsource type=pwl wave=[" + " \\\n".join(blocks) + "]"


def fixture(data, meta, mode):
    settings, wave = meta["diagnostic"], meta["wave"]
    slot, period = settings["slot_s"], settings["bank_period_s"]
    first = settings["aperture_s"][0]
    prior_close = wave["main_track_close_s"] - period
    if (mode not in MODES or len(settings["master_clock_nodes"]) != 8
            or abs(period-8*slot)>1e-18 or abs(first-38*PS)>1e-18 or wave["vdd_V"]!=VDD
            or not prior_close < first-32.5*PS < first-7.5*PS < first):
        raise ValueError("Wrong native timing or supply")
    if re.search(rb'(?:ti_eq|XTIDrainEq)',data,re.I):
        raise ValueError("Equalizer collision")
    if not re.search(rb'^subckt SAR_TG \(a b en enb vdd\)$',data,re.M):
        raise ValueError("Missing original TG definition")
    lines = []
    for bank in range(8):
        positive, negative = ("inp","inn") if bank == 0 else (f"ti_bufp{bank}", f"ti_bufn{bank}")
        gate, bar = gate_names(bank)
        for side,node in (("n",positive),("p",negative)):
            if not re.search(rf"^RTIload{bank}{side} \(vdd {node}\) resistor ".encode(),data,re.M):
                raise ValueError("Wrong physical differential drain")
        points=clock_points(mode,first+bank*slot,period,wave["stop_s"])
        lines.extend([pwl(gate,points), pwl(bar,[(t,VDD-v) for t,v in points]),
                      f"XTIDrainEq{bank}a ({positive} {negative} {gate} {bar} vdd) SAR_TG",
                      f"XTIDrainEq{bank}b ({negative} {positive} {gate} {bar} vdd) SAR_TG"])
    anchor=b"\nRTIload0p "
    saves=("\nsave "+" ".join(wave["saved_signals"])+"\n").encode()
    if data.count(anchor)!=1 or data.count(saves)!=1:
        raise ValueError("Ambiguous fixture or save anchor")
    return data.replace(anchor,b"\n"+"\n".join(lines).encode()+anchor).replace(
        saves,saves[:-1]+b" "+" ".join(equalizer_nodes()).encode()+b"\n")

def build(index):
    case = case_spec(index)
    base, native, control_pin = _control(case["control_case_index"])
    meta = deepcopy(native)
    diag, wave = meta["diagnostic"], meta["wave"]
    if (diag["active_bank"] != 0 or diag["active_branch"] != 0 or diag["handoff_pair"] != ["inp", "inn"]
            or wave["dac_pair"] != ["mp", "mn"] or wave["low_pair"] != ["lp", "ln"]
            or diag["cml"]["tail_gate_bias_V"] != 0.5
            or diag["cml"]["load_per_output_ohm"] != float(format(1100/case["parallel_cells"], "g"))):
        raise ValueError("Unexpected native CML setup or selected SAR")
    data = fixture(base, meta, case["study_mode"])
    wave["saved_signals"].extend(equalizer_nodes())
    pin = sha256(data).hexdigest()
    if pin in prior_input_hashes():
        raise ValueError("Duplicate physical input")
    diag.update(case=case, control_sha256=control_pin, study_stage=STAGE, study_account=ACCOUNT,
                study_mode=case["study_mode"], cml_output_pair=list(diag["handoff_pair"]),
                secondary_main_pair=list(wave["dac_pair"]), secondary_low_pair=list(wave["low_pair"]))
    meta["portable_sha256"] = pin
    return data, meta

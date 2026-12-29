"""Matched physical primary-switch isolation contrasts on the 794080 RC8 families."""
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
STAGE, ACCOUNT, CONTROL_TAU_PS = "B", "second", 8
TIMING_NAME = "PAM4_TI112_SECONDARY_TIMING_ACCT2_TT_20261202"
TIMING_MANIFEST = "796753e24df6e9b41a2dd9278050dafdcdef4c8a1e7385af40f75bf024c64908"
INVENTORY_SHA = "19ecc4bd7af8f69e322d281926dc60866af333d0baf817be32938b2a6d0f7d74"
STIMULI = ("plateau", "alternate", "multilevel")
MODES = ("SERIES", "CLAMP_OFF", "CLAMP_ON")
GROUPS = tuple(product((125, 250), (4, 6), (2.5, 5), MODES))
CASE_IDS = tuple(range(72))
GUARD = 3e-12
MID = ["ti_isomidp0", "ti_isomidn0"]
CLOCK = ["ti_isock_0", "ti_isockb_0"]
REF = "ti_isoref"
PROBES = MID + CLOCK + [REF]
# Capture the entire primitive/geometry suffix from the sealed original unit.
PRIMARY = re.compile(rb"^MTI1([NP])([0-7])([pn])(_hold[23])? \(([^)]+)\) ([^\r\n]+)$",re.M)


@lru_cache(maxsize=1)
def timing():
    p = Path(os.environ.get("PAM4_TIMING_PACKAGE", HERE.parent/TIMING_NAME)).resolve(strict=True)
    raw = (p/"SHA256SUMS.txt").read_bytes()
    if p.name != TIMING_NAME or sha256(raw).hexdigest() != TIMING_MANIFEST:
        raise ValueError("Incorrect native RC8 reference package")
    for line in raw.decode("ascii").splitlines():
        pin, name = line.split("  ", 1)
        if Path(name).name != name or sha256((p/name).read_bytes()).hexdigest() != pin:
            raise ValueError("Changed native RC8 reference file")
    spec = spec_from_file_location("_isolation_reference",p/"study_design.py")
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _parent():
    return timing()._parent()


def _control(index):
    return timing()._control(index)


def case_ids():
    return CASE_IDS


@lru_cache(maxsize=1)
def prior_input_hashes():
    raw = (HERE/"prior_pins.json").read_bytes()
    if sha256(raw).hexdigest() != INVENTORY_SHA:
        raise ValueError("Changed prior physical-input inventory")
    result = set(_parent()[0].prior_input_hashes())
    for record in json.loads(raw).values():
        pins = record["case_sha256_in_index_order"]
        if len(pins) != 72 or len(set(pins)) != 72 or not all(re.fullmatch("[0-9a-f]{64}",p) for p in pins):
            raise ValueError("Invalid historical campaign inventory")
        result.update(pins)
    if len(result) != 1887:
        raise ValueError("Incomplete prior input coverage")
    return frozenset(result)


def case_spec(index):
    if type(index) is not int or index not in CASE_IDS:
        raise ValueError("Unknown isolation case")
    group, history = divmod(index,3)
    rd, cells, cap, mode = GROUPS[group]
    parent, _ = _parent()
    j = parent.GROUPS.index((rd,cells,cap,CONTROL_TAU_PS))*3 + history
    native = parent.case_spec(j)
    if (native["diagnostic_only"] or native["primary_tg_parallel"]!=3 or native["stimulus"]!=STIMULI[history]
            or native["source_ohm"]!=1 or native["load_per_cell_ohm"]!=1100):
        raise ValueError("Unexpected native family")
    return dict(native,index=index,group_index=group,hardware_group=native["hardware_group"]+"_"+mode,
                control_case_index=j,control_global_index=j,control_local_index=j,control_stage="A",
                control_hardware_group=native["hardware_group"],study_mode=mode,study_stage=STAGE,study_account=ACCOUNT,
                series_leg_parallel=6,clamp_tg_parallel=int(mode!="SERIES"),clamp_switch_enabled=(mode=="CLAMP_ON"))


def primary_devices(data, mode):
    """Preserve unit geometry and original clock polarity; split the switch into equal series legs."""
    if mode not in MODES or b"ti_iso" in data or b"MTIiso" in data or b"RTIiso" in data:
        raise ValueError("Invalid topology or name collision")
    templates = {}
    def replace(m):
        kind, bank, side = (m[i].decode("ascii") for i in (1,2,3))
        suffix = m[4] or b""
        key = kind,bank,side
        units = templates.setdefault(key,{})
        if suffix in units:
            raise ValueError("Repeated native unit")
        units[suffix] = m[6]
        nm = kind == "N"
        gate = ("ti_phi1_" if nm else "ti_phi1b_")+bank
        body = "0" if nm else "vdd"
        hold, mid, bus = "ti_h1"+side+bank, "ti_isomid"+side+bank, "ti_bus"+side
        if m[5].decode("ascii") != f"{hold} {gate} {bus} {body}":
            raise ValueError("Unrecognized primary device wiring")
        def new(name,drain,g,source):
            return f"{name} ({drain} {g} {source} {body}) ".encode("ascii")+m[6]
        unit = int(suffix[-1:]) if suffix else 1
        names = []
        for leg,drain,source in (("a",mid,bus),("b",hold,mid)):
            for i in (2*unit-1,2*unit):
                names.append(new(f"MTIiso{leg}{kind}{bank}{side}_{i}",drain,gate,source))
        if unit == 1 and mode!="SERIES":
            cg = (("ti_isock_" if nm else "ti_isockb_")+bank) if mode=="CLAMP_ON" else body
            names.append(new(f"MTIisoc{kind}{bank}{side}",mid,cg,REF))
        return b"\n".join(names)
    result = PRIMARY.sub(replace,data)
    if (len(templates)!=32 or any(set(parts)!={b"",b"_hold2",b"_hold3"} or len(set(parts.values()))!=1
                                for parts in templates.values())):
        raise ValueError("Incomplete or heterogeneous native primary devices")
    return result


@lru_cache(maxsize=3)
def hardware_sources(stop):
    native=timing()._clock_library()
    if (native.APERTURE!=38e-12 or native.EDGE!=1e-12 or abs(native.BANK/2-35.714285714e-12)>1e-19):
        raise ValueError("Changed sampling-clock geometry")
    lines=["RTIisoTop (vdd ti_isoref) resistor r=189","RTIisoBottom (ti_isoref 0) resistor r=1000"]
    checks=[]
    for bank in range(8):
        close=native.APERTURE+bank*native.UI
        phase,bar=f"ti_phi1_{bank}",f"ti_phi1b_{bank}"
        check=[]
        native._clocks(check,phase,bar,native.APERTURE-native.BANK/2+bank*native.UI,native.BANK/2,native.BANK,stop)
        checks.extend(x.encode("ascii") for x in check)
        native._clocks(lines,f"ti_isock_{bank}",f"ti_isockb_{bank}",
                       close+GUARD,native.BANK/2-2*GUARD,native.BANK,stop)
    return b"\n".join(x.encode("ascii") for x in lines),checks


def build(index):
    case=case_spec(index)
    base, native_meta, ctrl=_control(case["control_case_index"])
    meta=deepcopy(native_meta)
    wave,d=meta["wave"],meta["diagnostic"]
    if (wave["input_cm_V"]!=0.756855 or d["active_bank"]!=0 or d["active_branch"]!=0
            or d["primary_hold_pair"]!=["ti_h1p0","ti_h1n0"] or d["handoff_pair"]!=["inp","inn"]):
        raise ValueError("Unexpected physical stimulus or branch")
    sources,clocks=hardware_sources(wave["stop_s"])
    if not all(base.count(clk)==1 for clk in clocks):
        raise ValueError("Native primary waveforms differ from the scheduled clamp clocks")
    circuit=primary_devices(base,case["study_mode"])
    def insert(m):
        return sources+b"\n"+m[0]+b" "+(" ".join(PROBES)).encode("ascii")
    circuit,n=re.subn(rb"^save [^\r\n]+$",insert,circuit,flags=re.M)
    if n!=1 or set(PROBES).intersection(wave["saved_signals"]):
        raise ValueError("Ambiguous switch probe selection")
    wave["saved_signals"].extend(PROBES)
    native=timing()._clock_library()
    d.update(case=case,control_sha256=ctrl,study_stage=STAGE,study_account=ACCOUNT,study_mode=case["study_mode"],
             primary_mid_pair=list(MID),clamp_clock_pair=list(CLOCK),clamp_ref_node=REF,
             clamp_open_s=native.APERTURE+GUARD,clamp_width_s=native.BANK/2-2*GUARD,
             clamp_switch_enabled=case["clamp_switch_enabled"],cml_output_pair=list(d["handoff_pair"]),
             secondary_main_pair=list(wave["dac_pair"]),secondary_low_pair=list(wave["low_pair"]))
    pin=sha256(circuit).hexdigest()
    if pin in prior_input_hashes():
        raise ValueError("Previously tested circuit")
    meta["portable_sha256"]=pin
    return circuit,meta

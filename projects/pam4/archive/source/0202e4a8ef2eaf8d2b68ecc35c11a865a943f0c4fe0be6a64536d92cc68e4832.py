"""One clocked bank-zero TG per leg with or without matched always-off cross devices."""
from zero_patch import clear_spec, SPAN_SCALE, REF_HI, REF_LO, REF_CM
CONTROL_HI, CONTROL_LO = REF_HI, REF_LO
PRECHARGE_BITS = (5,1,0)
PRECHARGE_WIDTH_NM = 240
CONTROL_PRECHARGE_WIDTH_NM = 240


def precharge_spec():
    return dict(precharge_devices=["SX","SY"], precharge_bits=list(PRECHARGE_BITS), precharge_width_nm=PRECHARGE_WIDTH_NM,
                control_precharge_width_nm=CONTROL_PRECHARGE_WIDTH_NM,
                trim_bits=[5,1,0], trim_pq_aF={"b5":[6,4],"b1":[4,6],"b0":[7.5,2.5]},
                control_trim_pq_aF={"b5":[6,4],"b1":[4,6],"b0":[7.5,2.5]},
                zero_window_ps=[], neutral_edges_ps=[], control_neutral_edges_ps=[], mask_dc_V=0.0, **clear_spec(),
                control_reference_span_scale=1.02,control_reference_hi_V=CONTROL_HI,control_reference_lo_V=CONTROL_LO)


from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
REAL_NAME = 'PAM4_TI112_CML_RTRACK_ACCT2_TT_20261216'
REAL_MANIFEST = 'c8d60a459246cb6efb17902e82e2b890927aed43f194c540557e87509165efa2'
REAL_AUTH = '66b8e45ddcdd8536f70666887f06d323d6ebb377900b7f7145d78b8323a3b911'
CONTROL_REPORT = '7031d30ba98f7b3d347a18146b681418205ee74f99627ae9f24bc05f71e72111'
PAIRED_SHA = '9f1b5fa56c952e1c58fae0404b09b27c0a16ebaf1a22e9dfd5557972dd163b92'
EVIDENCE_SHA = 'de0e4ce2bbfd8af7cbdf027354d4f026948daf74dedac5328bac4d1d611d4067'
INVENTORY_SHA = '3193c7b5d4fcaf6200b331374986eb449dc1c28a232ef57f03d2c94c7887e6ff'
PRIOR_INPUT_COUNT = 3579
STAGE, ACCOUNT = "A", "second"
MODES = ('TGCROSS',)
PARENT_MODE = 'RTRACK'
REFERENCE_PINS = {'0': 'c1300c5d34803c7d408972144a5e573cfb12c315b6cd76a4e9e5bfd4609fd449', '1': 'd077e03d8416a148b75cd045ca07d30d0802fd643d02ab3ed9381d1bef5802bc', '2': '27fc5c0ec675b0c9a798d70ef44396b4f113c70e80ab316dbf62ef83437396b8', '3': '48b6b017718d14eab398d5acafb6e3baf412922d8276522f5a30e9428d1f13b9', '4': '58ed7a418992527599a120a9f547b78f3d65a004d899e4f54e4f8949ca45c4c4', '5': '280ab128363bba47717766757a0a5eaf682faed589b4ffe12242bb45d26579db'}
QIN_PMOS_NM = 500
CONTROL_ARRAY = "851242"
TRACK_OHM = None
SHUNT_OHM = None
GAIN = 0.7893458881845794
REPLICAS = 1
CONTROL_IDS = tuple(range(6))
CASE_IDS = tuple(range(6))
STIMULI = ("plateau", "alternate", "multilevel")
GATE_PAIR = ["ti_freeze_gp", "ti_freeze_gn"]
CONTROL_NODES = ["ti_freeze_blend", "ti_freeze_command"]


def checked(condition, message):
    if not condition:
        raise ValueError(message)


def sealed(path, pin):
    raw = Path(path).read_bytes()
    checked(sha256(raw).hexdigest() == pin, "Changed source: " + Path(path).name)
    return raw


@lru_cache(maxsize=1)
def load_design(env, name, manifest, authorization):
    folder = Path(os.environ.get(env, HERE.parent/name)).resolve(strict=True)
    for line in sealed(folder/"SHA256SUMS.txt", manifest).decode("ascii").splitlines():
        pin, entry = line.split("  ", 1)
        checked(Path(entry).name == entry, "Unexpected source manifest path")
        sealed(folder/entry, pin)
    source = spec_from_file_location("_original_" + name.lower(), folder/"study_design.py")
    native = module_from_spec(source)
    source.loader.exec_module(native)
    # The two packages deliberately share a local helper name. Bind the sealed
    # predecessor to its own unmodified helper without changing sys.modules.
    patch_spec = spec_from_file_location("_real_control_helper", folder/"zero_patch.py")
    helper = module_from_spec(patch_spec)
    patch_spec.loader.exec_module(helper)
    native.patch_midpoint = helper.patch_midpoint
    native.clear_spec = helper.clear_spec
    return native, json.loads(sealed(folder/"AUTHORIZATION.json", authorization))["portable_sha256"]


def _parent():
    return load_design("PAM4_REAL_PACKAGE", REAL_NAME, REAL_MANIFEST, REAL_AUTH)


@lru_cache(maxsize=1)
def prior_input_hashes():
    inventory = json.loads(sealed(HERE/"prior_pins.json", INVENTORY_SHA))
    prior = {pin for entry in inventory.values() for pin in entry["portable_sha256"]}
    native, pins = _parent()
    checked(inventory[REAL_NAME]["authorization_sha256"] == REAL_AUTH
            and set(inventory[REAL_NAME]["portable_sha256"]) == set(pins.values()), "Incomplete CML control pins")
    checked(_parent()[0].prior_input_hashes() <= prior and len(prior) == PRIOR_INPUT_COUNT,
            "Incorrect prior input inventory")
    return frozenset(prior)


@lru_cache(maxsize=1)
def evidence():
    doc = json.loads(sealed(HERE/"control_evidence.json", EVIDENCE_SHA))
    checked(doc["control_array"] == "851242" and doc["control_report_sha256"] == CONTROL_REPORT
            and doc["paired_comparison_sha256"] == PAIRED_SHA and set(doc["controls"]) == set(map(str, CONTROL_IDS)),
            "Incorrect CML REAL evidence")
    return doc["controls"]


def verify_evidence(report_path, paired_path=None):
    p = Path(report_path)
    report = json.loads(sealed(p, CONTROL_REPORT))
    paired = json.loads(sealed(paired_path or os.environ.get("PAM4_REAL_COMPARISON",p.with_name("paired_comparison.json")), PAIRED_SHA))
    native, pins = _parent()
    checked(report["status"] == "complete" and report["planned_cases"] == report["completed_cases"] == 6
            and report["accepted_arrays"] == {"A":"851242"} and report["manifest_sha256"] == REAL_MANIFEST
            and report["authorization_sha256"] == REAL_AUTH and paired["trial_array"] == "851242"
            and paired["trial_sha256"] == CONTROL_REPORT and paired["control_array"] == "850853"
            and paired["matched_conversions"] == 72 and paired["fully_comparable_apertures"] == 144,
            "Incomplete measured REAL predecessor")
    for index in CONTROL_IDS:
        c, entry = report["cases"][index], evidence()[str(index)]
        spec = native.case_spec(index)
        checked(c["case_index"] == index and c["design"] == spec and c["state"] == "measured"
                and c["portable_sha256"] == pins[str(index)]
                and all(entry[k] == c[k] for k in ("portable_sha256","measurements_sha256","phase_sha256","retirement_sha256"))
                and entry["slots"] == native.evidence()[str(spec["control_case_index"])]["slots"]
                and all(entry[k] == spec[k] for k in ("rc_control_case_index","scale_control_case_index")),
                "Mismatched native control evidence")
        checked(c["stage_case_pass"] is (index%3!=0 if ACCOUNT=="first" else index!=5) and spec["study_mode"] == PARENT_MODE and spec["group_index"] == index//3
                and spec["degeneration_ohm"] == 125 and len(c["rows"]) == 12
                and report["diagnostic_groups_meeting_original_gates"]==['B0BIAS_0_RTRACK'] and not report["passing_hardware_groups"],
                "Expected measured RTRACK controls")
        for slot, row, master in zip(entry["slots"], c["rows"], entry["master_diff_V"], strict=True):
            checked(row["primary_hold_at_master"]["diff_V"] == master and -0.1 < master < 0.1,
                    "Wrong REAL master differential")
            checked(row["conversion"] == slot["conversion"] and row["target_code"] == slot["target_code"]
                    and row["target_diff_V"] == slot["target_diff_V"] and type(row["handoff_diff_pass"]) is bool,
                    "Changed paired CML stimulus")
    return evidence()


def case_ids():
    return CASE_IDS


def case_spec(index):
    checked(type(index) is int and index in CASE_IDS, "Unknown local case")
    old = _parent()[0].case_spec(index)
    kept = 0
    checked(old["study_mode"] == PARENT_MODE and old["study_account"] == ACCOUNT
            and old["input_unilateral"] is True and old["unilateral_gain"]==1. and old["unilateral_bank"]==0
            and old["control_case_index"] == index and old["group_index"] == index//3
            and old["intervention_bank"] == old["active_bank_clocked_tg_units"] == 0
            and old["active_bank_replica_units"] == old["active_bank_parked_tg_units"] == kept
            and old["parallel_cells"] == 4 and old["hold_fF"] == (2.5 if index<3 else 5.)
            and old["stimulus"] == STIMULI[index%3] and old["track_assist_ohm"] == (10. if ACCOUNT=="first" else 100.)
            and old["mask_dc_V"] == 0. and old["zero_window_ps"] == []
            and old["reference_span_scale"] == 1.02 and old["reference_common_V"] == .45
            and old["zero_lane"] == 0 and old["assist_advance_ps"] == 6 and old["output_isolated"] is True
            and all(old[k] == v for k,v in clear_spec().items()),"Unexpected switch control")
    checked(old["trim_pq_aF"]==precharge_spec()["control_trim_pq_aF"] and
            old["delayed_bank"]==4 and old["open_delay_ps"]==1.5,"Wrong parent trim or clock")
    checked(old["differential_scale"]==GAIN and old["buffer_differential_gain"]==(1. if ACCOUNT=="first" else GAIN)
            and old["shunt_ohm"]==(1770. if ACCOUNT=="first" else None) and old["qin_pmos_nm"]==500,
            "Wrong reference load, gain or input")
    return dict(old,reference_sha256=REFERENCE_PINS[str(index)],reference_array="851242",
                active_bank_clocked_tg_units=1,
                track_assist_ohm=TRACK_OHM,buffer_differential_gain=GAIN,shunt_ohm=SHUNT_OHM,
                control_trim_pq_aF=old["trim_pq_aF"],
                active_bank_parked_tg_units=0,active_bank_replica_units=REPLICAS,qin_pmos_nm=QIN_PMOS_NM,
                trim_pq_aF=precharge_spec()["trim_pq_aF"],study_mode=MODES[0],control_case_index=index,control_local_index=index,
                control_global_index=index,control_hardware_group=old["hardware_group"],
                hardware_group="RTRACK_"+str(index//3)+"_"+MODES[0],delayed_bank=4,open_delay_ps=1.5,input_unilateral=True,
                unilateral_bank=0,unilateral_gain=1.0,control_array=CONTROL_ARRAY)


def command_points(slots, mode):
    checked(mode in MODES, "Wrong intervention")
    pts=_parent()[0].command_points(slots,PARENT_MODE)
    checked(all(v==0 for seq in pts for t,v in seq), "Command must be zero")
    return pts


def common_input(data,spec):
    """Independently reconstruct the matching RTRACK control on the first account."""
    i=spec["index"]
    checked(spec==case_spec(i) and sha256(data).hexdigest()==evidence()[str(i)]["portable_sha256"],
            "Wrong native source or mapping")
    if ACCOUNT=="first":
        native=_parent()[0]
        original,_,_=native._control(i)
        base=native.common_input(original,native.case_spec(i))
        lines=base.splitlines()
        targets=[j for j,l in enumerate(lines) if l.startswith((b"BTItrackG0p ",b"BTItrackG0n "))]
        checked(len(targets)==2,"Missing original acquisition switch")
        for j in targets:
            checked(lines[j].endswith(b"/10.0)"),"Wrong acquisition control")
            lines[j]=lines[j][:-6]+b"/100.0)"
        data=b"\n".join(lines)+b"\n"
    checked(sha256(data).hexdigest()==REFERENCE_PINS[str(i)]==spec["reference_sha256"],
            "Common RTRACK reference mismatch")
    return data


def intervene(data,spec):
    common=common_input(data,spec)
    lines=common.splitlines()
    def unique(role):
        matches=[s for s in lines if s.startswith(role+b" ")]
        checked(len(matches)==1,"Nonunique transfer role")
        return matches[0]
    def clone(side,polarity,cross):
        # Borrow the sealed adjacent-bank unit, retaining all device geometry.
        src=((b"MTIreplica"+polarity+b"1"+side+b"_1") if cross else (b"MTI1"+polarity+b"1"+side))
        dst=src.replace(b"1"+side,b"0"+side,1)
        donor=unique(src)
        role,tail=donor.split(b") ",1)
        rail=b"0" if polarity==b"N" else b"vdd"
        gate=b"ti_phi1_" if polarity==b"N" else b"ti_phi1b_"
        bus=side if not cross else (b"n" if side==b"p" else b"p")
        def ports(bank):
            return b" ("+b" ".join((b"ti_h1"+side+bank,rail if cross else gate+bank,b"ti_bus"+bus,rail))
        checked(role==src+ports(b"1") and b"w=3u" in tail.split() and b"l=30n" in tail.split()
                and b"nf=1" in tail.split() and b"\n"+dst+b" " not in common,"Wrong transfer unit or collision")
        return dst+ports(b"0")+b") "+tail
    checked(REPLICAS==int(MODES==("TGCROSS",)) and MODES in (("TGONLY",),("TGCROSS",)),"Unexpected topology")
    for clock in [b"Vti_phi1_0",b"Vti_phi1b_0"]:
        checked(b"("+clock[1:]+b" 0)" in unique(clock),"Missing master driver")
    new=[]
    for side in (b"p",b"n"):
        for pol in (b"N",b"P"):
            new.append(clone(side,pol,False))
            if REPLICAS:
                new.append(clone(side,pol,True))
    omit={unique(b"BTItrackG0"+s) for s in (b"p",b"n")}
    checked(all(x.endswith(b"/100.0)") for x in omit),"Wrong common branch")
    index=min(lines.index(l) for l in omit)
    body=[l for l in lines if l not in omit]
    body[index:index]=new
    result=b"\n".join(body)+b"\n"
    checked(result.count(b"\nBTItrackG")==14 and b"\nBTItrackG0" not in result and
            result.count(b"\nMTIreplica")==84+4*REPLICAS and
            sum(result.count(b"\nMTI1"+pol) for pol in (b"N",b"P"))==88,
            "Unexpected primary population")
    return result


@lru_cache(maxsize=6)
def _control(index):
    checked(type(index) is int and index in CONTROL_IDS, "Invalid measured 851242 index")
    native, pins = _parent()
    raw, meta = native.build(index)
    pin = sha256(raw).hexdigest()
    checked(pin == pins[str(index)] == meta["portable_sha256"] == evidence()[str(index)]["portable_sha256"]
            and meta["diagnostic"]["case"] == native.case_spec(index)
            and meta["diagnostic"]["freeze_slots"] == evidence()[str(index)]["slots"], "Wrong direct CML control")
    return raw, meta, pin


def build(index):
    spec = case_spec(index)
    raw, baseline, control_pin = _control(spec["control_case_index"])
    trial, wave = intervene(raw, spec), dict(baseline["wave"])
    pin = sha256(trial).hexdigest()
    checked(pin not in prior_input_hashes(), "Duplicate historical input")
    diagnostic = dict(baseline["diagnostic"], case=spec, study_account=ACCOUNT, study_mode=spec["study_mode"], control_sha256=control_pin)
    return trial, dict(baseline, wave=wave, diagnostic=diagnostic, portable_sha256=pin)

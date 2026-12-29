"""Bank-zero clocked transmission gate with a P-channel-only cross replica."""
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
TG_NAME = 'PAM4_TI112_CML_TGCROSS_ACCT2_TT_20261216'
TG_MANIFEST = '541849f989f2077ce42239c67639f05ba9b2e692075cc810c96afedd5b72d3e8'
TG_AUTH = 'da19befa7065a501dad72ddbce3b433100dc954cdd2b414766f9dd824c12f06f'
CONTROL_REPORT = '3a0cebd9f310b6aac952ceaa1f89038061d552164317d8d400c568b4ff909f5f'
PAIRED_SHA = '0a2ac5ca90e9e7fb3127663a59ee3d2ff26ca9eb8af9c2f88c6180f2f1a39bec'
EVIDENCE_SHA = '616a3080a0cc5c46659bacf6c5d1c348f63dbf072e2d9be9df3bddbde0604754'
INVENTORY_SHA = '46e8834ed54e2ae27fdbd2f09e0fcba18176455b8b93202c5b2cc605b936b7af'
PRIOR_INPUT_COUNT = 3603
STAGE, ACCOUNT = "A", "second"
MODES = ('TGPC',)
PCROSS_PINS = {'0': '542b1d3dd337f2831607d7924838739e7fefa2c903c197fbb31ffa134490f8ea', '1': '33acfd0a6c3f93924b1be34708ee0bafddbef48fba4018e154b7e2b1e796d665', '2': '9f138ff88dd238a530485bda8a92d92b4ffd850ccc83b76c32f1566770e721e7', '3': '7170233ef85a665d765731260223f85846ecefaede06a5a386a3dfda98ff40b4', '4': 'a12f9f259e41fd94df96ed9cfa449f5c34e314de457baffa51367d8ad1deccd5', '5': 'a5a7ec7e536ab383dc4c083df455b43d4f4fef5da9842922955e3d83923b5601'}
PCROSS_REPORT = 'dab27359138d7971ea9d0b010d34d9c74a0f4be05170a5d38a383c2aa7778f44'
PCROSS_PAIR = 'a37bbb88f591d9976432df958e99c61626c807234df7d610ab973200ef51802b'
PARENT_MODE = 'TGCROSS'
REFERENCE_PINS = {'0': 'fd71aea58e389638248eb079e9efd39f419dd5500e37698ea75c38166e220cbc', '1': '692cd3d1675e81de28187c710086abef1013f58dccd5bb22030ee760f5f72ca1', '2': '6cf3ab5015c2a694a08d2514c04ca934e45f0d96668d1c0cf7a9a98ba66a7756', '3': 'b900e0ba0660e7c0ccfddf5c9697983072c1f721d28590f76779142094833ee0', '4': 'b0885b5a1345b4b1a97909773f32af2ffa5de8b7d3eb92de3ea306599db3c602', '5': '9435ae04017d963455c6c5cdd69bd46ef4a6cb7a6869ed7c724b5e4415910600'}
QIN_PMOS_NM = 500
CONTROL_ARRAY = "852260"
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
    patch_spec = spec_from_file_location("_tg_control_helper", folder/"zero_patch.py")
    helper = module_from_spec(patch_spec)
    patch_spec.loader.exec_module(helper)
    native.patch_midpoint = helper.patch_midpoint
    native.clear_spec = helper.clear_spec
    return native, json.loads(sealed(folder/"AUTHORIZATION.json", authorization))["portable_sha256"]


def _parent():
    return load_design("PAM4_TG_PACKAGE", TG_NAME, TG_MANIFEST, TG_AUTH)


@lru_cache(maxsize=1)
def prior_input_hashes():
    inventory = json.loads(sealed(HERE/"prior_pins.json", INVENTORY_SHA))
    prior = {pin for entry in inventory.values() for pin in entry["portable_sha256"]}
    pcross = inventory["PAM4_TI112_CML_PCROSS_ACCT2_TT_20261216"]
    checked(pcross["authorization_sha256"] == "cbc5f1725e0cd84328a139effff78bfdd2c5de213298dc0be63ed77dd425b7b5"
            and pcross["portable_sha256"] == sorted(PCROSS_PINS.values()),
            "Wrong 854329 portable pins")
    native, pins = _parent()
    checked(inventory[TG_NAME]["authorization_sha256"] == TG_AUTH
            and set(inventory[TG_NAME]["portable_sha256"]) == set(pins.values()), "Incomplete CML control pins")
    checked(_parent()[0].prior_input_hashes() <= prior and len(prior) == PRIOR_INPUT_COUNT,
            "Incorrect prior input inventory")
    return frozenset(prior)


@lru_cache(maxsize=1)
def evidence():
    doc = json.loads(sealed(HERE/"control_evidence.json", EVIDENCE_SHA))
    checked(doc["control_array"] == "852260" and doc["control_report_sha256"] == CONTROL_REPORT
            and doc["paired_comparison_sha256"] == PAIRED_SHA and set(doc["controls"]) == set(map(str, CONTROL_IDS)),
            "Incorrect CML TG evidence")
    return doc["controls"]


def verify_evidence(report_path, paired_path=None):
    p = Path(report_path)
    report = json.loads(sealed(p, CONTROL_REPORT))
    paired = json.loads(sealed(paired_path or os.environ.get("PAM4_TG_COMPARISON",p.with_name("paired_comparison.json")), PAIRED_SHA))
    native, pins = _parent()
    checked(report["status"] == "complete" and report["planned_cases"] == report["completed_cases"] == 6
            and report["accepted_arrays"] == {"A":"852260"} and report["manifest_sha256"] == TG_MANIFEST
            and report["authorization_sha256"] == TG_AUTH and paired["trial_array"] == "852260"
            and paired["trial_sha256"] == CONTROL_REPORT and paired["control_array"] == "851242"
            and paired["matched_conversions"] == 72 and paired["fully_comparable_apertures"] == 144,
            "Incomplete measured TG predecessor")
    for index in CONTROL_IDS:
        c, entry = report["cases"][index], evidence()[str(index)]
        spec = native.case_spec(index)
        checked(c["case_index"] == index and c["design"] == spec and c["state"] == "measured"
                and c["portable_sha256"] == pins[str(index)]
                and all(entry[k] == c[k] for k in ("portable_sha256","measurements_sha256","phase_sha256","retirement_sha256"))
                and entry["slots"] == native.evidence()[str(spec["control_case_index"])]["slots"]
                and all(entry[k] == spec[k] for k in ("rc_control_case_index","scale_control_case_index")),
                "Mismatched native control evidence")
        checked(c["stage_case_pass"] is False and spec["study_mode"] == PARENT_MODE and spec["group_index"] == index//3
                and spec["degeneration_ohm"] == 125 and len(c["rows"]) == 12
                and report["diagnostic_groups_meeting_original_gates"]==[] and not report["passing_hardware_groups"],
                "Expected measured TGCROSS controls")
        for slot, row, master in zip(entry["slots"], c["rows"], entry["master_diff_V"], strict=True):
            checked(row["primary_hold_at_master"]["diff_V"] == master and -0.1 < master < 0.1,
                    "Wrong TG master differential")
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
            and old["intervention_bank"] == 0 and old["active_bank_clocked_tg_units"] == 1
            and old["active_bank_replica_units"] == REPLICAS and old["active_bank_parked_tg_units"] == kept
            and old["parallel_cells"] == 4 and old["hold_fF"] == (2.5 if index<3 else 5.)
            and old["stimulus"] == STIMULI[index%3] and old["track_assist_ohm"] is None
            and old["mask_dc_V"] == 0. and old["zero_window_ps"] == []
            and old["reference_span_scale"] == 1.02 and old["reference_common_V"] == .45
            and old["zero_lane"] == 0 and old["assist_advance_ps"] == 6 and old["output_isolated"] is True
            and all(old[k] == v for k,v in clear_spec().items()),"Unexpected switch control")
    checked(old["trim_pq_aF"]==precharge_spec()["control_trim_pq_aF"] and
            old["delayed_bank"]==4 and old["open_delay_ps"]==1.5,"Wrong parent trim or clock")
    checked(old["differential_scale"]==GAIN and old["buffer_differential_gain"]==GAIN
            and old["shunt_ohm"] is None and old["qin_pmos_nm"]==500,
            "Wrong reference load, gain or input")
    return dict(old,reference_sha256=REFERENCE_PINS[str(index)],reference_array=CONTROL_ARRAY,
                active_bank_clocked_tg_units=1,active_bank_clocked_pmos_units=0,active_bank_pmos_replica_units=REPLICAS,
                track_assist_ohm=TRACK_OHM,buffer_differential_gain=GAIN,shunt_ohm=SHUNT_OHM,
                control_trim_pq_aF=old["trim_pq_aF"],
                active_bank_parked_tg_units=0,active_bank_replica_units=0,qin_pmos_nm=QIN_PMOS_NM,
                trim_pq_aF=precharge_spec()["trim_pq_aF"],study_mode=MODES[0],control_case_index=index,control_local_index=index,
                control_global_index=index,control_hardware_group=old["hardware_group"],
                hardware_group=PARENT_MODE+"_"+str(index//3)+"_"+MODES[0],delayed_bank=4,open_delay_ps=1.5,input_unilateral=True,
                unilateral_bank=0,unilateral_gain=1.0,control_array=CONTROL_ARRAY)


def command_points(slots, mode):
    checked(mode in MODES, "Wrong intervention")
    pts=_parent()[0].command_points(slots,PARENT_MODE)
    checked(all(v==0 for seq in pts for t,v in seq), "Command must be zero")
    return pts


def common_input(data,spec):
    i=spec["index"]
    checked(spec==case_spec(i) and spec["reference_array"]==CONTROL_ARRAY and
            sha256(data).hexdigest()==REFERENCE_PINS[str(i)]==spec["reference_sha256"]
            ==evidence()[str(i)]["portable_sha256"],"Wrong measured TG parent")
    return data


def intervene(data,spec):
    lines=common_input(data,spec).splitlines(keepends=True)
    checked((MODES,REPLICAS,ACCOUNT,PARENT_MODE) == (("TGPC",),1,"second","TGCROSS"),
        "Wrong primary sampler mapping")
    def unique(name):
        rows=[l for l in lines if l.startswith(name+b" ")]
        checked(len(rows)==1,"Wrong primary switch multiplicity")
        return rows[0]
    omit,active_n=set(),set()
    for side,opp in ((b"p",b"n"),(b"n",b"p")):
        for pol,clk,rail in ((b"N",b"ti_phi1_0",b"0"),(b"P",b"ti_phi1b_0",b"vdd")):
            checked(b"("+clk+b" 0)" in unique(b"V"+clk),"Missing master drive")
            for cross in range(1+REPLICAS):
                key=b"MTIreplica"+pol+b"0"+side+b"_1" if cross else b"MTI1"+pol+b"0"+side
                row=unique(key)
                conns,unit=row.split(b") ",1)
                terms=(b"ti_h1"+side+b"0",rail if cross else clk,b"ti_bus"+(opp if cross else side),rail)
                checked(conns==key+b" ("+b" ".join(terms) and
                        {b"w=3u",b"l=30n",b"nf=1"}<=set(unit.split()),"Unexpected TG unit")
                if pol==b"N":
                    (omit if cross else active_n).add(row)
    checked(len(omit)==len(active_n)==2 and not (omit & active_n),"Unexpected removal count")
    raw=b"".join(l for l in lines if l not in omit)
    checked(raw.count(b"\nBTItrackG")==14 and b"\nBTItrackG0" not in raw
            and raw.count(b"\nMTI1N0")==2 and b"\nMTIreplicaN0" not in raw
            and raw.count(b"\nMTI1P0")==2 and raw.count(b"\nMTIreplicaP0")==2*REPLICAS
            and raw.count(b"\nMTIreplica")==84+2*REPLICAS,"Unexpected TGPC population")
    # A second, independent check against the six accepted PCROSS inputs.
    pcross=b"".join(line for line in raw.splitlines(keepends=True) if line not in active_n)
    checked(sha256(pcross).hexdigest()==PCROSS_PINS[str(spec["index"])],
            "Removing the clocked N pair must reproduce PCROSS 854329")
    return raw


@lru_cache(maxsize=6)
def _control(index):
    checked(type(index) is int and index in CONTROL_IDS, "Invalid measured 852260 index")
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

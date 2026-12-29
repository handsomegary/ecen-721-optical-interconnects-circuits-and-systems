"""Lane 0: keep both direct devices, clock P, hold the direct N gate at zero."""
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
TG_NAME = 'PAM4_TI112_CML_TGONLY_ACCT1_TT_20261216'
TG_MANIFEST = 'a4327ab06d53eb32affbaf759d2e62ec656c1d583d58a242c76b1a98d1282be4'
TG_AUTH = 'cbf84091f41eb2b4cc4d6376dbcb5e8c4205aa931fb863f5e60e0a1c6706b172'
CONTROL_REPORT = 'a95e3f713994360589dc727a52abbb1cec71b360f44df59f1767081553197db5'
PAIRED_SHA = '5b66f85824e3b6c98d26142e84962084cee8e5550db56ba331f666ffd3004ad8'
EVIDENCE_SHA = '50dcc344dedfb67915690c3772519d005099f9d9d2eacbed71540a104a3b5617'
INVENTORY_SHA = '223a767db265ff8eded9e99707605acc3b12a50fc7007edca399785f61826b35'
ABSENT_PINS = {'0': 'f57a1c8aa40975afa7c3f1e1201e7368a3d9ffa527848de98dce334204a9f5cf', '1': 'f9854289243b0c99306f23c13dce76d1730c062aab578358403913f4092bf6fb', '2': '40985e72076313f78db7603c15fc6440ded1e4e38188c9b60e69726878a707e3', '3': '5b2891fcd807d888eb7a90c286502fae1711e061a7bdd7e8fa60c8bc0fbbf636', '4': '95d133da997b0aa7c591ae030adaf3092b2b010f41c8d701aeb0ff4e86eae4dd', '5': '4a77aa09a93804c1c3bda778bcfeda4bfa0e5f71e57e749a11dc9b4cb01ab2a0'}
DRIVEN_PINS = {'0': 'a3b56b60faf87d08d9fff114e2d95ce08c41cc0a57f7eb47a7fd52fd7b4e4eb4', '1': 'dc6e3c293c53073fb7d1edb662a551325aaf95995e3032d809f51a3c478f5f41', '2': '353aac1910b409a2270cff6711ad356d1ce03fe0f744c37fe2de50bf2a28453b', '3': 'd9da406a2e53bbad432631b6bc658de730525d1d2d6bff1f5c6a008c6ce90ae9', '4': 'c9c2b23c661726579f298e102118e9306e375b98fa87bb13d115ce1bfb378fef', '5': 'c190a42abc47b0f990bffda391f8b88b3f46463a06c18526dad1e1725691e91b'}
PRIOR_INPUT_COUNT = 3609
STAGE, ACCOUNT = "A", "first"
MODES = ('NQUIET',)
PARENT_MODE = 'TGONLY'
REFERENCE_PINS = {'0': 'a3b56b60faf87d08d9fff114e2d95ce08c41cc0a57f7eb47a7fd52fd7b4e4eb4', '1': 'dc6e3c293c53073fb7d1edb662a551325aaf95995e3032d809f51a3c478f5f41', '2': '353aac1910b409a2270cff6711ad356d1ce03fe0f744c37fe2de50bf2a28453b', '3': 'd9da406a2e53bbad432631b6bc658de730525d1d2d6bff1f5c6a008c6ce90ae9', '4': 'c9c2b23c661726579f298e102118e9306e375b98fa87bb13d115ce1bfb378fef', '5': 'c190a42abc47b0f990bffda391f8b88b3f46463a06c18526dad1e1725691e91b'}
QIN_PMOS_NM = 500
CONTROL_ARRAY = "852232"
TRACK_OHM = None
SHUNT_OHM = None
GAIN = 0.7893458881845794
REPLICAS = 0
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
    native, pins = _parent()
    checked(inventory[TG_NAME]["authorization_sha256"] == TG_AUTH
            and set(inventory[TG_NAME]["portable_sha256"]) == set(pins.values()), "Incomplete CML control pins")
    checked(_parent()[0].prior_input_hashes() <= prior and len(prior) == PRIOR_INPUT_COUNT,
            "Incorrect prior input inventory")
    return frozenset(prior)


@lru_cache(maxsize=1)
def evidence():
    doc = json.loads(sealed(HERE/"control_evidence.json", EVIDENCE_SHA))
    checked(doc["control_array"] == "852232" and doc["control_report_sha256"] == CONTROL_REPORT
            and doc["paired_comparison_sha256"] == PAIRED_SHA and set(doc["controls"]) == set(map(str, CONTROL_IDS)),
            "Incorrect CML TG evidence")
    return doc["controls"]


def verify_evidence(report_path, paired_path=None):
    p = Path(report_path)
    report = json.loads(sealed(p, CONTROL_REPORT))
    paired = json.loads(sealed(paired_path or os.environ.get("PAM4_TG_COMPARISON",p.with_name("paired_comparison.json")), PAIRED_SHA))
    native, pins = _parent()
    checked(report["status"] == "complete" and report["planned_cases"] == report["completed_cases"] == 6
            and report["accepted_arrays"] == {"A":"852232"} and report["manifest_sha256"] == TG_MANIFEST
            and report["authorization_sha256"] == TG_AUTH and paired["trial_array"] == "852232"
            and paired["trial_sha256"] == CONTROL_REPORT and paired["control_array"] == "851236"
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
                "Expected measured TGONLY controls")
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
                active_bank_clocked_tg_units=0,active_bank_clocked_pmos_units=1,active_bank_parked_nmos_units=1,active_bank_pmos_replica_units=REPLICAS,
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
    checked((MODES,REPLICAS,ACCOUNT,PARENT_MODE) in (
        (("NQUIET",),0,"first","TGONLY"),(("NQPC",),1,"second","TGCROSS")),
        "Wrong primary sampler mapping")
    def unique(name):
        rows=[l for l in lines if l.startswith(name+b" ")]
        checked(len(rows)==1,"Wrong primary switch multiplicity")
        return rows[0]
    direct, crossed = {}, set()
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
                    if cross:
                        crossed.add(row)
                    else:
                        checked(row.count(clk)==1,"Invalid primary N drive")
                        direct[row]=row.replace(clk,rail,1)
    checked(len(direct)==2 and len(crossed)==2*REPLICAS, "Incorrect device multiplicity")
    # These use the actual ordered byte streams of the already measured arms.
    driven=b"".join(l for l in lines if l not in crossed)
    absent=b"".join(l for l in lines if l not in crossed and l not in direct)
    index=str(spec["index"])
    checked(sha256(driven).hexdigest()==DRIVEN_PINS[index] and
            sha256(absent).hexdigest()==ABSENT_PINS[index],"Wrong matched physical reference")
    raw=b"".join(direct.get(l,l) for l in lines if l not in crossed)
    checked(raw.count(b"\nBTItrackG")==14 and b"\nBTItrackG0" not in raw
            and raw.count(b"\nMTI1N0")==2 and b"\nMTIreplicaN0" not in raw
            and raw.count(b"\nMTI1P0")==2 and raw.count(b"\nMTIreplicaP0")==2*REPLICAS
            and raw.count(b"\nMTIreplica")==84+2*REPLICAS,"Unexpected quiet-N population")
    return raw


@lru_cache(maxsize=6)
def _control(index):
    checked(type(index) is int and index in CONTROL_IDS, "Invalid measured 852232 index")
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

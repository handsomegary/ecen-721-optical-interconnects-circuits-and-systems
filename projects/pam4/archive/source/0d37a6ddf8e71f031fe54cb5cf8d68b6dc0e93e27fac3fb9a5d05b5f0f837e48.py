"""Reduce one idealization on the sealed six-case B0BIAS reference."""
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
B0PAIR_NAME = 'PAM4_TI112_CML_B0BIAS_ACCT2_TT_20261216'
B0PAIR_MANIFEST = 'ad50a6468f43ab78af27b69d9f50357f1cf8f87385ec87f504f5aa1b4ed71cd9'
B0PAIR_AUTH = '8366f87eab58018084ae8dc1ec2690e98ff66303f703b66c7277e076037824a2'
CONTROL_REPORT = '45e4e384cd127580479b6a1ae95a0cd1d30e62f5e92a59618f958add8d14490f'
PAIRED_SHA = '439ebda8dd8529b3b8cb4df554016d74b9fb236f88544a6630e9275ad1865cae'
EVIDENCE_SHA = '8e9d8cc044ff22d6eb8b111ddc08a3b8c2fdb58a3dc3bacfa9ac12222b7a8834'
INVENTORY_SHA = '7ad4bd23b140cce99389165c976f1c9e112bc776096758adeced7075cf5077b0'
PRIOR_INPUT_COUNT = 3567
STAGE, ACCOUNT = "A", "second"
MODES = ('RTRACK',)
PARENT_MODE = 'B0BIAS'
REFERENCE_PINS = {'0': 'bfc94fc78fc270adf4136f21b846411d326cc74f8fae35f93315aad5d80a66f8', '1': '4281247afe357cc55fe1376c9728b7c81d96efc1cae852549754aa1973e98d45', '2': '999b7f018f0663a048cf66d4824b7ee1a9249397dc7987cb894b3e366617e068', '3': '477edc6f5df5df23f6a9ec117a4746169fb8f8b392df1a9f9f6cd31e5ee3bc92', '4': '2044b7dd4f5488b664a4e81cc1cb1fb837eb035a4b82fbad463f4f4f743bdb81', '5': '7776b00830c00b28096539e49993374dc1cfb0aac8873bcca6bc84105cba05da'}
QIN_PMOS_NM = 500
CONTROL_ARRAY = "850853"
TRACK_OHM = 100.0
SHUNT_OHM = None
GAIN = 0.7893458881845794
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
    patch_spec = spec_from_file_location("_b0pair_control_helper", folder/"zero_patch.py")
    helper = module_from_spec(patch_spec)
    patch_spec.loader.exec_module(helper)
    native.patch_midpoint = helper.patch_midpoint
    native.clear_spec = helper.clear_spec
    return native, json.loads(sealed(folder/"AUTHORIZATION.json", authorization))["portable_sha256"]


def _parent():
    return load_design("PAM4_B0PAIR_PACKAGE", B0PAIR_NAME, B0PAIR_MANIFEST, B0PAIR_AUTH)


@lru_cache(maxsize=1)
def prior_input_hashes():
    inventory = json.loads(sealed(HERE/"prior_pins.json", INVENTORY_SHA))
    prior = {pin for entry in inventory.values() for pin in entry["portable_sha256"]}
    native, pins = _parent()
    checked(inventory[B0PAIR_NAME]["authorization_sha256"] == B0PAIR_AUTH
            and set(inventory[B0PAIR_NAME]["portable_sha256"]) == set(pins.values()), "Incomplete CML control pins")
    checked(_parent()[0].prior_input_hashes() <= prior and len(prior) == PRIOR_INPUT_COUNT,
            "Incorrect prior input inventory")
    return frozenset(prior)


@lru_cache(maxsize=1)
def evidence():
    doc = json.loads(sealed(HERE/"control_evidence.json", EVIDENCE_SHA))
    checked(doc["control_array"] == "850853" and doc["control_report_sha256"] == CONTROL_REPORT
            and doc["paired_comparison_sha256"] == PAIRED_SHA and set(doc["controls"]) == set(map(str, CONTROL_IDS)),
            "Incorrect CML B0PAIR evidence")
    return doc["controls"]


def verify_evidence(report_path, paired_path=None):
    p = Path(report_path)
    report = json.loads(sealed(p, CONTROL_REPORT))
    paired = json.loads(sealed(paired_path or os.environ.get("PAM4_B0PAIR_COMPARISON",p.with_name("paired_comparison.json")), PAIRED_SHA))
    native, pins = _parent()
    checked(report["status"] == "complete" and report["planned_cases"] == report["completed_cases"] == 6
            and report["accepted_arrays"] == {"A":"850853"} and report["manifest_sha256"] == B0PAIR_MANIFEST
            and report["authorization_sha256"] == B0PAIR_AUTH and paired["trial_array"] == "850853"
            and paired["trial_sha256"] == CONTROL_REPORT and paired["control_array"] == "850589"
            and paired["matched_conversions"] == 72 and paired["fully_comparable_apertures"] == 144,
            "Incomplete measured B0PAIR predecessor")
    for index in CONTROL_IDS:
        c, entry = report["cases"][index], evidence()[str(index)]
        spec = native.case_spec(index)
        checked(c["case_index"] == index and c["design"] == spec and c["state"] == "measured"
                and c["portable_sha256"] == pins[str(index)]
                and all(entry[k] == c[k] for k in ("portable_sha256","measurements_sha256","phase_sha256","retirement_sha256"))
                and entry["slots"] == native.evidence()[str(spec["control_case_index"])]["slots"]
                and all(entry[k] == spec[k] for k in ("rc_control_case_index","scale_control_case_index")),
                "Mismatched native control evidence")
        checked(c["stage_case_pass"] is (index%3!=2 or ACCOUNT=="second") and spec["study_mode"] == PARENT_MODE and spec["group_index"] == index//3
                and spec["degeneration_ohm"] == 125 and len(c["rows"]) == 12
                and report["diagnostic_groups_meeting_original_gates"]==['GUBARE_0_B0BIAS', 'GUBARE_1_B0BIAS'] and not report["passing_hardware_groups"],
                "Expected measured B0BIAS controls")
        for slot, row, master in zip(entry["slots"], c["rows"], entry["master_diff_V"], strict=True):
            checked(row["primary_hold_at_master"]["diff_V"] == master and -0.1 < master < 0.1,
                    "Wrong B0PAIR master differential")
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
            and old["stimulus"] == STIMULI[index%3] and old["track_assist_ohm"] == 10.
            and old["mask_dc_V"] == 0. and old["zero_window_ps"] == []
            and old["reference_span_scale"] == 1.02 and old["reference_common_V"] == .45
            and old["zero_lane"] == 0 and old["assist_advance_ps"] == 6 and old["output_isolated"] is True
            and all(old[k] == v for k,v in clear_spec().items()),"Unexpected switch control")
    checked(old["trim_pq_aF"]==precharge_spec()["control_trim_pq_aF"] and
            old["delayed_bank"]==4 and old["open_delay_ps"]==1.5,"Wrong parent trim or clock")
    checked(old["buffer_differential_gain"]==old["differential_scale"]==0.7893458881845794 and
            old["shunt_ohm"] is None and old["qin_pmos_nm"]==(240 if ACCOUNT=="first" else 500),
            "Parent transfer mismatch")
    return dict(old,reference_sha256=REFERENCE_PINS[str(index)],reference_array="850853",
                track_assist_ohm=TRACK_OHM,buffer_differential_gain=GAIN,shunt_ohm=SHUNT_OHM,
                control_trim_pq_aF=old["trim_pq_aF"],
                active_bank_parked_tg_units=0,active_bank_replica_units=0,qin_pmos_nm=QIN_PMOS_NM,
                trim_pq_aF=precharge_spec()["trim_pq_aF"],study_mode=MODES[0],control_case_index=index,control_local_index=index,
                control_global_index=index,control_hardware_group=old["hardware_group"],
                hardware_group="B0BIAS_"+str(index//3)+"_"+MODES[0],delayed_bank=4,open_delay_ps=1.5,input_unilateral=True,
                unilateral_bank=0,unilateral_gain=1.0,control_array=CONTROL_ARRAY)


def command_points(slots, mode):
    checked(mode in MODES, "Wrong intervention")
    pts=_parent()[0].command_points(slots,PARENT_MODE)
    checked(all(v==0 for seq in pts for t,v in seq), "Command must be zero")
    return pts


def common_input(data,spec):
    """Restore the B0BIAS input locally and attest it before any change."""
    i=spec["index"]
    checked(spec==case_spec(i) and sha256(data).hexdigest()==evidence()[str(i)]["portable_sha256"],
            "Wrong matched control or mapping")
    if ACCOUNT=="first":
        native=_parent()[0]
        # Remove only the local inverter experiment by rebuilding its sealed common bench.
        original,_,_=native._control(i)
        lines=native.common_input(original,native.case_spec(i)).decode("ascii").splitlines()
        end=lines.index("ends SAR_CMP_B0_DRAIN_TRIM")
        for k,side in enumerate("PQ"):
            j=end-2+k
            checked(lines[j].startswith("CDIAG_FINE_"+side+" ") and
                    lines[j].endswith(" c=%.1fe-18"%(8.5,1.5)[k]),"Wrong original b0 calibration")
            lines[j]=lines[j].rsplit(" c=",1)[0]+" c=%.1fe-18"%spec["trim_pq_aF"]["b0"][k]
        data=("\n".join(lines)+"\n").encode("ascii")
    checked(sha256(data).hexdigest()==REFERENCE_PINS[str(i)]==spec["reference_sha256"],
            "Common B0BIAS reference mismatch")
    return data


def intervene(data,spec):
    common=common_input(data,spec)
    lines=common.splitlines()
    def one(role):
        ids=[i for i,l in enumerate(lines) if l.startswith(role+b" ")]
        checked(len(ids)==1,"Missing or duplicate transfer role")
        return ids[0]
    if MODES==("RSHUNT",):
        checked(b"RTIScaleShunt" not in common and common.count(b"ti_scale_adj_")==4,"Unexpected driver")
        for side in [b"p",b"n"]:
            idx=one(b"ETIXfer0"+side)
            token=b" ti_scale_adj_"+side+b" "
            checked(lines[idx].count(token)==1 and lines[idx].endswith(b"gain=1"),"Expected isolated output")
            lines[idx]=lines[idx].replace(token,b" 0 ")
        for side in [b"P",b"N"]:
            del lines[one(b"ETIScale"+side)]
        lines.insert(one(b"ETIXfer0p"),b"RTIScaleShunt (ti_xfer_p0 ti_xfer_n0) resistor r=1770")
        checked(not any(b"ti_scale_adj_" in l for l in lines),"Attenuator still present")
    else:
        checked(MODES==("RTRACK",),"Wrong control")
        for side in [b"p",b"n"]:
            idx=one(b"BTItrackG0"+side)
            checked(lines[idx].endswith(b"/10.0)") and b"ti_h1"+side+b"0" in lines[idx],"Unexpected primary branch")
            lines[idx]=lines[idx][:-6]+b"/100.0)"
    return b"\n".join(lines)+b"\n"


@lru_cache(maxsize=6)
def _control(index):
    checked(type(index) is int and index in CONTROL_IDS, "Invalid measured 850853 index")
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

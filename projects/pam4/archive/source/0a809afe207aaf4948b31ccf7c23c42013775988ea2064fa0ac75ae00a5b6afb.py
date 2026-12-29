"""Compare one local b0 intervention with a byte-verified common GUBARE input."""
from zero_patch import clear_spec, SPAN_SCALE, REF_HI, REF_LO, REF_CM
CONTROL_HI, CONTROL_LO = REF_HI, REF_LO
PRECHARGE_BITS = (5,1,0)
PRECHARGE_WIDTH_NM = 240
CONTROL_PRECHARGE_WIDTH_NM = 240


def precharge_spec():
    return dict(precharge_devices=["SX","SY"], precharge_bits=list(PRECHARGE_BITS), precharge_width_nm=PRECHARGE_WIDTH_NM,
                control_precharge_width_nm=CONTROL_PRECHARGE_WIDTH_NM,
                trim_bits=[5,1,0], trim_pq_aF={"b5":[6,4],"b1":[4,6],"b0":[7.5,2.5]},
                control_trim_pq_aF={"b5":[6,4],"b1":[4,6],"b0":[8.5,1.5]},
                zero_window_ps=[], neutral_edges_ps=[], control_neutral_edges_ps=[], mask_dc_V=0.0, **clear_spec(),
                control_reference_span_scale=1.02,control_reference_hi_V=CONTROL_HI,control_reference_lo_V=CONTROL_LO)


from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
GAP_NAME = 'PAM4_TI112_CML_GUBARE_ACCT2_TT_20261216'
GAP_MANIFEST = 'bfa58e113240dde678acca66c8c37597c5f5eb50801c4949ce1d4362844a89dc'
GAP_AUTH = 'e9592f803a47eea0b3cfbdfb7d678157496130ec02091be7919417e073076df0'
CONTROL_REPORT = '60db6f72610b6ec431aba615cfeff9bb21ad7cbbad05a16bfa834fec352967ab'
PAIRED_SHA = '3aa3cdc04c7a2715c41a2da0ec544069bb137882d2d763258a4787ccaa776fff'
EVIDENCE_SHA = '2133e5a12b5da6636bb2a8e328cb66f28b97b97ac1c686a7f27a7d7e11466a43'
INVENTORY_SHA = '00b601b81d939db906f9b68fc7b855e3f9cefbad79446cdf0bc8e8ac96e4d3d9'
PRIOR_INPUT_COUNT = 3555
STAGE, ACCOUNT = "A", "second"
MODES = ('B0BIAS',)
PARENT_MODE = "GUBARE"
REFERENCE_PINS = {'0': '9a667296a13713dfa4809f4230cdd75ca53ac95fc448d343dac21ea3b65fd4fc', '1': '8942e6972a34f5d3434ec1f6632de27c14c4867bb40d8b54b7fe4113eb0ac543', '2': '77fe3fdac3e120062fadae7cc290a9d3f5c5de6f526a992a391c1a1733a3cb0a', '3': 'a2c02393e9212ce41cc2869e178335d6606d2e05d9364d4846d1a18f7ccab0f3', '4': 'f79dd503a4dd716faa218cf7d1429cff5e74e413e6f70cd5f6e3d94da9348c48', '5': '631b2febdda30e43bc1fab30f69298b385509292eb9c14562a4468479f12242e'}
QIN_PMOS_NM = 500
CONTROL_ARRAY = "850589"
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
    patch_spec = spec_from_file_location("_gap_control_helper", folder/"zero_patch.py")
    helper = module_from_spec(patch_spec)
    patch_spec.loader.exec_module(helper)
    native.patch_midpoint = helper.patch_midpoint
    native.clear_spec = helper.clear_spec
    return native, json.loads(sealed(folder/"AUTHORIZATION.json", authorization))["portable_sha256"]


def _parent():
    return load_design("PAM4_GAP_PACKAGE", GAP_NAME, GAP_MANIFEST, GAP_AUTH)


@lru_cache(maxsize=1)
def prior_input_hashes():
    inventory = json.loads(sealed(HERE/"prior_pins.json", INVENTORY_SHA))
    prior = {pin for entry in inventory.values() for pin in entry["portable_sha256"]}
    native, pins = _parent()
    checked(inventory[GAP_NAME]["authorization_sha256"] == GAP_AUTH
            and set(inventory[GAP_NAME]["portable_sha256"]) == set(pins.values()), "Incomplete CML control pins")
    checked(_parent()[0].prior_input_hashes() <= prior and len(prior) == PRIOR_INPUT_COUNT,
            "Incorrect prior input inventory")
    return frozenset(prior)


@lru_cache(maxsize=1)
def evidence():
    doc = json.loads(sealed(HERE/"control_evidence.json", EVIDENCE_SHA))
    checked(doc["control_array"] == "850589" and doc["control_report_sha256"] == CONTROL_REPORT
            and doc["paired_comparison_sha256"] == PAIRED_SHA and set(doc["controls"]) == set(map(str, CONTROL_IDS)),
            "Incorrect CML GAP evidence")
    return doc["controls"]


def verify_evidence(report_path, paired_path=None):
    p = Path(report_path)
    report = json.loads(sealed(p, CONTROL_REPORT))
    paired = json.loads(sealed(paired_path or os.environ.get("PAM4_GAP_COMPARISON",p.with_name("paired_comparison.json")), PAIRED_SHA))
    native, pins = _parent()
    checked(report["status"] == "complete" and report["planned_cases"] == report["completed_cases"] == 6
            and report["accepted_arrays"] == {"A":"850589"} and report["manifest_sha256"] == GAP_MANIFEST
            and report["authorization_sha256"] == GAP_AUTH and paired["trial_array"] == "850589"
            and paired["trial_sha256"] == CONTROL_REPORT and paired["control_array"] == "850362"
            and paired["matched_conversions"] == 72 and paired["fully_comparable_apertures"] == 144,
            "Incomplete measured GAP predecessor")
    for index in CONTROL_IDS:
        c, entry = report["cases"][index], evidence()[str(index)]
        spec = native.case_spec(index)
        checked(c["case_index"] == index and c["design"] == spec and c["state"] == "measured"
                and c["portable_sha256"] == pins[str(index)]
                and all(entry[k] == c[k] for k in ("portable_sha256","measurements_sha256","phase_sha256","retirement_sha256"))
                and entry["slots"] == native.evidence()[str(spec["control_case_index"])]["slots"]
                and all(entry[k] == spec[k] for k in ("rc_control_case_index","scale_control_case_index")),
                "Mismatched native control evidence")
        checked(c["stage_case_pass"] is (index%3 == 0 or (ACCOUNT=="second" and index%3==1)) and spec["study_mode"] == PARENT_MODE and spec["group_index"] == index//3
                and spec["degeneration_ohm"] == 125 and len(c["rows"]) == 12
                and not report["diagnostic_groups_meeting_original_gates"],
                "Expected measured GUBARE controls")
        for slot, row, master in zip(entry["slots"], c["rows"], entry["master_diff_V"], strict=True):
            checked(row["primary_hold_at_master"]["diff_V"] == master and -0.1 < master < 0.1,
                    "Wrong GAP master differential")
            checked(row["conversion"] == slot["conversion"] and row["target_code"] == slot["target_code"]
                    and row["target_diff_V"] == slot["target_diff_V"] and type(row["handoff_diff_pass"]) is bool,
                    "Changed paired CML stimulus")
    return evidence()


def case_ids():
    return CASE_IDS


def case_spec(index):
    checked(type(index) is int and index in CASE_IDS, "Unknown local case")
    old = _parent()[0].case_spec(index)
    kept = 3 if PARENT_MODE=="GUPARK" else 0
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
    return dict(old,reference_sha256=REFERENCE_PINS[str(index)],reference_array="850589",
                active_bank_parked_tg_units=0,active_bank_replica_units=0,qin_pmos_nm=QIN_PMOS_NM,
                trim_pq_aF=precharge_spec()["trim_pq_aF"],study_mode=MODES[0],control_case_index=index,control_local_index=index,
                control_global_index=index,control_hardware_group=old["hardware_group"],
                hardware_group="GUBARE_"+str(index//3)+"_"+MODES[0],delayed_bank=4,open_delay_ps=1.5,input_unilateral=True,
                unilateral_bank=0,unilateral_gain=1.0,control_array=CONTROL_ARRAY)


def command_points(slots, mode):
    checked(mode in MODES, "Wrong intervention")
    pts=_parent()[0].command_points(slots,PARENT_MODE)
    checked(all(v==0 for seq in pts for t,v in seq), "Command must be zero")
    return pts


def common_input(data,spec):
    """Reconstruct the exact GUBARE bench locally without using the other account."""
    import re
    i=spec["index"]
    checked(spec==case_spec(i) and sha256(data).hexdigest()==evidence()[str(i)]["portable_sha256"],
            "Wrong gap input or mapping")
    entries=data.splitlines(keepends=True)
    parked=re.compile(rb"^MTI(?:1[NP]0[pn](?:_hold[23])?|replica[NP]0[pn]_[123]) ")
    retained=[x for x in entries if not parked.match(x)]
    checked(len(entries)-len(retained)==(24 if ACCOUNT=="first" else 0),"Wrong bank zero population")
    common=b"".join(retained)
    checked(sha256(common).hexdigest()==REFERENCE_PINS[str(i)]==spec["reference_sha256"],
            "Not the matched physical GUBARE input")
    return common


def b0_only(data,spec):
    common=common_input(data,spec)
    lines=common.decode("ascii").splitlines()
    def one(prefix):
        matches=[i for i,l in enumerate(lines) if l.startswith(prefix)]
        checked(len(matches)==1,"Missing or duplicate role")
        return matches[0]
    start=one("subckt SAR_CMP_B0_DRAIN_TRIM ")
    end=one("ends SAR_CMP_B0_DRAIN_TRIM")
    checked(lines[one("XCMP0 ")].endswith(" SAR_CMP_B0_DRAIN_TRIM"), "Wrong b0 comparator")
    for k,side in enumerate("PQ"):
        j=end-2+k
        checked(lines[j].split()==["CDIAG_FINE_"+side,"("+side.lower(),"0)","capacitor","c=%.1fe-18"%(8.5,1.5)[k]],
                "Wrong base b0 drain split")
        if MODES==("B0BIAS",):
            lines[j]=lines[j].rsplit(" c=",1)[0]+" c=%.1fe-18"%spec["trim_pq_aF"]["b0"][k]
    if MODES==("QLOAD",):
        # Keep both branches, feedback and register loads. Use an already present PMOS geometry.
        inv=one("subckt SAR_INV ")
        checked(lines[inv+3]=="ends SAR_INV" and lines[inv+1].startswith("MN ") and
                lines[inv+2].startswith("MP ") and "SAR_B0_QINV" not in common.decode("ascii"),"Unexpected input cell")
        donors=[l.split() for l in lines[start+1:end] if l.startswith("SX ")]
        checked(len(donors)==1,"Missing geometry reference")
        donor,device=donors[0],lines[inv+2].split()
        checked(len(device)==len(donor)==44 and device[5]==donor[5] and "w=500n" in device and "w=240.0n" in donor,
                "Incompatible PMOS geometry")
        diff=[k for k in range(6,len(device)) if device[k]!=donor[k]]
        checked(len(diff)==7 and {device[k].split("=")[0] for k in diff}=={"w","ad","as","pd","ps","nrd","nrs"}
                and all(device[k].split("=")[0]==donor[k].split("=")[0] for k in diff), "Unexpected PMOS change")
        block=lines[inv:inv+4]
        block[0]=block[0].replace("SAR_INV","SAR_B0_QINV",1)
        block[2]=" ".join(device[:6]+donor[6:])
        block[3]="ends SAR_B0_QINV"
        for suffix in ("p","n"):
            j=one("XQIN0"+suffix+" ")
            checked(lines[j].endswith(" SAR_INV") and lines[j].split()[1]=="(q0"+suffix,
                    "Wrong raw-buffer input")
            lines[j]=lines[j][:-7]+"SAR_B0_QINV"
        lines[inv+4:inv+4]=block
    else:
        checked(MODES==("B0BIAS",) and spec["trim_pq_aF"]["b0"]==[7.5,2.5],"Wrong b0 intervention")
    return ("\n".join(lines)+"\n").encode("ascii")


@lru_cache(maxsize=6)
def _control(index):
    checked(type(index) is int and index in CONTROL_IDS, "Invalid measured 850589 index")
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
    trial, wave = b0_only(raw, spec), dict(baseline["wave"])
    pin = sha256(trial).hexdigest()
    checked(pin not in prior_input_hashes(), "Duplicate historical input")
    diagnostic = dict(baseline["diagnostic"], case=spec, study_account=ACCOUNT, study_mode=spec["study_mode"], control_sha256=control_pin)
    return trial, dict(baseline, wave=wave, diagnostic=diagnostic, portable_sha256=pin)

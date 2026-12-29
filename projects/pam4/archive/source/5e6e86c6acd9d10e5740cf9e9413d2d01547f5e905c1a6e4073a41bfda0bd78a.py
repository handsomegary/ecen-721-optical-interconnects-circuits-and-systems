"""Release differential forcing on the measured 848355 CML fixture."""
from zero_patch import clear_spec, SPAN_SCALE, REF_HI, REF_LO, REF_CM
CONTROL_HI, CONTROL_LO = REF_HI, REF_LO
PRECHARGE_BITS = (5,1,0)
PRECHARGE_WIDTH_NM = 240
CONTROL_PRECHARGE_WIDTH_NM = 240


def precharge_spec():
    return dict(precharge_devices=["SX","SY"], precharge_bits=list(PRECHARGE_BITS), precharge_width_nm=PRECHARGE_WIDTH_NM,
                control_precharge_width_nm=CONTROL_PRECHARGE_WIDTH_NM,
                trim_bits=[5,1,0], trim_pq_aF={"b5":[6,4],"b1":[4,6],"b0":[8.5,1.5]},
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
MIDPOINT_NAME = "PAM4_TI112_CML_MIDPOINT_ACCT1_TT_20261215"
MIDPOINT_MANIFEST = "7b43246e8db720b1e22762ef134660888ab05fca3323d38bf4bbaee40a1e19ca"
MIDPOINT_AUTH = "76255b8395e5c99aacd35f05f9217224501d716a622cfbd6f00b3bb442520124"
CONTROL_REPORT = "de82ce2c1f53bd84e4ee3d8fb214db50d7ed02123127662573a11483f5538857"
PAIRED_SHA = "8e5125f591b16b68419e39d8f683437ae2a1abdaf823b957a59374540fbc788a"
EVIDENCE_SHA = "59f0ea8112a1b6c03d2234b15643c1ccf8c7d9bfa60c007c58dcc7de307e2f82"
INVENTORY_SHA = "9e32b8f1951157b4e839bda1f5beea556233a41cf78ed1debff62c401577ddde"
PRIOR_INPUT_COUNT = 3471
STAGE, ACCOUNT = "A", "first"
MODES = ("FOLLOW", "CAPTURE")
CONTROL_IDS = tuple(range(12))
CASE_IDS = tuple(range(24))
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
    patch_spec = spec_from_file_location("_midpoint_control_helper", folder/"zero_patch.py")
    helper = module_from_spec(patch_spec)
    patch_spec.loader.exec_module(helper)
    native.patch_midpoint = helper.patch_midpoint
    native.clear_spec = helper.clear_spec
    return native, json.loads(sealed(folder/"AUTHORIZATION.json", authorization))["portable_sha256"]


def _parent():
    return load_design("PAM4_MIDPOINT_PACKAGE", MIDPOINT_NAME, MIDPOINT_MANIFEST, MIDPOINT_AUTH)


@lru_cache(maxsize=1)
def prior_input_hashes():
    inventory = json.loads(sealed(HERE/"prior_pins.json", INVENTORY_SHA))
    prior = {pin for entry in inventory.values() for pin in entry["portable_sha256"]}
    native, pins = _parent()
    checked(inventory[MIDPOINT_NAME]["authorization_sha256"] == MIDPOINT_AUTH
            and set(inventory[MIDPOINT_NAME]["portable_sha256"]) == set(pins.values()), "Incomplete CML control pins")
    checked(_parent()[0].prior_input_hashes() <= prior and len(prior) == PRIOR_INPUT_COUNT,
            "Incorrect prior input inventory")
    return frozenset(prior)


@lru_cache(maxsize=1)
def evidence():
    doc = json.loads(sealed(HERE/"control_evidence.json", EVIDENCE_SHA))
    checked(doc["control_array"] == "848355" and doc["control_report_sha256"] == CONTROL_REPORT
            and doc["paired_comparison_sha256"] == PAIRED_SHA and set(doc["controls"]) == set(map(str, CONTROL_IDS)),
            "Incorrect CML MIDPOINT evidence")
    return doc["controls"]


def verify_evidence(report_path, paired_path=None):
    p = Path(report_path)
    report = json.loads(sealed(p, CONTROL_REPORT))
    paired = json.loads(sealed(paired_path or os.environ.get("PAM4_MIDPOINT_COMPARISON",p.with_name("paired_comparison.json")), PAIRED_SHA))
    native, pins = _parent()
    checked(report["status"] == "complete" and report["planned_cases"] == report["completed_cases"] == len(CASE_IDS)
            and report["accepted_arrays"] == {"A":"848355"} and report["manifest_sha256"] == MIDPOINT_MANIFEST
            and report["authorization_sha256"] == MIDPOINT_AUTH and paired["trial_array"] == "848355"
            and paired["trial_sha256"] == CONTROL_REPORT and paired["control_array"] == "847713"
            and paired["matched_conversions"] == 288 and paired["fully_comparable_apertures"] == 576,
            "Incomplete measured MIDPOINT predecessor")
    for index in CONTROL_IDS:
        c, entry = report["cases"][index], evidence()[str(index)]
        spec = native.case_spec(index)
        checked(c["case_index"] == index and c["design"] == spec and c["state"] == "measured"
                and c["portable_sha256"] == pins[str(index)]
                and all(entry[k] == c[k] for k in ("portable_sha256","measurements_sha256","phase_sha256","retirement_sha256"))
                and entry["slots"] == native.evidence()[str(spec["control_case_index"])]["slots"]
                and all(entry[k] == spec[k] for k in ("rc_control_case_index","scale_control_case_index")),
                "Mismatched native control evidence")
        checked(c["stage_case_pass"] is True and spec["group_index"] == index//3
                and spec["degeneration_ohm"] == 125 and len(c["rows"]) == 12
                and spec["hardware_group"] in report["diagnostic_groups_meeting_original_gates"],
                "Only passing MIDPOINT triples may be used")
        for slot, row, master in zip(entry["slots"], c["rows"], entry["master_diff_V"], strict=True):
            checked(row["primary_hold_at_master"]["diff_V"] == master and -0.1 < master < 0.1,
                    "Wrong MIDPOINT master differential")
            checked(row["conversion"] == slot["conversion"] and row["target_code"] == slot["target_code"]
                    and row["target_diff_V"] == slot["target_diff_V"] and row["handoff_diff_pass"] is True,
                    "Changed paired CML stimulus")
    return evidence()


def case_ids():
    return CASE_IDS


def case_spec(index):
    checked(type(index) is int and index in CASE_IDS, "Invalid paired case index")
    mode = MODES[index//12]
    trial_index, index = index, index % 12
    native = _parent()[0].case_spec(index)
    checked(native["index"] == native["control_case_index"] == index and native["study_mode"] == "MIDPOINT"
            and native["zero_window_ps"] == [] and native["mask_dc_V"] == 0. and native["zero_lane"] == 0
            and native["reference_span_scale"] == 1.02 and native["reference_common_V"] == REF_CM == .45
            and native["reference_hi_V"] == CONTROL_HI and native["reference_lo_V"] == CONTROL_LO
            and all(native[k] == v for k,v in clear_spec().items())
            and native["trim_pq_aF"] == precharge_spec()["control_trim_pq_aF"] 
            and native["precharge_width_nm"] == 240
            and native["stimulus"] == STIMULI[index%3] and native["assist_parked"] is False
            and native["assist_advance_ps"] == 6 and native["secondary_main_parallel"] == 4
            and native["secondary_low_parallel"] == 1 and native["study_account"] == ACCOUNT
            and native["output_isolated"] is True and native["differential_scale"] == native["buffer_differential_gain"],
            "Unexpected direct CML control")
    return dict(native, index=trial_index, study_mode=mode, hardware_group=native["hardware_group"]+"_"+mode,
                control_hardware_group=native["hardware_group"], reference_span_scale=SPAN_SCALE,
                reference_hi_V=REF_HI, reference_lo_V=REF_LO, reference_common_V=REF_CM,
                actual_reference_span_V=REF_HI-REF_LO, **precharge_spec())


def command_points(slots, mode):
    checked(mode in MODES, "Unknown release mode")
    ids = [k for k, c in evidence().items() if c["slots"] == slots]
    checked(len(ids) == 1, "Unmatched control slots")
    blend, target = _parent()[0].command_points(slots, "MIDPOINT")
    if mode == "FOLLOW":
        return [(t,0.) for t,_ in blend], [(t,0.) for t,_ in target]
    master = evidence()[ids[0]]["master_diff_V"]
    checked(len(master) == len(slots) == 12 and len(target) == 24, "Incomplete capture")
    return blend, [(t,master[i//2]) for i,(t,_) in enumerate(target)]


def release(raw, spec):
    j = spec["control_case_index"]
    entry = evidence()[str(j)]
    checked(spec == case_spec(spec["index"]) and sha256(raw).hexdigest() == entry["portable_sha256"],
            "Unpinned MIDPOINT input")
    slots = entry["slots"]
    before = _parent()[0].command_points(slots, "MIDPOINT")
    after = command_points(slots, spec["study_mode"])
    for label, target, points in zip((b"VTIfreezeBlend", b"VTIfreezeCommand"), before, after, strict=True):
        selected = [line for line in raw.splitlines(keepends=True) if line.startswith(label+b" ")]
        checked(len(selected) == 1 and selected[0].endswith(b"]\n"), "Ambiguous fixture command")
        line = selected[0]
        prefix, body = line.split(b"wave=[")
        def encoded(seq):
            return " ".join(f"{t:.17g} {v:.17g}" for t,v in seq).encode("ascii") + b"]\n"
        checked(body == encoded(target) and all(t == u for (t,_),(u,_) in zip(target,points,strict=True)),
                "Changed fixture time or baseline")
        raw = raw.replace(line, prefix+b"wave=["+encoded(points), 1)
    return raw


@lru_cache(maxsize=24)
def _control(index):
    checked(type(index) is int and index in CONTROL_IDS, "Invalid measured 848355 index")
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
    trial, wave = release(raw, spec), dict(baseline["wave"])
    pin = sha256(trial).hexdigest()
    checked(pin not in prior_input_hashes(), "Duplicate historical input")
    diagnostic = dict(baseline["diagnostic"], case=spec, study_mode=spec["study_mode"], control_sha256=control_pin)
    return trial, dict(baseline, wave=wave, diagnostic=diagnostic, portable_sha256=pin)

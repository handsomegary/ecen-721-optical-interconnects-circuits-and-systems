"""Decide the first-account neutralization run from measured ISO and physical gain cases."""
from contextlib import contextmanager
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
RECEIPT = "neutral_gate.json"
ISO_SHA = "1f0b4a3bb1b7eb1d13bfa87096d8d245a04b497bb030514ccb14d77670513213"
CONTROL_SHA = "603dfea3d908d79d042719dc7a77bce36da03a602c029978a927069808c627a3"
GAIN_SEAL = "6aec4a56062595ebc6f885b6f2e5a1609663fcc4f08463af28d856f8c68a2392"
GAIN_APPROVAL = "0a9a242c5954a892636d77604ab22948e505beda2e1bfea12dacec85b44bf6f5"
GAIN_TICKET = "6ff9452f172613c7338fdbc4f14664d84db7ce5798330b3024500f95b6d5ba83"
GAIN_MODES = ("RD80", "BIAS520", "RD80_BIAS520")


def need(test, message):
    if not test:
        raise ValueError(message)


def canonical(record):
    return json.dumps(record, sort_keys=True, separators=(",",":"), allow_nan=False).encode()


def publish(path, record):
    """Atomically publish an immutable decision or case receipt; allow an identical replay."""
    need(path.resolve() == path, "Redirected gate output")
    raw = canonical(record) + b"\n"
    if path.exists():
        need(path.read_bytes() == raw, "Conflicting gate output")
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        try:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        except BaseException:
            out.close()
            temp.unlink()
            raise
    try:
        try:
            os.link(temp, path)
        except FileExistsError:
            need(path.read_bytes() == raw, "Concurrent gate decisions differ")
    finally:
        temp.unlink()


@contextmanager
def exclusive(path):
    import fcntl
    need(path.resolve() == path, "Redirected gate lock")
    with path.open("a+b") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        yield


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def load_iso():
    default = HERE.parent / "PAM4_TI112_ISO_RETRY_ACCT1_TT_20261201_RESULTS/reconciled/paired_comparison.json"
    raw = Path(os.environ.get("PAM4_ISO_MERGED_PAIR", default)).read_bytes()
    need(sha256(raw).hexdigest() == ISO_SHA, "Incorrect 800087/805033 native paired comparison")
    return json.loads(raw)


def qualification(paired):
    need(paired["diagnostic_only"] is True and paired["accepted_arrays"] == {"original":"800087","retry":"805033"}
         and paired["complete_ideal_law_coverage"] is True and paired["control_report_sha256"] == CONTROL_SHA
         and paired["stage_frontend_pass"] is None and paired["four_arm_slots"] == 288,
         "Wrong ISO controls, provenance or coverage")
    supported, seen = [], set()
    peak_cm_effect = 0.0
    for case in paired["cases"]:
        for slot in case["slots"]:
            for edge in ("low", "main"):
                key = (case["family"], case["history"], slot["conversion"], edge)
                need(key not in seen, "Repeated ISO observation")
                seen.add(key)
                a = slot["apertures"][edge]
                hand, hold = a["handoff_error_lsb"], a["hold_error_lsb"]
                need(all(a["cml_input_law_observed"][arm] is True for arm in ("follow","nominal","high"))
                     and all(math.isfinite(n[m]) for n in (hand,hold) for m in ("native","follow","nominal","high")),
                     "Incomplete input law or aperture readings")
                hold_gain = abs(hold["native"]) - abs(hold["follow"])
                hand_gain = abs(hand["native"]) - abs(hand["follow"])
                peak_cm_effect = max(peak_cm_effect, abs(hand["high"]-hand["nominal"]))
                if min(hold_gain, hand_gain) >= 1.0:
                    supported.append(dict(family=key[0], history=key[1], conversion=key[2], edge=edge,
                                          target_code=slot["target_code"], native_id=case["case_indices"]["native"]))
    need(len(seen) == 576 and len(supported) > 0, "No supported ISO experiment")
    return dict(iso_pair_sha256=ISO_SHA, native_control_sha256=CONTROL_SHA, apertures=len(seen),
                max_abs_high_minus_nominal_handoff_lsb=round(peak_cm_effect,9), supporting_slots=supported)


def verify_qualification(deep=True):
    raw = (HERE/"QUALIFICATION.json").read_bytes()
    auth = json.loads((HERE/"AUTHORIZATION.json").read_bytes())
    need(sha256(raw).hexdigest()==auth["qualification_sha256"], "Wrong qualification")
    q = json.loads(raw)
    need(q["iso_pair_sha256"]==ISO_SHA and q["native_control_sha256"]==CONTROL_SHA and q["supporting_slots"],
         "Invalid qualification inputs")
    if deep:
        need(q == qualification(load_iso()), "Qualification differs from the native paired measurements")
    return q


def verdict(report, q):
    need(report["accepted_arrays"] == {"A":"809483"} and report["execution_account"]=="first"
         and report["diagnostic_only"] is False and report["full_112gs_adc_pass"] is None
         and report["parent_array_id"] == "805033" and report["status"]=="complete"
         and report["completed_cases"] == report["planned_cases"] == len(report["cases"]) == 72
         and report["control_report_sha256"] == CONTROL_SHA and report["manifest_sha256"] == GAIN_SEAL
         and report["submission_sha256"] == GAIN_TICKET and report["approval_sha256"] == GAIN_APPROVAL,
         "Wrong or incomplete physical predecessor")
    cases, outcomes = {}, {}
    for case in report["cases"]:
        spec=case["design"]
        key=(spec["control_hardware_group"],spec["stimulus"],spec["study_mode"])
        need(key not in cases and key[2] in GAIN_MODES and case["state"]=="measured" and case["array_id"]=="809483"
             and len(case["rows"])==12 and type(case["stage_case_pass"]) is bool, "Invalid physical case")
        cases[key]=case
        outcomes.setdefault(spec["hardware_group"],{})[spec["stimulus"]]=case["stage_case_pass"]
    groups=report["hardware_groups"]
    need(len(groups)==len(outcomes)==24 and {g["hardware_group"] for g in groups}==set(outcomes)
         and all(g["complete"] is True and set(outcomes[g["hardware_group"]])=={"plateau","alternate","multilevel"}
                 and g["stage_group_pass"] is all(outcomes[g["hardware_group"]].values()) for g in groups),
         "Missing physical three-history gate")
    winners=sorted(g["hardware_group"] for g in groups if g["stage_group_pass"])
    need(winners==sorted(report["passing_hardware_groups"]) and report["stage_frontend_pass"] is bool(winners),
         "Inconsistent physical verdict")
    if winners:
        return dict(action="SKIP",reason="physical_gain_group_passed",passing_hardware_groups=winners,
                    residual_witness_slots=0,unavailable_slots=0,witness=None)
    count,missing,witness=0,0,None
    for slot in q["supporting_slots"]:
        values={}
        for mode in GAIN_MODES:
            case=cases[slot["family"],slot["history"],mode]
            row=case["rows"][slot["conversion"]]
            need(case["control_case_index"]==slot["native_id"] and row["target_code"]==slot["target_code"]
                 and row["conversion"]==slot["conversion"], "Gain and ISO controls or time slots differ")
            h=row["primary_hold_at_"+slot["edge"]]
            out=row["handoff_at_"+slot["edge"]]
            if h is None or out is None:
                continue
            vals=h["target_error_lsb"],out["target_error_lsb"]
            if all(isinstance(v,(int,float)) and math.isfinite(v) for v in vals):
                values[mode]=vals
        if len(values)!=3:
            missing+=1
            continue
        minimum=min(abs(v) for both in values.values() for v in both)
        if minimum>1.0:
            count+=1
            if witness is None or minimum>witness["minimum_abs_error_lsb"]:
                witness=dict(slot=slot,hold_and_handoff_lsb=values,minimum_abs_error_lsb=minimum)
    need(count>0 or missing==0, "Missing data could change the gain-residual decision")
    return dict(action="RUN" if count else "SKIP",reason="joint_hold_and_handoff_errors_persist" if count
                else "gain_resolved_joint_signature",passing_hardware_groups=[],residual_witness_slots=count,
                unavailable_slots=missing,witness=witness)


def gain_report(ticket):
    root=Path(ticket["predecessor_root"]).resolve(strict=True)
    need(digest(root/"submission.json")==GAIN_TICKET and digest(root/"approval.json")==GAIN_APPROVAL,
         "Wrong native gain receipts")
    accepted=json.loads((root/"submission.json").read_bytes())
    script=Path(accepted["argv"][-1]).resolve(strict=True)
    pkg=Path(os.environ["PAM4_GAIN_PACKAGE"]).resolve(strict=True)
    need(pkg==script.parent and script.name=="study.sbatch" and digest(pkg/"SHA256SUMS.txt")==GAIN_SEAL,
         "Wrong accepted gain package")
    for line in (pkg/"SHA256SUMS.txt").read_text(encoding="ascii").splitlines():
        pin,name=line.split("  ",1)
        need(Path(name).name==name and digest(pkg/name)==pin,"Changed gain package member")
    # The predecessor's own report generator checks native receipts even when the external collector has not run.
    result=subprocess.run([sys.executable,"-B",str(pkg/"study_run.py"),"report","--root",str(root)],
                          cwd=pkg,check=True,stdout=subprocess.PIPE)
    return json.loads(result.stdout),sha256(result.stdout).hexdigest()


def decision(root,ticket,readonly=False):
    root=Path(root)
    need(ticket["parent_array_id"]=="809483" and ticket["parent_manifest_sha256"]==GAIN_SEAL
         and ticket["root"]==str(root), "Gate not bound to the accepted gain dependency")
    binding=dict(schema="ti112_neutralization_gate_v1",array_id=ticket["job_id"],root=str(root),
                 parent_array_id="809483",approval_sha256=digest(root/"approval.json"),
                 submission_sha256=digest(root/"submission.json"),qualification_sha256=digest(HERE/"QUALIFICATION.json"))
    path=root/RECEIPT

    def read_receipt():
        need(path.resolve(strict=True)==path,"Redirected gate receipt")
        value=json.loads(path.read_bytes())
        check=sha256(canonical({k:v for k,v in value.items() if k!="content_sha256"})).hexdigest()
        need(check==value["content_sha256"] and all(value[k]==v for k,v in binding.items())
             and value["action"] in ("RUN","SKIP"),"Conflicting gate receipt")
        return value

    if path.is_file():
        return read_receipt()
    if readonly:
        return None
    with exclusive(root/".neutral.lock"):
        if not path.exists():
            q=verify_qualification(deep=True)
            report,pin=gain_report(ticket)
            value=dict(binding,**verdict(report,q),native_report_sha256=pin)
            value["content_sha256"]=sha256(canonical(value)).hexdigest()
            publish(path,value)
        return read_receipt()

"""Release one prequeued physical interaction experiment using its two native single-factor studies."""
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
FIRST = HERE.name == "PAM4_TI112_GAIN_NEUT_ACCT1_TT_20261203"
ACCOUNT = "first" if FIRST else "second"
SCHEMA = "ti112_pair_gate_v1"
RECEIPT = "pair_gate.json"
CONTROL = "603dfea3d908d79d042719dc7a77bce36da03a602c029978a927069808c627a3"
FULL = ("plateau","alternate","multilevel")
MODES = ("RD80","BIAS520","RD80_BIAS520") if FIRST else ("OPEN8ps","OPEN24ps","OPEN40ps")
FIXED = "NEUT" if FIRST else "M1L1"
PARENT = "809675" if FIRST else "808029"
# job, package, native manifest, approval and submission digests
SOURCES = {
    "variable": ("809483","PAM4_TI112_GAIN_ACCT1_TT_20261202",
                 "6aec4a56062595ebc6f885b6f2e5a1609663fcc4f08463af28d856f8c68a2392",
                 "0a9a242c5954a892636d77604ab22948e505beda2e1bfea12dacec85b44bf6f5",
                 "6ff9452f172613c7338fdbc4f14664d84db7ce5798330b3024500f95b6d5ba83"),
    "fixed": ("809675","PAM4_TI112_NEUTRALIZATION_ACCT1_TT_20261202",
              "2e678aa2389b77c9ef4e97fd628a8c9f49ee9ec7d856900550b8c7fda4ec7f96",
              "a2f931a329bf1eaf6c4e4e44ecf6c0cd98ed741ac58208e6b049079685ccfff7",
              "8cd17889a61558ed63506c230ec22d06c76460145d19ed5ef9c5389496ceb860")
} if FIRST else {
    "variable": ("808029","PAM4_TI112_SECONDARY_TIMING_ACCT2_TT_20261202",
                 "796753e24df6e9b41a2dd9278050dafdcdef4c8a1e7385af40f75bf024c64908",
                 "69ed80d83d9facbbff23fb17cfee83bb1587d99469ab3720018b13d78ef99b21",
                 "96ac50865b90cc76ed8117844fd6ab702da2954c2389c1f5ef1d90a21f4fd94a"),
    "fixed": ("805030","PAM4_TI112_APERTURE_ACCT2_TT_20261201",
              "7d1efd6f557524c63e27c5ed16d1d6e7e17c2b0b3424fb52fb64a765ab0f882a",
              "d1a4b4cc842a1f275de513b8726119ec894525c1c426c38819dca0bd9048ad41",
              "ffa43f4419017a26fc026867a48c4fe838f54da426da638af38f441ef6fffa9a")
}
PACKAGE_ENVS = ("PAM4_GAIN_PACKAGE","PAM4_NEUT_PACKAGE") if FIRST else ("PAM4_TIMING_PACKAGE","PAM4_DEC1_APERTURE_PACKAGE")
HISTORY_FILE = "paired_comparison.json"
HISTORY_FOLDER = "PAM4_TI112_ISO_RETRY_ACCT1_TT_20261201_RESULTS/reconciled" if FIRST else "PAM4_TI112_SETTLING_ACCT2_TT_20261202_RESULTS"
HISTORY_SHA = ("1f0b4a3bb1b7eb1d13bfa87096d8d245a04b497bb030514ccb14d77670513213" if FIRST
               else "20c2a0ce5ecc15e8e7f78eed01aa9e52acdb558613cb1d21c92c0e5a1d451c6a")


def need(value, message):
    if not value:
        raise ValueError(message)


def digest(data):
    return sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False).encode()


def publish_bytes(path, raw):
    need(path.resolve()==path, "Redirected output")
    if path.exists():
        need(path.read_bytes()==raw,"Conflicting immutable output "+path.name)
        return
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as stream:
        tmp=Path(stream.name)
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        try:
            os.link(tmp,path)
        except FileExistsError:
            need(path.read_bytes()==raw,"Conflicting concurrent output")
    finally:
        tmp.unlink()


def publish(path,record):
    publish_bytes(path,canonical(record)+b"\n")


@contextmanager
def exclusive(path):
    import fcntl
    need(path.resolve()==path,"Redirected decision lock")
    with path.open("a+b") as stream:
        fcntl.flock(stream.fileno(),fcntl.LOCK_EX)
        yield


def qualification():
    path=Path(os.environ.get("PAM4_PAIR_HISTORY",HERE.parent/HISTORY_FOLDER/HISTORY_FILE))
    data=path.read_bytes()
    need(digest(data)==HISTORY_SHA,"Unrecognized diagnostic comparison")
    q=json.loads(data)
    if FIRST:
        slots=[s["apertures"][edge] for c in q["cases"] for s in c["slots"] for edge in ("low","main")]
        count=sum(min(abs(v["native"])-abs(v["follow"]) for v in (a["hold_error_lsb"],a["handoff_error_lsb"]))>=1.0
                  for a in slots)
        need(q["complete_ideal_law_coverage"] is True and len(slots)==576 and count==211,"Unqualified ISO evidence")
        points=dict(joint_unloading_improvements=count,matched_apertures=len(slots))
    else:
        peaks=[g["trial_handoff_target_error_lsb"]["max_abs"] for g in q["groups"].values()]
        improved=sum(g["trial_handoff_target_error_lsb"]["max_abs"]<g["control_handoff_target_error_lsb"]["max_abs"]
                     for g in q["groups"].values())
        need(q["array_id"]=="808028" and q.get("diagnostic_only",True) is True,
             "Wrong settling experiment")
        need(q["stage_frontend_pass"] is None and q["trial_to_control_slots"]==864 and len(peaks)==24
             and min(peaks)>1.0 and improved==18,"Unqualified settling evidence")
        points=dict(improved_group_envelopes=improved,groups=len(peaks),best_worst_handoff_lsb=round(min(peaks),9))
    return dict(execution_account=ACCOUNT,diagnostic_sha256=HISTORY_SHA,native_control_sha256=CONTROL,
                single_factor_arrays={k:v[0] for k,v in SOURCES.items()},fixed_mode=FIXED,
                variable_modes=list(MODES),prior_measurements=points)


def verify_qualification(deep=True):
    raw=(HERE/"QUALIFICATION.json").read_bytes()
    auth=json.loads((HERE/"AUTHORIZATION.json").read_bytes())
    q=json.loads(raw)
    need(digest(raw)==auth["qualification_sha256"] and q["diagnostic_sha256"]==HISTORY_SHA
         and q["native_control_sha256"]==CONTROL and q["execution_account"]==ACCOUNT,"Wrong qualification")
    if deep:
        need(q==qualification(),"Frozen qualification differs from native comparison")
    return q


def inspect_report(report,kind):
    job,name,seal,approval,ticket=SOURCES[kind]
    need(report["schema"]==name.lower() and report["accepted_arrays"]=={"A":job}
         and report["control_report_sha256"]==CONTROL and report["planned_cases"]==72
         and report["execution_account"]==ACCOUNT and report["study_stage"]=="B" and report["diagnostic_only"] is False
         and report["approval_sha256"]==approval and report["submission_sha256"]==ticket
         and report["manifest_sha256"]==seal and report["full_112gs_adc_pass"] is None,
         "Wrong native report identity: "+kind)
    if report["status"]=="skipped":
        need(report["completed_cases"]==0 and report["skipped_cases"]==72 and report["stage_frontend_pass"] is None
             and not report["passing_hardware_groups"] and report["predecessor_gate"]["action"].upper()=="SKIP"
             and len(report["cases"])==72 and all(c["state"]=="skipped" for c in report["cases"]),
             "Inconsistent skipped precursor")
        return {},[]
    need(report["status"]=="complete" and report["completed_cases"]==len(report["cases"])==72,"Incomplete precursor")
    index={}
    by_group={}
    for c in report["cases"]:
        s=c["design"]
        key=(s["control_hardware_group"],s["stimulus"],s["study_mode"])
        need(key not in index and c["array_id"]==job and c["state"]=="measured" and len(c["rows"])==12
             and type(c["stage_case_pass"]) is bool,"Malformed measured precursor case")
        index[key]=c
        by_group.setdefault(s["hardware_group"],{})[s["stimulus"]]=c["stage_case_pass"]
    winners=sorted(g for g,hs in by_group.items() if all(hs.values()))
    need(len(by_group)==24 and all(set(hs)==set(FULL) for hs in by_group.values())
         and sorted(report["passing_hardware_groups"])==winners and report["stage_frontend_pass"] is bool(winners),
         "Original physical gates or history coverage differ")
    return index,winners


def value(row,edge):
    item=row["handoff_at_"+edge]
    if item is None or item["target_error_lsb"] is None:
        return None
    result=item["target_error_lsb"]
    need(type(result) in (int,float) and math.isfinite(result),"Invalid handoff reading")
    return result


def compare_peaks(points):
    """Do the two factors each improve the other's remaining worst slot?"""
    if any(v is None for _,arr in points for v in arr):
        return dict(known=False,supports=False)
    def at_peak(k):
        return max(points,key=lambda item:abs(item[1][k]))
    npeak,vpeak,fpeak=[at_peak(k) for k in range(3)]
    def witness(slot,other):
        key,values=slot
        return dict(stimulus=key[0],conversion=key[1],edge=key[2],native=values[0],variable=values[1],fixed=values[2],
                    abs_improvement_by_other_lsb=abs(values[0])-abs(values[other]))
    a,b=witness(vpeak,2),witness(fpeak,1)
    # Unit is one original ADC code. Compare effects on matched observations, and check all three histories.
    max_n=abs(npeak[1][0]); max_v=abs(vpeak[1][1]); max_f=abs(fpeak[1][2])
    go=(1.0 < max_v <= max_n and 1.0 < max_f <= max_n
        and min(a["abs_improvement_by_other_lsb"],b["abs_improvement_by_other_lsb"])>=1.0)
    return dict(known=True,supports=go,native_peak=max_n,variable_peak=max_v,fixed_peak=max_f,
                variable_worst_slot=a,fixed_worst_slot=b)


def evaluate(var,fixed,control):
    vi,vwins=inspect_report(var,"variable")
    fi,fwins=inspect_report(fixed,"fixed")
    winners=sorted(set(vwins+fwins))
    base=dict(passing_hardware_groups=winners,groups={},supporting_families=[])
    if winners or not vi or not fi:
        return dict(base,action="SKIP",reason="existing_physical_winner" if winners else "single_factor_skipped")
    need(control["accepted_arrays"]=={"A":"794080"} and control["status"]=="complete","Incorrect native controls")
    native={c["case_index"]:c for c in control["cases"]}
    families=sorted({k[0] for k in vi})
    need(len(families)==8 and set(families)=={k[0] for k in fi},"Mismatched RC families")
    unknown=set()
    supporting=set()
    for family in families:
        arms={}
        for mode in MODES:
            points=[]
            for history in FULL:
                v,f=vi[family,history,mode],fi[family,history,FIXED]
                ref=native[v["control_case_index"]]
                need(f["control_case_index"]==ref["case_index"] and ref["design"]["hardware_group"]==family
                     and ref["design"]["stimulus"]==history and ref["state"]=="measured" and len(ref["rows"])==12
                     and all(c["control_sha256"]==ref["portable_sha256"] and c["control_phase_sha256"]==ref["phase_sha256"]
                             and c["control_measurements_sha256"]==ref["measurements_sha256"] for c in (v,f)),
                     "Single factors use different measured baseline or history")
                for k,(n,vr,fr) in enumerate(zip(ref["rows"],v["rows"],f["rows"])):
                    need(n["conversion"]==k and all(r[field]==n[field] for r in (vr,fr) for field in
                         ("conversion","target_code","target_diff_V","intended_edges_s")),"Slot or aperture schedule differs")
                    for edge in ("low","main"):
                        points.append(((history,k,edge),[value(r,edge) for r in (n,vr,fr)]))
            arms[mode]=compare_peaks(points)
            if arms[mode]["supports"]:
                supporting.add(family)
            if not arms[mode]["known"]:
                unknown.add(family)
        base["groups"][family]=arms
    # The full design spans eight families. Require replication in two before opening this array.
    go=len(supporting)>=2
    need(go or len(supporting|unknown)<2, "Missing aperture readings could change the gate")
    base["supporting_families"]=sorted(supporting)
    return dict(base,action="RUN" if go else "SKIP",
                reason="reciprocal_improvement_in_multiple_families" if go else "insufficient_reciprocal_improvement")


def collect(kind,root):
    idx=0 if kind=="variable" else 1
    job,name,seal,approval,ticket=SOURCES[kind]
    pkg=Path(os.environ[PACKAGE_ENVS[idx]]).resolve(strict=True)
    source=Path(os.environ["PAM4_PAIR_"+kind.upper()+"_ROOT"]).resolve(strict=True)
    ticket_bytes=(source/"submission.json").read_bytes()
    data=json.loads(ticket_bytes)
    need(data["job_id"]==job and digest(ticket_bytes)==ticket and digest((source/"approval.json").read_bytes())==approval
         and pkg.name==name and data["root"]==str(source) and Path(data["argv"][-1])==pkg/"study.sbatch",
         "Unbound original single-factor package or run")
    manifest=(pkg/"SHA256SUMS.txt").read_bytes()
    need(digest(manifest)==seal,"Single-factor package checksum mismatch")
    for line in manifest.decode("ascii").splitlines():
        pin,member=line.split("  ",1)
        need(Path(member).name==member and digest((pkg/member).read_bytes())==pin,"Changed single-factor file")
    if not FIRST and kind=="fixed":
        raw=(source/"study_report.json").read_bytes()
        need(digest(raw)=="c35c953873cab271b324c80028b12c8958af58f85cfd282445d30a98c57f7b4c","Wrong retained aperture report")
    else:
        env=os.environ.copy()
        if not FIRST:
            env["PAM4_STUDY_PREDECESSOR_PACKAGE"]=str(pkg.parent/"PAM4_TI112_SETTLING_ACCT2_TT_20261202")
        raw=subprocess.run([sys.executable,"-B",str(pkg/"study_run.py"),"report","--root",str(source)],
                           cwd=pkg,env=env,check=True,stdout=subprocess.PIPE).stdout
    return raw


def decision(root,ticket,readonly=False):
    root=Path(root)
    need(ticket["root"]==str(root) and ticket["parent_array_id"]==PARENT and
         ticket["parent_manifest_sha256"]==SOURCES["fixed" if FIRST else "variable"][2],"Wrong account dependency")
    binding=dict(schema=SCHEMA,array_id=ticket["job_id"],root=str(root),parent_array_id=PARENT,
                 approval_sha256=digest((root/"approval.json").read_bytes()),submission_sha256=digest((root/"submission.json").read_bytes()),
                 qualification_sha256=digest((HERE/"QUALIFICATION.json").read_bytes()))
    path=root/RECEIPT
    def checked():
        need(path.resolve(strict=True)==path,"Redirected gate receipt")
        v=json.loads(path.read_bytes())
        need(all(v[k]==x for k,x in binding.items()) and v["action"] in ("RUN","SKIP")
             and digest(canonical({k:x for k,x in v.items() if k!="content_sha256"}))==v["content_sha256"],
             "Conflicting pair gate receipt")
        return v
    if path.is_file():
        return checked()
    if readonly:
        return None
    with exclusive(root/".pair-gate.lock"):
        if not path.exists():
            verify_qualification(deep=True)
            raw={k:collect(k,root) for k in SOURCES}
            ctrl=Path(os.environ["PAM4_CONTROL_REPORT"]).read_bytes()
            need(digest(ctrl)==CONTROL,"Incorrect measured native-control file")
            value=dict(binding,**evaluate(json.loads(raw["variable"]),json.loads(raw["fixed"]),json.loads(ctrl)),
                       native_report_sha256=CONTROL, factor_reports_sha256={k:digest(s) for k,s in raw.items()})
            for k,s in raw.items():
                publish_bytes(root/("pair_"+k+"_report.json"),s)
            value["content_sha256"]=digest(canonical(value))
            publish(path,value)
        return checked()

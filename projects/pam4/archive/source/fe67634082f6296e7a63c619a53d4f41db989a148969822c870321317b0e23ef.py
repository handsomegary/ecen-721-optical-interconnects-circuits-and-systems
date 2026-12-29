"""Bind release of each physical transplant family to the completed native 828138 measurements."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import study_design as design
import submit_study as queue

HERE=Path(__file__).resolve().parent
RECEIPT="transplant_gate.json"
CONTROL="e362433f4c3fedd220ed8f34cae72aa5308c31ca3306b5b6a67bd8a8b8137058"
HISTORIES=("plateau","alternate","multilevel")
MODES=("STRONG","PARK","ANTI","SYNC")
CHECKS={"edges_pass","source_target_pass","handoff_diff_pass","handoff_cm_pass","primary_clock_train","original_slice_code_gates"}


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



def eligible(decision,index):
    return design.case_spec(index)["control_hardware_group"] in decision["families"]


def evaluate(report, summary):
    need(report["accepted_arrays"]=={"A":"828138"} and report["completed_cases"]==72 and report["status"]=="complete"
         and report["diagnostic_only"] is True and report["stage_frontend_pass"] is None
         and report["approval_sha256"]==queue.PARENT_APPROVAL and report["submission_sha256"]==queue.PARENT_TICKET
         and report["manifest_sha256"]==queue.PARENT_SEAL and report["execution_account"]=="second",
         "Incomplete or unbound precursor. Retain the array and recover its evidence first.")
    need(summary["array_id"]=="828138" and summary["control_array"]=="827610" and summary["control_sha256"]==CONTROL
         and summary["trial_to_control_slots"]==864 and summary["unique_control_slots"]==288
         and summary["invalid_slot_count"]==0 and summary["diagnostic_only"] is True
         and not summary["passing_hardware_groups"] and summary["stage_frontend_pass"] is None,
         "Missing or invalid matched acquisition evidence")
    groups = {m:{} for m in MODES}
    for mode in MODES:
        rows=summary["original_gate_counts"][mode]["cases_detail"]
        need(len(rows)==24,"Wrong original case count")
        for row in rows:
            key=row["family"],row["history"]
            checks=row["checks"]
            need(key not in groups[mode] and set(checks)==CHECKS and all(type(x) is bool for x in checks.values())
                 and row["stage_case_pass"] is all(checks.values())
                 and checks["original_slice_code_gates"] is row["slice_gate"]["passed"],"Inconsistent original gates")
            groups[mode][key]=row["stage_case_pass"]
    families=[]; evidence={}
    for ix in range(0,72,9):
        family=design.case_spec(ix)["control_hardware_group"]
        parent_family=family+"_R0_TARGET_BOTH_ACQ_STRONG"
        item=summary["by_family"][parent_family]
        need(item["joint_eligible"]==36, "Missing family conversions")
        n={m:sum(groups[m][parent_family,h] for h in HISTORIES) for m in MODES}
        # Require the intended clock polarity to recover a failing family in all
        # three histories and eliminate an observed native code and CM deficit.
        stats=item["arms"]
        counts={}
        for m in MODES:
            a=stats[m]
            need(a["registered"]["available"]==36 and a["conversions"]==36,"Missing register observations")
            counts[m]={"large_code_errors":a["registered"]["outside_one"],"cm_violations":a["outside_native_common_mode_gate"]}
        release=(n["ANTI"]==3 and n["PARK"]<3 and n["SYNC"]<3 and n["STRONG"]<3
                 and counts["STRONG"]["cm_violations"]>0 and counts["STRONG"]["large_code_errors"]>0
                 and counts["ANTI"]["cm_violations"]==0 and counts["ANTI"]["large_code_errors"]==0)
        if release:
            families.append(family)
        evidence[family]=dict(cases_passing=n,counts=counts,release=release)
    return dict(action="RUN" if families else "SKIP",families=families,evidence=evidence)


def replay(root,ticket):
    pkg=Path(os.environ["PAM4_DUMMY_PACKAGE"]).resolve(strict=True)
    source=Path(ticket["predecessor_root"]).resolve(strict=True)
    control=Path(os.environ["PAM4_DUMMY_CONTROL_REPORT"]).resolve(strict=True)
    need(digest(control.read_bytes())==CONTROL and pkg.name==design.DUMMY_NAME
         and digest((source/"submission.json").read_bytes())==queue.PARENT_TICKET
         and digest((source/"approval.json").read_bytes())==queue.PARENT_APPROVAL
         and json.loads((source/"submission.json").read_bytes())["argv"][-1]==str(pkg/"study.sbatch"),
         "Parent report inputs or package path differ")
    design.dummy_package()  # Reverify parent's manifest and code before executing it.
    env=dict(os.environ,PAM4_CONTROL_REPORT=str(control),PAM4_STUDY_PACKAGE=str(pkg),PAM4_STUDY_ROOT=str(source))
    def native(args):
        return subprocess.run([sys.executable,"-B",*args],env=env,cwd=pkg,stdout=subprocess.PIPE,check=True).stdout
    raw=native(["study_run.py","report","--root",str(source)])
    report=json.loads(raw)
    need(report["status"]=="complete" and report["completed_cases"]==72, "Predecessor analysis incomplete")
    with tempfile.TemporaryDirectory(prefix=".parent-replay-",dir=root) as folder:
        tmp=Path(folder); trial=tmp/"study_report.json"; trial.write_bytes(raw)
        for i in range(72):
            phase=source/f"case-{i}"/"phase_receipt.json"
            target=tmp/f"case-{i}";target.mkdir()
            data=phase.read_bytes()
            need(report["cases"][i]["case_index"]==i and digest(data)==report["cases"][i]["phase_sha256"],
                 "Unmatched phase receipt")
            (target/"phase_receipt.json").write_bytes(data)
        args=["--trial",str(trial),"--trial-sha256",digest(raw),"--controls",str(control)]
        pair=native(["compare_study.py",*args])
        summary=native(["acquisition_summary.py",*args])
    measurements=json.loads(summary)
    need(measurements["trial_sha256"]==digest(raw) and json.loads(pair)["measured_trial_report_sha256"]==digest(raw),
         "Different native replay inputs")
    result=evaluate(report,measurements)
    pins={}
    for name,data in (("parent_report",raw),("parent_pairs",pair),("parent_summary",summary)):
        publish_bytes(root/(name+".json"),data)
        pins[name]=digest(data)
    return dict(result,native_replay_sha256=pins)


@contextmanager
def lane_lock(root,index):
    path=root/f".transplant-case-{index}.busy"
    path.mkdir()  # Independent from the cluster's file-lock service.
    try:
        yield
    finally:
        path.rmdir()


def decision(root,ticket,readonly=False):
    need(ticket["root"]==str(root) and ticket["parent_array_id"]=="828138" and ticket["parent_manifest_sha256"]==queue.PARENT_SEAL,
         "Wrong parent to child assignment")
    path=root/RECEIPT
    binding=dict(root=str(root),array_id=ticket["job_id"],parent_array_id="828138",
                 submission_sha256=digest((root/"submission.json").read_bytes()),approval_sha256=digest((root/"approval.json").read_bytes()))
    def checked():
        need(path.resolve(strict=True)==path,"Redirected release receipt")
        v=json.loads(path.read_bytes())
        need(all(v.get(k)==x for k,x in binding.items()) and v["action"]==("RUN" if v["families"] else "SKIP") and
             digest(canonical({k:x for k,x in v.items() if k!="content_sha256"}))==v["content_sha256"],
             "Inconsistent release receipt")
        if readonly:
            pins=v["native_replay_sha256"]
            need(set(pins)=={"parent_report","parent_pairs","parent_summary"} and
                 all((root/(k+".json")).resolve(strict=True)==root/(k+".json")
                     and digest((root/(k+".json")).read_bytes())==pin for k,pin in pins.items()),
                 "Missing or changed native releases")
        return v
    if path.is_file():
        return checked()
    if readonly:
        return None
    lock=root/".transplant-replay-in-progress"
    try:
        lock.mkdir(); elected=True
    except FileExistsError:
        elected=False
    try:
        if not elected:
            until=time.monotonic()+180
            while not path.is_file() and lock.is_dir() and time.monotonic()<until:
                time.sleep(1)
        if not path.is_file():
            # If an elected process was lost, readers may safely replay concurrently.
            # Each uses private temporary output, publishing only byte-identical data.
            result=dict(binding,**replay(root,ticket))
            result["content_sha256"]=digest(canonical(result))
            publish(path,result)
        return checked()
    finally:
        if elected:
            lock.rmdir()

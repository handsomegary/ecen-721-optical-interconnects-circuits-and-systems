"""Admit only evidenced timeout/never-started tasks and merge verified original + retry measurements."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import study_case as case
import study_run as core
import submit_study as queue
from study_case import digest, need, read

HERE = Path(__file__).resolve().parent
OLD_NAME = "PAM4_TI112_SECONDARY_DUMMY_ACCT2_TT_20261207"
OLD_PARENT = "828138"
OLD_LABEL = "pam4-ti112-secondary-dummy-acct2"
ARTIFACTS = ("case.json","phase_receipt.json","measurements.json","retirement_receipt.json","raw_cleanup_complete.json","run_status.json")
OUTPUTS = ("study_report.json","paired_comparison.json","acquisition_summary.json")


def raw(obj):
    return (json.dumps(obj,indent=2,allow_nan=False)+"\n").encode("utf8")


def immutable(path, data):
    if path.is_file():
        need(not path.is_symlink() and path.read_bytes()==data, "Different existing recovery record")
        return
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
        tmp=Path(f.name)
    try:
        try:
            os.link(tmp,path)
        except FileExistsError:
            need(not path.is_symlink() and path.read_bytes()==data, "Concurrent recovery record differs")
    finally:
        tmp.unlink(missing_ok=True)


def original_package():
    p=Path(os.environ.get("PAM4_DUMMY_PACKAGE",HERE.parent/OLD_NAME)).resolve(strict=True)
    a=read(case.AUTH)
    need(p.name==OLD_NAME and digest(p/"SHA256SUMS.txt")==a["old_manifest"], "Wrong original dummy package")
    for line in (p/"SHA256SUMS.txt").read_text(encoding="ascii").splitlines():
        pin,name=line.split("  ",1)
        need(Path(name).name==name and digest(p/name)==pin, "Changed original package member")
    return p


def original_root(path):
    p=path.absolute()
    a=read(case.AUTH)
    need(p.resolve(strict=True)==p and digest(p/"approval.json")==a["old_approval"] and
         digest(p/"submission.json")==a["old_submission"],"Wrong native 828138 receipts")
    ticket=read(p/"submission.json")
    need(ticket["state"]=="accepted" and ticket["job_id"]==OLD_PARENT and ticket["root"]==str(p)
         and ticket["argv"][-1]==str(original_package()/"study.sbatch"),"Stale parent run directory")
    return p


def call_old(root, command, index=None):
    argv=[sys.executable,"-B",str(original_package()/"study_run.py"),command,"--root",str(root)]
    if index is not None: argv.extend(("--index",str(index)))
    return json.loads(subprocess.check_output(argv))


def accounting(output,owner):
    seen={}
    for line in output.splitlines():
        job,state,rc,elapsed,nodes,user,name=(v.strip() for v in line.split("|"))
        need(user==owner and name==OLD_LABEL, "Wrong native accounting identity")
        if job==OLD_PARENT:
            continue
        match=re.fullmatch(r"828138_(?:([0-9]+)|\[([0-9,%-]+)\])",job)
        need(match,"Unexpected array accounting row")
        pieces=(match[1] or match[2].split("%")[0]).split(",")
        need(int(elapsed)>=0 and int(nodes)>=0 and re.fullmatch(r"[0-9]+:[0-9]+",rc),"Invalid accounting counters")
        state=state.split()[0]
        need(state in {"COMPLETED","FAILED","CANCELLED"}, "Original array has active or unsupported tasks")
        for piece in pieces:
            vals=piece.split("-")
            need(len(vals) in (1,2) and all(x.isdecimal() for x in vals), "Invalid compressed task list")
            lo=int(vals[0]); hi=int(vals[-1])
            need(0<=lo<=hi<72,"Out-of-range task index")
            for i in range(lo,hi+1):
                need(i not in seen,"Duplicate accounting task")
                seen[i]=dict(state=state,exit=rc,elapsed=int(elapsed),nodes=int(nodes))
    need(set(seen)==set(range(72)),"Need terminal accounting for every original task")
    return seen


def classify(root,index,slurm):
    p=root/f"case-{index}"
    if not p.exists():
        need(not p.is_symlink() and slurm["state"]=="CANCELLED" and slurm["elapsed"]==slurm["nodes"]==0,
             "Missing case is not proven never-started")
        return "never_started"
    need(p.resolve(strict=True)==p and p.is_dir(), "Redirected original case")
    facts=read(p/"case.json");status=read(p/"run_status.json")
    a=read(case.AUTH)
    need(facts["array_id"]==OLD_PARENT and facts["case_index"]==facts["array_task_id"]==index and
         facts["approval_sha256"]==a["old_approval"] and facts["submission_sha256"]==a["old_submission"]
         and facts["portable_sha256"]==a["portable_sha256"][str(index)] and
         status["case_sha256"]==digest(p/"case.json") and facts["slurm_job_id"]==status["slurm_job_id"]
         and status["design_source_sha256"]==a["old_manifest"] and
         status["input_deck_sha256_before"]==status["input_deck_sha256_after"]==facts["bench_sha256"]==digest(p/"bench.scs"),
         "Original case evidence or staged input changed")
    if status["status"]=="spectre_completed" and status["exit_code"]==0 and not status.get("timeout"):
        need(slurm["state"] in ("COMPLETED","FAILED") and slurm["nodes"]>0,"Unbound completed solver")
        return "reuse"
    need(slurm["state"]=="FAILED" and slurm["nodes"]>0 and slurm["exit"]!="0:0" and status.get("timeout") is True and
         status["exit_code"]==124 and status["status"]=="spectre_failed_or_source_changed" and
         not any((p/k).exists() for k in ("raw_cleanup_complete.json","phase_receipt.json")),
         "Different failure: preserve and inspect; no automatic rerun")
    return "timeout"


def classify_plan(states):
    need(set(states)==set(range(72)) and set(states.values())<={"timeout","reuse","never_started"},"Invalid recovery inventory")
    failed=sorted(i for i,k in states.items() if k=="timeout")
    need(failed,"No eligible timeout pilot")
    pilot=failed[0]
    return dict(reuse=sorted(i for i,k in states.items() if k=="reuse"),pilot=[pilot],
                retry=sorted(i for i,k in states.items() if k!="reuse" and i!=pilot))


def plan(root,src):
    owner,home=queue.io.local_identity()
    queue.account_fields(owner,home)
    need(root.parent==home/"ecen720_28nm"/"runs" and root.resolve(strict=True)==root and
         root.name == queue.PREFIX,"Wrong new recovery run root")
    src=original_root(src)
    q=subprocess.check_output(["squeue","--noheader","--user",owner,"--array","--format=%i|%j"],text=True)
    need(not any(x.split("|")[0].split("_")[0] in ("828138","828500") for x in q.splitlines()),
         "Original tasks or dependent remain active; reconcile before freezing inventory")
    ac=subprocess.check_output(["sacct","-X","-n","-P","-j",OLD_PARENT,
        "--format=JobID%128,State%48,ExitCode,ElapsedRaw,AllocNodes,User%64,JobName%128"],text=True)
    terminal=accounting(ac,owner)
    states={i:classify(src,i,row) for i,row in terminal.items()}
    for i in sorted(i for i,k in states.items() if k=="reuse"):
        if not (src/f"case-{i}"/"raw_cleanup_complete.json").is_file():
            call_old(src,"recover",i)
    original=call_old(src,"report")
    picked=classify_plan(states)
    need({r["case_index"] for r in original["cases"] if r["state"]=="measured"}==set(picked["reuse"]),
         "Original verified successes do not match scheduled recovery")
    plan=dict(schema="ti112_secondary_dummy_recovery_plan_v1",root=str(root),source_root=str(src),
              manifest_sha256=digest(case.MANIFEST),authorization_sha256=digest(case.AUTH),
              original_array=OLD_PARENT,old_approval_sha256=digest(src/"approval.json"),old_submission_sha256=digest(src/"submission.json"),
              original_evidence={str(i):dict(classification=states[i],accounting=terminal[i],
                  status_sha256=digest(src/f"case-{i}"/"run_status.json") if states[i]!="never_started" else None)
                  for i in range(72)},**picked)
    immutable(root/"plan.json",raw(plan))
    for key in ("pilot","retry"):
        (root/key).mkdir(exist_ok=True)
    return dict(pilot=picked["pilot"],retry=picked["retry"],reuse=picked["reuse"],plan_sha256=digest(root/"plan.json"))


def check_plan(wave, *, evidence=False):
    plan=read(wave.parent/"plan.json")
    need(wave.name in ("pilot","retry") and plan["root"]==str(wave.parent) and plan["original_array"]==OLD_PARENT
         and plan["manifest_sha256"]==digest(case.MANIFEST) and plan["authorization_sha256"]==digest(case.AUTH)
         and original_root(Path(plan["source_root"])).is_dir(),"Unbound native recovery plan")
    data=plan["original_evidence"]
    need(set(data)==set(map(str,range(72))),"Incomplete original inventory")
    selection=classify_plan({int(i):v["classification"] for i,v in data.items()})
    need(all(plan[k]==v for k,v in selection.items()),"Changed native recovery selection")
    if evidence:
        source=Path(plan["source_root"])
        for index in range(72):
            previous=data[str(index)]
            state=classify(source,index,previous["accounting"])
            need(state==previous["classification"] and
                 (state=="never_started" or digest(source/f"case-{index}"/"run_status.json")==previous["status_sha256"]),
                 "Original evidence changed since recovery inventory")
    return plan


def ready(wave):
    p=check_plan(wave,evidence=True)
    if wave.name=="retry":
        # A true completion receipt is necessary even if Slurm returned zero.
        pilot=core.report(wave.parent/"pilot")
        need(pilot["completed_cases"]==1 and pilot["cases"][p["pilot"][0]]["state"]=="measured",
             "Pilot not completed/analyzed; do not submit the remainder")


def collect(root,output):
    p=check_plan(root/"pilot");src=Path(p["source_root"])
    sources={"original":src,"pilot":root/"pilot","retry":root/"retry"}
    subsets={"original":p["reuse"],"pilot":p["pilot"],"retry":p["retry"]}
    active={k:sources[k] for k in ("original","pilot","retry") if subsets[k]}
    reports={k:(call_old(v,"report") if k=="original" else core.report(v)) for k,v in active.items()}
    arrays={k:reports[k]["accepted_arrays"]["A"] for k in active}
    need(len(set(arrays.values()))==len(arrays), "Duplicate native array ID")
    lineage={};rows={}
    source_hashes={}
    for k,directory in active.items():
        report=reports[k];role_indices=set(subsets[k])
        need({c["case_index"] for c in report["cases"] if c["state"]=="measured"}==role_indices,
             "Missing selected case; incomplete native array")
        source_hashes[k]={n:digest(directory/n) for n in ("approval.json","submission.json")}
        for i in sorted(role_indices):
            c=report["cases"][i];phase=read(directory/f"case-{i}"/"phase_receipt.json")
            need(c["case_index"]==i and c["array_id"]==arrays[k] and c["job_id"]==phase["job_id"]
                 and phase["submission_sha256"]==source_hashes[k]["submission.json"]
                 and phase["approval_sha256"]==source_hashes[k]["approval.json"]
                 and i not in rows,"Wrong per-case source")
            rows[i]=c
            lineage[str(i)]=dict(source=k,approval_sha256=phase["approval_sha256"],submission_sha256=phase["submission_sha256"],
                                 **{f:c[f] for f in ("array_id","job_id","portable_sha256","phase_sha256","measurements_sha256","retirement_sha256")})
    need(set(rows)==set(range(72)),"Incomplete merge")
    last=next(x for x in ("retry","pilot","original") if x in active)
    report=dict(reports[last]);planned={i:c["design"] for i,c in rows.items()}
    groups=[dict(g,study_stage="A",diagnostic_only=True) for g in core.grid.groups(planned,{i:c["stage_case_pass"] for i,c in rows.items()})]
    report.update(schema=case.SCHEMA,manifest_sha256=digest(case.MANIFEST),authorization_sha256=digest(case.AUTH),cases=[rows[i] for i in range(72)],status="complete",completed_cases=72,accepted_arrays=arrays,
                  last_array_id=arrays[last],case_sources=lineage,hardware_groups=groups,
                  diagnostic_groups_meeting_original_gates=[g["hardware_group"] for g in groups if g["stage_group_pass"]])
    need(output.absolute()==output and output.parent.resolve(strict=True)==output.parent and
         not output.is_symlink() and output not in active.values() and output!=root,"Invalid independent output")
    with tempfile.TemporaryDirectory(dir=output.parent,prefix=".ti112_recovery_export_") as td:
        tmp=Path(td)
        for i in range(72):
            source=active[lineage[str(i)]["source"]]/f"case-{i}";target=tmp/source.name;target.mkdir()
            for n in ARTIFACTS:shutil.copyfile(source/n,target/n)
        trial=tmp/OUTPUTS[0];trial.write_bytes(raw(report))
        argv=["--trial",str(trial),"--trial-sha256",digest(trial),"--controls",os.environ["PAM4_CONTROL_REPORT"]]
        for script,n in (("compare_study.py",OUTPUTS[1]),("acquisition_summary.py",OUTPUTS[2])):
            with (tmp/n).open("xb") as f: subprocess.run([sys.executable,"-B",str(HERE/script),*argv],stdout=f,check=True)
        trial.with_suffix(".sha256").write_bytes((digest(trial)+"  study_report.json\n").encode())
        receipt=dict(schema="ti112_secondary_dummy_recovery_merge_v1",status="complete",old_parent_array=OLD_PARENT,
                     plan_sha256=digest(root/"plan.json"),package_manifest_sha256=digest(case.MANIFEST),
                     authorization_sha256=digest(case.AUTH),accepted_arrays=arrays,source_receipts=source_hashes,
                     artifacts={n:digest(tmp/n) for n in OUTPUTS},case_sources=lineage)
        (tmp/"merge_receipt.json").write_bytes(raw(receipt))
        manifest="".join(digest(f)+"  "+f.relative_to(tmp).as_posix()+"\n" for f in sorted(tmp.rglob("*")) if f.is_file())
        (tmp/"SHA256SUMS.txt").write_bytes(manifest.encode("ascii"))
        if output.exists():
            need(output.is_dir() and (output/"SHA256SUMS.txt").read_bytes()==manifest.encode("ascii") and
                 all((output/f.relative_to(tmp)).is_file() and digest(output/f.relative_to(tmp))==digest(f) for f in tmp.rglob("*") if f.is_file()), "Different existing export")
        else:
            # Directory rename makes the manifest visible only with the complete set.
            tmp.rename(output)
    return dict(status="complete",cases=72,accepted_arrays=arrays,artifacts=receipt["artifacts"],
                merge_receipt_sha256=digest(output/"merge_receipt.json"),export_manifest_sha256=digest(output/"SHA256SUMS.txt"))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    sub=cli.add_subparsers(dest="cmd",required=True)
    a=sub.add_parser("plan");a.add_argument("--root",required=True,type=Path);a.add_argument("--original-root",required=True,type=Path)
    a=sub.add_parser("collect");a.add_argument("--root",required=True,type=Path);a.add_argument("--output",required=True,type=Path)
    args=cli.parse_args()
    result=plan(args.root.absolute(),args.original_root) if args.cmd=="plan" else collect(args.root.absolute(),args.output.absolute())
    print(json.dumps(result,indent=2))

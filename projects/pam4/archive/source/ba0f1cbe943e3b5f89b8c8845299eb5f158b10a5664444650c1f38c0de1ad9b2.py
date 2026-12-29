"""Publish only first-account isolation cases 10-71 or verify the existing accepted receipt."""
import argparse
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import re
import subprocess
import time

HERE = Path(__file__).resolve().parent
PREFIX = "pam4_ti112_iso_retry_acct1_tt_20261201."
REGISTRY = "iso-retry-10-71-first-20261201.json"
SCHEMA = "ti112_iso_retry_10_71_first_submission_20261201"
JOB_NAME = "pam4-ti112-iso-retry-acct1"
INDICES = list(range(10, 72))
SOURCE_APPROVAL = "1f7231dc3d23c09b556bbb8e0ea1d791a8f6902af2b4e8261cab1468629183d7"
SOURCE_TICKET = "efd0370bc000fc704b92e2883379bb6c2c0e5343b117b508dd8a2bf75602a9c6"
SOURCE_MANIFEST = "ec05ed82d55f5b34a3d2894813467c9bf43ef7f533d185008d839d9c69d449a6"
ORIGINAL_B_SEAL = "cdd04c914006e25a4796b527bc086181661baf7f5de201829c381398fd2460e9"
ORIGINAL_A_SEAL = "f3de9b846473add1df04a8567b98bc155a708959f098fab570986effb1437b3e"
ORIGINAL_PUBLISHER = "ee45105adc6712c4814b11cc60153c0110207332909ea1ae9de84997ff37f1eb"
LEGACY_REGISTRIES = ("transfer-acct1-submission-20261201.json", "aperture-acct1-submission-20261201.json")


def load(path, pin, name):
    if sha256(path.read_bytes()).hexdigest() != pin:
        raise ValueError("Unexpected scheduler dependency: " + path.name)
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


grid_package = Path(os.environ.get("PAM4_GRID_PACKAGE", HERE.parent/"PAM4_TI112_LONG_TT_20261127")).resolve(strict=True)
grid = load(grid_package/"grid_submit.py", "ccc9978721a792cdf5c91dac94f0593179108c61aafab1db0a3b74b5233e5a77", "_iso_retry_grid")
io = grid.io


def validate_root(root, home):
    root = Path(root).absolute()
    io.need(root == root.resolve(strict=True) and root.is_dir() and root.parent == home/"ecen720_28nm"/"runs"
            and root.name.startswith(PREFIX) and len(root.name) > len(PREFIX), "Expected a fresh first-account retry root")
    return root


def paths(root, guard):
    registry, mirror = guard/REGISTRY, root/"submission.json"
    io.need(all(p == p.resolve() and not p.is_symlink() for p in (registry, mirror)), "Redirected retry receipt")
    return registry, mirror


def binding(core, root, home, deep):
    review = core.verify_approval(root, deep=deep)
    manifest, approval, record = HERE/"SHA256SUMS.txt", root/"approval.json", root/"retry_binding.json"
    io.need(all(p == p.resolve(strict=True) and p.is_file() for p in (manifest, approval, record))
            and HERE.is_relative_to(home) and review["indices"] == INDICES and review["cases"] == 62
            and review["max_concurrent_cpus"] == 6 and review["first_account_fingerprint"] == sha256(str(home).encode()).hexdigest()
            and review["original_approval_sha256"] == review["approval_sha256"] == io.sha(approval) == SOURCE_APPROVAL
            and review["original_submission_sha256"] == SOURCE_TICKET and review["original_manifest_sha256"] == SOURCE_MANIFEST
            and review["retry_manifest_sha256"] == io.sha(manifest)
            and set(review["portable_sha256"]) == {str(i) for i in INDICES},
            "Retry differs from the approved first-account subset or original receipts")
    return dict(approval_sha256=SOURCE_APPROVAL, retry_binding_sha256=io.sha(record), manifest_sha256=review["retry_manifest_sha256"],
                original_submission_sha256=SOURCE_TICKET, original_manifest_sha256=SOURCE_MANIFEST)


def legacy(root, home):
    if root is None:
        return dict(legacy_b_root=None, legacy_b_job_id=None, legacy_a_job_id=None, legacy_submission_sha256=None)
    package = Path(os.environ["PAM4_LEGACY_STUDY_B_PACKAGE"]).resolve(strict=True)
    predecessor = Path(os.environ["PAM4_STUDY_PREDECESSOR_PACKAGE"]).resolve(strict=True)
    io.need(package.is_relative_to(home) and predecessor.is_relative_to(home)
            and io.sha(package/"SHA256SUMS.txt") == ORIGINAL_B_SEAL and io.sha(predecessor/"SHA256SUMS.txt") == ORIGINAL_A_SEAL,
            "Use the original published first-account transfer and aperture packages")
    publisher = load(package/"submit_study.py", ORIGINAL_PUBLISHER, "_iso_retry_legacy_b")
    root = publisher.validate_root(root, home, "B")
    pkt = publisher.checked_receipt(root)
    io.need(pkt["stage"] == "B" and pkt["execution_account"] == "first" and pkt["manifest_sha256"] == ORIGINAL_B_SEAL
            and pkt["parent_manifest_sha256"] == ORIGINAL_A_SEAL and pkt["dependency"] == "afterok:"+pkt["parent_array_id"],
            "Unverified original transfer/aperture chain")
    return dict(legacy_b_root=str(root), legacy_b_job_id=pkt["job_id"], legacy_a_job_id=pkt["parent_array_id"],
                legacy_submission_sha256=io.sha(root/"submission.json"))


def argv_for(root, bind, throttle, dependency):
    comment = "ti112isoretry:"+bind["retry_binding_sha256"]
    argv = ["sbatch","--parsable",f"--array=10-71%{throttle}","--nodes=1","--ntasks=1","--cpus-per-task=1","--mem=8G",
            "--time=02:00:00","--partition=adademic","--qos=olympus-academic","--account=all","--no-requeue","--export=ALL",
            "--job-name="+JOB_NAME,"--comment="+comment,"--output="+str(root/"iso-retry-%A_%a.out"),
            "--error="+str(root/"iso-retry-%A_%a.err")]
    if dependency is not None:
        argv.extend(["--dependency="+dependency, "--kill-on-invalid-dep=yes"])
    return comment,[*argv,str(HERE/"retry.sbatch")]


def accepted(packet, root, bind, previous):
    n = packet.get("initial_throttle")
    io.need(type(n) is int and 1 <= n <= 6, "Invalid retry throttle")
    dep = packet.get("dependency")
    parent = previous["legacy_b_job_id"]
    completed = packet.get("legacy_b_terminal_sha256")
    if parent:
        io.need((dep == "afterok:"+parent and completed is None) or
                (dep is None and isinstance(completed,str) and re.fullmatch(r"[0-9a-f]{64}",completed)),
                "Missing original chain dependency or terminal proof")
    else:
        io.need(dep is None and completed is None, "Unexpected retry dependency")
    comment, argv = argv_for(root, bind, n, dep)
    reply = packet.get("command",{})
    match = grid.ACK.fullmatch(reply.get("stdout",""))
    expected = dict(schema=SCHEMA,state="accepted",root=str(root),execution_account="first",array=f"10-71%{n}",
                    cases=62,indices=INDICES,comment=comment,argv=argv,**bind,**previous)
    io.need(all(k in packet and packet[k] == v for k,v in expected.items()) and reply.get("argv") == argv
            and reply.get("returncode") == 0 and not reply.get("stderr","missing").strip() and match
            and match[1] == packet.get("job_id") and match[1] not in {"800087","794080",parent,previous["legacy_a_job_id"]},
            "Invalid retry receipt; reconcile with Slurm")
    if completed is not None:
        event = packet.get("legacy_terminal_command",{})
        verify_terminal(event, parent)
        io.need(sha256(event["stdout"].encode()).hexdigest() == completed, "Changed terminal proof")
    return packet


def accounting_argv(parent):
    return ["sacct","--local","--noheader","--parsable2","--allocations","--jobs="+parent,"--format=JobID,State,ExitCode"]


def verify_terminal(reply, parent):
    io.need(reply.get("argv") == accounting_argv(parent) and reply.get("returncode") == 0
            and not reply.get("stderr","missing").strip(), "Could not check the original aperture array")
    seen = set()
    for line in reply["stdout"].splitlines():
        fields = line.split("|")
        io.need(len(fields) == 3 and fields[1] == "COMPLETED" and fields[2] == "0:0",
                "Need a successful original first-account aperture array")
        if fields[0] == parent:
            continue
        match = re.fullmatch(re.escape(parent)+r"_([0-9]+)",fields[0])
        io.need(match and int(match[1]) not in seen, "Ambiguous terminal array accounting")
        seen.add(int(match[1]))
    io.need(seen == set(range(72)), "Need terminal evidence for all 72 original aperture slots")


def checked_receipt(root, *, wait_seconds=0):
    import retry_run
    _, home = io.local_identity()
    root = validate_root(root,home)
    bind = binding(retry_run,root,home,False)
    registry,mirror = paths(root,home/"ECEN721"/grid.GUARD)
    deadline = time.monotonic()+wait_seconds
    while True:
        if mirror.is_file():
            io.need(registry.is_file() and registry.read_bytes() == mirror.read_bytes(), "Conflicting retry receipts")
            packet = io.read(mirror)
            return accepted(packet,root,bind,legacy(packet.get("legacy_b_root"),home))
        if registry.is_file():
            state = io.read(registry)
            io.need(state.get("state") in ("submitting","accepted") and state.get("root") == str(root), "Reconcile retry registry")
        io.need(time.monotonic() < deadline,"Accepted retry receipt missing")
        time.sleep(0.5)


class Submitter:
    command = io.Submitter.command

    def __init__(self, core, root, runner=subprocess.run):
        self.core,self.runner,self.clock = core,runner,io.now
        self.owner,self.home = io.local_identity()
        self.root = validate_root(root,self.home)
        self.guard = self.home/"ECEN721"/grid.GUARD
        self.commands = []

    def submit(self, throttle=6, after_original_b_root=None):
        io.need(type(throttle) is int and 1 <= throttle <= 6, "Retry throttle is 1 through 6")
        with grid.publication_lock(self.guard):
            bind = binding(self.core,self.root,self.home,True)
            previous = legacy(after_original_b_root,self.home)
            registry,mirror = paths(self.root,self.guard)
            if registry.exists():
                packet = accepted(io.read(registry),self.root,bind,previous)
                if not mirror.exists():
                    io.atomic(mirror,packet)
                io.need(registry.read_bytes() == mirror.read_bytes(), "Conflicting accepted retry receipts")
                return self.result("already_accepted",packet)
            io.need(not mirror.exists(), "Missing authoritative retry registry")
            if after_original_b_root is None:
                io.need(not any((self.guard/name).exists() for name in LEGACY_REGISTRIES),
                        "An existing first-account study registry must be reconciled on the original chain")
            reply = self.command(["squeue","--all","--local","--array","--noheader","--states=all","--user",self.owner,
                                  "--format=%i|%j|%T|%C|%u"],io.environment())
            io.need(reply["returncode"] == 0 and not reply["stderr"].strip(), "Could not verify first-account queue")
            known = {previous["legacy_a_job_id"]:"pam4-ti112-transfer-acct1",previous["legacy_b_job_id"]:"pam4-ti112-aperture-acct1"}
            conflicts,live = [],set()
            for row in io.queue(reply["stdout"],self.owner):
                number = row["job_id"].split("_")[0]
                if number in known:
                    io.need(row["name"] == known[number], "Original array job ID was reused")
                    live.add(number)
                elif any(t in row["name"].lower() for t in ("pam4","ti112","sar7")):
                    conflicts.append(row["job_id"])
            if conflicts:
                return dict(status="deferred_existing_project",existing_project_jobs=conflicts)
            dep,terminal = None,None
            parent = previous["legacy_b_job_id"]
            if parent:
                if parent in live:
                    dep = "afterok:"+parent
                else:
                    terminal = self.command(accounting_argv(parent),io.environment())
                    verify_terminal(terminal,parent)
                    io.need(not live, "The original transfer has live tasks")
            comment,argv = argv_for(self.root,bind,throttle,dep)
            packet = dict(schema=SCHEMA,state="submitting",root=str(self.root),execution_account="first",array=f"10-71%{throttle}",
                          cases=62,indices=INDICES,initial_throttle=throttle,comment=comment,argv=argv,dependency=dep,
                          legacy_b_terminal_sha256=sha256(terminal["stdout"].encode()).hexdigest() if terminal else None,
                          intent_utc=self.clock(),**bind,**previous)
            if terminal:
                packet["legacy_terminal_command"] = terminal
            io.need(binding(self.core,self.root,self.home,False) == bind and legacy(after_original_b_root,self.home) == previous,
                    "Retry approval or predecessor changed during admission")
            env = dict(io.environment(), PAM4_ISO_RETRY_ROOT=str(self.root), PAM4_ISO_RETRY_PACKAGE=str(HERE))
            io.atomic(registry,packet)
            try:
                reply = self.command(argv,env)
                match = grid.ACK.fullmatch(reply["stdout"])
                io.need(match,"Ambiguous retry acknowledgement")
                packet.update(state="accepted",job_id=match[1],command=reply,accepted_utc=self.clock())
                accepted(packet,self.root,bind,previous)
            except Exception as exc:
                packet.update(state="ambiguous",detail=str(exc),command=self.commands[-1])
                io.atomic(registry,packet)
                raise
            io.atomic(registry,packet)
            io.atomic(mirror,packet)
            return self.result("accepted",packet)

    @staticmethod
    def result(status,packet):
        return dict(status=status,job_id=packet["job_id"],array=packet["array"],cases=62,dependency=packet["dependency"])


if __name__ == "__main__":
    import retry_run
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root",type=Path,required=True)
    cli.add_argument("--max-parallel",type=int,choices=range(1,7),default=6)
    cli.add_argument("--after-original-b-root",type=Path)
    args=cli.parse_args()
    print(json.dumps(Submitter(retry_run,args.root).submit(args.max_parallel,args.after_original_b_root),sort_keys=True))


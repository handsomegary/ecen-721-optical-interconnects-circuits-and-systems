"""Submit two six-CPU TT arrays with a durable stage-A to stage-B dependency."""
from contextlib import contextmanager
from hashlib import sha256
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import time


HERE = Path(__file__).resolve().parent
PREFIX = "pam4_ti112_long_tt_"
SCHEMA = "ti112_long_grid_submission_20261127"
GUARD = ".ti112_long_grid_20261127"
STAGES = ("A", "B")
CASES = 108
MAX_LANES = 6
QOS = "olympus-academic"
JOB_NAMES = {stage: "pam4-ti112-grid-" + stage.lower() for stage in STAGES}
JOB_ID = re.compile(r"[1-9][0-9]*")
ACK = re.compile(r"([1-9][0-9]*)(?:;[A-Za-z0-9_.-]+)?\n?")


def scheduler_io():
    near = Path(os.environ.get("PAM4_SAR7_NEAR_PACKAGE", HERE.parent/"PAM4_SAR7_NEAR_PASS_FULL_TT_20261121"))
    source = near.resolve(strict=True)/"near_submit.py"
    if sha256(source.read_bytes()).hexdigest() != "18437c21e0213d03ff0c68c1e67f2c17634d4134a8b25a887bc6c797fc41539a":
        raise ValueError("Changed queue helper")
    spec = importlib.util.spec_from_file_location("_ti112_grid_io", source)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    return helper


io = scheduler_io()


@contextmanager
def publication_lock(guard):
    """The OS releases the account lock if submission is interrupted between stages."""
    guard.mkdir(parents=True, exist_ok=True)
    io.need(guard.resolve(strict=True) == guard, "Redirected account registry")
    path = guard/"submit.lock"
    io.need(not path.is_symlink(), "Redirected account lock")
    with path.open("a+b") as stream:
        if os.name == "posix":
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:  # Unit tests on Windows use the same automatically released lock.
            import msvcrt
            if stream.tell() == 0:
                stream.write(b"\0")
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        yield


def validate_root(root, home):
    root = Path(root).absolute()
    io.need(root == root.resolve(strict=True) and root.is_dir() and root.name.startswith(PREFIX)
            and root.parent == home/"ecen720_28nm"/"runs", "Expected a dedicated first-account long-run root")
    return root


def paths(root, guard, stage):
    io.need(stage in STAGES, "Unknown grid stage")
    name = "submission-" + stage + ".json"
    registry, mirror = guard/name, root/name
    io.need(registry.resolve() == registry and mirror.resolve() == mirror, "Redirected submission receipt")
    return registry, mirror


def predecessor(root, guard, stage, approval_sha):
    if stage == "A":
        return None, None
    registry, mirror = paths(root, guard, "A")
    io.need(registry.is_file() and mirror.is_file() and registry.read_bytes() == mirror.read_bytes(),
            "Missing accepted stage-A receipts")
    accepted = validate_packet(io.read(mirror), root, "A", approval_sha, None, None)
    return accepted["job_id"], io.sha(mirror)


def validate_packet(packet, root, stage, approval_sha, parent_id, parent_sha):
    dep = "afterok:" + parent_id if parent_id else None
    throttle = packet.get("initial_throttle")
    io.need(packet.get("state") == "accepted" and packet.get("schema") == SCHEMA
            and packet.get("root") == str(root) and packet.get("stage") == stage
            and packet.get("parent_array_id") == parent_id and packet.get("dependency") == dep
            and packet.get("parent_submission_sha256") == parent_sha
            and packet.get("approval_sha256") == approval_sha
            and packet.get("manifest_sha256") == io.sha(HERE/"SHA256SUMS.txt")
            and type(throttle) is int and 1 <= throttle <= MAX_LANES
            and packet.get("array") == f"0-{CASES-1}%{throttle}"
            and type(packet.get("job_id")) is str and JOB_ID.fullmatch(packet["job_id"])
            and packet["job_id"] != parent_id,
            "Inconsistent accepted grid receipt; reconcile the registry and Slurm")
    return packet


def checked_receipt(root, stage, *, wait_seconds=0):
    """Read only fully published receipts. A scheduled task may start during acknowledgement."""
    _, home = io.local_identity()
    root = validate_root(root, home)
    guard = home/"ECEN721"/GUARD
    registry, mirror = paths(root, guard, stage)
    approval_sha = io.sha(root/"approval.json")
    deadline = time.monotonic() + wait_seconds
    while True:
        if mirror.is_file():
            io.need(registry.is_file() and mirror.read_bytes() == registry.read_bytes(), "Conflicting grid receipts")
            parent_id, parent_sha = predecessor(root, guard, stage, approval_sha)
            return validate_packet(io.read(mirror), root, stage, approval_sha, parent_id, parent_sha)
        if registry.is_file():
            entry = io.read(registry)
            io.need(entry.get("root") == str(root) and entry.get("stage") == stage
                    and entry.get("approval_sha256") == approval_sha
                    and entry.get("state") in ("submitting","accepted"),
                    "Submission requires Slurm reconciliation")
        io.need(time.monotonic() < deadline, "Accepted stage receipt has not been published")
        time.sleep(0.5)


class Submitter:
    def __init__(self, core, root, runner=subprocess.run):
        self.core, self.runner, self.clock = core, runner, io.now
        self.owner, self.home = io.local_identity()
        self.root = validate_root(root, self.home)
        self.guard = self.home/"ECEN721"/GUARD
        self.commands = []

    command = io.Submitter.command

    def existing(self, stage, approval_sha, parent_id, parent_sha):
        registry, mirror = paths(self.root, self.guard, stage)
        if not registry.exists():
            io.need(not mirror.exists(), "Missing account submission registry; reconcile before submitting")
            return None
        entry = io.read(registry)
        io.need(entry.get("state") == "accepted", "Grid intent requires Slurm reconciliation")
        packet = validate_packet(entry, self.root, stage, approval_sha, parent_id, parent_sha)
        if not mirror.exists():
            # A crash after the authoritative positive acknowledgement may interrupt only this copy.
            io.atomic(mirror, packet)
        io.need(mirror.read_bytes() == registry.read_bytes(), "Conflicting grid receipt; reconcile before submitting")
        return packet

    def conflicts(self, stage_a):
        result = self.command(["squeue","--all","--local","--array","--noheader","--states=all",
                               "--user",self.owner,"--format=%i|%j|%T|%C|%u"], io.environment())
        io.need(result["returncode"] == 0 and not result["stderr"].strip(), "Could not verify first-account queue")
        allowed = set()
        if stage_a:
            master = stage_a["job_id"]
            allowed = {master, *(f"{master}_{i}" for i in range(CASES))}
        conflicts = []
        for row in io.queue(result["stdout"], self.owner):
            if row["job_id"] in allowed:
                io.need(row["name"] == JOB_NAMES["A"], "Live job differs from the accepted stage-A array")
            elif any(word in row["name"].lower() for word in ("pam4", "ti112", "sar7")):
                conflicts.append(row["job_id"])
        return conflicts

    def issue(self, stage, throttle, approval_sha, approval, parent_id, parent_sha):
        registry, mirror = paths(self.root, self.guard, stage)
        array = f"0-{CASES-1}%{throttle}"
        dependency = "afterok:" + parent_id if parent_id else None
        comment = "ti112long:" + stage + ":" + approval_sha
        argv = ["sbatch","--parsable","--array="+array,"--nodes=1","--ntasks=1","--cpus-per-task=1",
                "--mem=8G","--time=02:00:00","--partition=adademic","--qos="+QOS,"--account=all",
                "--no-requeue","--export=ALL","--job-name="+JOB_NAMES[stage],"--comment="+comment,
                "--output="+str(self.root/(stage+"-%A_%a.out")),"--error="+str(self.root/(stage+"-%A_%a.err"))]
        if dependency:
            argv.extend(["--dependency="+dependency, "--kill-on-invalid-dep=yes"])
        argv.append(str(HERE/"grid.sbatch"))
        env = dict(io.environment(), PAM4_GRID_PACKAGE=str(HERE), PAM4_GRID_ROOT=str(self.root), PAM4_GRID_STAGE=stage)
        packet = dict(schema=SCHEMA, state="submitting", root=str(self.root), stage=stage, array=array,
                      initial_throttle=throttle, dependency=dependency, parent_array_id=parent_id,
                      parent_submission_sha256=parent_sha, approval_sha256=approval_sha,
                      manifest_sha256=approval["manifest_sha256"], intent_utc=self.clock(), comment=comment, argv=argv)
        io.need(not mirror.exists() and not registry.exists(), "Existing intent requires Slurm reconciliation")
        io.need(io.sha(self.root/"approval.json") == approval_sha, "Approval changed before submission")
        io.atomic(registry, packet)
        try:
            reply = self.command(argv, env)
            match = ACK.fullmatch(reply["stdout"])
            io.need(reply["returncode"] == 0 and not reply["stderr"].strip() and match and match[1] != parent_id,
                    "Ambiguous Slurm acknowledgement; reconcile by the recorded comment")
        except Exception as error:
            packet.update(state="ambiguous", detail=str(error), command=self.commands[-1])
            io.atomic(registry, packet)
            raise
        packet.update(state="accepted", job_id=match[1], accepted_utc=self.clock(), command=reply)
        io.atomic(registry, packet)
        io.atomic(mirror, packet)
        return packet

    def submit(self, throttle=MAX_LANES):
        io.need(type(throttle) is int and 1 <= throttle <= MAX_LANES, "Throttle must be 1 through 6")
        with publication_lock(self.guard):
            approval_sha = io.sha(self.root/"approval.json")
            approval = self.core.verify_approval(self.root, deep=True)
            io.need(approval["approved"] is True and approval["root"] == str(self.root)
                    and approval["first_account_fingerprint"] == sha256(str(self.home).encode()).hexdigest()
                    and approval["manifest_sha256"] == io.sha(HERE/"SHA256SUMS.txt")
                    and approval["max_concurrent_cpus"] == MAX_LANES and approval["stages"] == {"A":CASES,"B":CASES},
                    "Wrong grid admission binding")
            jobs = {}
            new_stages = []
            for stage in STAGES:
                parent_id, parent_sha = predecessor(self.root, self.guard, stage, approval_sha)
                admitted = self.existing(stage, approval_sha, parent_id, parent_sha)
                if not admitted:
                    if stage == "A":
                        io.need(not any(p.exists() for p in paths(self.root,self.guard,"B")),
                                "Orphan stage-B record requires Slurm reconciliation")
                    blocked = self.conflicts(jobs.get("A"))
                    if blocked:
                        return dict(status="deferred_existing_project", existing_project_jobs=blocked,
                                    jobs={s:item["job_id"] for s,item in jobs.items()})
                    admitted = self.issue(stage, throttle, approval_sha, approval, parent_id, parent_sha)
                    new_stages.append(stage)
                jobs[stage] = admitted
            return dict(status="accepted" if new_stages else "already_accepted",
                        jobs={s:item["job_id"] for s,item in jobs.items()}, dependency=jobs["B"]["dependency"],
                        initial_throttles={s:item["initial_throttle"] for s,item in jobs.items()}, cases=2*CASES)


if __name__ == "__main__":
    import grid_run
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, required=True)
    cli.add_argument("--max-parallel", type=int, choices=range(1,MAX_LANES+1), default=MAX_LANES)
    args = cli.parse_args()
    print(json.dumps(Submitter(grid_run,args.root).submit(args.max_parallel), sort_keys=True))

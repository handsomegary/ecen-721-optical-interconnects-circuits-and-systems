"""Submit the two sampler-balance arrays on the proven second Olympus account."""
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
PREFIX = "pam4_ti112_sampler_balance_tt_"
SCHEMA = "ti112_sampler_balance_submission_20261127"
GUARD = ".ti112_sampler_balance_20261127"
STAGES = ("A", "B")
CASES = 108
MAX_LANES = 6
QOS = "olympus-academic"
JOB_NAMES = {stage: "pam4-ti112-balance-" + stage.lower() for stage in STAGES}
JOB_ID = re.compile(r"[1-9][0-9]*")
ACK = re.compile(r"([1-9][0-9]*)(?:;[A-Za-z0-9_.-]+)?\n?")


GRID_SOURCE_PACKAGE = Path(os.environ.get("PAM4_GRID1_PACKAGE", HERE.parent/"PAM4_TI112_LONG_TT_20261127")).resolve(strict=True)
GRID_SUBMIT_SHA = "ccc9978721a792cdf5c91dac94f0593179108c61aafab1db0a3b74b5233e5a77"
FIRST_HOME_SHA = "c2f42cabbc4f000e322c8b575bc377b942cf46936776011a929b14f86faeaa4a"
SECOND_APPROVAL_SHA = "23f321a709d417b4a843c16edec1e4c94a4f596742c44d26a752b435b5343c41"
PROOF_RUN = "pam4_sar7_b0_balanced_tt_20261121.dhrAO6"


def shared_queue_tools():
    source = GRID_SOURCE_PACKAGE/"grid_submit.py"
    if sha256(source.read_bytes()).hexdigest() != GRID_SUBMIT_SHA:
        raise ValueError("Unexpected verified scheduler source")
    spec = importlib.util.spec_from_file_location("_balance_grid_io", source)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    return helper


base = shared_queue_tools()
io = base.io
publication_lock = base.publication_lock
paths = base.paths


def second_account(owner, home):
    """Use the original second-account SAR7 approval to bind the effective identity."""
    io.need(io.local_identity() == (owner, home), "Unexpected effective identity")
    home_fingerprint = sha256(str(home).encode("utf-8")).hexdigest()
    io.need(home_fingerprint != FIRST_HOME_SHA, "First account cannot execute the sampler balance study")
    historical_root = home/"ecen720_28nm"/"runs"/PROOF_RUN
    proof = Path(os.environ.get("PAM4_SECOND_ACCOUNT_PROOF", historical_root/"approval.json")).expanduser()
    proof = proof.resolve(strict=True)
    io.need(proof.is_relative_to(home) and io.sha(proof) == SECOND_APPROVAL_SHA,
            "Missing or changed original second-account SAR7 approval")
    binding = io.read(proof)
    io.need(binding.get("schema") == "sar7_b0_balanced_tt_20261121" and binding.get("approved") is True
            and binding.get("root") == str(historical_root)
            and binding.get("second_account_fingerprint") == home_fingerprint
            and binding.get("source_account_fingerprint") == FIRST_HOME_SHA,
            "Historical SAR7 approval does not bind this second account")
    package_keys = ("PAM4_TI112_PACKAGE", "PAM4_HOLD_PACKAGE", "PAM4_LOAD_PACKAGE", "PAM4_DRIVE_PACKAGE",
                    "PAM4_SAR7_NEAR_PACKAGE", "PAM4_SAR7_POOL_PACKAGE", "PAM4_SAR7_TRANSFER_PACKAGE",
                    "PAM4_SAR7_FINE_PACKAGE", "PAM4_SAR7_THREE_DAY_PACKAGE", "PAM4_C0_R5_ORIGINAL")
    sources = (Path(os.environ[key]).expanduser() for key in package_keys if key in os.environ)
    for source in (HERE, GRID_SOURCE_PACKAGE, *sources):
        io.need(source.resolve(strict=True).is_relative_to(home),
                "Stage the sampler and its source packages under the second account")
    return home_fingerprint


def validate_root(root, home):
    root = Path(root).absolute()
    io.need(root == root.resolve(strict=True) and root.is_dir() and root.name.startswith(PREFIX)
            and root.parent == home/"ecen720_28nm"/"runs", "Expected a dedicated second-account sampler run root")
    return root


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
    owner, home = io.local_identity()
    second_account(owner, home)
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
        self.fingerprint = second_account(self.owner, self.home)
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
        io.need(result["returncode"] == 0 and not result["stderr"].strip(), "Could not verify second-account queue")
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
        comment = "ti112balance:" + stage + ":" + approval_sha
        argv = ["sbatch","--parsable","--array="+array,"--nodes=1","--ntasks=1","--cpus-per-task=1",
                "--mem=8G","--time=02:00:00","--partition=adademic","--qos="+QOS,"--account=all",
                "--no-requeue","--export=ALL","--job-name="+JOB_NAMES[stage],"--comment="+comment,
                "--output="+str(self.root/(stage+"-%A_%a.out")),"--error="+str(self.root/(stage+"-%A_%a.err"))]
        if dependency:
            argv.extend(["--dependency="+dependency, "--kill-on-invalid-dep=yes"])
        argv.append(str(HERE/"skew.sbatch"))
        env = dict(io.environment(), PAM4_SKEW_PACKAGE=str(HERE), PAM4_SKEW_ROOT=str(self.root), PAM4_SKEW_STAGE=stage)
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
                    and approval["second_account_fingerprint"] == self.fingerprint
                    and approval["second_account_proof_sha256"] == SECOND_APPROVAL_SHA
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
    import skew_run
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, required=True)
    cli.add_argument("--max-parallel", type=int, choices=range(1,MAX_LANES+1), default=MAX_LANES)
    args = cli.parse_args()
    print(json.dumps(Submitter(skew_run,args.root).submit(args.max_parallel), sort_keys=True))

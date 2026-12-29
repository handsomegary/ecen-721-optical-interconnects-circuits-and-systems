"""Publish one independent 72-element TT array on the second Olympus account."""
import argparse
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import time


HERE = Path(__file__).resolve().parent
PREFIX = "pam4_ti112_primary_track_tt_"
SCHEMA = "ti112_primary_track_submission_20261128"
REGISTRY = "primary-track-submission-20261128.json"
CASES = 72
MAX_LANES = 6


def load_predecessor():
    package = Path(os.environ.get("PAM4_DEGEN_PACKAGE", HERE.parent / "PAM4_TI112_DRIVE_DEGEN_TT_20261128"))
    source = package.resolve(strict=True) / "drive_degen_submit.py"
    if sha256(source.read_bytes()).hexdigest() != "5991a5457d71d2f89dbcc68854dc742b977a61a72ed5877c258e7264844c127c":
        raise ValueError("Changed drive/degeneration account or queue helper")
    spec = importlib.util.spec_from_file_location("_primary_track_degen_submit", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


predecessor = load_predecessor()
sampler = predecessor.sampler
io = predecessor.io
SECOND_APPROVAL_SHA = predecessor.SECOND_APPROVAL_SHA


def second_account(owner, home):
    fingerprint = predecessor.second_account(owner, home)
    io.need(HERE.is_relative_to(home), "Stage the primary tracking package under the second account")
    return fingerprint


def validate_root(root, home):
    root = Path(root).absolute()
    io.need(root == root.resolve(strict=True) and root.is_dir() and root.name.startswith(PREFIX)
            and root.parent == home/"ecen720_28nm"/"runs", "Expected a dedicated second-account primary tracking run")
    return root


def receipt_paths(root, guard):
    registry, mirror = guard/REGISTRY, root/"submission.json"
    io.need(all(p.resolve() == p and not p.is_symlink() for p in (registry, mirror)), "Redirected submission receipt")
    return registry, mirror


def accepted(packet, root, approval_sha):
    throttle = packet.get("initial_throttle")
    io.need(packet.get("schema") == SCHEMA and packet.get("state") == "accepted"
            and packet.get("root") == str(root) and packet.get("approval_sha256") == approval_sha
            and packet.get("manifest_sha256") == io.sha(HERE/"SHA256SUMS.txt")
            and packet.get("dependency") is None and type(throttle) is int and 1 <= throttle <= MAX_LANES
            and packet.get("array") == f"0-{CASES-1}%{throttle}"
            and isinstance(packet.get("job_id"), str) and sampler.JOB_ID.fullmatch(packet["job_id"]),
            "Inconsistent accepted array; reconcile the registry with Slurm")
    return packet


def checked_receipt(root, *, wait_seconds=0):
    owner, home = io.local_identity()
    second_account(owner, home)
    root = validate_root(root, home)
    registry, mirror = receipt_paths(root, home/"ECEN721"/sampler.GUARD)
    approval_sha = io.sha(root/"approval.json")
    deadline = time.monotonic() + wait_seconds
    while True:
        if mirror.is_file():
            io.need(registry.is_file() and registry.read_bytes() == mirror.read_bytes(), "Conflicting submission receipts")
            return accepted(io.read(mirror), root, approval_sha)
        if registry.is_file():
            entry = io.read(registry)
            io.need(entry.get("root") == str(root) and entry.get("approval_sha256") == approval_sha
                    and entry.get("state") in ("submitting", "accepted"), "Submission requires Slurm reconciliation")
        io.need(time.monotonic() < deadline, "Accepted receipt has not been published")
        time.sleep(0.5)


class Submitter:
    command = io.Submitter.command

    def __init__(self, core, root, runner=subprocess.run):
        self.core, self.runner, self.clock = core, runner, io.now
        self.owner, self.home = io.local_identity()
        self.fingerprint = second_account(self.owner, self.home)
        self.root = validate_root(root, self.home)
        # Serialize the active-PAM4 check with the existing sampler publisher.
        self.guard = self.home/"ECEN721"/sampler.GUARD
        self.commands = []

    def submit(self, throttle=MAX_LANES):
        io.need(type(throttle) is int and 1 <= throttle <= MAX_LANES, "Throttle must be 1 through 6")
        with sampler.publication_lock(self.guard):
            approval_sha = io.sha(self.root/"approval.json")
            approval = self.core.verify_approval(self.root, deep=True)
            io.need(approval["approved"] is True and approval["root"] == str(self.root)
                    and approval["second_account_fingerprint"] == self.fingerprint
                    and approval["second_account_proof_sha256"] == SECOND_APPROVAL_SHA
                    and approval["cases"] == CASES and approval["max_concurrent_cpus"] == MAX_LANES
                    and approval["manifest_sha256"] == io.sha(HERE/"SHA256SUMS.txt"), "Wrong array admission binding")
            registry, mirror = receipt_paths(self.root, self.guard)
            if registry.exists():
                packet = accepted(io.read(registry), self.root, approval_sha)
                if not mirror.exists():
                    io.atomic(mirror, packet)
                io.need(registry.read_bytes() == mirror.read_bytes(), "Conflicting accepted receipts")
                return self.result("already_accepted", packet)
            io.need(not mirror.exists(), "Missing authoritative account registry; reconcile with Slurm")
            conflicts = sampler.Submitter.conflicts(self, None)
            if conflicts:
                return dict(status="deferred_existing_project", existing_project_jobs=conflicts)
            return self.issue(throttle, approval_sha, approval, registry, mirror)

    @staticmethod
    def result(status, packet):
        return dict(status=status, job_id=packet["job_id"], array=packet["array"],
                    initial_throttle=packet["initial_throttle"], dependency=None, cases=CASES)

    def issue(self, throttle, approval_sha, approval, registry, mirror):
        array = f"0-{CASES-1}%{throttle}"
        comment = "ti112primary:" + approval_sha
        argv = ["sbatch", "--parsable", "--array="+array, "--nodes=1", "--ntasks=1", "--cpus-per-task=1",
                "--mem=8G", "--time=02:00:00", "--partition=adademic", "--qos=olympus-academic",
                "--account=all", "--no-requeue", "--export=ALL", "--job-name=pam4-ti112-primary",
                "--comment="+comment, "--output="+str(self.root/"primary-%A_%a.out"),
                "--error="+str(self.root/"primary-%A_%a.err"), str(HERE/"primary.sbatch")]
        env = dict(io.environment(), PAM4_PRIMARY_PACKAGE=str(HERE), PAM4_PRIMARY_ROOT=str(self.root))
        packet = dict(schema=SCHEMA, state="submitting", root=str(self.root), array=array, initial_throttle=throttle,
                      dependency=None, approval_sha256=approval_sha, manifest_sha256=approval["manifest_sha256"],
                      intent_utc=self.clock(), comment=comment, argv=argv)
        io.need(io.sha(self.root/"approval.json") == approval_sha, "Approval changed before submission")
        io.need(not registry.exists() and not mirror.exists(), "Receipts appeared before dispatch")
        io.atomic(registry, packet)
        try:
            reply = self.command(argv, env)
            match = sampler.ACK.fullmatch(reply["stdout"])
            io.need(reply["returncode"] == 0 and not reply["stderr"].strip() and match,
                    "Ambiguous Slurm reply; reconcile using the recorded comment")
        except Exception as exc:
            packet.update(state="ambiguous", detail=str(exc), command=self.commands[-1])
            io.atomic(registry, packet)
            raise
        packet.update(state="accepted", job_id=match[1], accepted_utc=self.clock(), command=reply)
        io.atomic(registry, packet)
        io.atomic(mirror, packet)
        return self.result("accepted", packet)


if __name__ == "__main__":
    import primary_run
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, required=True)
    cli.add_argument("--max-parallel", type=int, choices=range(1, MAX_LANES+1), default=MAX_LANES)
    args = cli.parse_args()
    print(json.dumps(Submitter(primary_run, args.root).submit(args.max_parallel), sort_keys=True))

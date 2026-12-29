"""Queue the finite CML load diagnostic after the first account's hold array."""

import argparse
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess


HERE = Path(__file__).resolve().parent
PREFIX = "pam4_ti112_cml_load_tt_"
PARENT_ARRAY = "789270"
PARENT_RUN = "pam4_ti112_hold_memory_tt_20261126.McLXLZ"
PARENT_MANIFEST_SHA = "1708d1bb99d21cf621a1d2903c328ff2256f54708779d53c13a3e9fab3cc5274"
ANCESTOR_ARRAY = "788760"
ANCESTOR_APPROVAL_SHA = "7d3d9496aacafe09e9050ca58f265997cfbd2d9cd9f3cd89904c00047678716f"
REPORTED_APPROVAL_PREFIX = "decad633"
REPORTED_APPROVAL_SUFFIX = "51dc"
DEPENDENCY = "afterok:" + PARENT_ARRAY
QOS = "olympus-academic"
MAX_LANES = 3
CASES = 3
SCHEMA = "ti112_cml_load_submit_20261126"


def load_scheduler_io():
    near = Path(os.environ.get("PAM4_SAR7_NEAR_PACKAGE", HERE.parent/"PAM4_SAR7_NEAR_PASS_FULL_TT_20261121"))
    source = near.resolve(strict=True)/"near_submit.py"
    if sha256(source.read_bytes()).hexdigest() != "18437c21e0213d03ff0c68c1e67f2c17634d4134a8b25a887bc6c797fc41539a":
        raise ValueError("Changed scheduler helper")
    spec = importlib.util.spec_from_file_location("_load_scheduler_io", source)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    return helper


io = load_scheduler_io()


def verified_hold_approval(root):
    from load_case import hold
    io.need(io.sha(hold.HERE/"SHA256SUMS.txt") == PARENT_MANIFEST_SHA, "Unexpected hold verifier")
    return hold.verify_approval(root)


def parent_admission():
    """Resolve both full parent digests from the original first-account admission."""
    _, home = io.local_identity()
    root = home/"ecen720_28nm"/"runs"/PARENT_RUN
    declared = Path(os.environ.get("PAM4_HOLD_ROOT", root)).expanduser().resolve(strict=True)
    io.need(root == declared == root.resolve(strict=True), "Wrong hold predecessor run")
    approval_path = root/"approval.json"
    io.need(approval_path.resolve(strict=True) == approval_path, "Redirected predecessor approval")
    actual_sha = io.sha(approval_path)
    # Only these two fragments were present in the 22:57 notice. The sealed
    # hold verifier reconstructs every field; both receipts attest the full SHA.
    io.need(actual_sha.startswith(REPORTED_APPROVAL_PREFIX) and actual_sha.endswith(REPORTED_APPROVAL_SUFFIX),
            "Changed predecessor approval")
    approval = verified_hold_approval(root)
    io.need(approval == io.read(approval_path) and io.sha(approval_path) == actual_sha
            and approval["approved"] is True and approval["root"] == str(root)
            and approval["first_account_fingerprint"] == sha256(str(home).encode()).hexdigest()
            and approval["manifest_sha256"] == PARENT_MANIFEST_SHA
            and approval["parent_array_id"] == ANCESTOR_ARRAY
            and approval["parent_approval_sha256"] == ANCESTOR_APPROVAL_SHA
            and approval["dependency"] == "afterok:"+ANCESTOR_ARRAY, "Wrong CML ancestry or hold approval")
    receipt = root/"submission.json"
    registry = home/"ECEN721"/".ti112_hold_memory_788760_20261126"/"submission.json"
    io.need(receipt.resolve(strict=True) == receipt and registry.resolve(strict=True) == registry,
            "Redirected predecessor receipt")
    raw = receipt.read_bytes()
    io.need(raw == registry.read_bytes(), "Predecessor admission requires reconciliation")
    packet = json.loads(raw)
    io.need(packet["schema"] == "ti112_hold_memory_submit_20261126" and packet["state"] == "accepted"
            and packet["root"] == str(root) and packet["job_id"] == PARENT_ARRAY
            and packet["array"] == "0-5%6" and packet["initial_throttle"] == 6
            and packet["parent_array_id"] == ANCESTOR_ARRAY and packet["dependency"] == approval["dependency"]
            and packet["parent_submission_sha256"] == approval["parent_submission_sha256"]
            and packet["approval_sha256"] == actual_sha and packet["manifest_sha256"] == PARENT_MANIFEST_SHA,
            "Unexpected predecessor array, root or binding")
    return root, sha256(raw).hexdigest(), actual_sha


class Submitter:
    def __init__(self, core, root, runner=subprocess.run, identity=io.local_identity):
        self.core, self.runner, self.clock = core, runner, io.now
        self.owner, self.home = identity()
        self.root = Path(root).resolve(strict=True)
        io.need(self.root.parent == self.home/"ecen720_28nm"/"runs" and self.root.is_dir()
                and self.root.name.startswith(PREFIX), "Use a dedicated first-account load-diagnostic run root")
        self.guard = self.home/"ECEN721"/".ti112_cml_load_789270_20261126"
        self.registry = self.guard/"submission.json"
        self.receipt = self.root/"submission.json"
        self.commands = []

    command = io.Submitter.command

    def save(self, packet):
        packet["commands"] = self.commands
        io.atomic(self.registry, packet)
        io.atomic(self.receipt, packet)

    def conflicting_jobs(self):
        reply = self.command(["squeue", "--all", "--local", "--array", "--noheader", "--states=all",
                              "--user", self.owner, "--format=%i|%j|%T|%C|%u"], io.environment())
        io.need(reply["returncode"] == 0 and not reply["stderr"].strip(), "Could not verify first-account queue")
        conflicts = []
        ancestry = {
            job_id: name for master, n, name in [(ANCESTOR_ARRAY, 18, "pam4-ti112-fix"),
                                                  (PARENT_ARRAY, 6, "pam4-ti112-hold")]
            for job_id in (master, *(f"{master}_{i}" for i in range(n)))
        }
        for row in io.queue(reply["stdout"], self.owner):
            if row["job_id"] in ancestry:
                io.need(row["name"] == ancestry[row["job_id"]], "Queue row differs from the accepted predecessor")
                continue
            if any(label in row["name"].lower() for label in ("pam4", "ti112", "sar7")):
                conflicts.append(row["job_id"])
        return conflicts

    def submit(self, throttle=MAX_LANES):
        io.need(type(throttle) is int and 1 <= throttle <= MAX_LANES, "Throttle must be 1 through 3")
        with io.locked(self.guard):
            approval_sha = io.sha(self.root/"approval.json")
            if self.registry.exists() or self.receipt.exists():
                if self.registry.is_file() and self.receipt.is_file():
                    prior = io.read(self.registry)
                    if (prior == io.read(self.receipt) and prior.get("schema") == SCHEMA
                            and prior.get("state") == "accepted" and prior.get("root") == str(self.root)
                            and prior.get("dependency") == DEPENDENCY and prior.get("approval_sha256") == approval_sha
                            and re.fullmatch(r"[1-9][0-9]*", str(prior.get("job_id")))):
                        return dict(status="already_accepted", job_id=prior["job_id"])
                raise ValueError("Existing submission intent requires Slurm receipt reconciliation")
            parent_root, parent_sha, parent_approval_sha = parent_admission()
            approval = self.core.verify_approval(self.root)
            io.need(approval["approved"] is True and approval["root"] == str(self.root)
                    and approval["parent_array_id"] == PARENT_ARRAY and approval["parent_root"] == str(parent_root)
                    and approval["parent_approval_sha256"] == parent_approval_sha
                    and approval["parent_submission_sha256"] == parent_sha
                    and approval["first_account_fingerprint"] == sha256(str(self.home).encode()).hexdigest()
                    and approval["manifest_sha256"] == io.sha(HERE/"SHA256SUMS.txt")
                    and approval["max_concurrent_cpus"] == MAX_LANES, "Wrong diagnostic admission binding")
            conflicts = self.conflicting_jobs()
            if conflicts:
                return dict(status="deferred_existing_project", existing_project_jobs=conflicts)
            io.need(io.sha(self.root/"approval.json") == approval_sha, "Approval changed before submission")
            env = dict(io.environment(), PAM4_LOAD_PACKAGE=str(HERE), PAM4_LOAD_ROOT=str(self.root),
                       PAM4_HOLD_ROOT=str(parent_root))
            array = f"0-{CASES-1}%{throttle}"
            argv = ["sbatch", "--parsable", "--array="+array, "--dependency="+DEPENDENCY,
                    "--kill-on-invalid-dep=yes", "--nodes=1", "--ntasks=1", "--cpus-per-task=1", "--mem=8G",
                    "--time=02:00:00", "--partition=adademic", "--qos="+QOS, "--account=all",
                    "--export=ALL", "--no-requeue", "--job-name=pam4-ti112-load", "--comment=ti112load:"+approval_sha,
                    "--output="+str(self.root/"load-%A_%a.out"), "--error="+str(self.root/"load-%A_%a.err"),
                    str(HERE/"load.sbatch")]
            packet = dict(schema=SCHEMA, state="submitting", root=str(self.root), array=array, initial_throttle=throttle,
                          dependency=DEPENDENCY, parent_array_id=PARENT_ARRAY, parent_submission_sha256=parent_sha,
                          approval_sha256=approval_sha, manifest_sha256=approval["manifest_sha256"], intent_utc=self.clock())
            self.save(packet)
            try:
                reply = self.command(argv, env)
                match = re.fullmatch(r"([1-9][0-9]*)(?:;[A-Za-z0-9_.-]+)?\n?", reply["stdout"])
                io.need(reply["returncode"] == 0 and not reply["stderr"].strip() and match,
                        "Ambiguous Slurm acknowledgement")
            except Exception as exc:
                packet.update(state="ambiguous", detail=str(exc))
                self.save(packet)
                raise
            packet.update(state="accepted", job_id=match[1], accepted_utc=self.clock())
            self.save(packet)
            return dict(status="accepted", job_id=match[1], cases=CASES, lanes=throttle, dependency=DEPENDENCY)


if __name__ == "__main__":
    import load_run
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, required=True)
    cli.add_argument("--max-parallel", type=int, choices=range(1, MAX_LANES+1), default=MAX_LANES)
    args = cli.parse_args()
    print(json.dumps(Submitter(load_run, args.root).submit(args.max_parallel), sort_keys=True))

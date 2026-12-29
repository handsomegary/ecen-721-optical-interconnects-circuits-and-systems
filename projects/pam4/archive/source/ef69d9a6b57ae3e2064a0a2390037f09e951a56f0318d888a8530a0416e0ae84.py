"""Submit the bounded rank-two front-end experiment once on its approved account."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess

HERE = Path(__file__).resolve().parent
PREFIX = "pam4_ti112_frontend_fix_tt_"
QOS = "olympus-academic"
LANES = 6
CASES = 18


def need(condition, text):
    if not condition:
        raise ValueError(text)


def load_scheduler_io():
    package = Path(os.environ.get("PAM4_SAR7_NEAR_PACKAGE",
                                  HERE.parent / "PAM4_SAR7_NEAR_PASS_FULL_TT_20261121"))
    source = package.resolve(strict=True) / "near_submit.py"
    pin = hashlib.sha256(source.read_bytes()).hexdigest()
    need(pin == "18437c21e0213d03ff0c68c1e67f2c17634d4134a8b25a887bc6c797fc41539a",
         "Unexpected scheduler I/O library")
    spec = importlib.util.spec_from_file_location("_ti112_scheduler_io", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


io = load_scheduler_io()


class Submitter:
    def __init__(self, core, root, runner=subprocess.run, identity=io.local_identity):
        self.core, self.runner, self.clock = core, runner, io.now
        self.owner, home = identity()
        self.home = Path(home).resolve(strict=True)
        self.root = Path(root).resolve(strict=True)
        need(self.root.parent == self.home / "ecen720_28nm" / "runs" and self.root.name.startswith(PREFIX),
             "Use a dedicated first-account integration root")
        self.guard = self.home / "ECEN721" / ".ti112_frontend_fix_20261126"
        self.registry, self.receipt = self.guard / "submission.json", self.root / "submission.json"
        self.commands = []

    command = io.Submitter.command

    def capacity(self, requested):
        reply = self.command(["squeue", "--all", "--local", "--array", "--noheader", "--states=all",
                              "--user", self.owner, "--format=%i|%j|%T|%C|%u|%q|%r"], io.environment())
        need(reply["returncode"] == 0 and not reply["stderr"].strip(), "Could not query account queue")
        lines, reasons = [], {}
        for line in reply["stdout"].splitlines():
            row = [part.strip() for part in line.split("|")]
            need(len(row) == 7 and row[5], "Missing queue identity or QoS")
            reasons[row[0]] = row[6]
            lines.append("|".join(row[:5]))
        live = io.queue("\n".join(lines), self.owner)
        existing = [row["job_id"] for row in live if any(label in row["name"].lower()
                                                         for label in ("sar7", "ti112"))]
        # Reserve capacity for current/ready work. A serial chain waiting on dependencies
        # needs its largest task's allocation without adding every future task to the total.
        active, waiting = 0, 0
        for row in live:
            if row['state'] == 'PENDING' and reasons[row['job_id']] == 'Dependency':
                waiting = max(waiting, row['cpus'])
            elif row['state'] != 'PENDING' or reasons[row['job_id']] != 'DependencyNeverSatisfied':
                active += row['cpus']
        reserved = max(active, waiting)
        lanes = max(0, min(requested, LANES-reserved))
        if existing or not lanes:
            return 0, dict(status="deferred_capacity", existing_project_jobs=existing, reserved_cpus=reserved)
        return lanes, None

    def save(self, packet):
        packet["commands"] = self.commands
        io.atomic(self.registry, packet)
        io.atomic(self.receipt, packet)

    def submit(self, max_parallel=LANES):
        need(type(max_parallel) is int and 1 <= max_parallel <= LANES, "Parallel limit must be 1 through 6")
        with io.locked(self.guard):
            pin = io.sha(self.root / "approval.json")
            if self.registry.exists() or self.receipt.exists():
                if self.registry.is_file() and self.receipt.is_file():
                    prior = io.read(self.registry)
                    if (prior == io.read(self.receipt) and prior.get("approval_sha256") == pin
                            and prior.get("root") == str(self.root) and prior.get("state") == "accepted"):
                        return dict(status="already_accepted", job_id=prior["job_id"])
                raise ValueError("Existing submission intent requires Slurm receipt reconciliation")
            approval = self.core.verify_approval(self.root)
            need(approval["approved"] is True and approval["root"] == str(self.root)
                 and approval["max_concurrent_cpus"] == LANES
                 and approval["first_account_fingerprint"] == hashlib.sha256(str(self.home).encode()).hexdigest()
                 and approval["manifest_sha256"] == io.sha(HERE / "SHA256SUMS.txt")
                 and set(approval["portable_sha256"]) == {str(i) for i in range(CASES)}
                 and len(set(approval["portable_sha256"].values())) == CASES, "Unexpected account or case matrix")
            lanes, deferred = self.capacity(max_parallel)
            if deferred:
                return deferred
            need(io.sha(self.root / "approval.json") == pin, "Approval changed before admission")
            env = dict(io.environment(), PAM4_TI112_PACKAGE=str(HERE), PAM4_TI112_ROOT=str(self.root))
            array = f"0-{CASES-1}%{lanes}"
            argv = ["sbatch", "--parsable", "--array="+array, "--nodes=1", "--ntasks=1", "--cpus-per-task=1",
                    "--mem=8G", "--time=02:00:00", "--partition=adademic", "--qos="+QOS, "--account=all",
                    "--export=ALL", "--no-requeue",
                    "--job-name=pam4-ti112-fix", "--comment=ti112:"+pin,
                    "--output="+str(self.root/"frontend-%A_%a.out"), "--error="+str(self.root/"frontend-%A_%a.err"),
                    str(HERE/"ti.sbatch")]
            packet = dict(schema="ti112_frontend_fix_submit_v1", root=str(self.root), array=array, initial_throttle=lanes,
                          state="submitting", approval_sha256=pin, manifest_sha256=approval["manifest_sha256"],
                          intent_utc=self.clock())
            self.save(packet)
            try:
                response = self.command(argv, env)
                match = re.fullmatch(r"([1-9][0-9]*)(?:;[A-Za-z0-9_.-]+)?\n?", response["stdout"])
                need(response["returncode"] == 0 and not response["stderr"].strip() and match,
                     "Ambiguous sbatch acknowledgement")
            except Exception as error:
                packet.update(state="ambiguous", detail=str(error))
                self.save(packet)
                raise
            packet.update(state="accepted", job_id=match[1], accepted_utc=self.clock())
            self.save(packet)
            return dict(status="accepted", job_id=match[1], cases=CASES, lanes=lanes)


if __name__ == "__main__":
    import ti_run
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, required=True)
    cli.add_argument("--max-parallel", type=int, choices=range(1, LANES+1), default=LANES)
    args = cli.parse_args()
    print(json.dumps(Submitter(ti_run, args.root).submit(args.max_parallel), sort_keys=True))

"""Submit the 72-case CML input isolation TT array on the first Olympus account."""
import argparse
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import time


HERE = Path(__file__).resolve().parent
PREFIX = "pam4_ti112_cml_input_iso_tt_"
SCHEMA = "ti112_cml_input_iso_submission_20261129"
REGISTRY = "cml-input-iso-submission-20261129.json"
CASES = 72
MAX_LANES = 6
PREDECESSOR = "796891"
CONTROL_ARRAY = "794080"
FIRST_ADMISSION = "3a1eaa26c74c298152557b5bc3e42f6bfc21aca20ae8629cface63a75f10a0ab"


def load_grid_submitter():
    package = Path(os.environ.get("PAM4_GRID_PACKAGE", HERE.parent/"PAM4_TI112_LONG_TT_20261127"))
    source = package.resolve(strict=True)/"grid_submit.py"
    if sha256(source.read_bytes()).hexdigest() != "ccc9978721a792cdf5c91dac94f0593179108c61aafab1db0a3b74b5233e5a77":
        raise ValueError("Changed first-account grid publisher")
    spec = importlib.util.spec_from_file_location("_iso_grid_submit", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


grid = load_grid_submitter()
io = grid.io


def first_account(owner, home):
    from iso_case import parent

    io.need(parent.FIRST_ADMISSION == FIRST_ADMISSION, "Unexpected first-account admission source")
    io.need(HERE.is_relative_to(home), "Stage the CML input isolation package under the first account")
    return parent.first_account(owner, home)


def validate_root(root, home):
    root = Path(root).absolute()
    io.need(root == root.resolve(strict=True) and root.is_dir() and root.name.startswith(PREFIX)
            and root.parent == home/"ecen720_28nm"/"runs", "Expected a dedicated first-account CML input isolation run")
    return root


def receipt_paths(root, guard):
    registry, mirror = guard/REGISTRY, root/"submission.json"
    io.need(all(p.resolve() == p and not p.is_symlink() for p in (registry, mirror)), "Redirected submission receipt")
    return registry, mirror


def accepted(packet, root, approval_sha):
    throttle = packet.get("initial_throttle")
    dependency = packet.get("dependency")
    argv = packet.get("argv", [])
    dependency_flags = [word for word in argv if word.startswith(("--dependency", "--kill-on-invalid-dep"))]
    expected_flags = ["--dependency=afterok:" + PREDECESSOR, "--kill-on-invalid-dep=yes"] if dependency else []
    io.need(packet.get("schema") == SCHEMA and packet.get("state") == "accepted"
            and packet.get("root") == str(root) and packet.get("approval_sha256") == approval_sha
            and packet.get("manifest_sha256") == io.sha(HERE/"SHA256SUMS.txt")
            and dependency in (None, "afterok:" + PREDECESSOR) and dependency_flags == expected_flags
            and type(throttle) is int and 1 <= throttle <= MAX_LANES
            and packet.get("array") == f"0-{CASES-1}%{throttle}"
            and isinstance(packet.get("job_id"), str) and grid.JOB_ID.fullmatch(packet["job_id"])
            and packet["job_id"] not in (PREDECESSOR, CONTROL_ARRAY),
            "Inconsistent accepted array; reconcile the registry with Slurm")
    return packet


def checked_receipt(root, *, wait_seconds=0):
    owner, home = io.local_identity()
    first_account(owner, home)
    root = validate_root(root, home)
    registry, mirror = receipt_paths(root, home/"ECEN721"/grid.GUARD)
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
        self.fingerprint = first_account(self.owner, self.home)
        self.root = validate_root(root, self.home)
        # Serialize the active-PAM4 check with the existing first-account grid publisher.
        self.guard = self.home/"ECEN721"/grid.GUARD
        self.commands = []

    def submit(self, throttle=MAX_LANES, afterok=None):
        io.need(type(throttle) is int and 1 <= throttle <= MAX_LANES, "Throttle must be 1 through 6")
        io.need(afterok in (None, PREDECESSOR), "Only completed differential-shunt array 796891 is an admitted predecessor")
        with grid.publication_lock(self.guard):
            approval_sha = io.sha(self.root/"approval.json")
            approval = self.core.verify_approval(self.root, deep=True)
            io.need(approval["approved"] is True and approval["root"] == str(self.root)
                    and approval["first_account_fingerprint"] == self.fingerprint
                    and approval["first_account_admission_sha256"] == FIRST_ADMISSION
                    and approval["cases"] == CASES
                    and approval["max_concurrent_cpus"] == MAX_LANES
                    and approval["manifest_sha256"] == io.sha(HERE/"SHA256SUMS.txt"), "Wrong array admission binding")
            registry, mirror = receipt_paths(self.root, self.guard)
            if registry.exists():
                packet = accepted(io.read(registry), self.root, approval_sha)
                io.need(afterok is None or packet["dependency"] == "afterok:" + afterok,
                        "Existing receipt has a different dependency")
                if not mirror.exists():
                    io.atomic(mirror, packet)
                io.need(registry.read_bytes() == mirror.read_bytes(), "Conflicting accepted receipts")
                return self.result("already_accepted", packet)
            io.need(not mirror.exists(), "Missing authoritative account registry; reconcile with Slurm")
            conflicts = grid.Submitter.conflicts(self, None)
            if afterok:
                predecessor_lanes = {afterok, *(f"{afterok}_{i}" for i in range(CASES))}
                conflicts = [job for job in conflicts if job not in predecessor_lanes]
            if conflicts:
                return dict(status="deferred_existing_project", existing_project_jobs=conflicts)
            return self.issue(throttle, afterok, approval_sha, approval, registry, mirror)

    @staticmethod
    def result(status, packet):
        return dict(status=status, job_id=packet["job_id"], array=packet["array"],
                    initial_throttle=packet["initial_throttle"], dependency=packet["dependency"], cases=CASES)

    def issue(self, throttle, afterok, approval_sha, approval, registry, mirror):
        array = f"0-{CASES-1}%{throttle}"
        dependency = "afterok:" + afterok if afterok else None
        comment = "ti112cmlinputiso:" + approval_sha
        argv = ["sbatch", "--parsable", "--array="+array, "--nodes=1", "--ntasks=1", "--cpus-per-task=1",
                "--mem=8G", "--time=02:00:00", "--partition=adademic", "--qos=olympus-academic",
                "--account=all", "--no-requeue", "--export=ALL", "--job-name=pam4-ti112-cml-input-iso",
                "--comment="+comment, "--output="+str(self.root/"cml-input-iso-%A_%a.out"),
                "--error="+str(self.root/"cml-input-iso-%A_%a.err")]
        if dependency:
            argv.extend(["--dependency=" + dependency, "--kill-on-invalid-dep=yes"])
        argv.append(str(HERE/"iso.sbatch"))
        env = dict(io.environment(), PAM4_ISO_PACKAGE=str(HERE), PAM4_ISO_ROOT=str(self.root))
        packet = dict(schema=SCHEMA, state="submitting", root=str(self.root), array=array, initial_throttle=throttle,
                      dependency=dependency, approval_sha256=approval_sha, manifest_sha256=approval["manifest_sha256"],
                      intent_utc=self.clock(), comment=comment, argv=argv)
        io.need(io.sha(self.root/"approval.json") == approval_sha, "Approval changed before submission")
        io.need(not registry.exists() and not mirror.exists(), "Submission receipts appeared before dispatch")
        io.atomic(registry, packet)
        try:
            reply = self.command(argv, env)
            match = grid.ACK.fullmatch(reply["stdout"])
            io.need(reply["returncode"] == 0 and not reply["stderr"].strip()
                    and match and match[1] not in (PREDECESSOR, CONTROL_ARRAY),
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
    import iso_run
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, required=True)
    cli.add_argument("--max-parallel", type=int, choices=range(1, MAX_LANES+1), default=MAX_LANES)
    cli.add_argument("--afterok", choices=[PREDECESSOR], help="Explicitly chain to the preceding first-account differential-shunt array")
    args = cli.parse_args()
    print(json.dumps(Submitter(iso_run, args.root).submit(args.max_parallel, args.afterok), sort_keys=True))

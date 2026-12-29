"""Queue the primary phase array or its primary edge successor on the second account."""
import argparse
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import time


HERE = Path(__file__).resolve().parent
LABELS = {"A": "phase", "B": "edge"}
PACKAGES = {stage: f"PAM4_TI112_PRIMARY_{label.upper()}_TT_20261129" for stage, label in LABELS.items()}
PREFIXES = {stage: f"pam4_ti112_primary_{label}_tt_" for stage, label in LABELS.items()}
SCHEMAS = {stage: f"ti112_primary_{label}_submission_20261129" for stage, label in LABELS.items()}
REGISTRIES = {stage: f"primary-{label}-submission-20261129.json" for stage, label in LABELS.items()}
JOB_NAMES = {stage: f"pam4-ti112-primary-{label}" for stage, label in LABELS.items()}
CASES = 72
MAX_LANES = 6


def package_stage(package):
    for stage, name in PACKAGES.items():
        if package.name == name:
            return stage
    raise ValueError("Expected a sealed primary phase or primary edge package directory")


STAGE = package_stage(HERE)
PREFIX = PREFIXES[STAGE]
REGISTRY = REGISTRIES[STAGE]
SCHEMA = SCHEMAS[STAGE]


def load_dummy():
    package = Path(os.environ.get("PAM4_DUMMY_PACKAGE", HERE.parent/"PAM4_TI112_PRIMARY_DUMMY_TT_20261129"))
    source = package.resolve(strict=True)/"dummy_submit.py"
    if sha256(source.read_bytes()).hexdigest() != "477b734f56bf49130cab6e01b456bd35d3ba1899d630c1931d2837765324629e":
        raise ValueError("Changed second-account dummy submission helper")
    spec = importlib.util.spec_from_file_location("_acquisition_dummy_submit", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


dummy = load_dummy()
io = dummy.io
sampler = dummy.sampler
SECOND_APPROVAL_SHA = dummy.SECOND_APPROVAL_SHA


def second_account(owner, home):
    fingerprint = dummy.second_account(owner, home)
    io.need(HERE.is_relative_to(home), "Stage the acquisition package under the second account")
    return fingerprint


def validate_root(root, home, stage=None):
    stage = stage or package_stage(HERE)
    root = Path(root).absolute()
    io.need(root.resolve(strict=True) == root and root.is_dir() and root.name.startswith(PREFIXES[stage])
            and root.parent == home/"ecen720_28nm"/"runs", "Wrong second-account acquisition run root")
    return root


def receipt_paths(root, guard, stage=None):
    registry = guard/REGISTRIES[stage or package_stage(HERE)]
    mirror = root/"submission.json"
    io.need(all(p.resolve() == p and not p.is_symlink() for p in (registry, mirror)), "Redirected submission receipt")
    return registry, mirror


def approval_binding(package, root, fingerprint):
    stage = package_stage(package)
    approval_path, manifest, auth_path = root/"approval.json", package/"SHA256SUMS.txt", package/"AUTHORIZATION.json"
    io.need(all(p.resolve(strict=True) == p and p.is_file() for p in (approval_path, manifest, auth_path)),
            "Redirected approval or package seal")
    approval_bytes = approval_path.read_bytes()
    approval = json.loads(approval_bytes)
    auth = io.read(auth_path)
    auth_sha, manifest_sha = io.sha(auth_path), io.sha(manifest)
    io.need(manifest.read_text(encoding="ascii").splitlines().count(auth_sha+"  AUTHORIZATION.json") == 1,
            "Static authorization differs from the package seal")
    io.need(auth.get("stage") == stage and auth.get("execution_account") == "second"
            and approval.get("approved") is True and approval.get("stage") == stage
            and approval.get("root") == str(root) and approval.get("cases") == CASES
            and approval.get("max_concurrent_cpus") == MAX_LANES
            and approval.get("second_account_fingerprint") == fingerprint
            and approval.get("second_account_proof_sha256") == SECOND_APPROVAL_SHA
            and approval.get("authorization_sha256") == auth_sha and approval.get("manifest_sha256") == manifest_sha
            and isinstance(auth.get("portable_sha256"), dict) and approval.get("portable_sha256") == auth["portable_sha256"],
            "Wrong second-account acquisition approval or package binding")
    return dict(approval_sha256=sha256(approval_bytes).hexdigest(), manifest_sha256=manifest_sha)


def submission_argv(package, root, approval_sha, array, dependency):
    stage = package_stage(package)
    label = LABELS[stage]
    comment = "ti112primary"+label+":"+approval_sha
    argv = ["sbatch", "--parsable", "--array="+array, "--nodes=1", "--ntasks=1", "--cpus-per-task=1",
            "--mem=8G", "--time=02:00:00", "--partition=adademic", "--qos=olympus-academic",
            "--account=all", "--no-requeue", "--export=ALL", "--job-name="+JOB_NAMES[stage],
            "--comment="+comment, "--output="+str(root/(label+"-%A_%a.out")),
            "--error="+str(root/(label+"-%A_%a.err"))]
    if dependency:
        argv.extend(["--dependency="+dependency, "--kill-on-invalid-dep=yes"])
    return comment, [*argv, str(package/"acquisition.sbatch")]


def empty_parent():
    return dict(predecessor_root=None, parent_array_id=None, parent_submission_sha256=None,
                parent_approval_sha256=None, parent_manifest_sha256=None, dependency=None)


def accepted(packet, package, root, binding, parent):
    stage = package_stage(package)
    throttle = packet.get("initial_throttle")
    io.need(type(throttle) is int and 1 <= throttle <= MAX_LANES, "Invalid accepted array throttle")
    array = f"0-{CASES-1}%{throttle}"
    comment, argv = submission_argv(package, root, binding["approval_sha256"], array, parent["dependency"])
    command = packet.get("command", {})
    ack = sampler.ACK.fullmatch(command.get("stdout", ""))
    expected = dict(schema=SCHEMAS[stage], state="accepted", stage=stage, root=str(root), comment=comment,
                    array=array, argv=argv, **binding, **parent)
    io.need(all(key in packet and packet[key] == value for key, value in expected.items())
            and command.get("argv") == argv and command.get("returncode") == 0
            and not command.get("stderr", "missing").strip() and ack and ack[1] == packet.get("job_id")
            and ack[1] != parent["parent_array_id"], "Inconsistent accepted receipt; reconcile with Slurm")
    return packet


def phase_package(home):
    package = Path(os.environ.get("PAM4_PHASE_PACKAGE", HERE.parent/PACKAGES["A"])).resolve(strict=True)
    io.need(package.is_relative_to(home) and package_stage(package) == "A",
            "Stage the primary phase predecessor package under the second account")
    io.need(io.read(HERE/"AUTHORIZATION.json").get("predecessor_manifest_sha256") == io.sha(package/"SHA256SUMS.txt"),
            "The edge authorization does not identify this phase manifest")
    return package


def parent_binding(predecessor_root, home, guard, fingerprint):
    if package_stage(HERE) == "A":
        io.need(predecessor_root is None, "The phase array is independent")
        return empty_parent()
    io.need(predecessor_root is not None, "The edge array requires the accepted phase run root")
    root = validate_root(predecessor_root, home, "A")
    package = phase_package(home)
    binding = approval_binding(package, root, fingerprint)
    registry, mirror = receipt_paths(root, guard, "A")
    io.need(registry.is_file() and mirror.is_file(), "Missing accepted phase registry or run receipt")
    receipt = registry.read_bytes()
    io.need(receipt == mirror.read_bytes(), "Conflicting predecessor registry and run receipt")
    packet = accepted(json.loads(receipt), package, root, binding, empty_parent())
    return dict(predecessor_root=str(root), parent_array_id=packet["job_id"],
                parent_submission_sha256=sha256(receipt).hexdigest(), parent_approval_sha256=binding["approval_sha256"],
                parent_manifest_sha256=binding["manifest_sha256"], dependency="afterok:"+packet["job_id"])


def checked_receipt(root, *, wait_seconds=0):
    owner, home = io.local_identity()
    fingerprint = second_account(owner, home)
    root = validate_root(root, home)
    guard = home/"ECEN721"/sampler.GUARD
    registry, mirror = receipt_paths(root, guard)
    binding = approval_binding(HERE, root, fingerprint)
    deadline = time.monotonic()+wait_seconds
    while True:
        if mirror.is_file():
            receipt = mirror.read_bytes()
            io.need(registry.is_file() and registry.read_bytes() == receipt, "Conflicting submission receipts")
            packet = json.loads(receipt)
            parent = parent_binding(packet.get("predecessor_root"), home, guard, fingerprint)
            return accepted(packet, HERE, root, binding, parent)
        if registry.is_file():
            entry = io.read(registry)
            io.need(entry.get("root") == str(root) and entry.get("approval_sha256") == binding["approval_sha256"]
                    and entry.get("state") in ("submitting", "accepted"), "Submission requires Slurm reconciliation")
        io.need(time.monotonic() < deadline, "Accepted receipt has not been published")
        time.sleep(0.5)


class Submitter:
    command = io.Submitter.command

    def __init__(self, core, root, runner=subprocess.run, *, predecessor_root=None):
        self.core, self.runner, self.clock = core, runner, io.now
        self.owner, self.home = io.local_identity()
        self.fingerprint = second_account(self.owner, self.home)
        self.root = validate_root(root, self.home)
        self.predecessor_root = predecessor_root
        self.guard = self.home/"ECEN721"/sampler.GUARD
        self.commands = []

    def conflicts(self, parent_id):
        reply = self.command(["squeue", "--all", "--local", "--array", "--noheader", "--states=all",
                              "--user", self.owner, "--format=%i|%j|%T|%C|%u"], io.environment())
        io.need(reply["returncode"] == 0 and not reply["stderr"].strip(), "Could not verify second-account queue")
        allowed = {parent_id, *(f"{parent_id}_{i}" for i in range(CASES))} if parent_id else set()
        conflicts = []
        for row in io.queue(reply["stdout"], self.owner):
            if row["job_id"] in allowed:
                io.need(row["name"] == JOB_NAMES["A"], "Live job differs from the accepted phase array")
            elif any(word in row["name"].lower() for word in ("pam4", "ti112", "sar7")):
                conflicts.append(row["job_id"])
        return conflicts

    @staticmethod
    def result(status, packet):
        return dict(status=status, job_id=packet["job_id"], cases=CASES, stage=packet["stage"], array=packet["array"],
                    initial_throttle=packet["initial_throttle"], dependency=packet["dependency"])

    def submit(self, throttle=MAX_LANES):
        io.need(type(throttle) is int and 1 <= throttle <= MAX_LANES, "Throttle must be 1 through 6")
        with sampler.publication_lock(self.guard):
            binding = approval_binding(HERE, self.root, self.fingerprint)
            self.core.verify_approval(self.root, deep=True)
            parent = parent_binding(self.predecessor_root, self.home, self.guard, self.fingerprint)
            registry, mirror = receipt_paths(self.root, self.guard)
            if registry.exists():
                packet = accepted(io.read(registry), HERE, self.root, binding, parent)
                if not mirror.exists():
                    io.atomic(mirror, packet)
                io.need(registry.read_bytes() == mirror.read_bytes(), "Conflicting accepted receipts")
                return self.result("already_accepted", packet)
            io.need(not mirror.exists(), "Missing authoritative account registry; reconcile with Slurm")
            conflicts = self.conflicts(parent["parent_array_id"])
            if conflicts:
                return dict(status="deferred_existing_project", existing_project_jobs=conflicts)
            return self.issue(throttle, binding, parent, registry, mirror)

    def issue(self, throttle, binding, parent, registry, mirror):
        array = f"0-{CASES-1}%{throttle}"
        stage = package_stage(HERE)
        comment, argv = submission_argv(HERE, self.root, binding["approval_sha256"], array, parent["dependency"])
        env = dict(io.environment(), PAM4_ACQUISITION_ROOT=str(self.root), PAM4_ACQUISITION_PACKAGE=str(HERE))
        if stage == "B":
            env["PAM4_PHASE_PACKAGE"] = str(phase_package(self.home))
        packet = dict(schema=SCHEMAS[stage], state="submitting", stage=stage, root=str(self.root), array=array,
                      initial_throttle=throttle, intent_utc=self.clock(), comment=comment, argv=argv, **binding, **parent)
        io.need(approval_binding(HERE, self.root, self.fingerprint) == binding
                and parent_binding(self.predecessor_root, self.home, self.guard, self.fingerprint) == parent,
                "Approval or predecessor changed before dispatch")
        io.need(not registry.exists() and not mirror.exists(), "Receipts appeared before dispatch")
        io.atomic(registry, packet)
        try:
            reply = self.command(argv, env)
            match = sampler.ACK.fullmatch(reply["stdout"])
            io.need(reply["returncode"] == 0 and not reply["stderr"].strip() and match
                    and match[1] != parent["parent_array_id"], "Ambiguous Slurm reply; reconcile using the recorded comment")
        except Exception as exc:
            packet.update(state="ambiguous", detail=str(exc), command=self.commands[-1])
            io.atomic(registry, packet)
            raise
        packet.update(state="accepted", job_id=match[1], accepted_utc=self.clock(), command=reply)
        io.atomic(registry, packet)
        io.atomic(mirror, packet)
        return self.result("accepted", packet)


if __name__ == "__main__":
    import acquisition_run
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, required=True)
    if STAGE == "B":
        cli.add_argument("--predecessor-root", type=Path, required=True)
    cli.add_argument("--max-parallel", type=int, choices=range(1, MAX_LANES+1), default=MAX_LANES)
    args = cli.parse_args()
    publisher = Submitter(acquisition_run, args.root, predecessor_root=getattr(args, "predecessor_root", None))
    print(json.dumps(publisher.submit(args.max_parallel), sort_keys=True))

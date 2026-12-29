"""Submit the TT CML b2 transfer study on the first Olympus account."""
from contextlib import ExitStack, contextmanager
import admission
import errno
import argparse
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time


HERE = Path(__file__).resolve().parent
ACCOUNT, ALIAS, STAGE = "first", "acct1", "A"
CASES, MAX_LANES = 24, 5
LABELS = {"A":"cml_b2_transfer"}
PACKAGE = "PAM4_TI112_CML_B2_TRANSFER_ACCT1_TT_20261208"
PREFIX = "pam4_ti112_cml_b2_transfer_acct1_tt_20261208."
ROOT_NAME = PREFIX + "from834577"
REGISTRY = "cml-b2-transfer-acct1-submission-20261208.json"
PREFIXES, REGISTRIES = {"A":PREFIX}, {"A":REGISTRY}
SCHEMAS = {"A":"ti112_cml_b2_transfer_acct1_submission_20261208"}
JOB_NAMES = {"A":"pam4-ti112-cml-b2-transfer-acct1"}

def package_stage(package):
    if package.name != PACKAGE:
        raise ValueError("Wrong CML b2 transfer package")
    return STAGE


def load_file(path, pin, name):
    if path.resolve(strict=True) != path or sha256(path.read_bytes()).hexdigest() != pin:
        raise ValueError("Changed submission dependency: " + path.name)
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def dependency_path(key, name):
    return Path(os.environ.get(key, HERE.parent / name)).resolve(strict=True)


provider_path = dependency_path("PAM4_GRID_PACKAGE", "PAM4_TI112_LONG_TT_20261127")
provider = load_file(provider_path/"grid_submit.py", "ccc9978721a792cdf5c91dac94f0593179108c61aafab1db0a3b74b5233e5a77",
                     "_freeze_grid_submit")
io = provider.io


def account_fields(owner, home):
    io.need(HERE.is_relative_to(home) and provider_path.is_relative_to(home), "Stage the CML b2 transfer package on the first account")
    package = dependency_path("PAM4_TI112_PACKAGE", "PAM4_TI112_FRONTEND_FIX_TT_20261126")
    io.need(package.is_relative_to(home) and
            io.sha(package/"ti_design.py") == "35b13110d5bee6b24b71fb5ba0ae31c48d9e95524bdd591a13f1088e5cfcf705",
            "Changed first-account proof dependency")
    sys.path.insert(0, str(package))
    try:
        proof = load_file(package/"ti_run.py", "df5de1a8b5d80ceb1c46ea19cf49b1823734b452500913ff432c6e9e71b024e8",
                          "_study_first_account")
    finally:
        sys.path.remove(str(package))
    io.need(proof.ti_design.HERE == package, "First-account proof imported from a different stage")
    return dict(execution_account=ACCOUNT, first_account_fingerprint=proof.first_account(owner, home),
                first_account_admission_sha256=proof.FIRST_ADMISSION)


def validate_root(root, home, stage=None):
    stage = stage or package_stage(HERE)
    root = Path(root).absolute()
    io.need(root.resolve(strict=True) == root and root.is_dir() and root.name == ROOT_NAME and root.parent == home/"ecen720_28nm"/"runs", "Wrong study run root for this account and stage")
    return root


def receipt_paths(root, guard, stage=None):
    registry = guard/REGISTRIES[stage or package_stage(HERE)]
    mirror = root/"submission.json"
    io.need(all(p.resolve() == p and not p.is_symlink() for p in (registry, mirror)), "Redirected submission receipt")
    return registry, mirror


def approved_evidence():
    """Validate the independent ideal-arm result before allowing a CML transfer."""
    result = admission.verified_decision()
    io.need(isinstance(result, dict) and result.get("execute") is True,
            "834782 evidence does not qualify the CML transfer")
    return result


def evidence_sha256(result):
    payload = json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return sha256(payload.encode("ascii")).hexdigest()


def approval_binding(package, root, identity):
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
    pins = auth.get("portable_sha256")
    io.need(isinstance(pins, dict) and pins.keys() == {str(i) for i in range(CASES)}
            and all(isinstance(pin, str) and re.fullmatch(r"[0-9a-f]{64}", pin) for pin in pins.values()),
            "Invalid portable input inventory")
    io.need(auth.get("stage") == stage and auth.get("execution_account") == ACCOUNT
            and approval.get("approved") is True and approval.get("stage") == stage
            and approval.get("root") == str(root) and approval.get("cases") == CASES
            and approval.get("max_concurrent_cpus") == MAX_LANES
            and all(approval.get(key) == value for key, value in identity.items())
            and approval.get("authorization_sha256") == auth_sha and approval.get("manifest_sha256") == manifest_sha
            and approval.get("portable_sha256") == pins,
            "Study approval differs from its bound stage, account or inputs")
    decision = approved_evidence()
    admission_sha = evidence_sha256(decision)
    io.need(approval.get("admission_834782") == decision and approval.get("admission_sha256") == admission_sha,
            "834782 admission differs from its approved evidence")
    return dict(approval_sha256=sha256(approval_bytes).hexdigest(), manifest_sha256=manifest_sha,
                admission_sha256=admission_sha)


def submission_argv(package, root, approval_sha, array, dependency):
    stage = package_stage(package)
    label = LABELS[stage]
    comment = "ti112"+label+"-"+ALIAS+":"+approval_sha
    argv = ["sbatch", "--parsable", "--array="+array, "--nodes=1", "--ntasks=1", "--cpus-per-task=1",
            "--mem=8G", "--time=03:00:00", "--partition=adademic", "--qos=olympus-academic",
            "--account=all", "--no-requeue", "--export=ALL", "--job-name="+JOB_NAMES[stage],
            "--comment="+comment, "--output="+str(root/(label+"-%A_%a.out")),
            "--error="+str(root/(label+"-%A_%a.err"))]
    if dependency:
        argv.extend(["--dependency="+dependency, "--kill-on-invalid-dep=yes"])
    return comment, [*argv, str(package/"study.sbatch")]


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
    ack = provider.ACK.fullmatch(command.get("stdout", ""))
    expected = dict(schema=SCHEMAS[stage], state="accepted", stage=stage, execution_account=ACCOUNT, root=str(root), comment=comment,
                    array=array, argv=argv, **binding, **parent)
    io.need(all(key in packet and packet[key] == value for key, value in expected.items())
            and command.get("argv") == argv and command.get("returncode") == 0
            and not command.get("stderr", "missing").strip() and ack and ack[1] == packet.get("job_id")
            and ack[1] != parent["parent_array_id"], "Inconsistent accepted receipt; reconcile with Slurm")
    return packet


def parent_binding(predecessor_root, home, guard, identity):
    io.need(predecessor_root is None, "This study reuses completed evidence without a live scheduler dependency")
    return empty_parent()


def checked_receipt(root, *, wait_seconds=0):
    owner, home = io.local_identity()
    identity = account_fields(owner, home)
    root = validate_root(root, home)
    guard = home/"ECEN721"/provider.GUARD
    registry, mirror = receipt_paths(root, guard)
    binding = approval_binding(HERE, root, identity)
    deadline = time.monotonic()+wait_seconds
    while True:
        if mirror.is_file():
            receipt = mirror.read_bytes()
            io.need(registry.is_file() and registry.read_bytes() == receipt, "Conflicting submission receipts")
            packet = json.loads(receipt)
            parent = parent_binding(packet.get("predecessor_root"), home, guard, identity)
            return accepted(packet, HERE, root, binding, parent)
        if registry.is_file():
            entry = io.read(registry)
            io.need(entry.get("root") == str(root) and entry.get("approval_sha256") == binding["approval_sha256"]
                    and entry.get("state") in ("submitting", "accepted"), "Submission requires Slurm reconciliation")
        io.need(time.monotonic() < deadline, "Accepted receipt has not been published")
        time.sleep(0.5)


@contextmanager
def publication_lock(guard):
    with ExitStack() as stack:
        for delay in (1, 2, 4, 8, None):
            try:
                stack.enter_context(provider.publication_lock(guard))
                break
            except OSError as exc:
                if exc.errno != errno.ENOLCK or delay is None:
                    raise
                time.sleep(delay)
        yield


class Submitter:
    command = io.Submitter.command

    def __init__(self, core, root, runner=subprocess.run, *, predecessor_root=None):
        self.core, self.runner, self.clock = core, runner, io.now
        self.owner, self.home = io.local_identity()
        self.identity = account_fields(self.owner, self.home)
        self.root = validate_root(root, self.home)
        self.predecessor_root = predecessor_root
        self.guard = self.home/"ECEN721"/provider.GUARD
        self.commands = []

    def conflicts(self):
        reply = self.command(["squeue", "--all", "--local", "--array", "--noheader", "--states=all",
                              "--user", self.owner, "--format=%i|%j|%T|%C|%u"], io.environment())
        io.need(reply["returncode"] == 0 and not reply["stderr"].strip(), "Could not verify this account queue")
        conflicts = []
        for row in io.queue(reply["stdout"], self.owner):
            if any(word in row["name"].lower() for word in ("pam4","ti112","sar7")):
                conflicts.append(row["job_id"])
        return conflicts

    @staticmethod
    def result(status, packet):
        return dict(status=status, job_id=packet["job_id"], cases=CASES, stage=packet["stage"], array=packet["array"],
                    initial_throttle=packet["initial_throttle"], dependency=packet["dependency"])

    def submit(self, throttle=MAX_LANES):
        io.need(type(throttle) is int and 1 <= throttle <= MAX_LANES, "Throttle must be 1 through 5")
        with publication_lock(self.guard):
            binding = approval_binding(HERE, self.root, self.identity)
            self.core.verify_approval(self.root, deep=True)
            parent = parent_binding(self.predecessor_root, self.home, self.guard, self.identity)
            registry, mirror = receipt_paths(self.root, self.guard)
            if registry.exists():
                packet = accepted(io.read(registry), HERE, self.root, binding, parent)
                if not mirror.exists():
                    io.atomic(mirror, packet)
                io.need(registry.read_bytes() == mirror.read_bytes(), "Conflicting accepted receipts")
                return self.result("already_accepted", packet)
            io.need(not mirror.exists(), "Missing authoritative account registry; reconcile with Slurm")
            conflicts = self.conflicts()
            if conflicts:
                return dict(status="deferred_existing_project", existing_project_jobs=conflicts)
            return self.issue(throttle, binding, parent, registry, mirror)

    def issue(self, throttle, binding, parent, registry, mirror):
        array = f"0-{CASES-1}%{throttle}"
        stage = package_stage(HERE)
        comment, argv = submission_argv(HERE, self.root, binding["approval_sha256"], array, parent["dependency"])
        env = dict(io.environment(), PAM4_STUDY_ROOT=str(self.root), PAM4_STUDY_PACKAGE=str(HERE))
        packet = dict(schema=SCHEMAS[stage], state="submitting", stage=stage, execution_account=ACCOUNT, root=str(self.root), array=array,
                      initial_throttle=throttle, intent_utc=self.clock(), comment=comment, argv=argv, **binding, **parent)
        io.need(approval_binding(HERE, self.root, self.identity) == binding
                and parent_binding(self.predecessor_root, self.home, self.guard, self.identity) == parent,
                "Approval or predecessor changed before dispatch")
        io.need(not registry.exists() and not mirror.exists(), "Receipts appeared before dispatch")
        io.atomic(registry, packet)
        try:
            reply = self.command(argv, env)
            match = provider.ACK.fullmatch(reply["stdout"])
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
    import study_run
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, required=True)
    cli.add_argument("--max-parallel", type=int, choices=range(1, MAX_LANES+1), default=MAX_LANES)
    args = cli.parse_args()
    publisher = Submitter(study_run, args.root, predecessor_root=None)
    print(json.dumps(publisher.submit(args.max_parallel), sort_keys=True))

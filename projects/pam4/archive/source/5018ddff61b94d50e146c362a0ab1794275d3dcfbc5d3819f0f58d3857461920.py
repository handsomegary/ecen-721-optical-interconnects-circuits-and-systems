"""Submit the transfer array or its aperture successor on the bound Olympus account."""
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
LABELS = {"A": "transfer", "B": "aperture"}
ACCOUNTS = {"acct1": "first", "acct2": "second"}
CASES = 72
MAX_LANES = 6
PACKAGES_BY_ACCOUNT = {
    account: {stage: f"PAM4_TI112_{label.upper()}_{alias.upper()}_TT_20261201" for stage, label in LABELS.items()}
    for alias, account in ACCOUNTS.items()
}


def package_account(package):
    for account, names in PACKAGES_BY_ACCOUNT.items():
        if package.name in names.values():
            return account
    raise ValueError("Unexpected December 1 transfer or aperture package directory")


ACCOUNT = package_account(HERE)
ALIAS = next(alias for alias, account in ACCOUNTS.items() if account == ACCOUNT)
PACKAGES = PACKAGES_BY_ACCOUNT[ACCOUNT]
PREFIXES = {stage: f"pam4_ti112_{label}_{ALIAS}_tt_" for stage, label in LABELS.items()}
SCHEMAS = {stage: f"ti112_{label}_{ALIAS}_submission_20261201" for stage, label in LABELS.items()}
REGISTRIES = {stage: f"{label}-{ALIAS}-submission-20261201.json" for stage, label in LABELS.items()}
JOB_NAMES = {stage: f"pam4-ti112-{label}-{ALIAS}" for stage, label in LABELS.items()}


def package_stage(package):
    for stage, name in PACKAGES.items():
        if package.name == name:
            return stage
    raise ValueError("Expected a study package for this account")


STAGE = package_stage(HERE)
PREFIX = PREFIXES[STAGE]
REGISTRY = REGISTRIES[STAGE]
SCHEMA = SCHEMAS[STAGE]


def load_file(path, pin, module_name):
    if sha256(path.read_bytes()).hexdigest() != pin:
        raise ValueError("Changed queue dependency: " + path.name)
    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def dependency_path(key, name):
    return Path(os.environ.get(key, HERE.parent / name)).resolve(strict=True)


if ACCOUNT == "first":
    provider_path = dependency_path("PAM4_GRID_PACKAGE", "PAM4_TI112_LONG_TT_20261127")
    provider = load_file(provider_path / "grid_submit.py", "ccc9978721a792cdf5c91dac94f0593179108c61aafab1db0a3b74b5233e5a77",
                         "_study_grid_submit")
else:
    provider_path = dependency_path("PAM4_SKEW_PACKAGE", "PAM4_TI112_SAMPLER_BALANCE_TT_20261127")
    provider = load_file(provider_path / "skew_submit.py", "b12214797c8da2181e7bdd5a65fa4994b90aaa126f20c06fdde806fd2b48f46a",
                         "_study_skew_submit")
io = provider.io


def account_fields(owner, home):
    io.need(HERE.is_relative_to(home) and provider_path.is_relative_to(home), "Stage the study under its account")
    if ACCOUNT == "second":
        return dict(execution_account=ACCOUNT, second_account_fingerprint=provider.second_account(owner, home),
                    second_account_proof_sha256=provider.SECOND_APPROVAL_SHA)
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
    io.need(root.resolve(strict=True) == root and root.is_dir() and root.name.startswith(PREFIXES[stage])
            and root.parent == home/"ecen720_28nm"/"runs", "Wrong study run root for this account and stage")
    return root


def receipt_paths(root, guard, stage=None):
    registry = guard/REGISTRIES[stage or package_stage(HERE)]
    mirror = root/"submission.json"
    io.need(all(p.resolve() == p and not p.is_symlink() for p in (registry, mirror)), "Redirected submission receipt")
    return registry, mirror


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
    return dict(approval_sha256=sha256(approval_bytes).hexdigest(), manifest_sha256=manifest_sha)


def submission_argv(package, root, approval_sha, array, dependency):
    stage = package_stage(package)
    label = LABELS[stage]
    comment = "ti112"+label+"-"+ALIAS+":"+approval_sha
    argv = ["sbatch", "--parsable", "--array="+array, "--nodes=1", "--ntasks=1", "--cpus-per-task=1",
            "--mem=8G", "--time=02:00:00", "--partition=adademic", "--qos=olympus-academic",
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


def predecessor_package(home):
    package = Path(os.environ.get("PAM4_STUDY_PREDECESSOR_PACKAGE", HERE.parent/PACKAGES["A"])).resolve(strict=True)
    io.need(package.is_relative_to(home) and package_stage(package) == "A",
            "Stage the transfer predecessor package under the same account")
    io.need(io.read(HERE/"AUTHORIZATION.json").get("predecessor_manifest_sha256") == io.sha(package/"SHA256SUMS.txt"),
            "The aperture authorization does not identify the transfer manifest")
    return package


def retry_binding(predecessor_root, home, first_package):
    io.need(predecessor_root is not None, "The revised transfer requires the accepted ISO retry run")
    package = Path(os.environ["PAM4_ISO_RETRY_PACKAGE"]).resolve(strict=True)
    auth = io.read(first_package/"AUTHORIZATION.json")
    manifest = package/"SHA256SUMS.txt"
    io.need(auth.get("retry_predecessor_required") is True and package.is_relative_to(home)
            and package.name == "PAM4_TI112_ISO_RETRY_ACCT1_TT_20261201"
            and io.sha(manifest) == auth["retry_manifest_sha256"]
            and manifest.read_text(encoding="ascii").splitlines().count(auth["retry_submit_sha256"]+"  submit_retry.py") == 1,
            "The revised transfer does not identify this ISO retry publisher")
    for line in manifest.read_text(encoding="ascii").splitlines():
        pin,name = line.split("  ",1)
        path = package/name
        io.need(Path(name).name == name and path.resolve(strict=True) == path and io.sha(path) == pin,
                "Changed ISO retry package file")
    retry = load_file(package/"submit_retry.py", auth["retry_submit_sha256"], "_chain_iso_retry")
    root = retry.validate_root(predecessor_root, home)
    sys.path.insert(0,str(package))
    try:
        packet = retry.checked_receipt(root)
    finally:
        sys.path.remove(str(package))
    io.need(packet["execution_account"] == "first" and packet["indices"] == list(range(10,72))
            and packet["manifest_sha256"] == auth["retry_manifest_sha256"]
            and packet["legacy_b_root"] is None and packet["dependency"] is None,
            "Cannot start the revised chain behind an original-study fallback")
    return dict(predecessor_root=str(root), parent_array_id=packet["job_id"],
                parent_submission_sha256=io.sha(root/"submission.json"), parent_approval_sha256=packet["approval_sha256"],
                parent_manifest_sha256=packet["manifest_sha256"], dependency="afterok:"+packet["job_id"])


def parent_binding(predecessor_root, home, guard, identity):
    if package_stage(HERE) == "A":
        return retry_binding(predecessor_root, home, HERE)
    io.need(predecessor_root is not None, "The aperture array requires the accepted transfer run root")
    root = validate_root(predecessor_root, home, "A")
    package = predecessor_package(home)
    binding = approval_binding(package, root, identity)
    registry, mirror = receipt_paths(root, guard, "A")
    io.need(registry.is_file() and mirror.is_file(), "Missing accepted transfer registry or run receipt")
    receipt = registry.read_bytes()
    io.need(receipt == mirror.read_bytes(), "Conflicting predecessor registry and run receipt")
    transfer_packet = json.loads(receipt)
    upstream = retry_binding(transfer_packet.get("predecessor_root"), home, package)
    packet = accepted(transfer_packet, package, root, binding, upstream)
    return dict(predecessor_root=str(root), parent_array_id=packet["job_id"],
                parent_submission_sha256=sha256(receipt).hexdigest(), parent_approval_sha256=binding["approval_sha256"],
                parent_manifest_sha256=binding["manifest_sha256"], dependency="afterok:"+packet["job_id"])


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

    def conflicts(self, parent):
        reply = self.command(["squeue", "--all", "--local", "--array", "--noheader", "--states=all",
                              "--user", self.owner, "--format=%i|%j|%T|%C|%u"], io.environment())
        io.need(reply["returncode"] == 0 and not reply["stderr"].strip(), "Could not verify this account queue")
        parent_id = parent["parent_array_id"]
        if package_stage(HERE) == "A":
            allowed = {parent_id:"pam4-ti112-iso-retry-acct1",
                       **{f"{parent_id}_{i}":"pam4-ti112-iso-retry-acct1" for i in range(10,72)}}
        else:
            allowed = {parent_id:JOB_NAMES["A"], **{f"{parent_id}_{i}":JOB_NAMES["A"] for i in range(CASES)}}
            predecessor = io.read(Path(parent["predecessor_root"])/"submission.json")
            retry_id = predecessor["parent_array_id"]
            allowed.update({retry_id:"pam4-ti112-iso-retry-acct1",
                            **{f"{retry_id}_{i}":"pam4-ti112-iso-retry-acct1" for i in range(10,72)}})
        conflicts = []
        for row in io.queue(reply["stdout"], self.owner):
            if row["job_id"] in allowed:
                io.need(row["name"] == allowed[row["job_id"]], "Live job differs from its accepted predecessor")
            elif any(word in row["name"].lower() for word in ("pam4", "ti112", "sar7")):
                conflicts.append(row["job_id"])
        return conflicts

    @staticmethod
    def result(status, packet):
        return dict(status=status, job_id=packet["job_id"], cases=CASES, stage=packet["stage"], array=packet["array"],
                    initial_throttle=packet["initial_throttle"], dependency=packet["dependency"])

    def submit(self, throttle=MAX_LANES):
        io.need(type(throttle) is int and 1 <= throttle <= MAX_LANES, "Throttle must be 1 through 6")
        with provider.publication_lock(self.guard):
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
            conflicts = self.conflicts(parent)
            if conflicts:
                return dict(status="deferred_existing_project", existing_project_jobs=conflicts)
            return self.issue(throttle, binding, parent, registry, mirror)

    def issue(self, throttle, binding, parent, registry, mirror):
        array = f"0-{CASES-1}%{throttle}"
        stage = package_stage(HERE)
        comment, argv = submission_argv(HERE, self.root, binding["approval_sha256"], array, parent["dependency"])
        env = dict(io.environment(), PAM4_STUDY_ROOT=str(self.root), PAM4_STUDY_PACKAGE=str(HERE))
        if stage == "B":
            env["PAM4_STUDY_PREDECESSOR_PACKAGE"] = str(predecessor_package(self.home))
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
    cli.add_argument("--predecessor-root", type=Path, required=True)
    cli.add_argument("--max-parallel", type=int, choices=range(1, MAX_LANES+1), default=MAX_LANES)
    args = cli.parse_args()
    publisher = Submitter(study_run, args.root, predecessor_root=getattr(args, "predecessor_root", None))
    print(json.dumps(publisher.submit(args.max_parallel), sort_keys=True))

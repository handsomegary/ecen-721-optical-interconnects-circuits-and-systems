"""Submit a measured-predecessor TT study under the second-account six-CPU limit."""
import argparse
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import time


HERE = Path(__file__).resolve().parent
ACCOUNT = "second"
ALIAS = "acct2"
CASES = 72
MAX_LANES = 6
LABELS = {"A":"settling", "B":"secondary_timing"}
PACKAGES = {s:f"PAM4_TI112_{label.upper()}_ACCT2_TT_20261202" for s,label in LABELS.items()}
PREFIXES = {s:f"pam4_ti112_{label}_acct2_tt_20261202." for s,label in LABELS.items()}
SCHEMAS = {s:f"ti112_{label}_acct2_submission_20261202" for s,label in LABELS.items()}
REGISTRIES = {s:f"{label}-acct2-submission-20261202.json" for s,label in LABELS.items()}
JOB_NAMES = {"A":"pam4-ti112-settling-acct2", "B":"pam4-ti112-sec-timing-acct2"}
LEGACY_A_SHA = "02af4f26117e402c582cf1409b2a5579dce4eb58b146ce997c61b570a24ef22f"
LEGACY_B_SHA = "7d1efd6f557524c63e27c5ed16d1d6e7e17c2b0b3424fb52fb64a765ab0f882a"
LEGACY_RECEIPTS = {"A":"17fc7198112ecdf810e36813c86001f2a709f9746079b38d8b736412544bb698",
                   "B":"ffa43f4419017a26fc026867a48c4fe838f54da426da638af38f441ef6fffa9a"}
LEGACY_APPROVALS = {"A":"3872eade19b12e71b7744bbc69ed4c82d57423d8d08d06f0c9c8491dcb3f1f1e",
                    "B":"d1a4b4cc842a1f275de513b8726119ec894525c1c426c38819dca0bd9048ad41"}
LEGACY_PUBLISHER = "ee45105adc6712c4814b11cc60153c0110207332909ea1ae9de84997ff37f1eb"
LEGACY_JOBS = {"805029":"pam4-ti112-transfer-acct2", "805030":"pam4-ti112-aperture-acct2"}


def package_stage(package):
    for stage,name in PACKAGES.items():
        if package.name == name:
            return stage
    raise ValueError("Expected a December 2 second-account TT study")


STAGE = package_stage(HERE)
PREFIX, REGISTRY, SCHEMA = PREFIXES[STAGE], REGISTRIES[STAGE], SCHEMAS[STAGE]


def load_file(path, pin, name):
    if path.resolve(strict=True) != path or sha256(path.read_bytes()).hexdigest() != pin:
        raise ValueError("Changed submission dependency: " + path.name)
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


provider_path = Path(os.environ.get("PAM4_SKEW_PACKAGE", HERE.parent/"PAM4_TI112_SAMPLER_BALANCE_TT_20261127")).resolve(strict=True)
provider = load_file(provider_path/"skew_submit.py","b12214797c8da2181e7bdd5a65fa4994b90aaa126f20c06fdde806fd2b48f46a","_dec2_skew_submit")
io = provider.io


def account_fields(owner, home):
    io.need(HERE.is_relative_to(home) and provider_path.is_relative_to(home), "Stage both packages under the working account")
    return dict(execution_account=ACCOUNT, second_account_fingerprint=provider.second_account(owner, home),
                second_account_proof_sha256=provider.SECOND_APPROVAL_SHA)


def known_legacy(home):
    runs = home/"ecen720_28nm"/"runs"
    stage = runs/"pam4_ti112_acct2_pkg_20261201.Oupvxo"
    return dict(A_package=stage/"PAM4_TI112_TRANSFER_ACCT2_TT_20261201",
                B_package=stage/"PAM4_TI112_APERTURE_ACCT2_TT_20261201",
                A_root=runs/"pam4_ti112_transfer_acct2_tt_20261201.sfzZAL",
                B_root=runs/"pam4_ti112_aperture_acct2_tt_20261201.SM0Akg")


def legacy_receipt(home):
    locations = known_legacy(home)
    for p in locations.values():
        io.need(p == p.resolve(strict=True) and p.is_dir() and p.is_relative_to(home), "Wrong native 805029/805030 location")
    native = load_file(locations["B_package"]/"submit_study.py", LEGACY_PUBLISHER, "_dec1_aperture_pub")
    owner, actual_home = io.local_identity()
    io.need(home == actual_home, "Different native account")
    identity = native.account_fields(owner, home)
    guard = home/"ECEN721"/provider.GUARD
    parent = native.empty_parent()
    for stage,job,seal in (("A","805029",LEGACY_A_SHA),("B","805030",LEGACY_B_SHA)):
        package = locations[stage+"_package"]
        root = native.validate_root(locations[stage+"_root"],home,stage)
        bind = native.approval_binding(package,root,identity)
        registry,mirror = native.receipt_paths(root,guard,stage)
        raw = registry.read_bytes()
        io.need(raw == mirror.read_bytes() and sha256(raw).hexdigest()==LEGACY_RECEIPTS[stage]
                and bind == dict(approval_sha256=LEGACY_APPROVALS[stage],manifest_sha256=seal),
                "Different original array approval, seal or submission")
        pkt = native.accepted(json.loads(raw),package,root,bind,parent)
        io.need(pkt["job_id"] == job and pkt["array"] == "0-71%6", "Different December 1 native array")
        parent = dict(predecessor_root=str(root),parent_array_id=job,parent_submission_sha256=LEGACY_RECEIPTS[stage],
                      parent_approval_sha256=bind["approval_sha256"],parent_manifest_sha256=seal,dependency="afterok:"+job)
    return pkt,root

def validate_root(root, home, stage=None):
    stage = stage or package_stage(HERE)
    root = Path(root).absolute()
    io.need(root.resolve(strict=True) == root and root.is_dir() and root.name.startswith(PREFIXES[stage])
            and len(root.name) > len(PREFIXES[stage]) and root.parent == home/"ecen720_28nm"/"runs", "Wrong study run root for this account and stage")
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


def controller_argv(parent):
    return ["scontrol","--oneliner","show","job",parent]


def controller_state(reply, parent):
    io.need(isinstance(reply,dict) and reply.get("argv")==controller_argv(parent),
            "Unexpected predecessor lookup")
    if reply.get("returncode") != 0:
        io.need(not reply.get("stdout","").strip() and re.fullmatch(
            r"(?:slurm_load_jobs error: |scontrol: (?:error: )?)?invalid job id specified[.]?",
            reply.get("stderr","").strip(),re.I), "Slurm could not confirm the predecessor has expired")
        return "expired"
    owner,_ = io.local_identity()
    expected_name = LEGACY_JOBS.get(parent, JOB_NAMES["A"])
    lines = reply["stdout"].splitlines()
    io.need(lines and not reply["stderr"].strip(),"Missing controller job record")
    for line in lines:
        fields = dict(v.split("=",1) for v in line.split() if "=" in v)
        io.need(fields.get("ArrayJobId",fields.get("JobId")) == parent
                and fields.get("JobName")==expected_name and fields.get("UserId","").split("(",1)[0]==owner
                and fields.get("JobState") in {"PENDING","RUNNING","COMPLETING","COMPLETED","CONFIGURING"},
                "Predecessor ID, owner, name or state differs in the controller")
    return "addressable"


def accounting_argv(parent):
    return ["sacct","--local","--noheader","--parsable2","--allocations","--jobs="+parent,"--format=JobID,State,ExitCode"]


def verify_terminal(reply, parent):
    io.need(isinstance(reply,dict) and reply.get("argv")==accounting_argv(parent) and reply.get("returncode")==0
            and not reply.get("stderr","missing").strip(), "Cannot verify terminal predecessor accounting")
    seen = set()
    for row in reply["stdout"].splitlines():
        fields = row.split("|")
        io.need(len(fields)==3 and fields[1:]==["COMPLETED","0:0"], "Predecessor has not succeeded")
        if fields[0] == parent:
            continue
        match = re.fullmatch(re.escape(parent)+r"_([0-9]+)",fields[0])
        io.need(match and int(match[1]) not in seen, "Unexpected or repeated terminal array element")
        seen.add(int(match[1]))
    io.need(seen == set(range(CASES)), "Missing terminal predecessor elements")


def dependency_from(packet, parent):
    job = parent["parent_array_id"]
    terminal = packet.get("terminal_command")
    controller = packet.get("controller_command")
    if terminal is None:
        io.need(controller is None or controller_state(controller,job) == "addressable", "Missing active predecessor")
        return "afterok:"+job
    io.need(controller_state(controller,job) == "expired", "Omit afterok only for an expired predecessor")
    verify_terminal(terminal,job)
    return None


def predecessor_package(home):
    package = Path(os.environ.get("PAM4_STUDY_PREDECESSOR_PACKAGE", HERE.parent/PACKAGES["A"])).resolve(strict=True)
    io.need(package.is_relative_to(home) and package_stage(package) == "A" and
            io.read(HERE/"AUTHORIZATION.json")["predecessor_manifest_sha256"]==io.sha(package/"SHA256SUMS.txt"),
            "Different predecessor study package")
    return package


def native_parent(root, package, home):
    packet, actual_root = legacy_receipt(home)
    io.need(root is not None and Path(root).absolute() == actual_root and packet["job_id"] == "805030"
            and packet["parent_array_id"]=="805029" and packet["dependency"]=="afterok:805029"
            and io.read(package/"AUTHORIZATION.json")["predecessor_manifest_sha256"]==LEGACY_B_SHA,
            "Set the first predecessor to the verified 805030 native aperture array")
    return dict(predecessor_root=str(actual_root),parent_array_id="805030",parent_submission_sha256=LEGACY_RECEIPTS["B"],
                parent_approval_sha256=LEGACY_APPROVALS["B"],parent_manifest_sha256=LEGACY_B_SHA)


def parent_binding(predecessor_root, home, guard, identity):
    if package_stage(HERE)=="A":
        return native_parent(predecessor_root,HERE,home)
    io.need(predecessor_root is not None, "Secondary timing needs the accepted settling array")
    root = validate_root(predecessor_root,home,"A")
    package = predecessor_package(home)
    binding = approval_binding(package,root,identity)
    registry, mirror = receipt_paths(root,guard,"A")
    io.need(registry.is_file() and mirror.is_file(), "Missing accepted settling receipt")
    raw = registry.read_bytes()
    io.need(raw == mirror.read_bytes(), "Conflicting settling receipts")
    entry = json.loads(raw)
    ancestor = native_parent(entry.get("predecessor_root"), package, home)
    packet = accepted(entry, package,root,binding,ancestor)
    return dict(predecessor_root=str(root),parent_array_id=packet["job_id"],parent_submission_sha256=sha256(raw).hexdigest(),
                parent_approval_sha256=binding["approval_sha256"],parent_manifest_sha256=binding["manifest_sha256"])

def accepted(packet, package, root, binding, parent):
    stage = package_stage(package)
    throttle = packet.get("initial_throttle")
    io.need(type(throttle) is int and 1 <= throttle <= MAX_LANES, "Invalid accepted array throttle")
    array = f"0-{CASES-1}%{throttle}"
    dependency = dependency_from(packet, parent)
    comment, argv = submission_argv(package, root, binding["approval_sha256"], array, dependency)
    command = packet.get("command", {})
    ack = provider.ACK.fullmatch(command.get("stdout", ""))
    expected = dict(schema=SCHEMAS[stage], state="accepted", stage=stage, execution_account=ACCOUNT, root=str(root), comment=comment,
                    array=array, argv=argv, dependency=dependency, **binding, **parent)
    io.need(all(key in packet and packet[key] == value for key, value in expected.items())
            and command.get("argv") == argv and command.get("returncode") == 0
            and not command.get("stderr", "missing").strip() and ack and ack[1] == packet.get("job_id")
            and ack[1] not in {*LEGACY_JOBS, parent["parent_array_id"]}, "Inconsistent accepted receipt; reconcile with Slurm")
    return packet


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

    def snapshot(self, parent_id):
        reply = self.command(["squeue","--all","--local","--array","--noheader","--states=all",
                              "--user",self.owner,"--format=%i|%j|%T|%C|%u"],io.environment())
        io.need(reply["returncode"]==0 and not reply["stderr"].strip(), "Cannot read second-account queue")
        allowed = dict(LEGACY_JOBS)
        if package_stage(HERE) == "B":
            allowed[parent_id] = JOB_NAMES["A"]
        conflicts, live = [],set()
        for row in io.queue(reply["stdout"],self.owner):
            job = row["job_id"]
            base = job.split("_")[0]
            if base in allowed:
                io.need(re.fullmatch(re.escape(base)+r"(?:_(?:[0-9]|[1-6][0-9]|7[01]))?",job)
                        and row["name"]==allowed[base], "Live ID differs from the approved ancestor array")
                live.add(base)
            elif any(word in row["name"].lower() for word in ("pam4","ti112","sar7")):
                conflicts.append(job)
        return conflicts, live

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
            conflicts, live = self.snapshot(parent["parent_array_id"])
            if conflicts:
                return dict(status="deferred_existing_project", existing_project_jobs=conflicts)
            controller, terminal = None, None
            parent_id = parent["parent_array_id"]
            if parent_id not in live:
                controller = self.command(controller_argv(parent_id), io.environment())
                if controller_state(controller,parent_id) == "expired":
                    terminal = self.command(accounting_argv(parent_id), io.environment())
                    verify_terminal(terminal, parent_id)
            return self.issue(throttle, binding, parent, registry, mirror, controller, terminal)

    def issue(self, throttle, binding, parent, registry, mirror, controller, terminal):
        array = f"0-{CASES-1}%{throttle}"
        stage = package_stage(HERE)
        dependency = dependency_from(dict(controller_command=controller, terminal_command=terminal),parent)
        comment, argv = submission_argv(HERE, self.root, binding["approval_sha256"], array, dependency)
        env = dict(io.environment(), PAM4_STUDY_ROOT=str(self.root), PAM4_STUDY_PACKAGE=str(HERE))
        locations = known_legacy(self.home)
        for previous, label in (("A","TRANSFER"),("B","APERTURE")):
            env["PAM4_DEC1_"+label+"_PACKAGE"] = str(locations[previous+"_package"])
            env["PAM4_DEC1_"+label+"_ROOT"] = str(locations[previous+"_root"])
        if stage == "B":
            env["PAM4_STUDY_PREDECESSOR_PACKAGE"] = str(predecessor_package(self.home))
        packet = dict(schema=SCHEMAS[stage], state="submitting", stage=stage, execution_account=ACCOUNT, root=str(self.root), array=array,
                      initial_throttle=throttle, intent_utc=self.clock(), comment=comment, argv=argv, dependency=dependency,
                      controller_command=controller, terminal_command=terminal, **binding, **parent)
        io.need(approval_binding(HERE, self.root, self.identity) == binding
                and parent_binding(self.predecessor_root, self.home, self.guard, self.identity) == parent,
                "Approval or predecessor changed before dispatch")
        io.need(not registry.exists() and not mirror.exists(), "Receipts appeared before dispatch")
        io.atomic(registry, packet)
        try:
            reply = self.command(argv, env)
            match = provider.ACK.fullmatch(reply["stdout"])
            io.need(reply["returncode"] == 0 and not reply["stderr"].strip() and match
                    and match[1] not in {*LEGACY_JOBS, parent["parent_array_id"]}, "Ambiguous Slurm reply; reconcile using the recorded comment")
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

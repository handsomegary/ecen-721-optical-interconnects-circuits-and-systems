"""Publish the matched physical interaction array on its approved account."""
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
ACCOUNT, ALIAS, STAGE = "second", "acct2", "B"
CASES, MAX_LANES = 72, 6
LABEL = "switch_timing"
PACKAGE = "PAM4_TI112_SWITCH_TIMING_ACCT2_TT_20261203"
PREFIX = "pam4_ti112_switch_timing_acct2_tt_20261203."
SCHEMA = "ti112_switch_timing_acct2_submission_20261203"
REGISTRY = "switch_timing-acct2-submission-20261203.json"
JOB_NAME = "pam4-ti112-switch-timing-acct2"
PARENT_JOB = "808029"
PARENT_NAME = "pam4-ti112-sec-timing-acct2"
PARENT_ROOT = "pam4_ti112_secondary_timing_acct2_tt_20261202.BUoLRa"
PARENT_PACKAGE = "PAM4_TI112_SECONDARY_TIMING_ACCT2_TT_20261202"
PARENT_SEAL = "796753e24df6e9b41a2dd9278050dafdcdef4c8a1e7385af40f75bf024c64908"
PARENT_TICKET = "96ac50865b90cc76ed8117844fd6ab702da2954c2389c1f5ef1d90a21f4fd94a"
PARENT_APPROVAL = "69ed80d83d9facbbff23fb17cfee83bb1587d99469ab3720018b13d78ef99b21"
PARENT_REGISTRY = "secondary_timing-acct2-submission-20261202.json"
GRANDPARENT_JOB = "808028"
GRANDPARENT_NAME = "pam4-ti112-settling-acct2"
PARENT_INDICES = range(72)


def load_file(path, pin, name):
    if path.resolve(strict=True) != path or sha256(path.read_bytes()).hexdigest() != pin:
        raise ValueError("Changed submission dependency: " + path.name)
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def dependency_path(key, name):
    return Path(os.environ.get(key, HERE.parent / name)).resolve(strict=True)


provider_path = Path(os.environ.get("PAM4_SKEW_PACKAGE", HERE.parent/"PAM4_TI112_SAMPLER_BALANCE_TT_20261127")).resolve(strict=True)
provider = load_file(provider_path/"skew_submit.py","b12214797c8da2181e7bdd5a65fa4994b90aaa126f20c06fdde806fd2b48f46a","_dec2_skew_submit")
io = provider.io


def account_fields(owner, home):
    io.need(HERE.is_relative_to(home) and provider_path.is_relative_to(home), "Stage both packages under the working account")
    return dict(execution_account=ACCOUNT, second_account_fingerprint=provider.second_account(owner, home),
                second_account_proof_sha256=provider.SECOND_APPROVAL_SHA)


def parent_binding(predecessor_root, home, guard):
    runs = home/"ecen720_28nm"/"runs"
    root = runs / PARENT_ROOT
    io.need(predecessor_root is not None and Path(predecessor_root).absolute() == root,
            "Use the accepted 808029 predecessor root")
    files = {root/"approval.json": PARENT_APPROVAL, root/"submission.json": PARENT_TICKET,
             guard/PARENT_REGISTRY: PARENT_TICKET}
    for path, pin in files.items():
        io.need(path.resolve(strict=True) == path and path.is_file() and io.sha(path) == pin,
                "Original predecessor file identity differs: " + path.name)
    ticket = io.read(root/"submission.json")
    io.need(ticket["job_id"] == PARENT_JOB and ticket["state"] == "accepted" and ticket["array"] == "0-71%6"
            and ticket["root"] == str(root) and ticket["execution_account"] == ACCOUNT
            and ticket["stage"] == "B" and ticket["parent_array_id"] == GRANDPARENT_JOB
            and ticket["dependency"] == "afterok:"+GRANDPARENT_JOB and ticket["approval_sha256"] == PARENT_APPROVAL
            and ticket["manifest_sha256"] == PARENT_SEAL, "Original predecessor approval or acceptance differs")
    package = dependency_path("PAM4_PAIR_PARENT_PACKAGE", PARENT_PACKAGE)
    script = package / "study.sbatch"
    io.need(package.is_relative_to(runs) and package.name == PARENT_PACKAGE
            and str(script) == ticket["argv"][-1] and script.resolve(strict=True) == script
            and io.sha(package/"SHA256SUMS.txt") == PARENT_SEAL, "Wrong accepted parent package")
    return dict(predecessor_root=str(root),parent_array_id=PARENT_JOB,parent_manifest_sha256=PARENT_SEAL,
                parent_approval_sha256=PARENT_APPROVAL,parent_submission_sha256=PARENT_TICKET)


def validate_root(root, home):
    root = Path(root).absolute()
    io.need(root.resolve(strict=True) == root and root.is_dir() and root.name.startswith(PREFIX)
            and len(root.name) > len(PREFIX) and root.parent == home/"ecen720_28nm"/"runs", "Wrong study run root for this account and stage")
    return root


def receipt_paths(root, guard):
    registry = guard/REGISTRY
    mirror = root/"submission.json"
    io.need(all(p.resolve() == p and not p.is_symlink() for p in (registry, mirror)), "Redirected submission receipt")
    return registry, mirror


def approval_binding(package, root, identity):
    io.need(package.name == PACKAGE, "Unexpected interaction package directory")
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
    io.need(auth.get("stage") == STAGE and auth.get("execution_account") == ACCOUNT
            and approval.get("approved") is True and approval.get("stage") == STAGE
            and approval.get("root") == str(root) and approval.get("cases") == CASES
            and approval.get("max_concurrent_cpus") == MAX_LANES
            and all(approval.get(key) == value for key, value in identity.items())
            and approval.get("authorization_sha256") == auth_sha and approval.get("manifest_sha256") == manifest_sha
            and approval.get("portable_sha256") == pins,
            "Study approval differs from its bound stage, account or inputs")
    return dict(approval_sha256=sha256(approval_bytes).hexdigest(), manifest_sha256=manifest_sha)


def submission_argv(package, root, approval_sha, array, dependency):
    io.need(package.name == PACKAGE, "Unexpected interaction package directory")
    label = LABEL
    comment = "ti112"+label+"-"+ALIAS+":"+approval_sha
    argv = ["sbatch", "--parsable", "--array="+array, "--nodes=1", "--ntasks=1", "--cpus-per-task=1",
            "--mem=8G", "--time=02:00:00", "--partition=adademic", "--qos=olympus-academic",
            "--account=all", "--no-requeue", "--export=ALL", "--job-name="+JOB_NAME,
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
    expected_name = PARENT_NAME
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
    io.need(seen == set(PARENT_INDICES), "Missing terminal predecessor elements")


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


def accepted(packet, package, root, binding, parent):
    stage = STAGE
    throttle = packet.get("initial_throttle")
    io.need(type(throttle) is int and 1 <= throttle <= MAX_LANES, "Invalid accepted array throttle")
    array = f"0-{CASES-1}%{throttle}"
    dependency = dependency_from(packet, parent)
    comment, argv = submission_argv(package, root, binding["approval_sha256"], array, dependency)
    command = packet.get("command", {})
    ack = provider.ACK.fullmatch(command.get("stdout", ""))
    expected = dict(schema=SCHEMA, state="accepted", stage=stage, execution_account=ACCOUNT, root=str(root), comment=comment,
                    array=array, argv=argv, dependency=dependency, **binding, **parent)
    io.need(all(key in packet and packet[key] == value for key, value in expected.items())
            and command.get("argv") == argv and command.get("returncode") == 0
            and not command.get("stderr", "missing").strip() and ack and ack[1] == packet.get("job_id")
            and ack[1] not in {GRANDPARENT_JOB,parent["parent_array_id"]}, "Inconsistent accepted receipt; reconcile with Slurm")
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
            parent = parent_binding(packet.get("predecessor_root"), home, guard)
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
        io.need(reply["returncode"]==0 and not reply["stderr"].strip(), "Cannot read approved account queue")
        io.need(parent_id == PARENT_JOB, "Unexpected predecessor")
        conflicts, live = [],set()
        ancestors = {PARENT_JOB:PARENT_NAME, GRANDPARENT_JOB:GRANDPARENT_NAME}
        for row in io.queue(reply["stdout"],self.owner):
            job = row["job_id"]
            base = job.split("_")[0]
            if base in ancestors:
                io.need(re.fullmatch(re.escape(base)+r"(?:_(?:[0-9]|[1-6][0-9]|7[01]))?",job)
                        and row["name"]==ancestors[base], "Live ID differs from the approved ancestor array")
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
            parent = parent_binding(self.predecessor_root, self.home, self.guard)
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
        stage = STAGE
        dependency = dependency_from(dict(controller_command=controller, terminal_command=terminal),parent)
        comment, argv = submission_argv(HERE, self.root, binding["approval_sha256"], array, dependency)
        env = dict(io.environment(), PAM4_STUDY_ROOT=str(self.root), PAM4_STUDY_PACKAGE=str(HERE))
        packet = dict(schema=SCHEMA, state="submitting", stage=stage, execution_account=ACCOUNT, root=str(self.root), array=array,
                      initial_throttle=throttle, intent_utc=self.clock(), comment=comment, argv=argv, dependency=dependency,
                      controller_command=controller, terminal_command=terminal, **binding, **parent)
        io.need(approval_binding(HERE, self.root, self.identity) == binding
                and parent_binding(self.predecessor_root, self.home, self.guard) == parent,
                "Approval or predecessor changed before dispatch")
        io.need(not registry.exists() and not mirror.exists(), "Receipts appeared before dispatch")
        io.atomic(registry, packet)
        try:
            reply = self.command(argv, env)
            match = provider.ACK.fullmatch(reply["stdout"])
            io.need(reply["returncode"] == 0 and not reply["stderr"].strip() and match
                    and match[1] not in {GRANDPARENT_JOB,parent["parent_array_id"]}, "Ambiguous Slurm reply; reconcile using the recorded comment")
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

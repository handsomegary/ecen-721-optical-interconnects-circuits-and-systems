"""Reconcile the zero-execution Olympus incident and replace this pair of arrays once."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

from retry_evidence import collect as collect_evidence


OLD_NAME = "pam4_ti112_long_tt_20261127.OKc4Iq"
NEW_NAME = "pam4_ti112_long_tt_20261127.1s1XJv"
OLD_ID = {"A": "789957", "B": "789958"}
OLD_SHA = {
    "A": "09d431586ffbe6125a0eac58b4d2297204642ed643c4ff9254b1bbedf1cb3f82",
    "B": "fe8069437f427d228f445b077843736e9ed074b9006e12e0923312b7bc9cd3da",
}
APPROVAL_SHA = "5a17ddd1732fea416d29c33bef9a2bb4cf1b899709039dc9a9c07a1c2dc49c0a"
MANIFEST_SHA = "0ceee3a635324f0ef2efac96b8a351a858ee5ef76a81239fedf094094a697701"
INCIDENT_DIR = "incident-789957-789958"


def need(condition, message):
    if not condition:
        raise ValueError(message)


def real_path(path):
    need(path.resolve() == path and not path.is_symlink(), "Redirected path: " + str(path))
    return path


def sync_dir(path):
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def check_package(package):
    """Bind the stock code before importing it or invoking its deep verification."""
    package = real_path(Path(package).absolute())
    manifest = real_path(package / "SHA256SUMS.txt")
    need(sha256(manifest.read_bytes()).hexdigest() == MANIFEST_SHA, "Wrong stock A/B package manifest")
    for line in manifest.read_text(encoding="ascii").splitlines():
        pin, name = line.split("  ", 1)
        file = real_path(package / name)
        need(file.parent == package and sha256(file.read_bytes()).hexdigest() == pin, "Changed stock file " + name)
    return package


def check_roots(grid, sender):
    runs = sender.home / "ecen720_28nm" / "runs"
    old = grid.validate_root(runs / OLD_NAME, sender.home)
    new = grid.validate_root(runs / NEW_NAME, sender.home)
    need(sender.root == new and sender.guard == sender.home / "ECEN721" / grid.GUARD, "Wrong retry root or registry")
    need({p.name for p in old.iterdir()} == {"approval.json", "submission-A.json", "submission-B.json"},
         "Original run has evidence beyond approval and submission receipts")
    for p in old.iterdir():
        need(real_path(p).is_file(), "Original run contains a non-file")
    need(grid.io.sha(old / "approval.json") == APPROVAL_SHA, "Changed original approval")
    need(grid.io.sha(grid.HERE / "SHA256SUMS.txt") == MANIFEST_SHA, "Wrong stock manifest")
    for stage, job in OLD_ID.items():
        file = old / ("submission-" + stage + ".json")
        need(grid.io.sha(file) == OLD_SHA[stage], "Changed original " + stage + " receipt")
        parent_id, parent_pin = (None, None) if stage == "A" else (OLD_ID["A"], OLD_SHA["A"])
        packet = grid.validate_packet(grid.io.read(file), old, stage, APPROVAL_SHA, parent_id, parent_pin)
        need(packet["job_id"] == job, "Wrong original array ID")

    real_path(new / "approval.json")
    marker = real_path(new / "NOT_SUBMITTED.txt")
    need(not marker.exists() or marker.is_file(), "Invalid previous attempt marker")
    approval = sender.core.verify_approval(new, deep=True)
    expected = dict(grid.io.read(old / "approval.json"), root=str(new))
    need(approval == expected and grid.io.read(new / "approval.json") == expected and approval["approved"] is True
         and approval["manifest_sha256"] == MANIFEST_SHA and approval["stages"] == {"A": 108, "B": 108}
         and approval["max_concurrent_cpus"] == 6
         and approval["first_account_fingerprint"] == sha256(str(sender.home).encode()).hexdigest(),
         "Replacement approval must be the same approved first-account batch bound to the designated new root")
    return old, new, approval


def inspect_stage(grid, sender, archive, stage, approval_sha, parent_id, parent_sha):
    """Return the accepted replacement, or None when its submission is safe to plan."""
    registry, mirror = grid.paths(sender.root, sender.guard, stage)
    saved = real_path(archive / registry.name)
    if not saved.exists():
        need(registry.is_file() and grid.io.sha(registry) == OLD_SHA[stage] and not mirror.exists(),
             "Original registry must match its run mirror before rotation: " + stage)
        return None
    need(saved.is_file() and grid.io.sha(saved) == OLD_SHA[stage], "Damaged archived registry: " + stage)
    if not registry.exists():
        need(not mirror.exists(), "Missing live registry for a replacement receipt")
        return None
    packet = grid.io.read(registry)
    need(packet.get("state") == "accepted", "Unresolved Slurm intent; reconcile its comment before continuing")
    ticket = grid.validate_packet(packet, sender.root, stage, approval_sha, parent_id, parent_sha)
    need(ticket["job_id"] not in OLD_ID.values() and ticket["initial_throttle"] == 6, "Unexpected replacement job")
    need(not mirror.exists() or mirror.read_bytes() == registry.read_bytes(), "Conflicting replacement receipt")
    return ticket


def recover(submitter, mode, collect=collect_evidence):
    import grid_submit as grid

    need(mode in ("check", "submit"), "Choose check or submit")
    guard = real_path(submitter.guard)
    # Even the read-only check uses the existing stock lock. A missing lock or
    # registry in this historically submitted incident is not a fresh admission.
    need(guard.is_dir() and real_path(guard / "submit.lock").is_file(), "Missing original account lock")
    with grid.publication_lock(guard):
        old, new, approval = check_roots(grid, submitter)
        approval_sha = grid.io.sha(new / "approval.json")
        archive = real_path(guard / INCIDENT_DIR)
        incident = real_path(archive / "incident.json")
        binding = dict(original_root=str(old), original_ids=OLD_ID, original_receipts_sha256=OLD_SHA,
                       original_approval_sha256=APPROVAL_SHA, replacement_root=str(new),
                       replacement_approval_sha256=approval_sha, manifest_sha256=MANIFEST_SHA)
        if archive.exists():
            names = {p.name for p in archive.iterdir()}
            need(names <= {"incident.json", "submission-A.json", "submission-B.json"}, "Unrecognized incident files")
            need(not names or incident.is_file(), "Archived receipts need their incident binding")
        if incident.exists():
            record = grid.io.read(incident)
            need(record.get("binding") == binding and isinstance(record.get("evidence"), dict),
                 "Inconsistent incident record")

        admitted_a = inspect_stage(grid, submitter, archive, "A", approval_sha, None, None)
        archived_b = archive / "submission-B.json"
        need(not archived_b.exists() or admitted_a is not None, "Stage B rotated before an accepted replacement A")
        parent_id = admitted_a["job_id"] if admitted_a else None
        parent_sha = grid.io.sha(guard / "submission-A.json") if admitted_a else None
        admitted_b = inspect_stage(grid, submitter, archive, "B", approval_sha, parent_id, parent_sha)
        if not admitted_a:
            need({p.name for p in new.iterdir()} <= {"approval.json", "NOT_SUBMITTED.txt"},
                 "Unreceipted data in replacement root")
        elif not admitted_b:
            for p in new.iterdir():
                need(not p.name.startswith("B-") and not (p.name.startswith("case-") and
                     p.name[5:].isdecimal() and int(p.name[5:]) >= 108), "Unreceipted stage-B work")

        evidence = None
        if admitted_b is None:
            # A resumed partial admission must also observe that neither former
            # array was requeued while this process was down.
            evidence = collect(submitter)
            need(isinstance(evidence, dict), "Missing verified terminal evidence")
        jobs = {}
        issued = False
        for stage, ticket in (("A", admitted_a), ("B", admitted_b)):
            parent_id = jobs["A"]["job_id"] if stage == "B" and jobs.get("A") else None
            parent_sha = grid.io.sha(guard / "submission-A.json") if parent_id else None
            if ticket is None:
                blocked = submitter.conflicts(jobs.get("A"))
                if blocked:
                    return dict(status="deferred_existing_project", existing_project_jobs=blocked,
                                jobs={s: t["job_id"] for s, t in jobs.items()})
                if mode == "check":
                    return dict(status="ready", next_stage=stage, jobs={s: t["job_id"] for s, t in jobs.items()})
                if not incident.exists():
                    archive.mkdir(exist_ok=True)
                    sync_dir(guard)
                    grid.io.atomic(incident, dict(binding=binding, evidence=evidence, created_utc=grid.io.now()))
                registry, _ = grid.paths(new, guard, stage)
                saved = archive / registry.name
                if not saved.exists():
                    # During A rotation, the old B registry blocks any stock A
                    # admission following a crash. During B rotation the new A
                    # registry binds the only root allowed to submit B.
                    need(grid.io.sha(registry) == OLD_SHA[stage], "Registry changed during rotation")
                    registry.rename(saved)
                    sync_dir(archive)
                    sync_dir(guard)
                ticket = submitter.issue(stage, 6, approval_sha, approval, parent_id, parent_sha)
                need(ticket["job_id"] not in OLD_ID.values(), "Replacement ACK reused a retired job ID")
                issued = True
            if mode == "submit":
                # Also restores a missing run mirror after a committed positive ACK.
                ticket = submitter.existing(stage, approval_sha, parent_id, parent_sha)
            jobs[stage] = ticket
        return dict(status="accepted" if issued else "already_accepted",
                    jobs={s: t["job_id"] for s, t in jobs.items()}, dependency=jobs["B"]["dependency"],
                    initial_throttles={s: t["initial_throttle"] for s, t in jobs.items()}, cases=216)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("check", "submit"))
    parser.add_argument("--package", type=Path, required=True)
    args = parser.parse_args()
    package = check_package(args.package)
    sys.path.insert(0, str(package))
    import grid_run
    import grid_submit

    _, home = grid_submit.io.local_identity()
    sender = grid_submit.Submitter(grid_run, home / "ecen720_28nm" / "runs" / NEW_NAME)
    print(json.dumps(recover(sender, args.mode), sort_keys=True))


if __name__ == "__main__":
    main()

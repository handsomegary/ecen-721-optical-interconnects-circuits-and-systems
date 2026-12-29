"""Replay the original 800087 diagnostic plans for cases 10 through 71 on the first account."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
import tempfile


HERE = Path(__file__).resolve().parent
SCHEMA = "pam4_ti112_iso_retry_acct1_tt_20261201"
AUTH = HERE / "AUTHORIZATION.json"
MANIFEST = HERE / "SHA256SUMS.txt"
ORIGINAL_NAME = "PAM4_TI112_CML_INPUT_ISOLATION_TT_20261129"
ORIGINAL_ROOT_NAME = "pam4_ti112_cml_input_iso_tt_20261129.ZVV6Em"
ORIGINAL_MANIFEST = "ec05ed82d55f5b34a3d2894813467c9bf43ef7f533d185008d839d9c69d449a6"
ORIGINAL_AUTH = "a13c65a975f00f36fbb9802624d43e6eebf95ba707ade0b3dd92fad99ab82ecb"
INDICES = tuple(range(10,72))
FILES = {"AUTHORIZATION.json", "DEPENDENCIES.md", "HANDOFF_zh_TW.md", "retry.sbatch",
         "submit_retry.py", "test_submit_retry.py", "reconcile_retry.py", "test_reconcile_retry.py",
         "retry_run.py", "test_retry_run.py"}


def need(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def inventory(folder, expected_files=None):
    seen = set()
    for line in (folder/"SHA256SUMS.txt").read_text(encoding="ascii").splitlines():
        pin, name = line.split("  ", 1)
        path = folder/name
        need(name not in seen and Path(name).name == name and path.resolve(strict=True) == path
             and digest(path) == pin, "Changed or redirected package file: " + name)
        seen.add(name)
    need(expected_files is None or seen == expected_files, "Incomplete retry manifest")


source_package = Path(os.environ.get("PAM4_ISO_PACKAGE", HERE.parent/ORIGINAL_NAME)).resolve(strict=True)
need(digest(source_package/"SHA256SUMS.txt") == ORIGINAL_MANIFEST
     and digest(source_package/"AUTHORIZATION.json") == ORIGINAL_AUTH, "Different original 800087 package")
inventory(source_package)
sys.path.insert(0, str(source_package))
import iso_run as original
import submit_retry as queue

need(original.HERE == original.case.HERE == original.queue.HERE == source_package,
     "Original ISO runner, case and submission modules must come from the verified package")


def check_index(index):
    need(type(index) is int and index in INDICES, "Only original case indices 10 through 71 can be replayed")


def verify(deep=True):
    inventory(HERE, FILES)
    auth, native = read(AUTH), read(original.case.AUTH)
    fixed = dict(schema=SCHEMA, execution_account="first", original_array_id="800087", control_array="794080",
                 original_manifest_sha256=ORIGINAL_MANIFEST, original_authorization_sha256=ORIGINAL_AUTH,
                 maximum_solver_runs=len(INDICES), case_indices=list(INDICES),
                 control_report_sha256=native["control_report_sha256"])
    need(all(type(auth.get(k)) is type(v) and auth[k] == v for k,v in fixed.items()),
         "Retry authorization does not identify the original subset and control")
    for key in ("portable_sha256", "controls"):
        need(auth[key] == {str(i): native[key][str(i)] for i in INDICES}, "Retry differs from original plan: "+key)
    for key in ("original_submission_sha256", "original_approval_sha256"):
        need(re.fullmatch(r"[0-9a-f]{64}", auth[key]), "Missing original account evidence")
    original.verify(deep=deep)
    return auth


def canonical_file(path):
    need(path.is_file() and path.resolve(strict=True) == path, "Missing or redirected record: " + path.name)
    return path


def publish_once(path, data):
    """Install complete bytes only if the name is free; retries compare the original bytes."""
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".retry-write-", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        with temporary.open("wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            need(canonical_file(path).read_bytes() == data, "Existing record differs: " + path.name)
    finally:
        temporary.unlink()


def publish_json(path, record):
    publish_once(path, (json.dumps(record, indent=2, sort_keys=True, allow_nan=False)+"\n").encode("utf-8"))


def original_binding(root, source_root, deep):
    auth = verify(deep=False)
    owner, home = original.queue.io.local_identity()
    need(root == queue.validate_root(root, home) and root != source_root, "Expected a separate retry run directory")
    source_root = original.queue.validate_root(source_root, home)
    need(source_root.name == ORIGINAL_ROOT_NAME, "Wrong original run directory for 800087")
    approval = original.verify_approval(source_root, deep=deep)
    ticket = original.queue.checked_receipt(source_root)
    approval_bytes = canonical_file(source_root/"approval.json").read_bytes()
    approval_pin = sha256(approval_bytes).hexdigest()
    source_receipt = digest(canonical_file(source_root/"submission.json"))
    fingerprint = original.queue.first_account(owner, home)
    need(approval["approved"] is True and approval["root"] == str(source_root) and approval["cases"] == 72
         and approval["first_account_fingerprint"] == fingerprint
         and approval["first_account_admission_sha256"] == original.queue.FIRST_ADMISSION
         and approval["manifest_sha256"] == ORIGINAL_MANIFEST and approval["authorization_sha256"] == ORIGINAL_AUTH
         and approval["max_concurrent_cpus"] == 6 and json.loads(approval_bytes) == approval
         and ticket["state"] == "accepted" and ticket["job_id"] == "800087" and ticket["root"] == str(source_root)
         and ticket["manifest_sha256"] == ORIGINAL_MANIFEST and ticket["approval_sha256"] == approval_pin
         and auth["original_approval_sha256"] == approval_pin and auth["original_submission_sha256"] == source_receipt
         and all(approval["portable_sha256"][str(i)] == auth["portable_sha256"][str(i)] for i in INDICES),
         "Original 800087 approval, array, inputs or first-account receipts differ")
    binding = dict(schema=SCHEMA, execution_account="first", root=str(root), original_root=str(source_root),
                   original_array_id="800087", original_manifest_sha256=ORIGINAL_MANIFEST,
                   original_authorization_sha256=ORIGINAL_AUTH, original_submission_sha256=source_receipt,
                   original_approval_sha256=approval_pin, approval_sha256=approval_pin, control_array="794080",
                   cases=len(INDICES), indices=list(INDICES), max_concurrent_cpus=6,
                   first_account_fingerprint=fingerprint, first_account_admission_sha256=original.queue.FIRST_ADMISSION,
                   retry_manifest_sha256=digest(MANIFEST), retry_authorization_sha256=digest(AUTH),
                   portable_sha256=auth["portable_sha256"])
    return binding, approval_bytes


def prepare(root, source_root):
    binding, approval_bytes = original_binding(root, source_root, deep=True)
    if not (root/"retry_binding.json").exists():
        need(all(p.name == "approval.json" or p.name.startswith(".retry-write-") for p in root.iterdir()),
             "Expected a fresh retry root before preparation")
    publish_once(root/"approval.json", approval_bytes)
    publish_json(root/"retry_binding.json", binding)
    return binding


def verify_approval(root, deep=True):
    record = read(canonical_file(root/"retry_binding.json"))
    expected, approval_bytes = original_binding(root, Path(record["original_root"]), deep=deep)
    need(record == expected and canonical_file(root/"approval.json").read_bytes() == approval_bytes,
         "Retry binding or original approval copy differs")
    return expected


def assert_ticket(root, ticket, binding):
    need(ticket["state"] == "accepted" and ticket["root"] == str(root)
         and isinstance(ticket["job_id"], str) and re.fullmatch(r"[1-9][0-9]*", ticket["job_id"])
         and ticket["job_id"] not in ("800087","794080")
         and ticket["approval_sha256"] == binding["approval_sha256"]
         and ticket["original_submission_sha256"] == binding["original_submission_sha256"]
         and ticket["retry_binding_sha256"] == digest(canonical_file(root/"retry_binding.json"))
         and ticket["manifest_sha256"] == binding["retry_manifest_sha256"]
         and ticket["cases"] == len(INDICES) and ticket["indices"] == list(INDICES),
         "Retry case requires the new accepted subset receipt")


def phase_binding(root, index, ticket, facts, phase, binding):
    check_index(index)
    need(facts["portable_sha256"] == binding["portable_sha256"][str(index)]
         and facts["stage"] == "A" and facts["case_index"] == facts["array_task_id"] == index
         and facts["array_id"] == ticket["job_id"] == phase["array_id"]
         and str(facts["slurm_job_id"]) == phase["job_id"]
         and facts["approval_sha256"] == binding["approval_sha256"]
         and facts["submission_sha256"] == digest(canonical_file(root/"submission.json")),
         "New case evidence does not match the original input and accepted retry array")
    directory = root / f"case-{index}"
    return dict(schema=SCHEMA, original_array_id="800087", original_case_index=index,
                original_submission_sha256=binding["original_submission_sha256"],
                original_approval_sha256=binding["approval_sha256"], control_array="794080",
                retry_array_id=ticket["job_id"], retry_job_id=phase["job_id"], retry_root=str(root),
                retry_manifest_sha256=binding["retry_manifest_sha256"], retry_binding_sha256=ticket["retry_binding_sha256"],
                retry_submission_sha256=facts["submission_sha256"], portable_sha256=facts["portable_sha256"],
                control_sha256=facts["settings"]["control_sha256"], native_phase_sha256=digest(directory/"phase_receipt.json"),
                native_measurements_sha256=phase["measurements_sha256"])


def run(root, index, recover=False):
    check_index(index)
    binding = verify_approval(root, deep=False)
    ticket = queue.checked_receipt(root, wait_seconds=0 if recover else 90)
    assert_ticket(root, ticket, binding)
    job = None if recover else original.lane_job(ticket, index)
    approval = read(root/"approval.json")
    directory = root/f"case-{index}"
    with original.parent.case_lock(root, index):
        if not directory.exists():
            need(not recover, "New retry solver results must exist before recovery")
            original.case.execute(root, index, job, ticket, approval)
        directory, facts, status = original.case.evidence(root, index, ticket, approval)
        need(status["case_id"] == f"ti112_cml_input_iso_{index}", "Original solver identity differs")
        if not (directory/"raw_cleanup_complete.json").is_file():
            if not (directory/"phase_receipt.json").is_file():
                original.case.analyze(directory, facts, status)
            original.case.verify_gate_readback(directory)
            phase, _ = original.grid.case.checked_output(directory, facts, status)
            publish_json(directory/"retry_case_receipt.json", phase_binding(root, index, ticket, facts, phase, binding))
            original.grid.case.retire(directory, facts, status)
        phase, _ = original.grid.case.checked(directory, facts, status)
        expected = phase_binding(root, index, ticket, facts, phase, binding)
        need(read(canonical_file(directory/"retry_case_receipt.json")) == expected, "Wrong retry phase receipt")
    return dict(state="measured", **expected, stage_case_pass=phase["stage_case_pass"],
                stage_frontend_pass=None, full_112gs_adc_pass=None)


def report(root):
    binding = verify_approval(root, deep=False)
    approval = read(root/"approval.json")
    ticket = None
    if (root/"submission.json").is_file():
        ticket = queue.checked_receipt(root)
        assert_ticket(root, ticket, binding)
    cases, passed = [], {}
    all_specs = {i:original.design.case_spec(i) for i in range(72)}
    for i in INDICES:
        spec = all_specs[i]
        entry = dict(stage="A", local_index=i, case_index=i, design=spec, diagnostic_only=True,
                     control_stage=spec["control_stage"], control_local_index=spec["control_local_index"],
                     control_global_index=spec["control_case_index"], control_sha256=original.case.control_pin(spec))
        directory = root/f"case-{i}"
        if (directory/"raw_cleanup_complete.json").is_file():
            need(ticket is not None, "Measured retry without an accepted subset receipt")
            directory, facts, status = original.case.evidence(root, i, ticket, approval)
            phase, measures = original.grid.case.checked(directory, facts, status)
            original.case.verify_gate_readback(directory)
            expected = phase_binding(root, i, ticket, facts, phase, binding)
            need(expected == read(canonical_file(directory/"retry_case_receipt.json")), "Retry phase differs")
            rows = [original.with_handoff_residual(row) for row in measures["rows"]]
            passed[i] = phase["stage_case_pass"]
            entry.update(state="measured", array_id=phase["array_id"], job_id=phase["job_id"],
                         portable_sha256=phase["portable_sha256"], stage_case_pass=passed[i],
                         checks=measures["checks"], clock_train=measures["clock_train"], rows=rows,
                         worst_by_node=original.worst_by_node(rows), slice_counts=phase["scoring"]["counts"],
                         slice_gate=phase["scoring"]["gate"], codes=phase["scoring"]["codes"],
                         phase_sha256=expected["native_phase_sha256"], measurements_sha256=phase["measurements_sha256"],
                         retirement_sha256=digest(directory/"retirement_receipt.json"),
                         retry_case_receipt_sha256=digest(directory/"retry_case_receipt.json"))
        else:
            entry["state"] = "incomplete" if directory.exists() else "not_run"
        cases.append(entry)
    groups = [dict(g, diagnostic_only=True) for g in original.grid.groups(all_specs, passed)
              if any(i in INDICES for i in g["histories"].values())]
    return dict(schema=SCHEMA, stage="A", diagnostic_only=True, status="complete" if len(passed)==62 else "in_progress",
                accepted_arrays={"A":ticket["job_id"]} if ticket else {}, planned_cases=len(INDICES),
                completed_cases=len(passed), case_indices=list(INDICES), original_array_id="800087", control_array="794080",
                original_manifest_sha256=ORIGINAL_MANIFEST, original_submission_sha256=binding["original_submission_sha256"],
                original_approval_sha256=binding["approval_sha256"], approval_sha256=binding["approval_sha256"],
                manifest_sha256=binding["retry_manifest_sha256"], authorization_sha256=binding["retry_authorization_sha256"],
                retry_binding_sha256=digest(root/"retry_binding.json"),
                submission_sha256=digest(root/"submission.json") if ticket else None, cases=cases,
                hardware_groups=groups, diagnostic_groups_meeting_original_gates=[g["hardware_group"] for g in groups
                                                                                    if g["stage_group_pass"]],
                passing_hardware_groups=[], stage_frontend_pass=None, full_112gs_adc_pass=None)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    sub.add_parser("verify")
    for name in ("prepare","run","recover","report"):
        parser = sub.add_parser(name)
        parser.add_argument("--root", type=Path, required=True)
        if name == "prepare":
            parser.add_argument("--source-root", type=Path, required=True)
        if name in ("run","recover"):
            parser.add_argument("--index", type=int, choices=INDICES, required=True)
    args = cli.parse_args()
    if args.command == "verify":
        auth = verify()
        result = dict(cases=len(auth["case_indices"]), original_array_id=auth["original_array_id"], control_array="794080")
    else:
        root = args.root.absolute()
        if args.command == "prepare":
            result = prepare(root, args.source_root.absolute())
        elif args.command == "report":
            result = report(root)
        else:
            result = run(root, args.index, recover=args.command=="recover")
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()

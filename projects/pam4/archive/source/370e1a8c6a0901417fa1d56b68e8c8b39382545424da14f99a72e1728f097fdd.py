"""Replay the scientific decision and audit the original 810139 receipts without altering them."""
import argparse
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import re


PACKAGE = "PAM4_TI112_SWITCH_TIMING_ACCT2_TT_20261203"
EXPORT_MANIFEST = "29fd5a3544c7277561a6e698f3d709ec880b8e9fe8249417643f852e0378fd9c"
GATE_CODE = "01d364b0cb2906ab34da38d5350afdec8980f3794355434e62e0c8486f995ad0"
GATE_RECORD = "3b5adceec65af8acd296c0e6d36bc23b23532d5016257d5f7f67c786d118ea92"
PACKAGE_MANIFEST = "99f031a1025ec2cb4389b34d382ea4f8a0f0c133ea62e04137f611b1fd88e451"
BASE = Path(__file__).resolve().parent.parent
DEFAULT_CONTROL = BASE / "PAM4_TI112_RC_DEGEN_TT_20261128_RESULTS" / "rc_report.json"


def need(valid, message):
    if not valid:
        raise ValueError(message)


def digest(raw):
    return sha256(raw).hexdigest()


def verify_export(root):
    """The 09:05 snapshot has a known manifest, including log bytes for every index."""
    manifest = (root / "SHA256SUMS.txt").read_bytes()
    need(digest(manifest) == EXPORT_MANIFEST, "Wrong 810139 export manifest")
    names = set()
    for line in manifest.decode("ascii").splitlines():
        match = re.fullmatch(r"([a-f0-9]{64}) [* ]\./([.a-zA-Z0-9_-]+)", line)
        need(match is not None, "Malformed export manifest")
        expected, name = match.groups()
        path = root / name
        need(name not in names and path.resolve(strict=True) == path, "Repeated or redirected member")
        need(digest(path.read_bytes()) == expected, "Changed export member " + name)
        names.add(name)
    need(len(names) == 285, "Incomplete 09:05 snapshot")
    need({p.name for p in root.iterdir()} == names | {"SHA256SUMS.txt"}, "Snapshot contains unexpected evidence")


def original_gate(package):
    path = package / "pair_gate.py"
    need(package.name == PACKAGE and digest(path.read_bytes()) == GATE_CODE, "Wrong second-account gate")
    need(digest((package / "SHA256SUMS.txt").read_bytes()) == PACKAGE_MANIFEST, "Wrong original package")
    spec = importlib.util.spec_from_file_location("original_810139_gate", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def failed_before_solver(error, output):
    required = ('decision = pair_gate.decision(root, ticket)', 'with exclusive(root/".pair-gate.lock")',
                'fcntl.flock(stream.fileno(),fcntl.LOCK_EX)', 'OSError: [Errno 37] No locks available')
    cursor = 0
    for part in required:
        position = error.find(part, cursor)
        need(position >= 0, "Missing pre-solver ENOLCK traceback evidence")
        cursor = position + len(part)
    need(not output and not error[cursor:].strip(), "Unexpected output from failed index")


def check_skipped(raw, output, error, index, pins):
    row = json.loads(raw)
    job = row.get("job_id")
    need(isinstance(job, str) and job.isdecimal(), "Invalid job identity")
    expected = dict(pins, state="skipped", job_id=job, case_index=index)
    need(row == expected and type(row["case_index"]) is int, "Native skip receipt disagrees with array evidence")
    need(not error and json.loads(output) == dict(row, skip_receipt_sha256=digest(raw)),
         "Native task output disagrees with published receipt")
    return job


def audit(results, package, control):
    root = results.resolve(strict=True)
    verify_export(root)
    original = original_gate(package.resolve(strict=True))
    raw = {name:(root / name).read_bytes() for name in
           ("pair_gate.json","approval.json","submission.json","pair_variable_report.json","pair_fixed_report.json")}
    gate, ticket, approval = [json.loads(raw[name]) for name in ("pair_gate.json","submission.json","approval.json")]
    need(digest(raw["pair_gate.json"]) == GATE_RECORD, "Wrong native gate")
    signature = {k:v for k,v in gate.items() if k != "content_sha256"}
    need(digest(original.canonical(signature)) == gate["content_sha256"], "Native gate checksum mismatch")
    need(ticket["job_id"] == "810139" and ticket["state"] == "accepted" and ticket["array"] == "0-71%6"
         and ticket["parent_array_id"] == "808029" and ticket["dependency"] == "afterok:808029"
         and gate["root"] == ticket["root"] == approval["root"] and approval["approved"] is True
         and ticket["execution_account"] == approval["execution_account"] == "second", "Wrong native allocation")
    pins = dict(array_id=ticket["job_id"], approval_sha256=digest(raw["approval.json"]),
                submission_sha256=digest(raw["submission.json"]), gate_receipt_sha256=GATE_RECORD)
    need(all(gate[k] == pins[k] for k in ("array_id","approval_sha256","submission_sha256"))
         and ticket["approval_sha256"] == pins["approval_sha256"] and gate["parent_array_id"] == "808029"
         and ticket["manifest_sha256"] == approval["manifest_sha256"] == PACKAGE_MANIFEST
         and gate["qualification_sha256"] == digest((package / "QUALIFICATION.json").read_bytes()),
         "Inconsistent 810139 allocation binding")
    reference = control.read_bytes()
    need(digest(reference) == gate["native_report_sha256"] == original.CONTROL, "Wrong 794080 control")
    factors = {}
    for kind in ("variable","fixed"):
        content = raw["pair_" + kind + "_report.json"]
        need(digest(content) == gate["factor_reports_sha256"][kind], "Factor report differs from native receipt")
        factors[kind] = json.loads(content)
    replay = original.evaluate(factors["variable"], factors["fixed"], json.loads(reference))
    need(all(gate[k] == value for k,value in replay.items()) and replay["action"] == "SKIP"
         and replay["reason"] == "insufficient_reciprocal_improvement" and not replay["supporting_families"],
         "The native decision differs from the retained measurement replay")
    jobs = set()
    skipped, failed = [], []
    for index in range(72):
        error = (root / f"switch_timing-810139_{index}.err").read_text(encoding="utf-8")
        output = (root / f"switch_timing-810139_{index}.out").read_bytes()
        receipt = root / f"gate-skip-{index}.json"
        need(not (root / f"case-{index}").exists(), "Unexpected solver case directory")
        if receipt.exists():
            job = check_skipped(receipt.read_bytes(), output, error, index, pins)
            need(job not in jobs, "Duplicated allocation identity")
            jobs.add(job)
            skipped.append(index)
        else:
            failed_before_solver(error, output)
            failed.append(index)
    need(failed == list(range(5)) and skipped == list(range(5,72)), "Unexpected native index coverage")
    return dict(schema="ti112_810139_retained_skip_audit_v1", array_id="810139",
                scientific_disposition=replay["action"], reason=replay["reason"],
                source_families=len(replay["groups"]), supporting_families=replay["supporting_families"],
                native_array_status="incomplete_skip_receipts", authentic_skip_receipts=len(skipped),
                skipped_indices=skipped, pre_solver_enolck_indices=failed, observed_solver_cases=0,
                receipt_manifest_sha256=EXPORT_MANIFEST, native_gate_sha256=GATE_RECORD,
                gate_content_sha256=gate["content_sha256"], control_report_sha256=original.CONTROL,
                factor_reports_sha256=gate["factor_reports_sha256"], stage_frontend_pass=None, full_112gs_adc_pass=None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=BASE / (PACKAGE + "_RESULTS"))
    parser.add_argument("--package", type=Path, default=BASE / PACKAGE)
    parser.add_argument("--control", type=Path, default=DEFAULT_CONTROL)
    args = parser.parse_args()
    print(json.dumps(audit(args.results, args.package, args.control), indent=2, sort_keys=True))

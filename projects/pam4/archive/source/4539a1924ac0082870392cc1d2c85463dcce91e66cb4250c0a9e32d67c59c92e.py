"""Rank retained SAR7 last-bit measurements under the original integer code limits."""

import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILES = {
    "AUTHORIZATION.json", "HANDOFF_zh_TW.md", "audit.py", "evidence.py",
    "ranking.py", "test_audit.py", "test_evidence.py", "test_ranking.py",
}
MANIFEST = HERE / "SHA256SUMS.txt"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify():
    found = set()
    for line in MANIFEST.read_text(encoding="ascii").splitlines():
        checksum, name = line.split("  ", 1)
        if name not in FILES or name in found or digest(HERE / name) != checksum:
            raise ValueError("Invalid manifest entry: " + name)
        found.add(name)
    if found != FILES:
        raise ValueError("Incomplete manifest")
    from evidence import REPORT_SHA
    authorization = json.loads((HERE / "AUTHORIZATION.json").read_bytes())
    if (authorization["report_sha256"] != REPORT_SHA or authorization["case_indices"] != [0, 5, 6]
            or authorization["max_new_solver_runs"] != 0 or authorization["slurm_jobs"] != 0
            or authorization["change_formal_gate"] is not False):
        raise ValueError("Changed analysis scope")
    return {"package_manifest_sha256": digest(MANIFEST), "source_report_sha256": REPORT_SHA,
            "analysis": "sar7_b0_retained_margin_20261121", "solver_runs": 0,
            "case_indices": [0, 5, 6]}


def make_approval(root, report, approved):
    return dict(verify(), source_root=str(root.resolve(strict=True)),
                report=str(report.resolve(strict=True)), approved=approved)


def coarse_pair(cases):
    """Compare only identical six-bit histories in the mirrored physical arms."""
    from evidence import PHASES
    pairs = list(zip(cases[0], cases[5], cases[6], strict=True))
    if len(pairs) != 12:
        raise ValueError("Expected twelve aligned histories")
    for index, (base, first, second) in enumerate(pairs):
        if (any((r["conversion"], r["target"], r["actual_prefix_code"]) !=
                (index, base["target"], base["actual_prefix_code"]) for r in (base, first, second))
                or (first["decision"], second["decision"]) != (0, 1)):
            raise ValueError("Changed upper bits, ordering, or coarse polarity")
    ranges = {}
    for phase in PHASES:
        ranges[phase] = {}
        for name in ("held_lsb", "sense_output_in_adc_lsb"):
            deltas = [b["phases"][phase][name] - a["phases"][phase][name] for _, a, b in pairs]
            ranges[phase][name] = {"min": min(deltas), "max": max(deltas), "mean": sum(deltas)/len(deltas)}
    return {"conversions": len(pairs), "bit0_flips": sum(a["decision"] != b["decision"] for _, a, b in pairs),
            "delta_case6_minus_case5": ranges}


def write_once(path, obj):
    data = (json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=".sar7-", suffix=".tmp")
    staged = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as temp:
            temp.write(data)
        try:
            os.link(staged, path)
        except FileExistsError:
            if path.is_symlink() or path.read_bytes() != data:
                raise ValueError("Output exists with different content")
    finally:
        staged.unlink(missing_ok=True)
    return hashlib.sha256(data).hexdigest()


def run(root, report, approval_file, output):
    if output.resolve().is_relative_to(root.resolve(strict=True)):
        raise ValueError("Use a separate audit output directory to preserve source evidence")
    approval = make_approval(root, report, True)
    if json.loads(approval_file.read_bytes()) != approval:
        raise ValueError("Approval does not match this package, source and scope")
    from evidence import load_evidence
    from ranking import analyze
    cases, pins = load_evidence(root, report)
    measured_codes = {}
    for case_id, rows in cases.items():
        errors = [row["base_code"] - row["target"] for row in rows]
        measured_codes[case_id] = {"signed_errors": errors, "wrong": sum(e != 0 for e in errors),
                                   "maximum_absolute_error": max(map(abs, errors))}
    result = {"analysis": approval["analysis"], "package_manifest_sha256": approval["package_manifest_sha256"],
              "approval_sha256": digest(approval_file), "evidence": pins, "solver_runs": 0,
              "physical_full_tt_pass_from_this_analysis": None,
              "measured_codes": measured_codes,
              "coarse_load_swap": coarse_pair(cases), "baseline_margin_analysis": analyze(cases[0]),
              "observations": cases,
              "interpretation": [
                  "Only the two upper-prefix-preserving coarse load endpoints and the unmodified control are measured.",
                  "Threshold rankings project possible integer codes for frozen upper decisions and one common threshold.",
                  "A threshold on a saved voltage is a diagnostic proxy. It is neither an input-referred offset nor a physical trim setting.",
                  "Four saved phases and unsigned separation latency do not reconstruct a signed regeneration waveform.",
                  "Only a physical full run with the original rails, register, CM and read-window gates can establish TT success."
              ]}
    return write_once(output, result)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    actions = cli.add_subparsers(dest="action", required=True)
    actions.add_parser("verify")
    for action in ("approval-template", "run"):
        parser = actions.add_parser(action)
        parser.add_argument("--root", type=Path, required=True)
        parser.add_argument("--report", type=Path, required=True)
        if action == "run":
            parser.add_argument("--approval", type=Path, required=True)
            parser.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    if args.action == "run":
        print(run(args.root, args.report, args.approval, args.output))
    elif args.action == "verify":
        print(json.dumps(verify(), indent=2))
    else:
        print(json.dumps(make_approval(args.root, args.report, False), indent=2))


if __name__ == "__main__":
    main()

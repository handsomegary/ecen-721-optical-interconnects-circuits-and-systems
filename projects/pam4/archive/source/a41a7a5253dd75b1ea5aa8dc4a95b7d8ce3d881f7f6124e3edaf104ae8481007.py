"""Verify the published analysis package's member inventory."""
from hashlib import sha256
from pathlib import Path

root = Path(__file__).resolve().parent
members = {}
for line in (root / "SHA256SUMS.txt").read_text("ascii").splitlines():
    expected, name = line.split("  ", 1)
    if Path(name).name != name or name in members:
        raise ValueError("Invalid package member")
    member = root / name
    if member.is_symlink() or not member.is_file() or sha256(member.read_bytes()).hexdigest() != expected:
        raise ValueError("Changed package member " + name)
    members[name] = expected
required = {"audit.py", "test_audit.py", "verify.py", "AUTHORIZATION.json", "HANDOFF_zh_TW.md",
            "SUMMARY_zh_TW.md", "analysis_summary.json"}
if set(members) != required:
    raise ValueError("Incomplete package inventory")
print("Analysis package verified")

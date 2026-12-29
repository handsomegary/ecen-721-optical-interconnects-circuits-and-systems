"""Retire only the unused allocations from the accepted 828138 and 828500 runs."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess


PARENT = "828138"
CHILD = "828500"
PINS = {
    PARENT: ("cc22979e96019e7fc64f2c0ba7e682227cea9ed8ee131eb6ca294d53a6715312",
             "c499f5af3ccb1e65921b3baa13a0d5fa3034f4eb6bf51e5a1dc651cb24e74588"),
    CHILD: ("e52709a736428f408ac9291252b54cef799658544a0894dd70d14f5fe03871fb",
            "30b04d245dc10bd7690c1ab169410160e87574db48ed0c6b80146e4be0bc63f4"),
}


class StillRunning(ValueError):
    """A confirmed allocation must reach its natural terminal state."""


def require(ok, message):
    if not ok:
        raise ValueError(message)


def native_ticket(root, job):
    approval_pin, ticket_pin = PINS[job]
    records = []
    for name, pin in (("approval.json", approval_pin), ("submission.json", ticket_pin)):
        raw = (root / name).read_bytes()
        require(hashlib.sha256(raw).hexdigest() == pin, "Native receipt differs for " + job)
        records.append(json.loads(raw))
    approval, ticket = records
    require(approval["approved"] is True and ticket["state"] == "accepted" and
            ticket["job_id"] == job and ticket["execution_account"] == "second" and
            approval["root"] == ticket["root"] == str(root) and ticket["approval_sha256"] == approval_pin,
            "Run root or acceptance differs for " + job)
    return ticket


def inspect_queue(job, output, owner, job_name, root):
    """The expanded live snapshot authorizes only never-started, waiting elements."""
    if job == CHILD:
        require(not any(root.glob("case-*")) and not any(root.glob("gate-skip-*.json")) and
                not (root / "transplant_gate.json").exists(),
                "828500 contains case evidence; preserve and reconcile it first")
    indices = set()
    for line in output.splitlines():
        if not line.strip():
            continue
        fields = [s.strip() for s in line.split("|")]
        require(len(fields) == 7, "Unexpected squeue format")
        base, index, state, elapsed, user, name, reason = fields
        require(base == job and re.fullmatch(r"[0-9]+", index) and
                name == job_name and user == owner, "Job identity changed")
        i = int(index)
        require(0 <= i < 72 and i not in indices, "Unexpected or repeated array element")
        if state in {"RUNNING", "COMPLETING", "CONFIGURING", "SUSPENDED"}:
            raise StillRunning(f"{job}_{i} is {state}; wait and recheck")
        require(state == "PENDING", "Unexpected live state; inspect original accounting")
        require(re.fullmatch(r"(?:0+-)?(?:0+:){1,2}0+", elapsed), "Pending element has recorded runtime")
        if job == PARENT:
            require(i >= 12 and reason in {"JobHeldUser", "JobHeldAdmin"}, "Unexpected parent element or hold state")
        else:
            require(reason.startswith("Dependency"), "Unexpected child wait reason")
        require(not (root / f"case-{i}").exists(), "Existing case evidence; preserve for recovery")
        indices.add(i)
    return sorted(indices)


def live_queue(job, owner):
    args = ["squeue", "--array", "--noheader", "--jobs=" + job, "--user=" + owner,
            "--format=%F|%K|%T|%M|%u|%j|%r"]
    result = subprocess.run(args, capture_output=True, text=True, timeout=60)
    if result.returncode == 0:
        return result.stdout
    if "invalid job id" in result.stderr.lower():
        # A departed controller record cannot be acted on. The recovery planner
        # separately requires native terminal accounting for the original array.
        return ""
    raise RuntimeError("squeue could not verify " + job)


def cancel_args(job, owner, indices):
    require(job in PINS and bool(indices) and all(type(i) is int and
            (12 if job == PARENT else 0) <= i < 72 for i in indices), "Invalid cancel selection")
    return ["scancel", "--user=" + owner, "--state=PENDING", *[f"{job}_{i}" for i in indices]]


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--parent-root", type=Path, required=True)
    cli.add_argument("--child-root", type=Path, required=True)
    cli.add_argument("--apply", action="store_true")
    args = cli.parse_args()
    import os
    import pwd
    owner = pwd.getpwuid(os.getuid()).pw_name
    roots = {PARENT: args.parent_root.resolve(strict=True), CHILD: args.child_root.resolve(strict=True)}
    tickets = {j: native_ticket(roots[j], j) for j in roots}
    child = tickets[CHILD]
    require(child["parent_array_id"] == PARENT and child["predecessor_root"] == str(roots[PARENT]) and
            child["dependency"] == "afterok:" + PARENT and child["parent_submission_sha256"] == PINS[PARENT][1],
            "Child chain differs")
    decisions = {}
    for job, ticket in tickets.items():
        names = [v.split("=", 1)[1] for v in ticket["argv"] if v.startswith("--job-name=")]
        require(len(names) == 1, "Missing job name")
        try:
            decisions[job] = inspect_queue(job, live_queue(job, owner), owner, names[0], roots[job])
        except StillRunning as exc:
            print(json.dumps({"status": "waiting_for_original_allocation", "reason": str(exc),
                              "cancellation_requests": 0}))
            if args.apply:
                raise SystemExit(2)
            return
    print(json.dumps({"operation": "apply" if args.apply else "audit", "pending_indices": decisions}), flush=True)
    if args.apply:
        for job in (CHILD, PARENT):
            if decisions[job]:
                subprocess.run(cancel_args(job, owner, decisions[job]), check=True, timeout=120)
        print("Cancellation requests returned. Verify terminal allocation states with sacct before planning the retry.")


if __name__ == "__main__":
    main()

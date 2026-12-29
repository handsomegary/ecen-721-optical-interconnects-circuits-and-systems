"""Check live Slurm evidence for the November 27 first-account incident."""

from datetime import datetime
import os
import re


FIRST = "789957"
SECOND = "789958"
CASES = set(range(108))
FIRST_TIME = datetime(2026, 11, 27, 6, 8, 14)
LAST_TIME = datetime(2026, 11, 27, 6, 8, 17)
UNASSIGNED = {"", "none", "(none)", "unknown", "(unknown)", "(null)", "n/a",
              "none assigned"}
JOB_NAMES = ("pam4-ti112-grid-a", "pam4-ti112-grid-b")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def task_ids(value):
    """Decode Slurm numeric task IDs and its bracketed range notation."""
    if re.fullmatch(r"[0-9]{1,3}", value):
        ids = {int(value)}
        require(ids <= CASES, "Task outside the approved array")
        return ids
    match = re.fullmatch(r"\[([0-9,:\-]+)(%6)?\](%6)?", value)
    require(match and not (match[2] and match[3]), "Unknown array range: " + value)
    ids = set()
    for part in match[1].split(","):
        item = re.fullmatch(r"([0-9]{1,3})(?:-([0-9]{1,3})(?::([0-9]{1,3}))?)?", part)
        require(item, "Malformed array range: " + value)
        first, last, step = int(item[1]), int(item[2] or item[1]), int(item[3] or 1)
        require(0 <= first <= last < 108 and step > 0, "Range outside the approved array")
        segment = set(range(first, last + 1, step))
        require(ids.isdisjoint(segment), "Overlapping array range: " + value)
        ids.update(segment)
    return ids


def check_accounting(output):
    seen = {FIRST: set(), SECOND: set()}
    counts = {"batch": 0, "extern": 0}
    for line in output.splitlines():
        fields = [field.strip() for field in line.split("|")]
        require(len(fields) == 8, "Unexpected sacct field count")
        job, state, code, elapsed, start, end, reason, nodes = fields
        identity = re.fullmatch(r"(789957|789958)_([^\.]+)(?:\.(\w+))?", job)
        require(identity, "Unexpected job or step: " + job)
        master, component, step = identity.groups()
        ids = task_ids(component)
        cancelled = re.fullmatch(r"CANCELLED(?: by [^\s|]+)?", state)
        if step:
            require(master == FIRST and step in counts and len(ids) == 1,
                    "Unexpected execution step: " + job)
            if step == "batch":
                require(cancelled and code == "0:53", "Unexpected batch outcome: " + job)
            else:
                require(state == "COMPLETED", "Unexpected external step outcome: " + job)
            counts[step] += 1
            continue
        require(seen[master].isdisjoint(ids), "Duplicate accounting records: " + job)
        seen[master].update(ids)
        if master == FIRST:
            require(component.isdigit() and state == "FAILED" and code == "0:53"
                    and elapsed in {"0", "1"}, "Different stage-A failure: " + job)
            began, ended = (datetime.strptime(t, "%Y-%m-%dT%H:%M:%S") for t in (start, end))
            require(FIRST_TIME <= began <= ended <= LAST_TIME
                    and (ended - began).total_seconds() == int(elapsed),
                    "Stage A ran outside the incident window: " + job)
        else:
            # Some Slurm versions fill a never-started allocation's Start with End.
            # The old B receipt independently binds afterok to the failed A array.
            require(cancelled and elapsed == "0" and nodes.lower() in UNASSIGNED
                    and (start.lower() in UNASSIGNED or start == end),
                    "Stage B may have executed: " + job)
            require(reason in {"Dependency", "DependencyNeverSatisfied"} or reason.lower() in UNASSIGNED,
                    "Unexpected stage-B cancellation reason: " + job)
    require(all(ids == CASES for ids in seen.values()), "Incomplete accounting for the two 108-case arrays")
    return {"failed_A": len(seen[FIRST]), "cancelled_B": len(seen[SECOND]), "A_steps": counts}


def collect(submitter):
    """Run under the original guard lock along with the caller's old-root inventory check."""
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("SQUEUE_", "SACCT_")) and key not in {"SLURM_CLUSTERS", "SLURM_FEDERATION"}}
    env.update(LC_ALL="C", TZ="America/Chicago", SLURM_TIME_FORMAT="standard", SLURM_BITSTR_LEN="1024")
    owner = "--user=" + submitter.owner
    acct = submitter.command(["sacct", owner, "--jobs=" + FIRST + "," + SECOND, "--noheader", "--parsable2",
                              "--duplicates", "--starttime=2026-11-27T00:00:00",
                              "--format=JobID%300,State%64,ExitCode,ElapsedRaw,Start,End,Reason%80,NodeList%64"], env)
    require(acct["returncode"] == 0 and not acct["stderr"].strip(), "Could not obtain complete sacct evidence")
    evidence = check_accounting(acct["stdout"])
    # Asking squeue for purged IDs may yield an error. Check the account's two
    # original job names while allowing its replacement arrays to be visible.
    queue = submitter.command(["squeue", owner, "--name=" + ",".join(JOB_NAMES), "--noheader",
                               "--all", "--local", "--array", "--states=all", "--format=%F|%i|%j|%u"], env)
    require(queue["returncode"] == 0 and not queue["stderr"].strip(), "Could not verify the old arrays have left squeue")
    for line in queue["stdout"].splitlines():
        fields = [field.strip() for field in line.split("|")]
        require(len(fields) == 4, "Malformed scoped squeue result")
        master, job, name, user = fields
        require(re.fullmatch(r"[1-9][0-9]*", master)
                and re.fullmatch(master + r"(?:_[0-9]+)?", job)
                and name in JOB_NAMES and user == submitter.owner, "Unexpected scoped squeue result")
        require(master not in (FIRST, SECOND), "An original array is still visible in squeue")
    evidence.update(sacct=acct, squeue=queue, timezone="America/Chicago")
    return evidence

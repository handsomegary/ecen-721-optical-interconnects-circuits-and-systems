"""Make one results-based decision per submitted array using the completed native campaigns."""
from contextlib import contextmanager
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile


CONTROL_SHA = "603dfea3d908d79d042719dc7a77bce36da03a602c029978a927069808c627a3"
SOURCES = {"A": ("805029", ("R0","Rhalf","Rload")), "B": ("805030", ("M1L1","M3L1","M2L2"))}
RECEIPT = "gate_receipt.json"


def need(test, message):
    if not test:
        raise ValueError(message)


def canonical(record):
    return json.dumps(record, sort_keys=True, separators=(",",":"), allow_nan=False).encode()


def publish(path, record):
    """Atomically publish an immutable decision or case receipt; allow an identical replay."""
    need(path.resolve() == path, "Redirected gate output")
    raw = canonical(record) + b"\n"
    if path.exists():
        need(path.read_bytes() == raw, "Conflicting gate output")
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        try:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        except BaseException:
            out.close()
            temp.unlink()
            raise
    try:
        try:
            os.link(temp, path)
        except FileExistsError:
            need(path.read_bytes() == raw, "Concurrent gate decisions differ")
    finally:
        temp.unlink()


@contextmanager
def exclusive(path):
    import fcntl
    need(path.resolve() == path, "Redirected gate lock")
    with path.open("a+b") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        yield


def index_cases(report, stage, receipts, manifests):
    job,modes = SOURCES[stage]
    need(report["study_stage"] == stage and report["execution_account"] == "second"
         and report["status"] == "complete" and report["planned_cases"] == report["completed_cases"] == 72
         and report["accepted_arrays"] == {"A":job} and report["diagnostic_only"] is (stage=="A")
         and report["submission_sha256"] == receipts[stage] and report["manifest_sha256"] == manifests[stage]
         and report["control_report_sha256"] == CONTROL_SHA and report["full_112gs_adc_pass"] is None,
         "Wrong or incomplete account-two native report")
    need((stage == "A" and report["parent_array_id"] is None)
         or (stage == "B" and report["parent_array_id"] == "805029" and report["dependency"] == "afterok:805029"),
         "Wrong historical transfer/aperture linkage")
    cases = report["cases"]
    groups = report["hardware_groups"]
    need(len(cases) == 72 and len(groups) == 24 and {c["case_index"] for c in cases} == set(range(72))
         and len({c["job_id"] for c in cases}) == 72 and all(g["complete"] is True for g in groups),
         "Predecessor histories or receipts incomplete")
    winner = sorted(g["hardware_group"] for g in groups if g["stage_group_pass"] is True)
    need(sorted(report["passing_hardware_groups"]) == ([] if stage=="A" else winner),
         "Inconsistent predecessor winner list")
    need(report["stage_frontend_pass"] is (None if stage=="A" else bool(winner)), "Predecessor verdict differs")
    out = {}
    for c in cases:
        spec = c["design"]
        j = c["control_global_index"]
        key = (j,spec["study_mode"])
        need(c["array_id"] == job and c["state"] == "measured" and c["control_case_index"] == j
             and spec["control_case_index"] == j and c["control_sha256"] and key not in out
             and spec["study_mode"] in modes and len(c["rows"]) == 12
             and [r["conversion"] for r in c["rows"]] == list(range(12)), "Unbound native predecessor case")
        out[key] = c
    indices = set(j for j,_ in out)
    need(len(indices) == 24 and set(out) == {(j,m) for j in indices for m in modes}, "Unmatched native arms")
    return out,winner


def reading(row,edge):
    if not (row["edges_pass"] and row["source_target_pass"]):
        return None
    obs = row["handoff_at_" + edge]
    at = row["measured_edges_s"][1 if edge=="low" else 2]
    if obs is None or at is None:
        return None
    err = obs["target_error_lsb"]
    need(math.isfinite(err) and math.isfinite(at), "Nonfinite precursor measurement")
    return err


def evidence(stage, transfer, aperture, control):
    """Use same physical family/history/slot. Units are signed target-referred LSB."""
    need(control["status"] == "complete" and control["accepted_arrays"] == {"A":"794080"},
         "Wrong RC8 control source")
    native = {c["case_index"]:c for c in control["cases"]}
    indices = {j for j,_ in transfer}
    need(indices == {j for j,_ in aperture}, "Transfer and aperture use different controls")
    examined, supports, worst = 0, 0, None
    families = {}
    for j in sorted(indices):
        base = native[j]
        family = base["design"]["hardware_group"]
        history = base["design"]["stimulus"]
        arms = {m:records[(j,m)] for records,s in ((transfer,"A"),(aperture,"B")) for m in SOURCES[s][1]}
        need(base["state"] == "measured" and base["design"]["bypass_tau_ps"] == 8 and all(
             c["control_sha256"] == base["portable_sha256"] and c["control_phase_sha256"] == base["phase_sha256"]
             and c["control_measurements_sha256"] == base["measurements_sha256"]
             and c["design"]["control_hardware_group"] == family and c["design"]["stimulus"] == history
             for c in arms.values()), "Baseline trial or receipt mismatch")
        count = families.setdefault(family, {"valid_native_slots":0,"matched_slots":0,"unavailable_slots":0,"supporting_slots":0})
        for k, original in enumerate(base["rows"]):
            rows = {m:c["rows"][k] for m,c in arms.items()}
            need(original["conversion"] == k and all(all(r[key] == original[key] for key in
                 ("conversion","target_code","target_diff_V","intended_edges_s")) for r in rows.values()),
                 "Precursor target or aperture schedule mismatch")
            for edge, window in (("low","master_to_low"),("main","low_to_main")):
                e = reading(original,edge)
                if e is None:
                    count["unavailable_slots"] += 1
                    continue
                count["valid_native_slots"] += 1
                examined += 1
                vals = {m:reading(r,edge) for m,r in rows.items()}
                if stage=="A":
                    trace = original["rc_transient"][window]
                    if trace is None or vals["R0"] is None or vals["Rload"] is None:
                        count["unavailable_slots"] += 1
                        continue
                    excursion = trace["handoff_peak_to_peak_lsb"]
                    need(math.isfinite(excursion) and excursion >= 0, "Invalid measured window excursion")
                    gain = max(abs(e),abs(vals["Rload"])) - abs(vals["R0"])
                    strength = min(excursion,gain)
                    details = dict(r0_lsb=vals["R0"],rload_lsb=vals["Rload"],r0_abs_improvement_lsb=gain,
                                   native_window_peak_to_peak_lsb=excursion)
                else:
                    modes = ("M2L2",) if edge=="low" else ("M1L1","M3L1")
                    if any(vals[m] is None for m in modes):
                        count["unavailable_slots"] += 1
                        continue
                    observed = [e,*(vals[m] for m in modes)]
                    strength = max(observed)-min(observed)
                    details = dict(signed_arm_lsb={m:vals[m] for m in modes},span_lsb=strength)
                count["matched_slots"] += 1
                if abs(e) <= 1.0 or strength < 1.0:
                    continue
                supports += 1
                count["supporting_slots"] += 1
                if worst is None or strength > worst["strength_lsb"]:
                    worst = dict(control_case=j,family=family,stimulus=history,conversion=k,edge=edge,
                                 native_lsb=e,strength_lsb=strength,**details)
    need(all(c["matched_slots"] > 0 for c in families.values()), "No valid matched slots in a precursor family")
    if supports == 0:
        need(all(c["unavailable_slots"] == 0 for c in families.values()),
             "Predecessor slots missing; absence of a stage signature is unresolved")
    return dict(examined_native_slots=examined, supporting_slots=supports, families=families, witness=worst)


def export_report(package, root, env, expected_manifest):
    raw = (package/"SHA256SUMS.txt").read_bytes()
    need(sha256(raw).hexdigest() == expected_manifest, "Changed predecessor package manifest")
    for line in raw.decode("ascii").splitlines():
        pin,name=line.split("  ",1)
        path=package/name
        need(Path(name).name==name and path==path.resolve(strict=True)
             and sha256(path.read_bytes()).hexdigest() == pin, "Changed predecessor report dependency")
    result = subprocess.run([sys.executable, "-B", str(package/"study_run.py"), "report", "--root", str(root)],
                            cwd=package, env=env, check=True, stdout=subprocess.PIPE)
    return json.loads(result.stdout), sha256(result.stdout).hexdigest()


def measure(queue,stage):
    _,home = queue.io.local_identity()
    paths = queue.known_legacy(home)
    env = dict(os.environ,PAM4_STUDY_PREDECESSOR_PACKAGE=str(paths["A_package"]))
    controlpath = Path(os.environ["PAM4_CONTROL_REPORT"]).resolve(strict=True)
    controlbytes = controlpath.read_bytes()
    need(sha256(controlbytes).hexdigest() == CONTROL_SHA, "Wrong 794080 control bytes")
    control = json.loads(controlbytes)
    pins = {}
    arms = {}
    manifests = {"A":queue.LEGACY_A_SHA,"B":queue.LEGACY_B_SHA}
    for phase in ("A","B"):
        package, run = paths[phase+"_package"], paths[phase+"_root"]
        report, pins[phase] = export_report(package, run, env, manifests[phase])
        arms[phase], winner = index_cases(report,phase,queue.LEGACY_RECEIPTS,manifests)
    if winner:
        return dict(action="skip",reason="805030_physical_frontend_pass",passing_hardware_groups=winner,
                    native_report_sha256=pins,control_report_sha256=CONTROL_SHA,evidence=None)
    delta = evidence(stage,arms["A"],arms["B"],control)
    go = delta["supporting_slots"] > 0
    return dict(action="run" if go else "skip",reason="measured_stage_signature" if go else "no_measured_stage_signature",
                passing_hardware_groups=[],native_report_sha256=pins,control_report_sha256=CONTROL_SHA,evidence=delta)


def checked(path,binding):
    need(path == path.resolve(strict=True), "Redirected gate receipt")
    record = json.loads(path.read_bytes())
    checksum = record["content_sha256"]
    need(checksum == sha256(canonical({k:v for k,v in record.items() if k!="content_sha256"})).hexdigest()
         and all(record[k] == v for k,v in binding.items())
         and record["action"] in ("run","skip"), "Gate receipt digest or lineage differs")
    return record


def get(root,queue,stage,ticket,approval_pin,submission_pin,readonly=False):
    binding = dict(schema="pam4_ti112_dec2_gate_v1",stage=stage,root=str(root),array_id=ticket["job_id"],
                   approval_sha256=approval_pin,submission_sha256=submission_pin,
                   parent_array_id=ticket["parent_array_id"],parent_manifest_sha256=ticket["parent_manifest_sha256"])
    path = root/RECEIPT
    if path.is_file():
        return checked(path,binding)
    if readonly:
        return None
    # On Olympus this advisory lock covers the two native report collections.  Other slots
    # read the same atomic decision and never re-collect the native arrays.
    with exclusive(root/".gate.lock"):
        if not path.is_file():
            value = dict(binding, **measure(queue,stage))
            value["content_sha256"] = sha256(canonical(value)).hexdigest()
            publish(path,value)
        return checked(path,binding)

"""Read-only exception inventory and non-authoritative measurements, 857044 only.

Run from the verified original package. No changes to the original measurement,
admission, or reporting code. No simulation, submission, recovery, or cleanup.
"""
from bisect import bisect_left
from hashlib import sha256
import json
import math
from pathlib import Path
import sys

PKG = "PAM4_TI112_CML_CROSS44_ACCT2_TT_20261217"
MANIFEST = "d7747571ec7362dbacf5f653caf2399f78dbd22dabf8388840cfa5de17da3bb6"
PINS = {"approval.json": "30e2e0ff2922e9aaae38ffdf16ff8cf53becf7d6bb23f56f0c73feee299f0c49",
        "submission.json": "87811e8b26b33768d140ebb012b34c65065fa2091b06a2ed04db067a7c90110d"}
FAIL = "Release witness: multiple off-grid events"


def need(ok, message):
    if not ok:
        raise ValueError(message)


def pin(path, expected):
    need(path.is_file() and path.resolve(strict=True) == path and
         sha256(path.read_bytes()).hexdigest() == expected, "File identity changed: " + path.name)


def original(folder):
    need(folder == folder.resolve(strict=True) and folder.name == PKG, "Wrong original package")
    manifest = folder / "SHA256SUMS.txt"
    pin(manifest, MANIFEST)
    names = set()
    for line in manifest.read_text("ascii").splitlines():
        expected, name = line.split("  ", 1)
        need(Path(name).name == name and name not in names, "Bad manifest")
        pin(folder / name, expected)
        names.add(name)
    need({p.name for p in folder.iterdir() if p.is_file()} == names | {manifest.name}, "Package changed")
    sys.path.insert(0, str(folder))


def retained(case, directory, facts, status):
    """Use the original checked parser, scoring and native observations in memory."""
    _, old, _, source, _, _ = case.parent.stack()
    source.base.run.__globals__["original"].verify_effective_scale((directory/"spectre.log").read_bytes())
    review = source.base.review
    inventory = status["raw_inventory"]
    need(sum(r["bytes"] for r in inventory) <= case.parent.MAX_TOTAL, "Invalid inventory")
    trace, = [r for r in inventory if r["path"] in ("raw/tranResponse.tran", review.RAW_NAME)]
    need(trace["bytes"] == 152384071, "Different case-2 trace")
    wave, settings = facts["wave"], facts["settings"]
    selected = case.admitted_probes(settings)
    need(selected <= {"time", *wave["saved_signals"]}, "Missing probes")
    parsed = review.safe_raw(directory, status, trace["path"].removeprefix("raw/"),
        parser=lambda p: review.parse_selected(p, required=selected, max_bytes=case.parent.MAX_FILE),
        max_bytes=case.parent.MAX_FILE)
    need(parsed.sha256 == trace["sha256"] and parsed.sweep_names == ["time"] and
         all(parsed.unit(k) == ("s" if k == "time" else "V") for k in selected), "Wrong trace")
    values = parsed.values
    score = old.scoring.score_full(values, wave, source.score)
    score["evaluation_authority"] = case.grid.case.SCHEMA
    m = case.parent.observe(values, wave, settings, source.score, old.full_pass(score))
    case.capture_transients(m["rows"], values, wave, settings, source.score)
    case.capture_sample_path(m["rows"], values, wave, settings, source.score)
    m["bank4_rise"] = case.gap_evidence(values, wave, settings)
    return m, score, values, parsed.sha256


def rejected(fn, reason, *args):
    try:
        fn(*args)
    except ValueError as err:
        if str(err) != reason:
            raise
    else:
        raise ValueError("Original aggregate rejection did not reproduce")


def inventory(rw, rows, values, wave, settings):
    """Cross-check actual bracket indices against the unmodified per-slot records."""
    need(settings["study_mode"] == "CROSS44" and settings["case"]["index"] == 2 and
         [r["conversion"] for r in rows] == list(range(12)), "Wrong trial")
    rejected(rw.attach, FAIL, rows, values, wave, settings)
    need(all("release_witness" not in r for r in rows), "Partial capture")
    times, dt = values["time"], wave["strobe_s"]
    need(len(times) == 27404 and dt == 2.5e-13 and
         all(math.isfinite(t) and round(t/dt) == j for j,t in enumerate(times)) and
         all(.99*dt <= b-a <= 1.01*dt for a,b in zip(times,times[1:])), "Axis mismatch")
    rails = rw.REQUIRED_NODES
    seen, events, copies = {}, [], []
    for row in rows:
        i = row["conversion"]
        touched = {}
        def sample(key, at):
            hi = bisect_left(times, at)
            lo = hi if times[hi] == at else hi-1
            need(0 <= lo <= hi < len(times), "Outside axis")
            for side, j in enumerate((lo, hi)):
                if abs(times[j]-j*dt) >= 1e-18:
                    touched.setdefault(j, []).append((key, side))
            return [times[lo],times[hi]], {n:[values[n][lo],values[n][hi]] for n in rails}
        def observe(j):
            return times[j-1],times[j],times[j+1],{n:values[n][j] for n in rails}
        rec = rw._record(row, wave, settings, sample, observe)
        need(len(rec["points"]) == 9 and len(touched) <= 1, "Slot inventory mismatch")
        copy = dict(row, release_witness=rec)
        rw.verify([copy], wave, settings)
        copies.append(copy)
        e = rec.get("grid_exception")
        need(bool(touched) == (e is not None), "Undeclared shift")
        if e is None:
            continue
        j, = touched
        left,t,right,volts = observe(j)
        need(j == e["grid_index"] and j not in seen and i == e["conversion"] and
             t == e["original_sample_s"] and [left,right] == e["neighbors_s"] and
             volts == e["sample_voltage"] and 1e-18 <= abs(t-j*dt) <= 6.8e-18 and
             max(abs(times[k]-k*dt) for k in (j-1,j+1)) < 1e-18 and
             e["affected_brackets"] == [key for key,side in touched[j]], "Event mismatch")
        seen[j] = i
        endpoints = []
        for key,side in touched[j]:
            p = rec["points"][key]
            need(p["trace_bracket_s"][side] == t and
                 all(p["bracket_voltage"][n][side] == volts[n] for n in rails), "Rail mismatch")
            endpoints.append(dict(point_ps=key, side=("left","right")[side],
                                  bracket_s=p["trace_bracket_s"], requested_s=p["time_s"]))
        events.append(dict(conversion=i, target=e["target"], grid_index=j, nominal_s=j*dt,
            actual_s=t, offset_as=(t-j*dt)*1e18, neighbors_s=[left,right],
            neighbor_offsets_as=[(times[k]-k*dt)*1e18 for k in (j-1,j+1)],
            endpoints=endpoints, rail_count=len(rails),
            rail_sha256=sha256(json.dumps(volts,sort_keys=True,allow_nan=False).encode()).hexdigest()))
    need(2 <= len(events) <= 12 and len({e["conversion"] for e in events}) == len(events),
         "Not distinct release slots")
    rejected(rw.verify, "Release witness: duplicate exception", copies, wave, settings)
    return dict(release_events=events, unique_release_indices=len(seen), axis_samples=len(times),
                axis_indices_ge_1as=sum(abs(t-j*dt) >= 1e-18 for j,t in enumerate(times)),
                release_points=108, per_slot_replay=True, original_rejection=FAIL), copies


def summarize(bd, records):
    """Original slot arithmetic only. No replacement report, phase, or candidate."""
    base, _ = bd.reference()
    cases, summaries = [], []
    for i,(m,score) in enumerate(records):
        spec = m["case"]
        need(i == spec["index"] and spec["hold_fF"] == (2.5 if i<3 else 5.) and
             spec["stimulus"] == bd.HISTORY[i%3] and len(m["rows"]) == 12, "Wrong observation order")
        slots = [bd.slot(r,raw,code,j) for j,(r,raw,code) in
                 enumerate(zip(m["rows"],score["raw_decisions"],score["codes"],strict=True))]
        counts = bd.budget(dict(m, slice_counts=score["counts"], slice_gate=score["gate"]), slots)
        old = base["cases"][i]
        need(old["case_index"] == i and old["hold_fF"] == spec["hold_fF"] and
             old["stimulus"] == spec["stimulus"], "Baseline mismatch")
        pairs = []
        for j,(a,b) in enumerate(zip(slots,old["slots"],strict=True)):
            need(a["conversion"] == b["conversion"] == j and
                 a["expected_code"] == b["expected_code"] == bd.TARGETS[j], "Slot mismatch")
            pairs.append(dict(conversion=j,target_code=a["expected_code"],trial=a,retx2=b))
        cases.append(dict(case_index=i,hold_fF=spec["hold_fF"],slots=pairs))
        summary = dict(case_index=i, from_retained_trace=(i==2),
                       readable=counts["available_comparator_codes"], wrong=counts["wrong_comparator_codes"],
                       unresolved_bits=84-counts["resolved_raw_trials"],
                       max_abs_code_error=counts["maximum_abs_comparator_code_error"],
                       checks=counts["original_checks"], slice_checks=counts["original_slice_checks"])
        summary["exceptions"] = [{k:e[k] for k in ("conversion","target","grid_index","offset_s",
                                                  "neighbors_s","affected_brackets")}
                                 for r in m["rows"] if (e:=r["release_witness"].get("grid_exception"))]
        summary["hold38_native_max_delta_lsb"] = max(abs(r["primary_hold_at_master"]["target_error_lsb"]
             -s["values"]["hold38_lsb"]) for r,s in zip(m["rows"],slots,strict=True))
        summary["by_slot"] = [{k:s["values"][k] for k in
            ("hold38_lsb","hold38p75_lsb","hold41_lsb","hold55_lsb","hold65_lsb",
             "bus38_lsb","cml_output41_lsb","cml_output55_lsb","cml_output65_lsb",
             "handoff55_lsb","handoff65_lsb","handoff55_cm_mV","handoff65_cm_mV")}
            for s in slots]
        summaries.append(summary)
    need(len(cases)==6, "Incomplete paired data")
    return dict(cases=summaries, targets=bd.TARGETS,
                history_metrics=bd.history_metrics.summarize(cases,bd.TARGETS))


def run(root, mode):
    original(Path.cwd())
    import bridge_direct as bd
    import study_run as sr
    case = sr.case
    need(root.resolve(strict=True)==root and sr.HERE==Path.cwd()==bd.HERE and
         sr.design.MODES==("CROSS44",) and sr.queue.CASES==6, "Wrong run")
    for name,digest in PINS.items():
        pin(root/name,digest)
    approval = sr.verify_approval(root)
    ticket = sr.queue.checked_receipt(root,wait_seconds=0)
    need(ticket["job_id"]=="857044" and ticket["approval_sha256"]==PINS["approval.json"], "Ticket")
    for path in [root/"study_report.json",root/"paired_comparison.json",root/"bridge_contrasts.json",
                 *(root/"case-2"/x for x in ("measurements.json","phase_receipt.json","raw_cleanup_complete.json")),
                 *(root/f"cml-coupling44-analyzing-{k}" for k in range(6))]:
        need(not path.exists() and not path.is_symlink(), "State changed since halt")
    directory,facts,status = case.evidence(root,2,ticket,approval)
    need(status["solver_completion_errors"]==0, "Solver error")
    m,score,values,trace = retained(case,directory,facts,status)
    wave,settings = facts["wave"],facts["settings"]
    audit,copies = inventory(case.release_witness,m["rows"],values,wave,settings)
    result = dict(array="857044",case_index=2,mode=mode,diagnostic_only=True,
                  original_status="blocked",official_recovery=False,stage_frontend_pass=None,
                  full_112gs_adc_pass=None,manifest_sha256=MANIFEST,receipts=PINS,
                  case_sha256=sr.digest(directory/"case.json"),status_sha256=sr.digest(directory/"run_status.json"),
                  transient_sha256=trace,portable_sha256=facts["portable_sha256"],audit=audit)
    if mode=="contrast":
        case.verify_gap(m["bank4_rise"],wave,settings)
        m["assist_clock_train"]=case.clock_train(values["time"],values,wave,settings["study_mode"])
        case.verify_measurement_paths(m,facts,{"scoring":score})
        case.verify_raw_readback(m["rows"],score["raw_decisions"],wave)
        records = []
        for i in range(6):
            if i==2:
                records.append((dict(m,rows=copies),score))
                continue
            d,f,s = case.evidence(root,i,ticket,approval)
            phase,measured = sr.grid.case.checked(d,f,s)
            sr.verify_measurements(measured,f,phase)
            records.append((measured,phase["scoring"]))
        result["provisional_only"]=summarize(bd,records)
        for i,c in enumerate(result["provisional_only"]["cases"]):
            if i!=2:
                need([(e["conversion"],e["target"],e["grid_index"]) for e in c["exceptions"]]
                     == ([] if i==3 else [(2,127,4725)]), "Completed case exception differs")
    return result


if __name__=="__main__":
    need(len(sys.argv)==3 and sys.argv[1] in ("events","contrast"), "Use events|contrast ROOT")
    print(json.dumps(run(Path(sys.argv[2]),sys.argv[1]),sort_keys=True,allow_nan=False))

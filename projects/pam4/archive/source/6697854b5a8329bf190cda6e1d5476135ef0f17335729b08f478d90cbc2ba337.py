"""Same-batch, read-only diagnostics for 857234 and 857240. Never write into the source."""
from bisect import bisect_left
from hashlib import sha256
import json
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
CONFIGS = json.loads((HERE/"pins.json").read_bytes())
GOOD = (0,1,3,4,5)
FAIL = "Release witness: multiple off-grid events"


def need(ok, message):
    if not ok:
        raise ValueError(message)


def pin(path, expected):
    need(path.is_file() and path.resolve(strict=True) == path and
         sha256(path.read_bytes()).hexdigest() == expected, "File identity changed: " + path.name)


def original(folder):
    job, = [j for j,c in CONFIGS.items() if c["package"] == folder.name]
    cfg = CONFIGS[job]
    need(folder == folder.resolve(strict=True) and folder.name == cfg["package"], "Wrong original package")
    manifest = folder / "SHA256SUMS.txt"
    pin(manifest, cfg["manifest"])
    names = set()
    for line in manifest.read_text("ascii").splitlines():
        expected, name = line.split("  ", 1)
        need(Path(name).name == name and name not in names, "Bad manifest")
        pin(folder / name, expected)
        names.add(name)
    need({p.name for p in folder.iterdir() if p.is_file()} == names | {manifest.name}, "Package changed")
    sys.path.insert(0, str(folder))
    return job, cfg


def retained(case, directory, facts, status):
    """Use the original checked parser, scoring and native observations in memory."""
    _, old, _, source, _, _ = case.parent.stack()
    source.base.run.__globals__["original"].verify_effective_scale((directory/"spectre.log").read_bytes())
    review = source.base.review
    inventory = status["raw_inventory"]
    need(sum(r["bytes"] for r in inventory) <= case.parent.MAX_TOTAL, "Invalid inventory")
    trace, = [r for r in inventory if r["path"] in ("raw/tranResponse.tran", review.RAW_NAME)]
    need(0 < trace["bytes"] <= case.parent.MAX_FILE and (facts["array_id"] != "857234" or trace["bytes"] == 152384038), "Different case-2 trace")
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


def inventory(rw, rows, values, wave, settings, arm):
    """Cross-check actual bracket indices against the unmodified per-slot records."""
    need(settings["study_mode"] == arm and settings["case"]["index"] == 2 and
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



def summarize(bd, m, score, i):
    spec = m["case"]
    need(i == spec["index"] and spec["hold_fF"] == (2.5 if i<3 else 5.) and
         spec["stimulus"] == bd.HISTORY[i%3] and len(m["rows"]) == 12, "Wrong observation order")
    slots = [bd.slot(r,raw,code,j) for j,(r,raw,code) in
             enumerate(zip(m["rows"],score["raw_decisions"],score["codes"],strict=True))]
    counts = bd.budget(dict(m, slice_counts=score["counts"], slice_gate=score["gate"]), slots)
    original = counts.pop("stage_case_pass")
    exc = [{k:e[k] for k in ("conversion","target","grid_index","offset_s","neighbors_s","affected_brackets")}
           for r in m["rows"] if (e:=r["release_witness"].get("grid_exception"))]
    need((len(exc)>1) == (i==2), "Unexpected release status")
    rows = []
    for slot,row in zip(slots,m["rows"],strict=True):
        v = slot["values"]
        p = row["release_witness"]["points"]["37.5"]["nodes"]
        keep = {k:x for k,x in v.items() if k.startswith(("hold","bus","handoff","cml_output","b0_","source"))}
        keep["hold37p5_minus_bus_lsb"] = (p["hold"]["diff_V"]-p["bus"]["diff_V"])/bd.LSB
        bits = slot["bits"]
        rows.append(dict(conversion=slot["conversion"],target=slot["expected_code"],values=keep,
            bits_msb_to_lsb=bits,first_unresolved=None if None not in bits else 6-bits.index(None),
            code=slot["comparator_code"],register=slot["registered_565_code"]))
    return dict(index=i,hold_fF=spec["hold_fF"],stimulus=spec["stimulus"],provisional_only=(i==2),
                original_case_pass=None if i==2 else original,counts=counts,exceptions=exc,
                bank4_rise=len(m["bank4_rise"]),slots=rows)


def run(root, operation, witness=None):
    job, cfg = original(Path.cwd())
    import bridge_direct as bd
    import study_run as sr
    case = sr.case
    need(root.resolve(strict=True)==root and sr.HERE==Path.cwd()==bd.HERE and
         sr.design.MODES==(cfg["mode"],) and sr.queue.CASES==6, "Wrong run")
    for name,digest in cfg["receipts"].items():
        pin(root/name,digest)
    approval = sr.verify_approval(root)
    ticket = sr.queue.checked_receipt(root,wait_seconds=0)
    need(ticket["job_id"]==job and ticket["approval_sha256"]==cfg["receipts"]["approval.json"]
         and approval["portable_sha256"]==cfg["portable"], "Ticket or inputs changed")
    files = ("measurements.json","phase_receipt.json","raw_cleanup_complete.json","retirement_receipt.json")
    def unchanged():
        for path in [root/"study_report.json",root/"study_report.tmp",root/"study_report.sha256",
                     root/"paired_comparison.json",root/"bridge_contrasts.json",
                     *(root/"case-2"/x for x in files),
                     *(root/f"cml-stepmemory-analyzing-{k}" for k in range(6))]:
            need(not path.exists() and not path.is_symlink(), "State changed since halt")
    unchanged()
    result = dict(array=job,arm=cfg["mode"],diagnostic_only=True,original_status="blocked",
                  official_recovery=False,stage_frontend_pass=None,full_112gs_adc_pass=None,
                  manifest_sha256=cfg["manifest"],receipts=cfg["receipts"],operation=operation)
    if operation=="completed":
        cases=[]
        for i in GOOD:
            d,f,s=case.evidence(root,i,ticket,approval)
            need(s["solver_completion_errors"]==0 and all((d/x).is_file() and not (d/x).is_symlink()
                 for x in files), "Incomplete finished case")
            phase,measured=sr.grid.case.checked(d,f,s)
            sr.verify_measurements(measured,f,phase)
            rec=summarize(bd,measured,phase["scoring"],i)
            rec.update(portable_sha256=f["portable_sha256"],native_sha256={x:sr.digest(d/x) for x in files})
            cases.append(rec)
        result["cases"]=cases
    else:
        directory,facts,status = case.evidence(root,2,ticket,approval)
        need(status["solver_completion_errors"]==0, "Solver error")
        m,score,values,trace = retained(case,directory,facts,status)
        wave,settings = facts["wave"],facts["settings"]
        audit,copies=inventory(case.release_witness,m["rows"],values,wave,settings,cfg["mode"])
        result.update(case_index=2,case_sha256=sr.digest(directory/"case.json"),
                      status_sha256=sr.digest(directory/"run_status.json"),transient_sha256=trace,
                      portable_sha256=facts["portable_sha256"],audit=audit)
        if operation=="provisional":
            need(witness.is_file() and not witness.is_symlink() and
                 json.loads(witness.read_bytes())==dict(result,operation="events"),"Events changed")
            case.verify_gap(m["bank4_rise"],wave,settings)
            m["assist_clock_train"]=case.clock_train(values["time"],values,wave,settings["study_mode"])
            case.verify_measurement_paths(m,facts,{"scoring":score})
            case.verify_raw_readback(m["rows"],score["raw_decisions"],wave)
            result["provisional_only"]=summarize(bd,dict(m,rows=copies),score,2)
    unchanged()
    return result


if __name__=="__main__":
    op,*paths=sys.argv[1:]
    need(op in ("completed","events","provisional") and len(paths)==1+(op=="provisional"),
         "Use completed|events ROOT or provisional ROOT EVENTS")
    print(json.dumps(run(Path(paths[0]),op,Path(paths[1]) if len(paths)>1 else None),
                     sort_keys=True,allow_nan=False))

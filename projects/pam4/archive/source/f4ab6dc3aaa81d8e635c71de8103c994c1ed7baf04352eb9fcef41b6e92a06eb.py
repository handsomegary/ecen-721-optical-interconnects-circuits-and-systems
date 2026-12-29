"""Compare clocked dummy switches, identical static dummies and measured no-dummy controls."""
import argparse
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path


HERE = Path(__file__).resolve().parent
CONTROL_SHA = "765efeb8d80d15e223739d8835ada17819afa6ed610e35739f16a677f5f575a8"
ARMS = ("clocked", "static", "no_dummy")
FACTORS = ("parallel_cells", "primary_nmos_parallel", "primary_pmos_parallel", "source_ohm",
           "load_per_cell_ohm", "degeneration_ohm", "hold_fF", "stimulus")
HISTORIES = {"plateau", "alternate", "multilevel"}
EARLY = (-3, -1.5, -0.5, 0, 0.5, 1.5, 3)
LATE = (8, 12, 14.5, 17, 27)
EVENT_FIELDS = ("hold_target_lsb", "bus_target_lsb", "hold_minus_bus_lsb", "hold_cm_V")


def need(test, message):
    if not test:
        raise ValueError(message)


def finite(value):
    need(type(value) in (int, float) and isfinite(value), "Invalid observation")
    return value


def difference(a, b):
    return None if a is None or b is None else a-b


def contrasts(values):
    values = dict(values)
    values["clocked_minus_static"] = difference(values["clocked"], values["static"])
    if "no_dummy" in values:
        for arm in ("clocked", "static"):
            values[arm+"_minus_no_dummy"] = difference(values[arm], values["no_dummy"])
    return values


def ordered(case):
    rows = sorted(case["rows"], key=lambda r: r["conversion"])
    need([r["conversion"] for r in rows] == list(range(12)), "Missing or repeated slot")
    return rows


def samples(row, key, offsets):
    event = row[key]
    edge = row["measured_edges_s"][0]
    need(event["measured_edge_s"] == edge and finite(event["strobe_s"]) > 0, "Wrong measured master edge")
    need(tuple(p["offset_ps"] for p in event["samples"]) == offsets, "Unexpected offsets")
    for dt, sample in zip(offsets, event["samples"], strict=True):
        time, bracket = sample["time_s"], sample["trace_bracket_s"]
        if edge is None:
            need(time is None and bracket is None, "Time with no measured sample edge")
        else:
            need(abs(finite(time)-(finite(edge)+dt*1e-12)) <= 1e-22, "Wrong sample time")
        if bracket is None:
            need(all(sample[k] is None for k in EVENT_FIELDS), "Samples outside recorded trace")
        else:
            need(finite(bracket[0]) <= time <= finite(bracket[1]), "Invalid sampling bracket")
            for k in EVENT_FIELDS:
                finite(sample[k])
            need(abs(sample["hold_target_lsb"]-sample["bus_target_lsb"]-sample["hold_minus_bus_lsb"]) < 1e-8,
                 "Inconsistent hold/bus error")
    return event["samples"]


def aligned_window(rows, key, offsets):
    traces = {arm:samples(row,key,offsets) for arm,row in rows.items()}
    values = []
    for i,offset in enumerate(offsets):
        reading = {k:contrasts({arm:series[i][k] for arm,series in traces.items()}) for k in EVENT_FIELDS}
        values.append(dict(offset_ps=offset, **reading))
    return values


def observed(row, point, field):
    return None if row[point] is None else finite(row[point][field])


def compare(clocked, static, baseline):
    arms = dict(zip(ARMS,(clocked,static,baseline),strict=True))
    ctrl = baseline["design"]
    need(baseline["array_id"] == "793925" and all(c["state"] == "measured" for c in arms.values()), "Unmeasured trial")
    count = clocked["design"]["dummy_count"]
    p = ctrl["primary_pmos_parallel"]
    need(ctrl["hold_fF"] == 5 and ctrl["parallel_cells"] in (6,8,10) and ctrl["primary_nmos_parallel"] == 2
         and p in (4,8) and count in (p//4,p//2) and ctrl["degeneration_ohm"] == 300
         and ctrl["load_per_cell_ohm"] == 1100 and ctrl["source_ohm"] == 1, "Unexpected hardware factors")
    for mode, other in (("clocked",static),("static",clocked)):
        c = arms[mode]
        spec = c["design"]
        need(spec["dummy_mode"] == mode and spec["dummy_count"] == count and spec["paired_case_index"] == other["case_index"]
             and spec["control_case_index"] == baseline["case_index"] and spec["control_hardware_group"] == ctrl["hardware_group"]
             and c["control_sha256"] == baseline["portable_sha256"] and all(spec[k] == ctrl[k] for k in FACTORS),
             "Wrong dummy pair, control or physical factors")
    slots = []
    for triplet in zip(*(ordered(c) for c in arms.values()),strict=True):
        rows = dict(zip(ARMS,triplet,strict=True))
        ref = rows["no_dummy"]
        need(all(r[k] == ref[k] for r in rows.values() for k in ("target_code","target_diff_V","conversion","intended_edges_s")),
             "Unmatched target or nominal aperture")
        slot = dict(conversion=ref["conversion"], target_code=ref["target_code"])
        for point in ("primary_hold_at_master","primary_hold_at_low","primary_hold_at_main","handoff_at_low","handoff_at_main"):
            slot[point] = {field:contrasts({arm:observed(r,point,field) for arm,r in rows.items()})
                           for field in ("target_error_lsb","cm_error_mV")}
        slot["early_window"] = aligned_window(rows,"primary_track_window",EARLY)
        slot["post_master_window"] = aligned_window({a:rows[a] for a in ("clocked","static")},"post_master_window",LATE)
        slots.append(slot)
    return dict(family=ctrl["hardware_group"]+f"_dummy{count}", history=ctrl["stimulus"],
                case_indices={arm:c["case_index"] for arm,c in arms.items()},
                hardware_groups={arm:c["design"]["hardware_group"] for arm,c in arms.items()},
                stage_case_pass={arm:c["stage_case_pass"] for arm,c in arms.items()},slots=slots)


def worst(items,arm,field):
    readings = [(s["handoff_at_"+e][field][arm],c["history"],s["conversion"],e)
                for c in items for s in c["slots"] for e in ("low","main")]
    if any(v is None for v,_,_,_ in readings):
        return None
    v,h,i,e = max(readings,key=lambda x:abs(x[0]))
    return dict(absolute=abs(v), signed=v, history=h, conversion=i, aperture=e)


def group_summary(items):
    need(len(items) == 3 and {c["history"] for c in items} == HISTORIES, "Incomplete three-history group")
    result = dict(family=items[0]["family"], hardware_groups=items[0]["hardware_groups"],
                  stage_group_pass={a:all(c["stage_case_pass"][a] is True for c in items) for a in ARMS})
    for field in ("target_error_lsb","cm_error_mV"):
        peaks = {a:worst(items,a,field) for a in ARMS}
        result[field] = dict(peaks=peaks, worst_and_changes=contrasts({a:None if v is None else v["absolute"] for a,v in peaks.items()}))
    return result


def run(report_path,control_path):
    raw, old = report_path.read_bytes(),control_path.read_bytes()
    need(sha256(old).hexdigest() == CONTROL_SHA, "Unexpected 793925 report")
    auth_bytes = (HERE/"AUTHORIZATION.json").read_bytes()
    auth,r = json.loads(auth_bytes),json.loads(raw)
    controls = {c["case_index"]:c for c in json.loads(old)["cases"]}
    need(r["schema"] == auth["schema"] and r["authorization_sha256"] == sha256(auth_bytes).hexdigest()
         and r["manifest_sha256"] == sha256((HERE/"SHA256SUMS.txt").read_bytes()).hexdigest()
         and r["status"] == "complete" and r["completed_cases"] == len(r["cases"]) == 72, "Incomplete or unbound report")
    trial = {c["case_index"]:c for c in r["cases"]}
    need(set(trial) == set(range(72)), "Invalid trial inventory")
    for i,c in trial.items():
        key = str(i)
        b = auth["controls"][key]
        need(c["portable_sha256"] == auth["portable_sha256"][key] and c["control_sha256"] == b["control_sha256"]
             and all(c["design"][f] == b[f] for f in ("paired_case_index","control_case_index")), "Wrong input bindings")
    pairs,grouped,used = [],{},set()
    for i,c in sorted(trial.items()):
        if c["design"]["dummy_mode"] != "clocked":
            continue
        paired, ref = c["design"]["paired_case_index"], c["design"]["control_case_index"]
        need(i != paired and i not in used and paired not in used and paired in trial and ref in controls, "Duplicate pair")
        used.update((i,paired))
        item = compare(c,trial[paired],controls[ref])
        pairs.append(item)
        grouped.setdefault(item["family"],[]).append(item)
    need(used == set(trial) and len(grouped) == 12 and len({c["case_indices"]["no_dummy"] for c in pairs}) == 18,
         "Unexpected pairs or control count")
    groups = [group_summary(cases) for cases in grouped.values()]
    winners = {g["hardware_groups"][a] for g in groups for a in ("static","clocked") if g["stage_group_pass"][a]}
    need(winners == set(r["passing_hardware_groups"]) and r["stage_frontend_pass"] is bool(winners)
         and r["full_112gs_adc_pass"] is None,"Inconsistent original pass gates")
    return dict(report_sha256=sha256(raw).hexdigest(),control_report_sha256=CONTROL_SHA,paired_cases=len(pairs),
                paired_slots=sum(len(c["slots"]) for c in pairs),distinct_controls=18,groups=groups,cases=pairs,
                stage_frontend_pass=bool(winners),full_112gs_adc_pass=None)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--report",type=Path,required=True)
    cli.add_argument("--control-report",type=Path,required=True)
    args = cli.parse_args()
    print(json.dumps(run(args.report,args.control_report),indent=2,allow_nan=False))


"""Compare the physically staggered MAIN on the frozen SCALE fixture to both measured predecessors."""
import argparse
from collections import Counter
from functools import lru_cache
from hashlib import sha256
import importlib.util
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARENT = "PAM4_TI112_SCALE_MAIN_ACCT1_TT_20261208"
READER = "ddc749c339100f3b80f026c2fc16515a5ca7337f9e02b953113c869e3a95a15c"
CONTROL = "0d779668825d6977d90e72d1de414baeda2d327454cb9373334b36e8a0f50cfd"
PAIR = "57f40a45b676ef0a3ea83ebe30f0052217ea6e923acfc36ba4dc3edec3ba387b"
HISTORIES = ("plateau", "alternate", "multilevel")
REF, MAIN, EARLY = "SCALE", "SCALE_MAIN4", "SCALE_EARLY_OFF"
ARMS = (REF, MAIN, EARLY)
NODES = ("secondary_main", "secondary_low", "handoff", "cml_output")
COHORT_COUNTS = {"repaired_112":112, "new_42_85":31, "new_42":16, "new_85":15, "persistent_96":8,
                 "unresolved_85":1, "read_cm_exceeded":48, "dac_cm_exceeded":288}


def need(condition, why):
    if not condition:
        raise ValueError(why)


@lru_cache(maxsize=1)
def reader():
    directory = Path(os.environ.get("PAM4_MAIN_PACKAGE", HERE.parent / PARENT))
    path = directory / "compare_study.py"
    need(sha256(path.read_bytes()).hexdigest() == READER, "Wrong 834305 measurement reader")
    spec = importlib.util.spec_from_file_location("scale_main4_native_pairs", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def key(slot):
    return slot["family"], slot["history"], slot["conversion"]


def transitions(slots, field, source, trial):
    native = reader().native_reader()
    return dict(Counter(native.score_name(s["arms"][source][field]) + "_to_" +
                        native.score_name(s["arms"][trial][field]) for s in slots))


def summarize(slots):
    parent = reader()
    arms = {}
    for arm in ARMS:
        rows = [s["arms"][arm] for s in slots]
        if not rows:
            continue
        counts = {field:parent.limits([r[field] for r in rows]) for field in ("registered_error", "comparator_error")}
        counts.update({m:parent.limits([r["metrics"][m] for r in rows],10 if m.endswith("_mV") else 1)
                       for m in rows[0]["metrics"]})
        counts["unresolved_bits_msb_to_lsb"] = [sum(r["raw_bits_msb_to_lsb"][i] is None for r in rows)
                                                for i in range(7)]
        counts["unresolved_bits"] = sum(counts["unresolved_bits_msb_to_lsb"])
        counts["read_window_failures"] = sum(r["read_window_valid"] is False for r in rows)
        counts["common_mode_failures"] = sum(r["common_mode"]["valid"] is False for r in rows)
        b1 = Counter()
        for row in rows:
            target = row["target_code"]
            raw_bit = row["raw_bits_msb_to_lsb"][5]
            code = row["edges"]["main"]["registered_code"]
            expected_bit = (target>>1) & 1
            if raw_bit is None or code is None:
                b1["raw_unavailable" if raw_bit is None else "register_unavailable"] += 1
            else:
                registered_bit = (code>>1) & 1
                if raw_bit != registered_bit:
                    b1["raw_register_disagree"] += 1
                else:
                    b1["agree_correct" if raw_bit == expected_bit else "agree_wrong"] += 1
        counts["b1_raw_registered"] = dict(b1)
        arms[arm] = counts
    stats = parent.native_reader().stats
    return dict(conversions=len(slots), arms=arms,
                main4_to_early={f:transitions(slots,f,MAIN,EARLY) for f in ("registered_error","comparator_error")},
                scale_to_early={f:transitions(slots,f,REF,EARLY) for f in ("registered_error","comparator_error")},
                early_off_steps_V={label:{node:{k:stats([s["early_off_steps_V"][label][node][k] for s in slots])
                                                for k in ("diff_V", "cm_V")} for node in NODES}
                                   for label in ("early", "main")})


def groups_from_controls(slot):
    ref, main = (slot["arms"][a] for a in (REF,MAIN))
    old, current = ref["registered_error"], main["registered_error"]
    target = slot["target_code"]
    inside = reader().within
    flags = []
    if inside(old) is False and inside(current) is True and inside(ref["metrics"]["dac_67ps_lsb"]) is False:
        flags.append("repaired_112")
    if inside(old) is True and inside(current) is False:
        need((target,current) in ((42,-2),(85,2)), "Different newly wrong predecessor slot")
        flags.extend(("new_42_85","new_"+str(target)))
    if inside(old) is False and inside(current) is False:
        need((target,old,current) == (96,-2,2) and inside(ref["metrics"]["dac_67ps_lsb"]) is True,
             "Different persistent predecessor slot")
        flags.append("persistent_96")
    if current is None:
        need(inside(old) is True and target == 85, "Different missing predecessor slot")
        flags.append("unresolved_85")
    if inside(current) is False:
        actual = target+current
        need((actual ^ target)==2 and main["raw_bits_msb_to_lsb"][5]==((actual>>1) & 1)
             and main["comparator_error"] is None and inside(main["metrics"]["readout_cm_mV"],10) is True
             and inside(main["metrics"]["dac_67ps_lsb"]) is (target==42),
             "Different b1, DAC, or readout CM relationship within the original 39 errors")
    if inside(main["metrics"]["readout_cm_mV"],10) is False:
        flags.append("read_cm_exceeded")
    if inside(main["metrics"]["dac_67ps_cm_mV"],10) is False:
        flags.append("dac_cm_exceeded")
    return flags


def fixed(slots):
    native = reader().native_reader()
    groups = {name:[] for name in COHORT_COUNTS}
    for s in slots:
        for name in groups_from_controls(s):
            groups[name].append(s)
    need({n:len(v) for n,v in groups.items()} == COHORT_COUNTS, "Unexpected pinned error or common-mode strata")
    member_sets = {name:set(key(s) for s in chosen) for name,chosen in groups.items()}
    def status_changes(chosen):
        counts = Counter()
        members = {}
        for s in chosen:
            states = [native.score_name(s["arms"][arm]["registered_error"]) for arm in (MAIN,EARLY)]
            label = "_to_".join(states)
            counts[label] += 1
            members.setdefault(label,[]).append(list(key(s)))
        return dict(counts=dict(counts), members=members)
    return {n:dict(members=[list(key(s)) for s in chosen], registered_transitions=status_changes(chosen),
                   overlap={k:len(member_sets[n]&member_sets[k]) for k in member_sets},
                   by_history=dict(Counter(s["history"] for s in chosen)), summary=summarize(chosen))
            for n,chosen in groups.items()}


def witness(row):
    records = row["assist_witness"]
    # Native endpoint interpolation and rail timing are independently checked by the runtime.
    timeline = {name:None if w is None else dict(time_s=w["time_s"], clock_V=w["clock_V"],
                                                 nodes={node:w["nodes"][node] for node in NODES})
                for name,w in records.items()}
    steps = {}
    for edge in ("early", "main"):
        begin, end = (timeline[edge+"_"+s] for s in ("pre","post"))
        steps[edge] = {node:{field:end["nodes"][node][field]-begin["nodes"][node][field]
                             for field in ("cm_V","diff_V")} for node in NODES}
    return timeline, steps


def check_report(report, job):
    need(report["status"] == "complete" and report["completed_cases"] == report["planned_cases"] ==
         len(report["cases"]) == 24 and len({c["job_id"] for c in report["cases"]}) == 24
         and report["accepted_arrays"] == {"A":job} and report["execution_account"] == "first"
         and report["diagnostic_only"] is True and report["stage_frontend_pass"] is None
         and report["full_112gs_adc_pass"] is None and report["passing_hardware_groups"] == [],
         "Incomplete matched diagnostic")


def check_case(c, spec, i, job):
    need(c["design"] == spec and c["stage"] == c["study_stage"] == "A" and c["state"] == "measured"
         and c["case_index"] == c["local_index"] == spec["index"] == i and c["diagnostic_only"] is True
         and c["execution_account"] == "first" and c["array_id"] == job
         and c["design"]["stimulus"] == HISTORIES[i%3], "Wrong array element, history or family")


def compare(report_path, trial_sha, control_path, pair_path=None):
    import study_case
    import study_design as design
    trial_path, control_path = Path(report_path), Path(control_path)
    parent = reader()
    native = parent.native_reader()
    analyzer = native.native_analyzer()
    control = native.pinned(control_path,CONTROL)
    pair = native.pinned(Path(pair_path or os.environ.get("PAM4_MAIN_COMPARISON",
                                control_path.with_name("paired_comparison.json"))),PAIR)
    need(pair["trial_array"] == "834305" and pair["control_array"] == "833918" and
         pair["trial_sha256"] == CONTROL and pair["control_sha256"] == parent.CONTROL
         and pair["fully_comparable_apertures"] == 576, "Invalid 833918/834305 paired predecessor")
    old_slots = {key(s):s for s in pair["slots"]}
    need(len(old_slots)==len(pair["slots"])==288 and len(pair["case_gates"])==48, "Incomplete predecessor")
    old_gates = {(g["family"],g["history"],g["arm"]):g for g in pair["case_gates"]}
    trial = native.pinned(trial_path,trial_sha)
    job = trial["accepted_arrays"]["A"]
    need(type(job) is str and job.isdecimal() and int(job)>0 and job not in ("834305","833918","834550"),
         "Wrong trial array")
    check_report(trial,job)
    check_report(control,"834305")
    auth = native.pinned(HERE/"AUTHORIZATION.json",trial["authorization_sha256"])
    manifest = HERE/"SHA256SUMS.txt"
    need(native.sha(manifest)==trial["manifest_sha256"] and manifest.read_text("ascii").splitlines().count(
         trial["authorization_sha256"]+"  AUTHORIZATION.json")==1 and trial["schema"]==auth["schema"]==HERE.name.lower()
         and auth["execution_account"]=="first" and trial["control_array"]==auth["control_array"]=="834305"
         and trial["control_report_sha256"]==auth["control_report_sha256"]==CONTROL
         and trial["predecessor_comparison_sha256"]==auth["predecessor_comparison_sha256"]==PAIR,
         "Unbound trial package or native predecessor")
    planned, slots = {}, []
    gates = list(pair["case_gates"])
    for i,(c,old) in enumerate(zip(trial["cases"],control["cases"],strict=True)):
        family, h = divmod(i,3)
        history = HISTORIES[h]
        spec = design.case_spec(i)
        _, meta = design.build(i)
        link = parent.control_link(old)
        check_case(c,spec,i,job)
        check_case(old,old["design"],i,"834305")
        need(spec["study_mode"]==EARLY and old["design"]["study_mode"]==MAIN and spec["control_case_index"]==i
             and link==auth["controls"][str(i)] and all(c[k]==v for k,v in link.items())
             and c["portable_sha256"]==auth["portable_sha256"][str(i)]==meta["portable_sha256"]
             and c["portable_sha256"]!=old["portable_sha256"], "Source case or trial portable input changed")
        main_gate = old_gates[family,history,MAIN]
        need(all(main_gate[k]==old[k] for k in ("phase_sha256","measurements_sha256","portable_sha256"))
             and main_gate["passed"] is old["stage_case_pass"], "Predecessor gate differs")
        planned.setdefault(spec["hardware_group"],{})[history] = i
        main = parent.measured_slots(control_path,old,control,False,analyzer)
        measured = parent.measured_slots(trial_path,c,trial,True,analyzer)
        src = trial_path.parent/("case-"+str(i))
        facts = native.read(src/"case.json")  # Native reader has verified the retirement digest.
        need(facts["settings"]==meta["diagnostic"] and facts["wave"]==meta["wave"], "Unbound electrical measurements")
        measures = native.pinned(src/"measurements.json",c["measurements_sha256"])
        need(measures["assist_clock_train"]==c["assist_clock_train"], "Wrong measured assist clock train")
        phase = native.pinned(src/"phase_receipt.json",c["phase_sha256"])
        study_case.verify_measurement_paths(measures,facts,phase)
        rows = native.indexed(measures["rows"],12)
        for n in range(12):
            prev = old_slots[family,history,n]
            base = prev["arms"][REF]
            curr = main[n]
            new = measured[n]
            need(curr==prev["arms"][MAIN] and new["target_code"]==prev["target_code"]
                 and all(curr[k]==new[k] for k in ("target_code","target_diff_V","nominal_edges_s")),
                 "Mismatched pinned predecessor or trial aperture")
            timeline, steps = witness(rows[n])
            slots.append(dict(family=family,history=history,conversion=n,target_code=prev["target_code"],
                              arms={REF:base,MAIN:curr,EARLY:new}, early_off_witness=timeline, early_off_steps_V=steps,
                              early_minus_main4={k:native.delta(new["metrics"][k],v) for k,v in curr["metrics"].items()}))
        gates.append(dict(family=family,history=history,arm=EARLY,case_index=i,passed=c["stage_case_pass"],
                          original_gates=c["checks"],slice_gate=c["slice_gate"],slice_counts=c["slice_counts"],
                          portable_sha256=c["portable_sha256"],phase_sha256=c["phase_sha256"],
                          measurements_sha256=c["measurements_sha256"]))
    groups = {g["hardware_group"]:g for g in trial["hardware_groups"]}
    need(len(groups)==len(trial["hardware_groups"])==8 and set(groups)==set(planned), "Incomplete trial families")
    for label,members in planned.items():
        group = groups[label]
        need(group["histories"]==members and group["complete"] is True and group["diagnostic_only"] is True
             and group["stage_group_pass"] is all(trial["cases"][i]["stage_case_pass"] for i in members.values()),
             "Changed three-history gate")
    winners = sorted(k for k,g in groups.items() if g["stage_group_pass"])
    need(winners==sorted(trial["diagnostic_groups_meeting_original_gates"]), "Wrong family pass list")
    fully = sum(all(s["arms"][a]["metrics"][e+"_"+node+"_lsb"] is not None for a in ARMS
                    for node in ("handoff","secondary_main","secondary_low")) for s in slots for e in parent.EDGES)
    reg = native.score_name
    outside = [list(key(s)) for s in slots if reg(s["arms"][MAIN]["registered_error"])=="within_one"
               and reg(s["arms"][EARLY]["registered_error"])=="over_one"]
    return dict(schema=trial["schema"]+"_paired", diagnostic_only=True, stage_frontend_pass=None,
                full_112gs_adc_pass=None, trial_array=job,trial_sha256=trial_sha,control_array="834305",
                control_sha256=CONTROL,source_comparison_sha256=PAIR, matched_conversions=len(slots),
                matched_apertures=2*len(slots), fully_comparable_apertures=fully, overall=summarize(slots),
                by_history={h:summarize([s for s in slots if s["history"]==h]) for h in HISTORIES},
                by_family={str(f):summarize([s for s in slots if s["family"]==f]) for f in range(8)},
                fixed_predecessor_cohorts=fixed(slots), new_registered_errors_vs_main4=outside,
                diagnostic_groups_meeting_original_gates=winners,passing_hardware_groups=[],case_gates=gates,slots=slots)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for flag in ("control","report","output"):
        cli.add_argument("--"+flag,type=Path,required=True)
    cli.add_argument("--trial-sha256",required=True)
    args = cli.parse_args()
    reader().native_reader().write_result(args.output,compare(args.report,args.trial_sha256,args.control))


if __name__=="__main__":
    main()

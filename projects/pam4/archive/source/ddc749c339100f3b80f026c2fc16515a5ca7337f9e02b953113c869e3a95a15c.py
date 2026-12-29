"""Pair the measured nominal SCALE and SCALE_MAIN4 through acquisition and SAR readout."""
import argparse
from functools import lru_cache
from hashlib import sha256
import importlib.util
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARENT = "PAM4_TI112_CML_DIFF_SCALE_ACCT1_TT_20261208"
CONTROL = "3e8f94920fcb0bcb9e20db85fe24e0eadd432c2c73219b8fb75db9a5663ae6b3"
READER = "700f0001a99809669ae3c1e15707e8d56b83d0851bf6aa5b6ccf2d7976ca807f"
ARMS = ("SCALE", "SCALE_MAIN4")
HISTORIES = ("plateau", "alternate", "multilevel")
EDGES = ("low", "main")
BIT_GATES = {"all_original_raw_bits_resolved", "all_comparator_registered_codes_agree",
             "maximum_abs_code_error_at_most_1", "wrong_code_limit",
             "all_original_physical_read_windows_valid", "all_active_and_readout_common_modes_within_10mV"}


def need(condition, why):
    if not condition:
        raise ValueError(why)


@lru_cache(maxsize=1)
def native_reader():
    pkg = Path(os.environ.get("PAM4_SCALE_PACKAGE", HERE.parent / PARENT))
    path = pkg / "compare_study.py"
    need(sha256(path.read_bytes()).hexdigest() == READER, "Wrong R1 native measurement reader")
    spec = importlib.util.spec_from_file_location("scale_r1_measured_reader", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def control_link(case):
    return {"control_case_index":case["case_index"], "control_phase_sha256":case["phase_sha256"],
            "control_measurements_sha256":case["measurements_sha256"], "control_sha256":case["portable_sha256"]}


def decode_bits(bits):
    return None if None in bits else sum(b << (6-i) for i,b in enumerate(bits))


def measured_slots(path, case, report, trial, analyzer):
    native = native_reader()
    slots = native.conversion_data(path.parent, case, report, analyzer, trial=trial)
    rows = native.indexed(case["rows"],12)
    case_dir = path.parent / ("case-" + str(case["case_index"]))
    measured = native.pinned(case_dir/"measurements.json",case["measurements_sha256"])
    original = native.indexed(measured["rows"],12)
    if "raw_decisions" in case:
        native_bits = native.indexed(case["raw_decisions"],12)
        need(all(native_bits[i]["bits_msb_to_lsb"] == slots[i]["raw_bits_msb_to_lsb"] for i in range(12)),
             "Published raw bit pattern differs from the phase receipt")
    for i, slot in slots.items():
        row = rows[i]
        need(all(row.get(k)==v for k,v in original[i].items()), "Merged and native measurement differ")
        code = slot["edges"]["main"]
        need(slot["edges"]["low"]["target_code"] == code["target_code"] == slot["target_code"]
             and decode_bits(slot["raw_bits_msb_to_lsb"]) == code["comparator_code"],
             "Native raw bits disagree with comparator")
        for which in ("registered","comparator"):
            value = code[which+"_code"]
            need(slot[which+"_error"] == (None if value is None else value-slot["target_code"]),
                 "Code error inconsistent with target")
        metrics = {}
        for e in EDGES:
            path_record = row["sample_path"][e]
            need(path_record["time_s"] == slot["edges"][e]["measured_time_s"], "Different plate aperture")
            for node in ("handoff", "secondary_main", "secondary_low"):
                x = path_record["nodes"][node]
                metrics[e+"_"+node+"_lsb"] = None if x is None else x["target_error_lsb"]
                metrics[e+"_"+node+"_cm_mV"] = None if x is None else x["cm_error_mV"]
            need(metrics[e+"_handoff_lsb"] == slot["edges"][e]["signed_error_lsb"], "Different contact measurement")
        dac = slot["sampled_dac"]
        metrics["dac_67ps_lsb"] = None if dac is None else dac["target_error_lsb"]
        metrics["dac_67ps_cm_mV"] = None if dac is None else dac["cm_error_mV"]
        metrics.update(active_cm_mV=slot["common_mode"]["active_last_read_change_mV"],
                       readout_cm_mV=slot["common_mode"]["readout_565_change_mV"])
        slot["metrics"] = metrics
    checks=case["slice_gate"]["checks"]
    need(set(checks)==BIT_GATES and all(type(v) is bool for v in checks.values())
         and case["checks"]["original_slice_code_gates"] is all(checks.values()), "Changed original slice gates")
    return slots


def within(value, tolerance=1):
    return None if value is None else abs(value)<=tolerance


def limits(values, tolerance=1):
    result = native_reader().stats(values)
    result["outside_limit"] = sum(within(v,tolerance) is False for v in values)
    return result


def summarize(slots):
    result = {}
    for arm in ARMS:
        rows = [s["arms"][arm] for s in slots]
        if not rows:
            continue
        counts = {key:limits([s[key] for s in rows]) for key in ("registered_error","comparator_error")}
        counts.update({key:limits([s["metrics"][key] for s in rows],10 if key.endswith("_mV") else 1)
                       for key in rows[0]["metrics"]})
        counts["unresolved_bits_msb_to_lsb"] = [sum(s["raw_bits_msb_to_lsb"][i] is None for s in rows) for i in range(7)]
        counts["unresolved_bits"] = sum(counts["unresolved_bits_msb_to_lsb"])
        counts["read_window_failures"] = sum(s["read_window_valid"] is False for s in rows)
        counts["common_mode_failures"] = sum(s["common_mode"]["valid"] is False for s in rows)
        result[arm] = counts
    transitions = {}
    for key in ("registered_error","comparator_error"):
        matrix = {}
        for slot in slots:
            old,new = [native_reader().score_name(slot["arms"][arm][key]) for arm in ARMS]
            name = old+"_to_"+new
            matrix[name] = matrix.get(name,0)+1
        transitions[key] = matrix
    return dict(conversions=len(slots), arms=result, error_transitions=transitions)


def cohort(slots):
    groups={"dac_out_register_out":[], "dac_in_register_out":[]}
    for slot in slots:
        c=slot["arms"]["SCALE"]
        if within(c["registered_error"]) is False:
            ok=within(c["metrics"]["dac_67ps_lsb"])
            need(ok is not None, "Missing source DAC in fixed error cohort")
            groups["dac_in_register_out" if ok else "dac_out_register_out"].append(slot)
    need(len(groups["dac_out_register_out"])==112 and len(groups["dac_in_register_out"])==8
         and all(s["history"]=="plateau" and s["target_code"]==96 and s["conversion"]==4 and
                 s["arms"]["SCALE"]["raw_bits_msb_to_lsb"]==[1,0,1,1,1,1,None]
                 for s in groups["dac_in_register_out"]), "Change to predefined control cohorts")
    return {name:dict(summary=summarize(group), members=[[s["family"],s["history"],s["conversion"]] for s in group])
            for name,group in groups.items()}


def compare(report_path, trial_sha, control_path):
    import study_design as design
    native=native_reader()
    analyzer=native.native_analyzer()
    control=native.pinned(control_path,CONTROL)
    trial=native.pinned(report_path,trial_sha)
    authfile=HERE/"AUTHORIZATION.json"
    auth=native.pinned(authfile,trial["authorization_sha256"])
    manifest=HERE/"SHA256SUMS.txt"
    need(native.sha(manifest)==trial["manifest_sha256"] and manifest.read_text("ascii").splitlines().count(
         trial["authorization_sha256"]+"  AUTHORIZATION.json")==1 and
         trial["schema"]==auth["schema"]==HERE.name.lower() and auth["execution_account"]==trial["execution_account"]=="first"
         and trial["control_array"]==auth["control_array"]=="833918"
         and trial["control_report_sha256"]==auth["control_report_sha256"]==CONTROL,
         "Different trial package or native control")
    for report, size in ((control,48),(trial,24)):
        need(report["status"]=="complete" and report["planned_cases"]==report["completed_cases"]==len(report["cases"])==size
             and report["diagnostic_only"] is True and report["stage_frontend_pass"] is None
             and report["full_112gs_adc_pass"] is None and report["passing_hardware_groups"]==[]
             and set(report["accepted_arrays"])=={"A"} and len({c["job_id"] for c in report["cases"]})==size,
             "Incomplete TT diagnostic")
    job=trial["accepted_arrays"]["A"]
    need(job.isdecimal() and int(job)>0 and job not in ("832632","833918") and control["accepted_arrays"]=={"A":"833918"},
         "Wrong trial or control array")
    slots,gates=[],[]
    expected_groups={}
    for i,c in enumerate(trial["cases"]):
        family,h=divmod(i,3)
        j=6*family+h
        old=control["cases"][j]
        spec=design.case_spec(i)
        _, electrical = design.build(i)
        link=control_link(old)
        need(c["design"]==spec and link==auth["controls"][str(i)] and all(c[k]==v for k,v in link.items())
             and spec["control_case_index"]==j and c["portable_sha256"]==auth["portable_sha256"][str(i)]==electrical["portable_sha256"]
             and c["portable_sha256"]!=old["portable_sha256"], "Source case or portable electrical input changed")
        expected_groups.setdefault(spec["hardware_group"],{})[HISTORIES[h]]=i
        arms={}
        for path,report,case,mode,idx in ((control_path,control,old,ARMS[0],j),(report_path,trial,c,ARMS[1],i)):
            need(case["state"]=="measured" and case["case_index"]==case["local_index"]==case["design"]["index"]==idx
                 and case["stage"]==case["study_stage"]=="A" and case["diagnostic_only"] is True
                 and case["execution_account"]=="first" and case["array_id"]==report["accepted_arrays"]["A"]
                 and case["design"]["study_mode"]==mode and case["design"]["stimulus"]==HISTORIES[h],
                 "Invalid family, history or measured array identity")
            arms[mode]=measured_slots(path,case,report,mode==ARMS[1],analyzer)
            gates.append(dict(family=family, history=HISTORIES[h], arm=mode, case_index=idx,
                              passed=case["stage_case_pass"], original_gates=case["checks"],
                              slice_gate=case["slice_gate"], slice_counts=case["slice_counts"],
                              portable_sha256=case["portable_sha256"], phase_sha256=case["phase_sha256"],
                              measurements_sha256=case["measurements_sha256"]))
        for n in range(12):
            a,b=[arms[mode][n] for mode in ARMS]
            need(all(a[k]==b[k] for k in ("target_code","target_diff_V","nominal_edges_s")),"Unmatched conversion")
            slots.append(dict(family=family,history=HISTORIES[h],conversion=n,target_code=a["target_code"],
                              arms={ARMS[0]:a,ARMS[1]:b}, main4_minus_scale={k:native.delta(b["metrics"][k],v)
                              for k,v in a["metrics"].items()}))
    published={g["hardware_group"]:g for g in trial["hardware_groups"]}
    need(len(published)==len(trial["hardware_groups"])==8 and set(published)==set(expected_groups),"Wrong hardware families")
    for k,index in expected_groups.items():
        group=published[k]
        need(group["histories"]==index and group["complete"] is True and group["diagnostic_only"] is True
             and group["stage_group_pass"] is all(trial["cases"][i]["stage_case_pass"] for i in index.values()),
             "Incomplete original three-history family evidence")
    winners=sorted(g for g,r in published.items() if r["stage_group_pass"])
    need(winners==sorted(trial["diagnostic_groups_meeting_original_gates"]),"Different three-history pass list")
    complete=sum(all(s["arms"][arm]["metrics"][e+"_"+node+"_lsb"] is not None
                     for arm in ARMS for node in ("handoff","secondary_main","secondary_low"))
                 for s in slots for e in EDGES)
    return dict(schema=trial["schema"]+"_paired", diagnostic_only=True, stage_frontend_pass=None,full_112gs_adc_pass=None,
                trial_array=job,trial_sha256=trial_sha,control_array="833918",control_sha256=CONTROL,
                matched_conversions=len(slots),matched_apertures=2*len(slots),fully_comparable_apertures=complete,
                overall=summarize(slots),by_history={h:summarize([s for s in slots if s["history"]==h]) for h in HISTORIES},
                by_family={str(f):summarize([s for s in slots if s["family"]==f]) for f in range(8)},
                fixed_scale_cohorts=cohort(slots), diagnostic_groups_meeting_original_gates=winners,
                passing_hardware_groups=[],case_gates=gates,slots=slots)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    for key in ("control","report","output"):
        cli.add_argument("--"+key,type=Path,required=True)
    cli.add_argument("--trial-sha256",required=True)
    args=cli.parse_args()
    native_reader().write_result(args.output,compare(args.report,args.trial_sha256,args.control))


if __name__=="__main__":
    main()

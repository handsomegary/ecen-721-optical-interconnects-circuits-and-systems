"""Compare actual tracking and retained 38 ps capture against 848355, without rescoring."""
import argparse
import math
import os
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from statistics import median

import study_design as design

HERE = Path(__file__).resolve().parent
PARENT = design.MIDPOINT_NAME
CONTROL = design.CONTROL_REPORT
PAIR = design.PAIRED_SHA
OLD, FOLLOW, CAPTURE = ARMS = ("MIDPOINT", "FOLLOW", "CAPTURE")
EDGES = ("low", "main")
LSB = .1/128
EARLY_READER = "32b1a7517769ea0d7fc823a34d3b7df97925e34d4523ddd50e1cb54ba56ae349"
HISTORIES = ("plateau", "alternate", "multilevel")
FRONT_GATES = {"edges_pass","source_target_pass","handoff_diff_pass","handoff_cm_pass",
               "primary_clock_train","original_slice_code_gates"}


def need(condition, message):
    if not condition:
        raise ValueError(message)


@lru_cache(maxsize=2)
def reader(name, env, pin):
    path = Path(os.environ.get(env, HERE.parent/name))/"compare_study.py"
    need(sha256(path.read_bytes()).hexdigest()==pin, "Unexpected measurement reader")
    spec = spec_from_file_location("_paired_"+name, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def early_reader():
    return reader("PAM4_TI112_SCALE_EARLY_OFF_ACCT1_TT_20261208", "PAM4_EARLY_PACKAGE", EARLY_READER)


def slot_key(s):
    return s["family"], s["history"], s["conversion"]


def code_profile(rows):
    """Disjoint bins, so a one-LSB error cannot be mistaken for a larger error or a missing code."""
    out = {}
    for key in ("registered_error","comparator_error"):
        errors = [row[key] for row in rows]
        bins = dict(exact=0, one_lsb=0, over_one=0, missing=0)
        for error in errors:
            if error is None:
                bins["missing"] += 1
                continue
            need(math.isfinite(error) and error==int(error), "Nonintegral code error")
            name = "exact" if error==0 else "one_lsb" if abs(error)==1 else "over_one"
            bins[name] += 1
        out[key] = dict(**bins,nonzero=bins["one_lsb"]+bins["over_one"])
    return out


def check_counts(c, obs):
    """Recount the phase-authority quantities on the actual trial and control observations."""
    rows = list(obs.values())
    comp = [r["comparator_error"] for r in rows if r["comparator_error"] is not None]
    counts = dict(conversions=len(rows),expected_raw_trials=7*len(rows),
                  resolved_raw_trials=sum(bit is not None for row in rows for bit in row["raw_bits_msb_to_lsb"]),
                  available_comparator_codes=len(comp),
                  available_registered_codes=sum(r["registered_error"] is not None for r in rows),
                  comparator_registered_agreements=sum(r["comparator_error"] is not None and
                                                       r["comparator_error"]==r["registered_error"] for r in rows),
                  wrong_comparator_codes=sum(err!=0 for err in comp),
                  maximum_abs_comparator_code_error=max(map(abs,comp),default=None),
                  valid_physical_read_windows=sum(r["read_window_valid"] is True for r in rows),
                  valid_common_mode_frames=sum(r["common_mode"]["valid"] is True for r in rows))
    need(all(c["slice_counts"][k]==v for k,v in counts.items()),"Original SAR counts differ from measured slots")
    need(set(c["checks"])==FRONT_GATES and all(type(v) is bool for v in c["checks"].values()) and
         c["stage_case_pass"] is all(c["checks"].values()),"Changed original case checks")


    expected = {
        "all_original_raw_bits_resolved": counts["resolved_raw_trials"] == 84,
        "all_comparator_registered_codes_agree": counts["comparator_registered_agreements"] == 12,
        "maximum_abs_code_error_at_most_1": len(comp) == 12 and max(map(abs, comp)) <= 1,
        "wrong_code_limit": len(comp) == 12 and counts["wrong_comparator_codes"] <= 6,
        "all_original_physical_read_windows_valid": counts["valid_physical_read_windows"] == 12,
        "all_active_and_readout_common_modes_within_10mV": counts["valid_common_mode_frames"] == 12,
    }
    need(len(rows) == 12 and c["slice_gate"]["checks"] == expected
         and c["checks"]["original_slice_code_gates"] is all(expected.values()), "Changed SAR gates")


def native_gate(case, family, history, arm):
    return dict(family=family,history=history,arm=arm,case_index=case["case_index"],passed=case["stage_case_pass"],
                original_gates=case["checks"],slice_gate=case["slice_gate"],slice_counts=case["slice_counts"],
                phase_sha256=case["phase_sha256"],measurements_sha256=case["measurements_sha256"],
                portable_sha256=case["portable_sha256"])


def delta(x,y):
    return None if x is None or y is None else x-y


def signed_stats(series):
    finite = [x for x in series if x is not None]
    need(all(math.isfinite(x) for x in finite), "Nonfinite metric")
    return dict(available=len(finite), missing=len(series)-len(finite),
                minimum=min(finite,default=None), maximum=max(finite,default=None),
                median=median(finite) if finite else None, worst_abs=max(map(abs,finite),default=None))


def node_error(node,target):
    if node is None:
        return None
    err = (node["diff_V"]-target)/LSB
    need(math.isfinite(err) and math.isclose(err,node["target_error_lsb"],abs_tol=1e-9,rel_tol=0),
         "Inconsistent signed transfer error")
    return node["target_error_lsb"]


def transfer(row, obs, frozen):
    target = row["target_diff_V"]
    master = row["primary_hold_at_master"]
    measured = node_error(master,target)
    reference = (frozen-target)/LSB
    result = dict(master_lsb=measured, master_delta_vs_848355_lsb=delta(measured,reference),
                  master_diff_V=None if master is None else master["diff_V"],
                  master_time_s=row["measured_edges_s"][0],
                  source_lsb=node_error(row["source_at_master"],target),
                  bus_lsb=node_error(row["bus_at_master"],target))
    for edge in EDGES:
        path = row["sample_path"][edge]
        nodes = path["nodes"] if path.get("time_s") is not None else {}
        hold = node_error(row["primary_hold_at_"+edge],target)
        err = node_error(row["handoff_at_"+edge],target)
        need(err==obs["edges"][edge]["signed_error_lsb"], "Handoff signed error mismatch")
        view = dict(live_hold_lsb=hold, drift_from_master_lsb=delta(hold,measured),
                    cml_input_lsb=node_error(nodes.get("cml_input"),target),
                    cml_output_lsb=node_error(nodes.get("cml_output"),target), handoff_lsb=err,
                    handoff_cm_mV=obs["edges"][edge]["cm_error_mV"],
                    complete=all(obs["metrics"][edge+"_"+n+"_lsb"] is not None
                                 for n in ("handoff","secondary_main","secondary_low")))
        result[edge] = view
    return result


def make_slot(family,history,n,arms,paths,frozen):
    need(set(arms)==set(paths)==set(ARMS), "Missing arm")
    a=arms[OLD]
    need(all(a[k]==v[k] for v in arms.values() for k in ("target_code","target_diff_V","nominal_edges_s")),
         "Unmatched conversion or aperture")
    need(paths[OLD]["master_diff_V"] == frozen, "Retained capture differs from 848355")
    contrasts = {}
    for label,lhs,rhs in (("capture_minus_midpoint", CAPTURE, OLD),
                          ("follow_minus_capture", FOLLOW, CAPTURE), ("follow_minus_midpoint", FOLLOW, OLD)):
        contrasts[label] = {}
        for edge in EDGES:
            left,right = (paths[arm][edge] for arm in (lhs,rhs))
            contrasts[label][edge] = {k:delta(left[k],right[k])
                                      for k in ("live_hold_lsb","cml_input_lsb","handoff_lsb","handoff_cm_mV")}
    return dict(family=family,history=history,conversion=n,target_code=a["target_code"],
                capture_command_V=frozen,arms=arms,transfer=paths,contrasts=contrasts)


def summarize(slots):
    metrics={}
    for arm in ARMS:
        rows = [s["arms"][arm] for s in slots]
        paths = [s["transfer"][arm] for s in slots]
        result=dict(conversions=len(rows),code_profile=code_profile(rows),
                    unresolved_bits_msb_to_lsb=[sum(r["raw_bits_msb_to_lsb"][j] is None for r in rows)
                                               for j in range(7)],
                    invalid_read_windows=sum(r["read_window_valid"] is not True for r in rows),
                    invalid_common_modes=sum(r["common_mode"]["valid"] is not True for r in rows))
        for key in ("master_lsb","master_delta_vs_848355_lsb","source_lsb","bus_lsb"):
            result[key] = signed_stats([p[key] for p in paths])
        for edge in EDGES:
            view = {k:signed_stats([p[edge][k] for p in paths])
                    for k in ("live_hold_lsb","drift_from_master_lsb","cml_input_lsb",
                              "cml_output_lsb","handoff_lsb","handoff_cm_mV")}
            errors = [p[edge]["handoff_lsb"] for p in paths]
            view["outside_one_lsb"] = sum(e is not None and abs(e)>1 for e in errors)
            view["within_one_lsb"] = sum(e is not None and abs(e)<=1 for e in errors)
            view["incomplete"] = sum(not p[edge]["complete"] for p in paths)
            result[edge] = view
        metrics[arm]=result
    diffs = {label:{edge:{k:signed_stats([s["contrasts"][label][edge][k] for s in slots])
                                for k in ("cml_input_lsb","live_hold_lsb","handoff_lsb","handoff_cm_mV")}
                    for edge in EDGES} for label in slots[0]["contrasts"]}
    return dict(arms=metrics, contrasts=diffs)


def coverage(slots):
    missing=[]
    triples=0
    for s in slots:
        for edge in EDGES:
            valid = {arm:s["transfer"][arm][edge]["complete"] for arm in ARMS}
            triples += all(valid.values())
            for arm in (FOLLOW,CAPTURE):
                if not (valid[OLD] and valid[arm]):
                    missing.append([*slot_key(s),arm,edge])
    return dict(matched_triplets=len(slots),matched_conversions=len(slots)*2,matched_apertures=len(slots)*4,
                fully_comparable_apertures=4*len(slots)-len(missing),missing_apertures=missing,
                fully_comparable_triplet_apertures=triples)


def compare(report_path, trial_sha, control_path):
    import study_case
    early = early_reader()
    parent = early.reader()
    native = parent.native_reader()
    analyzer = native.native_analyzer()
    report_path, control_path = Path(report_path), Path(control_path)
    control = native.pinned(control_path,CONTROL)
    pair = native.pinned(Path(os.environ.get("PAM4_MIDPOINT_COMPARISON",control_path.with_name("paired_comparison.json"))),PAIR)
    need(pair["trial_array"]=="848355" and pair["trial_sha256"]==CONTROL and pair["control_array"]=="847713" and
         pair["fully_comparable_apertures"]==576, "Wrong retained MIDPOINT comparison")
    retained = {slot_key(s):s for s in pair["slots"]}
    retained_gates = {(g["family"],g["history"]):g for g in pair["case_gates"] if g["arm"]==OLD}
    need(len(pair["slots"])==len(retained)==288 and len(retained_gates)==24, "Incomplete retained evidence")
    trial = native.pinned(report_path,trial_sha)
    job = trial["accepted_arrays"]["A"]
    need(type(job) is str and job.isdecimal() and int(job)>0 and job not in ("848362","834782","834550","848355","834305","839968","839982","834577","842600","844792","844814","845584","845591","842588","845982","846395","846398","845979","846936","846930","847367","847713","847724"),
         "Invalid trial job")
    early.check_report(trial,job)
    early.check_report(control,"848355")
    approval = native.pinned(report_path.parent/"approval.json",trial["approval_sha256"])
    submission = native.pinned(report_path.parent/"submission.json",trial["submission_sha256"])
    need(approval["approved"] is True and submission["job_id"] == job and submission["state"] == "accepted"
         and submission["approval_sha256"] == trial["approval_sha256"], "Unbound submission")
    auth = native.pinned(HERE/"AUTHORIZATION.json",trial["authorization_sha256"])
    manifest = HERE/"SHA256SUMS.txt"
    need(native.sha(manifest)==trial["manifest_sha256"] and
         manifest.read_text("ascii").splitlines().count(trial["authorization_sha256"]+"  AUTHORIZATION.json")==1 and
         trial["schema"]==auth["schema"]==HERE.name.lower() and auth["execution_account"]=="first" and
         trial["control_array"]==auth["control_array"]=="848355" and
         trial["control_report_sha256"]==auth["control_report_sha256"]==CONTROL and
         trial["predecessor_comparison_sha256"]==auth["predecessor_comparison_sha256"]==PAIR,
         "Unbound package or direct control")
    slots,gates,families = [],[],{}
    evidence = design.evidence()
    for j,old in enumerate(control["cases"][:12]):
        family,h = divmod(j,3)
        history = HISTORIES[h]
        early.check_case(old,old["design"],j,"848355")
        need(old["design"]["study_mode"]==OLD and old["design"]["group_index"]==family
             and old["stage_case_pass"] is True, "Not a complete MIDPOINT family")
        before = parent.measured_slots(control_path,old,control,False,analyzer)
        check_counts(old,before)
        gates.append(native_gate(old,family,history,OLD))
        need(gates[-1]==retained_gates[family,history],"Changed MIDPOINT gate evidence")
        original = native.pinned(control_path.parent/f"case-{j}"/"measurements.json", old["measurements_sha256"])
        anchor = evidence[str(j)]["master_diff_V"]
        need(len(anchor)==12 and all(math.isfinite(x) for x in anchor), "Incomplete master capture")
        rows={OLD:before}
        samples={OLD:native.indexed(original["rows"],12)}
        link=parent.control_link(old)
        for arm,i in ((FOLLOW,j),(CAPTURE,j+12)):
            c = trial["cases"][i]
            spec = design.case_spec(i)
            _,meta = design.build(i)
            early.check_case(c,spec,i,job)
            need(spec["study_mode"]==arm and spec["group_index"]==family and
                 spec["hardware_group"]==old["design"]["hardware_group"]+"_"+arm and
                 spec["control_case_index"]==spec["control_local_index"]==spec["control_global_index"]==j and
                 c["control_global_index"]==c["control_local_index"]==j and link==auth["controls"][str(i)] and
                 all(c[k]==v for k,v in link.items()) and
                 auth["portable_sha256"][str(i)]==c["portable_sha256"]==meta["portable_sha256"]!=old["portable_sha256"],
                 "Wrong control or portable input")
            families.setdefault(spec["hardware_group"],{})[history] = i
            rows[arm] = parent.measured_slots(report_path,c,trial,True,analyzer)
            check_counts(c,rows[arm])
            gates.append(native_gate(c,family,history,arm))
            src = report_path.parent/f"case-{i}"
            facts = native.read(src/"case.json")
            need(facts["settings"]==meta["diagnostic"] and facts["wave"]==meta["wave"], "Unbound design")
            m = native.pinned(src/"measurements.json",c["measurements_sha256"])
            phase = native.pinned(src/"phase_receipt.json",c["phase_sha256"])
            need(m["assist_clock_train"]==c["assist_clock_train"], "Wrong assist clock train")
            study_case.verify_measurement_paths(m,facts,phase)
            study_case.verify_raw_readback(m["rows"],phase["scoring"]["raw_decisions"],facts["wave"])
            samples[arm]=native.indexed(m["rows"],12)
        for n in range(12):
            obs = {arm:rows[arm][n] for arm in ARMS}
            need(obs[OLD]==retained[family,history,n]["arms"][OLD],"Changed retained control")
            paths = {arm:transfer(samples[arm][n],obs[arm],anchor[n]) for arm in ARMS}
            slots.append(make_slot(family,history,n,obs,paths,anchor[n]))
    published = {g["hardware_group"]:g for g in trial["hardware_groups"]}
    need(len(published)==len(trial["hardware_groups"])==8 and set(published)==set(families),
         "Incomplete hardware families")
    for label,indices in families.items():
        g = published[label]
        need(len(indices)==3 and g["histories"]==indices and g["complete"] is True and g["diagnostic_only"] is True and
             g["stage_group_pass"] is all(trial["cases"][v]["stage_case_pass"] for v in indices.values()),
             "Changed three-history gate")
    winners = sorted(k for k,v in published.items() if v["stage_group_pass"])
    need(winners==sorted(trial["diagnostic_groups_meeting_original_gates"]),"Different family pass list")
    need(len(gates)==36 and len(slots)==len(set(map(slot_key,slots)))==144, "Incomplete release study")
    return dict(schema=trial["schema"]+"_paired",diagnostic_only=True,stage_frontend_pass=None,full_112gs_adc_pass=None,
                control_array="848355",control_sha256=CONTROL,source_comparison_sha256=PAIR,trial_array=job,
                trial_sha256=trial_sha,**coverage(slots),overall=summarize(slots),
                by_history={h:summarize([s for s in slots if s["history"]==h]) for h in HISTORIES},
                by_family={str(f):summarize([s for s in slots if s["family"]==f]) for f in range(4)},
                case_gates=gates,diagnostic_groups_meeting_original_gates=winners,passing_hardware_groups=[],slots=slots)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for flag in ("control","report","output"):
        cli.add_argument("--"+flag,type=Path,required=True)
    cli.add_argument("--trial-sha256",required=True)
    args = cli.parse_args()
    result = compare(args.report,args.trial_sha256,args.control)
    early_reader().reader().native_reader().write_result(args.output,result)


if __name__=="__main__":
    main()


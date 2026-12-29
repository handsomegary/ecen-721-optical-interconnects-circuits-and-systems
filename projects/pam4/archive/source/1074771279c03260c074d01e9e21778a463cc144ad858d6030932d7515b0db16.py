"""Measure the acquisition and hold consequences of BOOST and CROSS against 848970 FOLLOW."""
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
PARENT = design.RELEASE_NAME
CONTROL = design.CONTROL_REPORT
PAIR = design.PAIRED_SHA
OLD, BOOST, CROSS = ARMS = ("FOLLOW", "BOOST", "CROSS")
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


def common_error(node):
    if node is None:
        return None
    value = node["cm_error_mV"]
    need(math.isfinite(value) and math.isclose(value, (node["cm_V"]-.756855)*1000., abs_tol=1e-8, rel_tol=0.),
         "Inconsistent common-mode observation")
    return value


PRIMARY = ("master_lsb", "master_cm_mV", "hold_41_lsb", "hold_41_cm_mV",
           "drift_38_to_41_lsb", "source_lsb", "bus_lsb", "hold_minus_bus_38_lsb",
           "bus_65_minus_55_lsb", "hold_65_minus_55_lsb")
APERTURE = ("bus_lsb", "live_hold_lsb", "hold_cm_mV", "drift_from_master_lsb",
            "drift_from_41_lsb", "cml_input_lsb", "cml_output_lsb", "handoff_lsb", "handoff_cm_mV")
CONTRASTS = (("boost_minus_follow", BOOST, OLD), ("cross_minus_boost", CROSS, BOOST),
             ("cross_minus_follow", CROSS, OLD))


def transfer(row, obs, reference):
    target = row["target_diff_V"]
    master = row["primary_hold_at_master"]
    measured = node_error(master,target)
    bus = node_error(row["bus_at_master"],target)
    pre = row["track_witness"]["after_standard"]
    need(math.isclose(pre["time_s"],obs["nominal_edges_s"][0]+3e-12,abs_tol=1e-18,rel_tol=0),
         "Misaligned 41 ps witness")
    post = pre["nodes"]["hold"]
    p41 = node_error(post,target)
    result = dict(master_lsb=measured, master_delta_vs_848970_lsb=delta(measured,(reference-target)/LSB),
                  master_diff_V=None if master is None else master["diff_V"],
                  master_time_s=row["measured_edges_s"][0], master_cm_mV=common_error(master),
                  hold_41_lsb=p41, hold_41_cm_mV=common_error(post), hold_41_time_s=pre["time_s"],
                  drift_38_to_41_lsb=delta(p41,measured), source_lsb=node_error(row["source_at_master"],target),
                  bus_lsb=bus, hold_minus_bus_38_lsb=delta(measured,bus))
    for edge in EDGES:
        path = row["sample_path"][edge]
        nodes = path["nodes"] if path.get("time_s") is not None else {}
        hold = node_error(row["primary_hold_at_"+edge],target)
        err = node_error(row["handoff_at_"+edge],target)
        need(err==obs["edges"][edge]["signed_error_lsb"], "Handoff signed error mismatch")
        view = dict(live_hold_lsb=hold, drift_from_master_lsb=delta(hold,measured),
                    drift_from_41_lsb=delta(hold,p41), hold_cm_mV=common_error(row["primary_hold_at_"+edge]),
                    bus_lsb=node_error(row["bus_at_"+edge],target),
                    cml_input_lsb=node_error(nodes.get("cml_input"),target),
                    cml_output_lsb=node_error(nodes.get("cml_output"),target), handoff_lsb=err,
                    handoff_cm_mV=obs["edges"][edge]["cm_error_mV"],
                    complete=all(obs["metrics"][edge+"_"+n+"_lsb"] is not None
                                 for n in ("handoff","secondary_main","secondary_low")))
        result[edge] = view
    for name, key in (("bus","bus_lsb"),("hold","live_hold_lsb")):
        result[name+"_65_minus_55_lsb"] = delta(result["main"][key], result["low"][key])
    return result


def make_slot(family,history,n,arms,paths,reference):
    need(set(arms)==set(paths)==set(ARMS), "Missing arm")
    a=arms[OLD]
    need(all(a[k]==v[k] for v in arms.values() for k in ("target_code","target_diff_V","nominal_edges_s")),
         "Unmatched conversion or aperture")
    need(paths[OLD]["master_diff_V"] == reference, "Retained FOLLOW master differs from 848970")
    contrasts = {}
    for label,lhs,rhs in CONTRASTS:
        contrasts[label] = {"primary": {k:delta(paths[lhs][k],paths[rhs][k]) for k in PRIMARY}}
        for edge in EDGES:
            left,right = (paths[arm][edge] for arm in (lhs,rhs))
            contrasts[label][edge] = {k:delta(left[k],right[k]) for k in APERTURE}
    bus = paths[OLD]["bus_65_minus_55_lsb"]
    return dict(family=family,history=history,conversion=n,target_code=a["target_code"],
                reference_master_V=reference,arms=arms,transfer=paths,contrasts=contrasts,
                large_control_bus_step=None if bus is None else abs(bus)>=50.)


def large_bus(slots):
    # Define membership once from the retained control. Compare only the same
    # complete triplets, listing every missing trial and the original denominator.
    cohort = [s for s in slots if s["large_control_bus_step"] is True]
    missing = [[*slot_key(s),a] for s in cohort for a in ARMS
               if s["transfer"][a]["hold_65_minus_55_lsb"] is None]
    paired = [s for s in cohort if all(s["transfer"][a]["hold_65_minus_55_lsb"] is not None for a in ARMS)]
    metrics = {}
    for a in ARMS:
        vals = [s["transfer"][a]["hold_65_minus_55_lsb"] for s in paired]
        metrics[a] = dict(median_abs_hold_change_lsb=median(map(abs,vals)) if vals else None,
                          signed_hold_change_lsb=signed_stats(vals))
    return dict(control="848970 FOLLOW", threshold_lsb=50, selected=len(cohort), paired=len(paired),
                missing_control_steps=sum(s["large_control_bus_step"] is None for s in slots),
                missing=missing, arms=metrics)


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
        for key in (*PRIMARY,"master_delta_vs_848970_lsb"):
            result[key] = signed_stats([p[key] for p in paths])
        for edge in EDGES:
            view = {k:signed_stats([p[edge][k] for p in paths])
                    for k in APERTURE}
            errors = [p[edge]["handoff_lsb"] for p in paths]
            view["outside_one_lsb"] = sum(e is not None and abs(e)>1 for e in errors)
            view["within_one_lsb"] = sum(e is not None and abs(e)<=1 for e in errors)
            view["incomplete"] = sum(not p[edge]["complete"] for p in paths)
            result[edge] = view
        metrics[arm]=result
    diffs = {label:{edge:{k:signed_stats([s["contrasts"][label][edge][k] for s in slots])
                                for k in (PRIMARY if edge=="primary" else APERTURE)}
                    for edge in ("primary",*EDGES)} for label,_,_ in CONTRASTS}
    return dict(arms=metrics, contrasts=diffs, large_bus_step=large_bus(slots))


def coverage(slots):
    missing=[]
    triples=0
    for s in slots:
        for edge in EDGES:
            valid = {arm:s["transfer"][arm][edge]["complete"] for arm in ARMS}
            triples += all(valid.values())
            for arm in (BOOST,CROSS):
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
    pair = native.pinned(Path(os.environ.get("PAM4_RELEASE_COMPARISON",control_path.with_name("paired_comparison.json"))),PAIR)
    need(pair["trial_array"]=="848970" and pair["trial_sha256"]==CONTROL and pair["control_array"]=="848355" and
         pair["fully_comparable_apertures"]==576, "Wrong retained RELEASE comparison")
    retained = {slot_key(s):s for s in pair["slots"]}
    retained_gates = {(g["family"],g["history"]):g for g in pair["case_gates"] if g["arm"]==OLD}
    need(len(pair["slots"])==len(retained)==144 and len(retained_gates)==12, "Incomplete retained evidence")
    trial = native.pinned(report_path,trial_sha)
    job = trial["accepted_arrays"]["A"]
    need(type(job) is str and job.isdecimal() and int(job)>0 and job not in ("848355","848362","834782","834550","848970","834305","839968","839982","834577","842600","844792","844814","845584","845591","842588","845982","846395","846398","845979","846936","846930","847367","847713","847724"),
         "Invalid trial job")
    early.check_report(trial,job)
    early.check_report(control,"848970")
    approval = native.pinned(report_path.parent/"approval.json",trial["approval_sha256"])
    submission = native.pinned(report_path.parent/"submission.json",trial["submission_sha256"])
    need(approval["approved"] is True and submission["job_id"] == job and submission["state"] == "accepted"
         and submission["approval_sha256"] == trial["approval_sha256"], "Unbound submission")
    auth = native.pinned(HERE/"AUTHORIZATION.json",trial["authorization_sha256"])
    manifest = HERE/"SHA256SUMS.txt"
    need(native.sha(manifest)==trial["manifest_sha256"] and
         manifest.read_text("ascii").splitlines().count(trial["authorization_sha256"]+"  AUTHORIZATION.json")==1 and
         trial["schema"]==auth["schema"]==HERE.name.lower() and auth["execution_account"]=="first" and
         trial["control_array"]==auth["control_array"]=="848970" and
         trial["control_report_sha256"]==auth["control_report_sha256"]==CONTROL and
         trial["predecessor_comparison_sha256"]==auth["predecessor_comparison_sha256"]==PAIR,
         "Unbound package or direct control")
    slots,gates,families = [],[],{}
    evidence = design.evidence()
    for j,old in enumerate(control["cases"][:12]):
        family,h = divmod(j,3)
        history = HISTORIES[h]
        early.check_case(old,old["design"],j,"848970")
        need(old["design"]["study_mode"]==OLD and old["design"]["group_index"]==family
             and old["stage_case_pass"] is False, "Not an original FOLLOW case")
        before = parent.measured_slots(control_path,old,control,False,analyzer)
        check_counts(old,before)
        gates.append(native_gate(old,family,history,OLD))
        need(gates[-1]==retained_gates[family,history],"Changed FOLLOW gate evidence")
        original = native.pinned(control_path.parent/f"case-{j}"/"measurements.json", old["measurements_sha256"])
        anchor = evidence[str(j)]["master_diff_V"]
        need(len(anchor)==12 and all(math.isfinite(x) for x in anchor), "Incomplete FOLLOW master reference")
        rows={OLD:before}
        samples={OLD:native.indexed(original["rows"],12)}
        link=parent.control_link(old)
        for arm,i in ((BOOST,j),(CROSS,j+12)):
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
    need(large_bus(slots)["selected"] == 72 and all(
         large_bus([s for s in slots if s["family"]==f])["selected"] == 18 for f in range(4)),
         "Changed retained bus-step cohort")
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
    need(len(gates)==36 and len(slots)==len(set(map(slot_key,slots)))==144, "Incomplete conductance study")
    return dict(schema=trial["schema"]+"_paired",diagnostic_only=True,stage_frontend_pass=None,full_112gs_adc_pass=None,
                control_array="848970",control_sha256=CONTROL,source_comparison_sha256=PAIR,trial_array=job,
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


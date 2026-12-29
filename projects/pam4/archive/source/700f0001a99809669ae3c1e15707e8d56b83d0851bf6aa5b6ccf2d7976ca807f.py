"""Compare measured RC4 ISO, differential SCALE and inter-drain SHUNT at matched slots."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import importlib.util
import json
import math
import os
from pathlib import Path
from statistics import median
import tempfile

HERE = Path(__file__).resolve().parent
PARENT = "PAM4_TI112_CML_TRACK_SETTLING_ACCT1_TT_20261207"
NATIVE_COMPARISON = "f3fa9227124569996f8caef896dcf21e0f9312b64305bc5823deac721256f702"
CONTROL = "f0e6cbf175fa91aaabe093b2a9b35767a021db3cdf25a745d304c3cd2cc08730"
MODES = ("ISO", "SCALE", "SHUNT")
HISTORIES = ("plateau", "alternate", "multilevel")
EDGES = ("low", "main")
LSB = 0.00078125
SCALES = {125: 0.7893458881845794, 250: 0.8537318662209279}


def need(ok, why):
    if not ok:
        raise ValueError(why)


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def pinned(path, expected):
    data = path.read_bytes()
    need(sha256(data).hexdigest() == expected, "Wrong digest: " + path.name)
    return json.loads(data)


def indexed(rows, count):
    table = {row["conversion"]: row for row in rows}
    need(len(rows) == count and set(table) == set(range(count)), "Missing or repeated conversion")
    return table


def native_analyzer():
    pkg = Path(os.environ.get("PAM4_TRACK_PACKAGE", HERE.parent / PARENT))
    path = pkg / "compare_study.py"
    need(sha(path) == NATIVE_COMPARISON, "Historical comparison implementation changed")
    spec = importlib.util.spec_from_file_location("ti112_track_controls_compare", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def control_report(path):
    report = pinned(path, CONTROL)
    need(report["status"] == "complete" and report["accepted_arrays"] == {"A": "832632"}
         and report["completed_cases"] == 72 and len(report["cases"]) == 72, "Wrong 832632 cohort")
    sources = {}
    for family in range(8):
        for h, hist in enumerate(HISTORIES):
            j = 9 * family + 3 + h
            case = report["cases"][j]
            need(case["case_index"] == j and case["design"]["study_mode"] == "ISO"
                 and case["design"]["stimulus"] == hist and case["array_id"] == "832632"
                 and case["state"] == "measured", "Wrong native ISO source")
            sources[family, hist] = case
    return report, sources


def conversion_data(directory, case, report, analyzer, trial=False):
    # The report digest anchors both files. The original scorer holds bit/window evidence.
    path = directory / ("case-" + str(case["case_index"]))
    phase = pinned(path / "phase_receipt.json", case["phase_sha256"])
    meas = pinned(path / "measurements.json", case["measurements_sha256"])
    need(phase["measurements_sha256"] == case["measurements_sha256"] and
         phase["approval_sha256"] == report["approval_sha256"] and
         phase["submission_sha256"] == report["submission_sha256"] and
         all(phase[k] == case[k] for k in ("array_id","job_id","case_index","portable_sha256","stage_case_pass"))
         and phase["array_task_id"] == case["case_index"] and meas["case"] == case["design"]
         and meas["checks"] == case["checks"] and meas["stage_case_pass"] is case["stage_case_pass"],
         "Case/measurement/approval evidence mismatch")
    score = phase["scoring"]
    need(score["codes"] == case["codes"] and score["gate"] == case["slice_gate"]
         and score["counts"] == case["slice_counts"], "Original SAR evidence differs")
    if trial:
        analyzer.verify_case_files(directory, case, report["approval_sha256"], report["submission_sha256"])
    rows = indexed(meas["rows"], 12)
    native = analyzer.observations(case)
    raw = indexed(score["raw_decisions"], 12)
    windows = indexed(score["physical_read_windows"], 12)
    common = indexed(score["common_mode_records"], 12)
    out = {}
    for i, row in rows.items():
        bits = raw[i]["bits_msb_to_lsb"]
        need(len(bits) == 7 and all(b is None or type(b) is int and b in (0,1) for b in bits), "Invalid raw bits")
        by_edge = {e:native[i,e] for e in EDGES}
        for e, item in by_edge.items():
            v = row["handoff_at_"+e]
            need(item["signed_error_lsb"] == (v["target_error_lsb"] if v else None)
                 and item["cm_error_mV"] == (v["cm_error_mV"] if v else None), "Native handoff differs")
        out[i] = dict(target_code=row["target_code"], target_diff_V=row["target_diff_V"],
                      nominal_edges_s=row["intended_edges_s"], edges=by_edge, raw_bits_msb_to_lsb=bits,
                      read_window_valid=windows[i]["valid"], common_mode=common[i], sampled_dac=row["sampled_dac"],
                      registered_error=native[i,"main"]["registered_error"], comparator_error=native[i,"main"]["comparator_error"])
    return out


def stats(values):
    valid = [v for v in values if v is not None]
    need(all(math.isfinite(v) for v in valid), "Nonfinite native measurement")
    return dict(available=len(valid), missing=len(values)-len(valid), minimum=min(valid) if valid else None,
                maximum=max(valid) if valid else None, median=median(valid) if valid else None,
                worst_abs=max(map(abs, valid)) if valid else None)


def calibrate(controls):
    result = {}
    for resistance in SCALES:
        observed = []
        for (f,h), (case,slots) in controls.items():
            if case["design"]["degeneration_ohm"] != resistance:
                continue
            for i,slot in sorted(slots.items()):
                for edge in EDGES:
                    error = slot["edges"][edge]["signed_error_lsb"]
                    need(error is not None, "Missing native ISO aperture")
                    x = slot["target_diff_V"]/LSB
                    observed.append((h,slot["target_code"],x,x+error))
        train = [(x,y) for h,c,x,y in observed if h=="plateau" and c in (0,127)]
        need(len(train)==16 and len(observed)==288, "Wrong calibration cohort")
        xy = math.fsum(x * y for x, y in train)
        yy = math.fsum(y * y for _, y in train)
        scale = xy / yy
        need(math.isclose(scale,SCALES[resistance],abs_tol=2e-14,rel_tol=0), "Unexpected fitted differential scale")
        groups = {"all":observed, "heldout_histories":[r for r in observed if r[0]!="plateau"],
                  "heldout_histories_and_codes":[r for r in observed if r[0]!="plateau" and r[1] not in (0,127)]}
        residuals = {}
        for name, group in groups.items():
            errors = [scale*y-x for _,_,x,y in group]
            residuals[name] = dict(**stats(errors), within_one_lsb=sum(abs(e)<=1 for e in errors))
        result[str(resistance)] = dict(fit_through_origin=True, training_history="plateau",training_codes=[0,127],
                                       training_apertures=len(train), differential_scale=scale,
                                       projected_residual_lsb=residuals)
    return dict(schema="ti112_iso_static_projection_v1", control_sha256=CONTROL,
                source_array="832632", measured_sar_after_scaling=None, fit_by_degeneration_ohm=result)


def load_controls(path, analyzer):
    report,sources = control_report(path)
    return {k:(c,conversion_data(path.parent,c,report,analyzer)) for k,c in sources.items()}


def delta(x,y):
    return None if x is None or y is None else x-y


def score_name(v):
    return "unresolved" if v is None else "over_one" if abs(v)>1 else "within_one"


def compare(trial_path,trial_sha,control_path):
    import study_design as design
    report = pinned(trial_path,trial_sha)
    analyzer = native_analyzer()
    controls = load_controls(control_path,analyzer)
    projection = calibrate(controls)
    manifest,authfile = HERE/"SHA256SUMS.txt",HERE/"AUTHORIZATION.json"
    auth = read(authfile)
    need(manifest.read_text("ascii").splitlines().count(sha(authfile)+"  AUTHORIZATION.json")==1 and
         sha(authfile)==report["authorization_sha256"] and sha(manifest)==report["manifest_sha256"] and
         report["schema"]==auth["schema"]==HERE.name.lower() and report["control_array"]==auth["control_array"]=="832632" and
         report["control_report_sha256"]==auth["control_report_sha256"]==CONTROL, "Trial package or control binding differs")
    arrays = report["accepted_arrays"]
    need(report["status"]=="complete" and report["completed_cases"]==report["planned_cases"]==len(report["cases"])==48
         and report["diagnostic_only"] is True and report["full_112gs_adc_pass"] is None and report["stage_frontend_pass"] is None
         and report["passing_hardware_groups"]==[] and report["execution_account"]=="first"
         and set(arrays)=={"A"} and arrays["A"].isdigit() and arrays["A"] not in ("0","832632")
         and len({c["job_id"] for c in report["cases"]})==48, "Unexpected or incomplete diagnostic run")
    inventory = {(f,h,"ISO"):pair for (f,h),pair in controls.items()}
    groups = defaultdict(dict)
    for i,case in enumerate(report["cases"]):
        f, rem = divmod(i,6)
        m,h = divmod(rem,3)
        mode,hist = MODES[m+1],HISTORIES[h]
        old = controls[f,hist][0]
        spec = design.case_spec(i)
        link = auth["controls"][str(i)]
        need(case["state"]=="measured" and case["local_index"]==case["case_index"]==i and
             case["array_id"]==arrays["A"] and case["study_stage"]==case["stage"]=="A" and case["diagnostic_only"] is True
             and case["design"]==spec and spec["study_mode"]==mode and spec["stimulus"]==hist
             and spec["degeneration_ohm"]==old["design"]["degeneration_ohm"]
             and math.isclose(spec["differential_scale"],SCALES[spec["degeneration_ohm"]],abs_tol=2e-14,rel_tol=0)
             and spec["control_case_index"]==case["control_case_index"]==old["case_index"]==9*f+3+h
             and all(case[k]==v for k,v in link.items())
             and all(link[k]==old[o] for k,o in (("control_sha256","portable_sha256"),("control_phase_sha256","phase_sha256"),
                                                 ("control_measurements_sha256","measurements_sha256")))
             and case["portable_sha256"]==auth["portable_sha256"][str(i)], "Mismatched physical arm, input or control")
        groups[spec["hardware_group"]][hist] = (i,case["stage_case_pass"])
        inventory[f,hist,mode] = (case,conversion_data(trial_path.parent,case,report,analyzer,trial=True))
    published = {g["hardware_group"]:g for g in report["hardware_groups"]}
    need(set(published)==set(groups) and len(groups)==16, "Incomplete family verdicts")
    for key, members in groups.items():
        g = published[key]
        need(g["complete"] is True and g["diagnostic_only"] is True and set(members)==set(HISTORIES)
             and g["histories"]=={h:i for h,(i,_) in members.items()}
             and g["stage_group_pass"] is all(p for i,p in members.values()), "Published gate disagrees with cases")
    passed = sorted(k for k,g in published.items() if g["stage_group_pass"])
    need(sorted(report["diagnostic_groups_meeting_original_gates"])==passed, "Published diagnostic verdict differs")
    return dict(schema=report["schema"]+"_comparison", control_array="832632", control_sha256=CONTROL,
                trial_array=arrays["A"],trial_sha256=trial_sha,diagnostic_only=True,full_112gs_adc_pass=None,
                stage_frontend_pass=None,diagnostic_groups_meeting_original_gates=passed, passing_hardware_groups=[],
                offline_iso_projection=projection, **join(inventory))

def join(inventory):
    need(len(inventory)==72, "Incomplete ISO, SCALE and SHUNT cohort")
    joined, gates, contrasts = [], [], defaultdict(list)
    errors = defaultdict(list)
    results = defaultdict(Counter)
    for f in range(8):
        for h in HISTORIES:
            group = {mode:inventory[f,h,mode] for mode in MODES}
            for mode,(case,_) in group.items():
                gates.append(dict(family=f, history=h, mode=mode, case_index=case["case_index"],
                                  array_id=case["array_id"], original_gates=case["checks"],
                                  stage_case_pass=case["stage_case_pass"], slice_gate=case["slice_gate"],
                                  slice_counts=case["slice_counts"], phase_sha256=case["phase_sha256"],
                                  measurements_sha256=case["measurements_sha256"]))
            for i in range(12):
                obs = {mode:slots[i] for mode,(_,slots) in group.items()}
                base = obs["ISO"]
                need(all(all(v[k]==base[k] for k in ("target_code","target_diff_V","nominal_edges_s"))
                         for v in obs.values()), "Mismatched target, conversion or nominal aperture")
                effects = {}
                for edge in EDGES:
                    by = {m:v["edges"][edge] for m,v in obs.items()}
                    e = {m:v["signed_error_lsb"] for m,v in by.items()}
                    cm = {m:v["cm_error_mV"] for m,v in by.items()}
                    effects[edge] = {}
                    for key,left,right in (("shunt_minus_scale","SHUNT","SCALE"),
                                           ("shunt_minus_iso","SHUNT","ISO"), ("scale_minus_iso","SCALE","ISO")):
                        effect = dict(handoff_error_lsb=delta(e[left],e[right]),handoff_cm_mV=delta(cm[left],cm[right]))
                        effects[edge][key] = effect
                        for field,val in effect.items():
                            contrasts[edge,key,field].append(val)
                    for mode in MODES:
                        errors[mode,edge,"signed_handoff_error_lsb"].append(e[mode])
                        errors[mode,edge,"handoff_cm_error_mV"].append(cm[mode])
                for mode,v in obs.items():
                    counts = results[mode]
                    counts[score_name(v["registered_error"])+"_registered"] += 1
                    counts[score_name(v["comparator_error"])+"_comparator"] += 1
                    counts["unresolved_bits"] += v["raw_bits_msb_to_lsb"].count(None)
                    counts["invalid_read_windows"] += int(not v["read_window_valid"])
                    counts["invalid_active_readout_cm_frames"] += int(not v["common_mode"]["valid"])
                joined.append(dict(family=f,hardware_control=group["ISO"][0]["design"]["hardware_group"],
                                   history=h,conversion=i,target_code=base["target_code"],arms=obs,measured_differences=effects))
    need(len(joined)==288, "Wrong matched conversion cohort")
    complete = sum(all(obs["edges"][edge]["signed_error_lsb"] is not None for obs in row["arms"].values())
                   for edge in EDGES for row in joined)
    group_counts = {}
    for mode in MODES:
        cm = [r for r in gates if r["mode"]==mode]
        group_counts[mode] = {name:sum(r["original_gates"][name] for r in cm) for name in cm[0]["original_gates"]}
    return dict(matched_conversions=288, matched_apertures=576, fully_comparable_apertures=complete,
                slots=joined, case_gates=gates,case_gate_pass_counts=group_counts,
                sar_counts={mode:dict(tally) for mode,tally in results.items()},
                measured_arm_summary=[dict(mode=m,edge=e,quantity=q,**stats(values)) for (m,e,q),values in errors.items()],
                measured_difference_summary=[dict(edge=e,effect=k,quantity=q,**stats(v)) for (e,k,q),v in contrasts.items()])


def write_result(path, result):
    data = (json.dumps(result,separators=(",",":"),allow_nan=False)+"\n").encode("utf-8")
    if path.exists():
        need(path.is_file() and not path.is_symlink() and path.read_bytes()==data, "Existing output differs")
        return
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as out:
        tmp = Path(out.name)
        out.write(data)
    try:
        os.link(tmp,path)
    except FileExistsError:
        need(not path.is_symlink() and path.read_bytes()==data,"Concurrent result differs")
    finally:
        tmp.unlink(missing_ok=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action",required=True)
    for name in ("calibration","compare"):
        parser = sub.add_parser(name)
        parser.add_argument("--control",type=Path,required=True)
        parser.add_argument("--output",type=Path,required=True)
        if name=="compare":
            parser.add_argument("--report",type=Path,required=True)
            parser.add_argument("--trial-sha256",required=True)
    args = cli.parse_args()
    if args.action=="calibration":
        data = calibrate(load_controls(args.control,native_analyzer()))
    else:
        data = compare(args.report,args.trial_sha256,args.control)
    write_result(args.output,data)


if __name__=="__main__":
    main()

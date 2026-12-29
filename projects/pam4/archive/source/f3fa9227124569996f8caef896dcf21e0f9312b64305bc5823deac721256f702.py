"""Pair the measured 815288 TARGET control and three diagnostic interventions."""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path
from statistics import median
import os
import tempfile

HERE = Path(__file__).resolve().parent
CONTROL_SHA = "805234b5ef4f061ab64ec981c3ea9695bf0f28be644a100a3ff1910f89415321"
MODES = ("TARGET", "EARLY", "ISO", "EARLY_ISO")
EDGES = ("low", "main")
HISTORIES = ("plateau", "alternate", "multilevel")
CHECKS = ("edges_pass", "source_target_pass", "handoff_diff_pass", "handoff_cm_pass",
          "primary_clock_train", "original_slice_code_gates")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def pin(path):
    return sha256(path.read_bytes()).hexdigest()


def indexed(rows, key, count):
    require(isinstance(rows, list) and len(rows) == count and all(type(r[key]) is int for r in rows),
            "Wrong inventory for " + key)
    result = {row[key]: row for row in rows}
    require(set(result) == set(range(count)), "Missing or duplicate " + key)
    return result


def same_file(path, expected):
    require(pin(path) == expected, "Receipt digest mismatch: " + path.name)


def verify_case_files(root, case, approval_sha, submission_sha):
    import study_case

    directory = root / ("case-" + str(case["case_index"]))
    phasefile = directory / "phase_receipt.json"
    mfile = directory / "measurements.json"
    rfile = directory / "retirement_receipt.json"
    for path, key in ((phasefile, "phase_sha256"), (mfile, "measurements_sha256"), (rfile, "retirement_sha256")):
        same_file(path, case[key])
    phase, measurements, retirement = map(read, (phasefile, mfile, rfile))
    cleanup = read(directory / "raw_cleanup_complete.json")
    for filename in ("case.json", "run_status.json"):
        same_file(directory / filename, retirement["output_sha256"][filename])
    facts = read(directory / "case.json")
    status = read(directory / "run_status.json")
    require(status["slurm_job_id"] == facts["slurm_job_id"] == case["job_id"] and
            status["status"] == "spectre_completed" and status["exit_code"] == 0 and
            status["case_sha256"] == retirement["output_sha256"]["case.json"] and
            status["input_deck_sha256_before"] == status["input_deck_sha256_after"] == facts["bench_sha256"],
            "Source or solver evidence differs from measured task")
    require(cleanup["retirement_sha256"] == case["retirement_sha256"] and
            retirement["output_sha256"]["measurements.json"] == case["measurements_sha256"] and
            retirement["output_sha256"]["phase_receipt.json"] == case["phase_sha256"] and
            phase["measurements_sha256"] == case["measurements_sha256"],
            "Open measurement or retirement chain")
    require(phase["case_index"] == phase["array_task_id"] == case["case_index"] and
            facts["case_index"] == facts["array_task_id"] == case["case_index"] and
            facts["array_id"] == case["array_id"] and phase["approval_sha256"] == facts["approval_sha256"] == approval_sha and
            phase["submission_sha256"] == facts["submission_sha256"] == submission_sha and
            facts["portable_sha256"] == case["portable_sha256"] and
            all(phase[k] == case[k] for k in ("array_id", "job_id", "portable_sha256", "stage_case_pass")) and
            phase["full_112gs_adc_pass"] is None and measurements["full_112gs_adc_pass"] is None and
            measurements["case"] == facts["settings"]["case"] == case["design"],
            "Case identity or upstream receipt mismatch")
    require(measurements["checks"] == case["checks"] and measurements["stage_case_pass"] is case["stage_case_pass"] and
            measurements["clock_train"] == case["clock_train"] and
            all(phase["scoring"][k] == case[c] for k, c in (("counts", "slice_counts"), ("codes", "codes"), ("gate", "slice_gate"))),
            "Published measurements or codes differ from native receipts")
    measured = indexed(measurements["rows"], "conversion", 12)
    reported = indexed(case["rows"], "conversion", 12)
    for i, row in measured.items():
        require(all(reported[i].get(k) == v for k, v in row.items()), "Native measurement row differs from report")
    study_case.verify_sample_path(measurements["rows"], facts)


def observations(case):
    rows = indexed(case["rows"], "conversion", 12)
    codes = indexed(case["codes"], "conversion", 12)
    checks = case["checks"]
    require(set(checks) == set(CHECKS) and all(type(v) is bool for v in checks.values()) and
            case["stage_case_pass"] is all(checks.values()) and
            checks["primary_clock_train"] is case["clock_train"]["actual_clock_train_pass"] and
            checks["original_slice_code_gates"] is case["slice_gate"]["passed"], "Inconsistent original gates")
    for key in CHECKS[:4]:
        require(all(type(r[key]) is bool for r in rows.values()) and
                checks[key] is all(r[key] for r in rows.values()), "Aperture and case gate disagree")
    result = {}
    for i, row in rows.items():
        code = codes[i]
        require(row["target_code"] == code["expected_code"], "Code and aperture targets differ")
        for offset, edge in enumerate(EDGES, start=1):
            at = row["measured_edges_s"][offset]
            node = row["handoff_at_" + edge]
            require((at is None) == (node is None), "Unbound handoff aperture")
            if node is None:
                require(not row["edges_pass"] and not case["stage_case_pass"], "Missing aperture scored as pass")
            else:
                require(all(math.isfinite(v) for v in (at, node["target_error_lsb"], node["cm_error_mV"])),
                        "Nonfinite aperture")
            result[i, edge] = dict(target_code=row["target_code"], target_diff_V=row["target_diff_V"],
                nominal_time_s=row["intended_edges_s"][offset], measured_time_s=at,
                signed_error_lsb=None if node is None else node["target_error_lsb"],
                cm_error_mV=None if node is None else node["cm_error_mV"],
                comparator_code=code["comparator_code"], comparator_error=code["comparator_error"],
                registered_code=code["registered_565_code"], registered_error=code["registered_error"])
    return result


def contrasts(values):
    """Signed effects relative to base, plus improvement in absolute error. Keep unavailable terms null."""
    def difference(a, b, absolute=False):
        x, y = values[a], values[b]
        if x is None or y is None:
            return None
        return abs(y) - abs(x) if absolute else x - y
    edges = (("early_given_loaded", "EARLY", "TARGET"), ("early_given_isolated", "EARLY_ISO", "ISO"),
             ("isolate_given_standard", "ISO", "TARGET"), ("isolate_given_early", "EARLY_ISO", "EARLY"),
             ("joint_vs_target", "EARLY_ISO", "TARGET"))
    signed = {k: difference(a, b) for k, a, b in edges}
    signed["interaction"] = (None if any(v is None for v in values.values()) else
                             (values["EARLY_ISO"] - values["ISO"]) - (values["EARLY"] - values["TARGET"]))
    return signed, {k: difference(a, b, True) for k, a, b in edges}


def halfspan(values):
    if any(v is None for v in values):
        return None
    return (max(values) - min(values)) / 2


def summarize(values):
    observed = [v for v in values if v is not None]
    return dict(available=len(observed), missing=len(values)-len(observed),
                median=median(observed) if observed else None, maximum=max(observed) if observed else None,
                minimum=min(observed) if observed else None)


def join(arms, history_gates):
    require(len(arms) == 576, "Expected 576 four-arm aperture slots")
    slots, grouped = [], defaultdict(dict)
    aggregate = defaultdict(list)
    for (family, history, i, edge), samples in sorted(arms.items()):
        require(set(samples) == set(MODES), "Missing or duplicate factorial arm")
        base = samples["TARGET"]
        require(all(all(v[k] == base[k] for k in ("target_code", "target_diff_V", "nominal_time_s"))
                    for v in samples.values()), "Target or nominal aperture mismatch")
        signed = {k: v["signed_error_lsb"] for k, v in samples.items()}
        effects, benefits = contrasts(signed)
        slots.append(dict(family=family, history=history, conversion=i, target_code=base["target_code"], edge=edge,
                          arms=samples, signed_effect_lsb=effects, reduction_in_abs_error_lsb=benefits))
        grouped[family, i, base["target_code"], edge][history] = signed
        for name, v in benefits.items():
            aggregate[history, edge, name].append(v)
    require(len(grouped) == 192 and len(history_gates) == 96, "Incomplete histories or case gates")
    spans = []
    for (family, i, code, edge), histories in sorted(grouped.items()):
        require(set(histories) == set(HISTORIES), "Missing input history")
        bounds = {m: halfspan([histories[h][m] for h in HISTORIES]) for m in MODES}
        spans.append(dict(family=family, conversion=i, target_code=code, edge=edge, half_span_lsb=bounds))
    return dict(four_arm_apertures=len(slots), fully_comparable=sum(all(a["signed_error_lsb"] is not None
                     for a in s["arms"].values()) for s in slots), paired_apertures=slots, history_triplets=spans,
                half_span_summary={edge:{m:summarize([s["half_span_lsb"][m] for s in spans if s["edge"]==edge])
                                         for m in MODES} for edge in EDGES},
                absolute_error_improvement_by_history=[dict(history=h, edge=e, effect=k, **summarize(v))
                                                        for (h,e,k),v in sorted(aggregate.items())],
                case_gates=[dict(family=f, history=h, mode=m, **v) for (f,h,m),v in sorted(history_gates.items())])


def compare(trial_path, control_path, trial_sha256):
    import study_design as design

    same_file(trial_path, trial_sha256)
    same_file(control_path, CONTROL_SHA)
    manifest, authfile = HERE/"SHA256SUMS.txt", HERE/"AUTHORIZATION.json"
    auth = read(authfile)
    require(manifest.read_text("ascii").splitlines().count(pin(authfile)+"  AUTHORIZATION.json") == 1,
            "Authorization differs from package manifest")
    report, control = read(trial_path), read(control_path)
    require(report["schema"] == auth["schema"] == HERE.name.lower() and
            report["authorization_sha256"] == pin(authfile) and report["manifest_sha256"] == pin(manifest) and
            report["control_report_sha256"] == auth["control_report_sha256"] == CONTROL_SHA and
            report["control_array"] == auth["control_array"] == "815288" and
            report["execution_account"] == auth["execution_account"] == "first" and
            report["stage"] == report["study_stage"] == auth["stage"] == "A" and
            report["diagnostic_only"] is True and report["full_112gs_adc_pass"] is None and
            report["stage_frontend_pass"] is None and report["passing_hardware_groups"] == [] and
            report["planned_cases"] == report["completed_cases"] == 72 and report["status"]=="complete" and
            control["accepted_arrays"] == {"A":"815288"} and control["status"]=="complete",
            "Wrong trial or control provenance, incomplete results, or diagnostic boundary crossed")
    require(set(report["accepted_arrays"])=={"A"}, "Wrong accepted array inventory")
    array_id = report["accepted_arrays"]["A"]
    require(isinstance(array_id,str) and array_id.isdigit() and array_id not in ("0","815288"), "Wrong trial array ID")
    root = trial_path.parent
    sources = indexed(control["cases"], "case_index", 72)
    trials = indexed(report["cases"], "case_index", 72)
    require(len({c["job_id"] for c in trials.values()}) == 72, "Repeated trial task ID")
    arms, gates, wins = defaultdict(dict), {}, defaultdict(dict)
    for index, case in trials.items():
        spec = design.case_spec(index)
        binding = auth["controls"][str(index)]
        old_index = spec["control_case_index"]
        old = sources[old_index]
        fam, history, mode = old["design"]["control_hardware_group"], spec["stimulus"], spec["study_mode"]
        require(old_index == 9*(index//9)+6+index%3 and old["design"]["study_mode"]=="TARGET" and
                old["design"]["stimulus"]==history and history in HISTORIES and mode in MODES[1:] and
                all(case[k] == v for k,v in binding.items()) and
                all(binding[k] == old[c] for k,c in (("control_sha256","portable_sha256"),
                    ("control_measurements_sha256","measurements_sha256"), ("control_phase_sha256","phase_sha256"))) and
                case["design"] == spec and case["array_id"] == array_id and case["state"] == "measured" and
                case["stage"] == case["study_stage"] == "A" and case["diagnostic_only"] is True and
                case["local_index"] == index and case["execution_account"] == "first" and
                case["control_case_index"] == case["control_local_index"] == case["control_global_index"] == old_index and
                case["portable_sha256"] == auth["portable_sha256"][str(index)], "Wrong bound case or arm")
        verify_case_files(root, case, report["approval_sha256"], report["submission_sha256"])
        key = fam, history, mode
        require(key not in gates, "Duplicate trial family/history/mode")
        wins[spec["hardware_group"]][history] = (index, case["stage_case_pass"])
        for arm, item in (("TARGET", old), (mode,case)):
            if (fam,history,arm) in gates:
                continue
            obs = observations(item)
            gates[fam,history,arm] = dict(array_id=item["array_id"], case_index=item["case_index"],
                phase_sha256=item["phase_sha256"], measurements_sha256=item["measurements_sha256"],
                checks=item["checks"], stage_case_pass=item["stage_case_pass"], slice_counts=item["slice_counts"])
            for (i, edge), reading in obs.items():
                arms[fam,history,i,edge][arm] = reading
    require(len(wins)==24 and len(report["hardware_groups"])==24, "Incomplete trial groups")
    published = {g["hardware_group"]: g for g in report["hardware_groups"]}
    require(set(published)==set(wins), "Wrong published hardware groups")
    for g, histories in wins.items():
        rec=published[g]
        require(set(histories)==set(HISTORIES) and rec["complete"] is True and rec["diagnostic_only"] is True and
                rec["histories"] == {h:i for h,(i,_) in histories.items()} and
                rec["stage_group_pass"] is all(p for _,p in histories.values()), "Wrong hardware gate")
    qualifying=sorted(g for g, r in published.items() if r["stage_group_pass"])
    require(sorted(report["diagnostic_groups_meeting_original_gates"]) == qualifying, "Published verdict differs")
    return dict(schema=report["schema"], array_id=array_id, control_array="815288", trial_sha256=trial_sha256,
                control_sha256=CONTROL_SHA, diagnostic_only=True, diagnostic_groups_meeting_original_gates=qualifying,
                passing_hardware_groups=[], stage_frontend_pass=None, full_112gs_adc_pass=None, **join(arms,gates))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--report", "--trial", "--trial-report", required=True, type=Path)
    cli.add_argument("--control", "--controls", "--control-report", required=True, type=Path)
    cli.add_argument("--trial-sha256", required=True)
    cli.add_argument("--output", type=Path)
    args = cli.parse_args()
    data = json.dumps(compare(args.report, args.control, args.trial_sha256), separators=(",",":"), allow_nan=False)
    if args.output is None:
        print(data)
    else:
        payload=(data+"\n").encode("utf-8")
        if args.output.exists():
            require(args.output.read_bytes()==payload, "Existing output differs; preserve it for review")
        else:
            with tempfile.NamedTemporaryFile(dir=args.output.parent, delete=False) as f:
                temp=Path(f.name)
                f.write(payload)
            try:
                os.link(temp, args.output)
            except FileExistsError:
                require(args.output.read_bytes()==payload, "Concurrent output differs")
            finally:
                temp.unlink(missing_ok=True)


if __name__ == "__main__":
    main()


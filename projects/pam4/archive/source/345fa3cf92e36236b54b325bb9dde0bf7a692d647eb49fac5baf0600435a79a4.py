"""Bind the 72 full-load inputs to the original grid analysis and retirement protocol."""
from bisect import bisect_left, bisect_right
from hashlib import sha256
import math
import os
from pathlib import Path
import sys

import rc_design as design


HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "SHA256SUMS.txt"
AUTH = HERE / "AUTHORIZATION.json"
SCHEMA = "pam4_ti112_rc_degen_tt_20261128"
GRID_MANIFEST = "0ceee3a635324f0ef2efac96b8a351a858ee5ef76a81239fedf094094a697701"
GRID_AUTH = "2c384454fb0489c3a4d93ae7cbc2ddf36f911c4c8c36184a5cb44b9d36c4c2b7"
grid_package = Path(os.environ.get("PAM4_GRID_PACKAGE", HERE.parent / "PAM4_TI112_LONG_TT_20261127")).resolve(strict=True)
manifest = (grid_package / "SHA256SUMS.txt").read_bytes()
if sha256(manifest).hexdigest() != GRID_MANIFEST:
    raise ValueError("Changed historical grid package")
for line in manifest.decode("ascii").splitlines():
    pin, name = line.split("  ", 1)
    if Path(name).name != name or sha256((grid_package/name).read_bytes()).hexdigest() != pin:
        raise ValueError("Changed grid dependency: " + name)
sys.path.insert(0, str(grid_package))
import grid_run as grid
from grid_case import digest, need, parent, read, save

need(grid.HERE == grid.case.HERE == grid_package and digest(grid.case.AUTH) == GRID_AUTH,
     "Original grid path/authorization mismatch")


def check_index(index):
    need(type(index) is int and 0 <= index < 72, "Unknown RC degeneration case")


def control_pin(spec):
    index = spec["control_case_index"]
    need(type(index) is int and spec["control_stage"] == "A" and index == grid.case.global_index(spec["control_stage"], spec["control_local_index"]),
         "Incorrect physical control stage or index")
    return read(grid.case.AUTH)["portable_sha256"][str(index)]


def bound_input(index, expected_hash):
    check_index(index)
    portable, meta = design.build(index)
    diag, wave = meta["diagnostic"], meta["wave"]
    spec = design.case_spec(index)
    need(sha256(portable).hexdigest() == expected_hash == meta["portable_sha256"]
         and diag["case"] == spec
         and diag["control_sha256"] == control_pin(spec)
         and diag["winner_portable_sha256"] == parent.SLICE_SHA
         and tuple(cv["expected_code"] for cv in wave["conversions"]) == parent.TARGETS
         and (parent.stack()[1].scoring.required_nodes() | parent.probes(diag)) <= {"time", *wave["saved_signals"]},
         "Physical input, grid control, waveform, SAR scorer or probes differ")
    return portable, meta


def execute(root, index, slurm_job, ticket, approval):
    portable, meta = bound_input(index, approval["portable_sha256"][str(index)])
    source = parent.stack()[3]
    original = source.base.run.__globals__["original"]
    kit = original.model_preflight.verify_private_kit(Path(os.environ["PAM4_PDK_ROOT"]), "tt")
    simulator, env = source.common.environment()
    token = source.base.review.gm_center64.BASE.MODEL_TOKEN.encode("ascii")
    private_path = kit["model_root"].encode("utf-8")
    actual = portable.replace(token, private_path)
    need(portable.count(token) == 1 and actual.replace(private_path, token) == portable, "Invalid TT staging")
    directory = root / f"case-{index}"
    directory.mkdir()
    with (directory/"bench.scs").open("xb") as stream:
        stream.write(actual)
    # Preserve the grid's on-disk measurement schema for its pinned analyzer.
    # Campaign, solver and approval identities are independently bound to this run.
    facts = dict(schema=grid.case.SCHEMA, campaign_schema=SCHEMA, stage="A", case_index=index,
                 array_task_id=index, array_id=ticket["job_id"], slurm_job_id=slurm_job,
                 approval_sha256=digest(root/"approval.json"), submission_sha256=digest(root/"submission.json"),
                 winner_sha256=parent.PHASE_SHA, portable_sha256=meta["portable_sha256"],
                 bench_sha256=digest(directory/"bench.scs"), settings=meta["diagnostic"], wave=meta["wave"])
    save(directory/"case.json", facts)
    source.common.run_classic(directory, facts["bench_sha256"],
        dict(format=SCHEMA, case_id=f"ti112_rc_degen_{index}", case_sha256=digest(directory/"case.json"),
             design_source_sha256=digest(MANIFEST)),
        read(AUTH)["solver_timeout_seconds"], simulator, env, max_solver_file_bytes=parent.MAX_FILE)


def evidence(root, index, ticket, approval):
    check_index(index)
    directory = root / f"case-{index}"
    need(directory.resolve(strict=True) == directory, "Redirected case directory")
    facts, status = read(directory/"case.json"), read(directory/"run_status.json")
    spec = design.case_spec(index)
    need(ticket["state"] == "accepted" and ticket["root"] == str(root)
         and ticket["job_id"] == facts["array_id"] and facts["stage"] == "A"
         and facts["case_index"] == facts["array_task_id"] == index
         and facts["schema"] == grid.case.SCHEMA and facts["campaign_schema"] == status["format"] == SCHEMA
         and facts["settings"]["case"] == spec
         and facts["settings"]["control_sha256"] == control_pin(spec)
         and str(facts["slurm_job_id"]).isdecimal() and facts["slurm_job_id"] == status["slurm_job_id"]
         and ticket["approval_sha256"] == facts["approval_sha256"] == digest(root/"approval.json")
         and facts["submission_sha256"] == digest(root/"submission.json")
         and facts["portable_sha256"] == approval["portable_sha256"][str(index)]
         and facts["winner_sha256"] == parent.PHASE_SHA and status["case_sha256"] == digest(directory/"case.json")
         and status["design_source_sha256"] == digest(MANIFEST)
         and status["input_deck_sha256_before"] == status["input_deck_sha256_after"] == facts["bench_sha256"]
         == digest(directory/"bench.scs") and status["spectre_log_sha256"] == digest(directory/"spectre.log")
         and status["status"] == "spectre_completed" and status["exit_code"] == 0,
         "RC degeneration physical case or solver receipt differs")
    return directory, facts, status


def transient_window(start, end, times, readings):
    """Extrema of the piecewise-linear stored waveform, inclusive of both measured edges."""
    if start is None or end is None or not times[0] <= start < end <= times[-1]:
        return None
    interior = times[bisect_right(times, start):bisect_left(times, end)]
    samples = [readings(t) for t in (start, *interior, end)]
    low = min(samples, key=lambda s: s["handoff_target_error_lsb"])
    high = max(samples, key=lambda s: s["handoff_target_error_lsb"])
    peak = max(samples, key=lambda s: abs(s["handoff_minus_hold_lsb"]))
    return dict(start_s=start, end_s=end, sample_count=len(samples), start=samples[0], end=samples[-1],
                handoff_min_lsb=low["handoff_target_error_lsb"], handoff_min_time_s=low["time_s"],
                handoff_max_lsb=high["handoff_target_error_lsb"], handoff_max_time_s=high["time_s"],
                handoff_peak_to_peak_lsb=high["handoff_target_error_lsb"] - low["handoff_target_error_lsb"],
                peak_abs_handoff_minus_hold_lsb=abs(peak["handoff_minus_hold_lsb"]),
                peak_abs_handoff_minus_hold_time_s=peak["time_s"],
                signed_handoff_minus_hold_at_peak_lsb=peak["handoff_minus_hold_lsb"])


def capture_transients(rows, values, wave, settings, scorer):
    pairs = {label: settings[label + "_pair"] for label in ("source", "bus", "primary_hold", "handoff")}
    nodes = {node for pair in pairs.values() for node in pair}
    strobe, lsb, cm_ref = wave["strobe_s"], wave["lsb_V"], wave["input_cm_V"]
    need(math.isfinite(strobe) and strobe > 0 and math.isfinite(lsb) and lsb > 0 and math.isfinite(cm_ref),
         "Invalid analog measurement scale")
    times = scorer.validate_trace_arrays(values, nodes, wave["stop_s"], strobe)

    def pair_voltages(label, at):
        p, n = pairs[label]
        return scorer.interpolate(times, values[p], at), scorer.interpolate(times, values[n], at)

    for row in rows:
        master, low, main = row["measured_edges_s"]
        target = row["target_diff_V"]
        need(math.isfinite(target), "Invalid selected-slot target")

        def readings(at):
            errors = {}
            for label in ("bus", "primary_hold", "handoff"):
                p, n = pair_voltages(label, at)
                errors[label] = (p - n - target) / lsb
            return dict(time_s=at, bus_target_error_lsb=errors["bus"],
                        hold_target_error_lsb=errors["primary_hold"], handoff_target_error_lsb=errors["handoff"],
                        handoff_minus_hold_lsb=errors["handoff"] - errors["primary_hold"])

        row["rc_transient"] = dict(strobe_s=strobe,
                                   master_to_low=transient_window(master, low, times, readings),
                                   low_to_main=transient_window(low, main, times, readings))
        for edge, time in (("low", low), ("main", main)):
            for label in ("source", "bus"):
                observed = None
                if time is not None and times[0] <= time <= times[-1]:
                    p, n = pair_voltages(label, time)
                    diff, cm = p - n, (p + n) / 2
                    observed = dict(diff_V=diff, cm_V=cm, target_error_lsb=(diff-target)/lsb,
                                    cm_error_mV=1000*(cm-cm_ref))
                row[label + "_at_" + edge] = observed


def analyze(directory, case, status):
    _, old, _, source, _, _ = parent.stack()
    source.base.run.__globals__["original"].verify_effective_scale((directory/"spectre.log").read_bytes())
    inventory = status["raw_inventory"]
    need(sum(item["bytes"] for item in inventory) <= parent.MAX_TOTAL, "Waveform inventory exceeds the case limit")
    traces = [r for r in inventory if r["path"] in ("raw/tranResponse.tran", source.base.review.RAW_NAME)]
    wave, diagnostics = case["wave"], case["settings"]
    selected = old.scoring.required_nodes() | parent.probes(diagnostics)
    need(len(traces) == 1 and selected <= {"time", *wave["saved_signals"]}, "Missing admitted voltage probes")
    trace = traces[0]
    parsed = source.base.review.safe_raw(directory, status, trace["path"].removeprefix("raw/"),
        parser=lambda p: source.base.review.parse_selected(p, required=selected, max_bytes=parent.MAX_FILE),
        max_bytes=parent.MAX_FILE)
    need(parsed.sha256 == trace["sha256"] and parsed.sweep_names == ["time"]
         and all(parsed.unit(k) == ("s" if k == "time" else "V") for k in selected), "Wrong transient or units")
    score = old.scoring.score_full(parsed.values, wave, source.score)
    score["evaluation_authority"] = grid.case.SCHEMA
    measures = parent.observe(parsed.values, wave, diagnostics, source.score, old.full_pass(score))
    capture_transients(measures["rows"], parsed.values, wave, diagnostics, source.score)
    save(directory/"measurements.json", measures)
    phase = dict(schema=grid.case.SCHEMA, stage=case["stage"], case_index=case["case_index"], array_task_id=case["array_task_id"],
                 job_id=case["slurm_job_id"], array_id=case["array_id"], approval_sha256=case["approval_sha256"],
                 submission_sha256=case["submission_sha256"], portable_sha256=case["portable_sha256"],
                 winner_sha256=parent.PHASE_SHA, transient_sha256=parsed.sha256, scoring=score,
                 stage_case_pass=measures["stage_case_pass"], full_112gs_adc_pass=None,
                 measurements_sha256=digest(directory/"measurements.json"))
    save(directory/"phase_receipt.json", phase)

"""Bind the 72 full-load inputs to the original sampler analysis and retirement protocol."""
from bisect import bisect_left
from hashlib import sha256
import math
import os
from pathlib import Path
import sys

import dummy_design as design


HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "SHA256SUMS.txt"
AUTH = HERE / "AUTHORIZATION.json"
SCHEMA = "pam4_ti112_primary_dummy_tt_20261129"
PRIMARY_MANIFEST = "cd0f3b5cbb90da8d7cb49a4c7e186b11162c81ae64f865d88f3b8c5973cd717a"
PRIMARY_AUTH = "dfe88052e2c9899390733f8b040ceef9d3f12d3d5ff850dca0831fdd35c1b70b"
primary_package = Path(os.environ.get("PAM4_PRIMARY_PACKAGE", HERE.parent / "PAM4_TI112_PRIMARY_TRACK_TT_20261128")).resolve(strict=True)
manifest = (primary_package / "SHA256SUMS.txt").read_bytes()
if sha256(manifest).hexdigest() != PRIMARY_MANIFEST:
    raise ValueError("Changed 793925 primary sampler package")
for line in manifest.decode("ascii").splitlines():
    pin, name = line.split("  ", 1)
    if Path(name).name != name or sha256((primary_package / name).read_bytes()).hexdigest() != pin:
        raise ValueError("Changed primary sampler dependency: " + name)
sys.path.insert(0, str(primary_package))
import primary_run as primary
from primary_case import digest, need, parent, read, sampler, save, drive

need(primary.HERE == primary.case.HERE == primary_package and digest(primary.case.AUTH) == PRIMARY_AUTH,
     "Original 793925 package path or authorization mismatch")


def check_index(index):
    need(type(index) is int and 0 <= index < 72, "Unknown primary switch case")


def bound_input(index, expected_hash):
    check_index(index)
    portable, meta = design.build(index)
    diag, wave = meta["diagnostic"], meta["wave"]
    spec = design.case_spec(index)
    need(sha256(portable).hexdigest() == expected_hash == meta["portable_sha256"]
         and diag["case"] == spec
         and diag["control_sha256"] == read(primary.case.AUTH)["portable_sha256"][str(spec["control_case_index"])]
         and diag["winner_portable_sha256"] == parent.SLICE_SHA
         and tuple(cv["expected_code"] for cv in wave["conversions"]) == parent.TARGETS
         and (parent.stack()[1].scoring.required_nodes() | parent.probes(diag)) <= {"time", *wave["saved_signals"]},
         "Physical input, measured primary-switch control, waveform, SAR scorer or probes differ")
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
    # Preserve the sampler's on-disk measurement schema for its pinned analyzer.
    # Campaign, solver and approval identities are independently bound to this run.
    facts = dict(schema=sampler.case.SCHEMA, campaign_schema=SCHEMA, stage="A", case_index=index,
                 array_task_id=index, array_id=ticket["job_id"], slurm_job_id=slurm_job,
                 approval_sha256=digest(root/"approval.json"), submission_sha256=digest(root/"submission.json"),
                 winner_sha256=parent.PHASE_SHA, portable_sha256=meta["portable_sha256"],
                 bench_sha256=digest(directory/"bench.scs"), settings=meta["diagnostic"], wave=meta["wave"])
    save(directory/"case.json", facts)
    source.common.run_classic(directory, facts["bench_sha256"],
        dict(format=SCHEMA, case_id=f"ti112_primary_dummy_{index}", case_sha256=digest(directory/"case.json"),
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
         and facts["schema"] == sampler.case.SCHEMA and facts["campaign_schema"] == status["format"] == SCHEMA
         and facts["settings"]["case"] == spec
         and facts["settings"]["control_sha256"] == read(primary.case.AUTH)["portable_sha256"][str(spec["control_case_index"])]
         and str(facts["slurm_job_id"]).isdecimal() and facts["slurm_job_id"] == status["slurm_job_id"]
         and ticket["approval_sha256"] == facts["approval_sha256"] == digest(root/"approval.json")
         and facts["submission_sha256"] == digest(root/"submission.json")
         and facts["portable_sha256"] == approval["portable_sha256"][str(index)]
         and facts["winner_sha256"] == parent.PHASE_SHA and status["case_sha256"] == digest(directory/"case.json")
         and status["design_source_sha256"] == digest(MANIFEST)
         and status["input_deck_sha256_before"] == status["input_deck_sha256_after"] == facts["bench_sha256"]
         == digest(directory/"bench.scs") and status["spectre_log_sha256"] == digest(directory/"spectre.log")
         and status["status"] == "spectre_completed" and status["exit_code"] == 0,
         "Primary switch case or solver receipt differs")
    return directory, facts, status


OFFSETS_PS = (-3.0, -1.5, -0.5, 0.0, 0.5, 1.5, 3.0)
LATE_OFFSETS_PS = (8.0, 12.0, 14.5, 17.0, 27.0)
VALUE_FIELDS = ("source_diff_V", "bus_diff_V", "hold_diff_V", "source_target_lsb", "bus_target_lsb",
                "hold_target_lsb", "hold_minus_bus_lsb", "hold_cm_V")


def sample_primary_window(values, wave, settings, scorer, rows):
    """Diagnose primary acquisition on the measured falling-edge time base."""
    pairs = [settings[k] for k in ("source_pair", "bus_pair", "primary_hold_pair")]
    signals = {node for pair in pairs for node in pair}
    strobe, lsb = wave["strobe_s"], wave["lsb_V"]
    need(math.isfinite(strobe) and strobe > 0 and math.isfinite(lsb) and lsb > 0, "Invalid strobe or LSB")
    times = scorer.validate_trace_arrays(values, signals, wave["stop_s"], strobe)
    for row in rows:
        edge, target = row["measured_edges_s"][0], row["target_diff_V"]
        need((edge is None or math.isfinite(edge)) and math.isfinite(target), "Invalid measured time or target")
        samples = []
        for offset in (*OFFSETS_PS, *LATE_OFFSETS_PS):
            time = None if edge is None else edge + offset * 1e-12
            sample = dict.fromkeys(VALUE_FIELDS)
            sample.update(offset_ps=offset, time_s=time, trace_bracket_s=None)
            if time is not None and times[0] <= time <= times[-1]:
                right = bisect_left(times, time)
                left = right if times[right] == time else right - 1
                sample["trace_bracket_s"] = [times[left], times[right]]
                readings = [(scorer.interpolate(times, values[p], time), scorer.interpolate(times, values[n], time))
                            for p, n in pairs]
                source, bus, hold = [p - n for p, n in readings]
                sample.update(source_diff_V=source, bus_diff_V=bus, hold_diff_V=hold,
                              source_target_lsb=(source-target)/lsb, bus_target_lsb=(bus-target)/lsb,
                              hold_target_lsb=(hold-target)/lsb, hold_minus_bus_lsb=(hold-bus)/lsb,
                              hold_cm_V=sum(readings[2])/2)
                need(all(math.isfinite(sample[k]) for k in VALUE_FIELDS), "Nonfinite primary observation")
            samples.append(sample)
        row["primary_track_window"] = dict(measured_edge_s=edge, strobe_s=strobe, samples=samples[:len(OFFSETS_PS)])
        row["post_master_window"] = dict(measured_edge_s=edge, strobe_s=strobe, samples=samples[len(OFFSETS_PS):])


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
    score["evaluation_authority"] = sampler.case.SCHEMA
    measures = parent.observe(parsed.values, wave, diagnostics, source.score, old.full_pass(score))
    sampler.case.sample_secondary_bus(parsed.values, wave, diagnostics, source.score, measures["rows"])
    sample_primary_window(parsed.values, wave, diagnostics, source.score, measures["rows"])
    save(directory/"measurements.json", measures)
    phase = dict(schema=sampler.case.SCHEMA, stage=case["stage"], case_index=case["case_index"], array_task_id=case["array_task_id"],
                 job_id=case["slurm_job_id"], array_id=case["array_id"], approval_sha256=case["approval_sha256"],
                 submission_sha256=case["submission_sha256"], portable_sha256=case["portable_sha256"],
                 winner_sha256=parent.PHASE_SHA, transient_sha256=parsed.sha256, scoring=score,
                 stage_case_pass=measures["stage_case_pass"], full_112gs_adc_pass=None,
                 measurements_sha256=digest(directory/"measurements.json"))
    save(directory/"phase_receipt.json", phase)

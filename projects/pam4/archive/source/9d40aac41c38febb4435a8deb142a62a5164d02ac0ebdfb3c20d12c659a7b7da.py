"""Bind each acquisition trial to its measured 793925 control and sealed analysis."""
from bisect import bisect_left, bisect_right
from functools import lru_cache
from hashlib import sha256
import math
import os
from pathlib import Path
import sys

import acquisition_design as design


HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "SHA256SUMS.txt"
AUTH = HERE / "AUTHORIZATION.json"
SCHEMA = "pam4_ti112_primary_phase_tt_20261129"
EXPERIMENT_STAGE = "A"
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
    need(type(index) is int and 0 <= index < 72, "Unknown acquisition case")


def control_pin(spec):
    index = spec["control_case_index"]
    check_index(index)
    control = primary.design.case_spec(index)
    matching = ("stimulus", "source_ohm", "hold_fF", "load_per_cell_ohm", "degeneration_ohm",
                "parallel_cells", "primary_nmos_parallel", "primary_pmos_parallel")
    need(spec["control_stage"] == control["stage"] == "A"
         and spec["control_global_index"] == spec["control_local_index"] == index
         and spec["control_hardware_group"] == control["hardware_group"]
         and all(spec[k] == control[k] for k in matching), "Incorrect 793925 control mapping")
    return read(primary.case.AUTH)["portable_sha256"][str(index)]


@lru_cache(maxsize=24)
def control_metadata(index):
    deck, meta = primary.design.build(index)
    need(sha256(deck).hexdigest() == meta["portable_sha256"] == read(primary.case.AUTH)["portable_sha256"][str(index)],
         "Wrong physical 793925 control deck")
    return meta


def bound_input(index, expected_hash):
    check_index(index)
    portable, meta = design.build(index)
    diag, wave = meta["diagnostic"], meta["wave"]
    spec = design.case_spec(index)
    control = control_metadata(spec["control_case_index"])
    reference = control["diagnostic"]
    need(wave == control["wave"]
         and all(diag[key] == value for key, value in reference.items() if key not in {"case", "control_sha256"})
         and all(diag[key] == spec[key] for key in ("primary_phase_shift_ps", "primary_turnoff_slew_ps",
                                                    "timing_sensitivity_only")),
         "Changed nominal aperture, SAR timing, stimulus targets or requested primary clock")
    need(sha256(portable).hexdigest() == expected_hash == meta["portable_sha256"]
         and diag["case"] == spec
         and diag["control_sha256"] == control_pin(spec)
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
        dict(format=SCHEMA, case_id=f"ti112_primary_phase_{index}", case_sha256=digest(directory/"case.json"),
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
         and status["case_id"] == f"ti112_primary_phase_{index}"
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
         "Primary switch case or solver receipt differs")
    return directory, facts, status


def crossing(grid, volts, center, threshold):
    """Interpolate one falling crossing within the original +/-3 ps clock search window."""
    left = max(1, bisect_left(grid, center - 3e-12))
    right = min(len(grid), bisect_right(grid, center + 3e-12) + 1)
    result = []
    for i in range(left, right):
        if volts[i-1] > threshold >= volts[i]:
            t = grid[i-1] + (grid[i] - grid[i-1]) * (volts[i-1] - threshold) / (volts[i-1] - volts[i])
            if abs(t-center) <= 3e-12:
                result.append((t, [grid[i-1], grid[i]]))
    return result[0] if len(result) == 1 else (None, None)


def measure_command(values, wave, settings, measures):
    """Additional diagnostic readings, independent of the absolute 793925 timing gates."""
    spec = settings["case"]
    shift = spec["primary_phase_shift_ps"] * 1e-12
    expected_width = 0.8 * spec["primary_turnoff_slew_ps"]
    centers = [nominal + shift for nominal in settings["aperture_s"]]
    train = parent.primary_sequence(values, dict(settings, aperture_s=centers), wave) if shift else measures["clock_train"]
    measures["command_clock_train"] = train
    grid, clock = values["time"], values[settings["master_clock_node"]]
    for row, nominal, command in zip(measures["rows"], settings["aperture_s"], centers, strict=True):
        need(row["intended_edges_s"][0] == nominal, "Measured row has a different nominal aperture")
        observations = [crossing(grid, clock, command, level*wave["vdd_V"]) for level in (0.9, 0.5, 0.1)]
        (high, _), (mid, _), (low, _) = observations
        width = None
        if high is not None and mid is not None and low is not None and high < mid < low:
            width = (low-high) * 1e12
        row["primary_command"] = dict(
            nominal_master_s=nominal, commanded_master_s=command, measured_master_s=mid,
            measured_minus_command_ps=None if mid is None else (mid-command)*1e12,
            measured_minus_nominal_ps=None if mid is None else (mid-nominal)*1e12,
            expected_90_10_ps=expected_width, measured_90_10_ps=width,
            measured_minus_expected_90_10_ps=None if width is None else width-expected_width,
            strobe_s=wave["strobe_s"], falling_crossings={
                label: dict(time_s=t, trace_bracket_s=bracket)
                for label, (t, bracket) in zip(("90pct", "50pct", "10pct"), observations, strict=True)})


def verify_command_output(measures, settings, wave):
    """Validate diagnostic interpolation evidence while RAW can still be reread."""
    spec = settings["case"]
    train = measures["command_clock_train"]
    need(set(train) == set(measures["clock_train"])
         and type(train["actual_clock_train_pass"]) is bool, "Missing measured command clock train")
    if spec["primary_phase_shift_ps"] == 0:
        need(train == measures["clock_train"], "Fixed-midpoint clock trains differ")
    for row, nominal in zip(measures["rows"], settings["aperture_s"], strict=True):
        obs = row["primary_command"]
        command = nominal + spec["primary_phase_shift_ps"] * 1e-12
        need(obs["nominal_master_s"] == row["intended_edges_s"][0] == nominal
             and obs["commanded_master_s"] == command and obs["strobe_s"] == wave["strobe_s"],
             "Acquisition readback has a different timing reference")
        crossings = obs["falling_crossings"]
        times = []
        for label in ("90pct", "50pct", "10pct"):
            time, bracket = crossings[label]["time_s"], crossings[label]["trace_bracket_s"]
            if time is None:
                need(bracket is None, "Missing threshold has an interpolation bracket")
            else:
                need(math.isfinite(time) and abs(time-command) <= 3e-12
                     and len(bracket) == 2 and all(math.isfinite(t) for t in bracket)
                     and bracket[0] <= time <= bracket[1] and bracket[0] < bracket[1],
                     "Invalid primary-clock crossing or trace bracket")
            times.append(time)
        high, mid, low = times
        width = (low-high)*1e12 if None not in times and high < mid < low else None
        expected_width = .8*spec["primary_turnoff_slew_ps"]
        need(obs["measured_master_s"] == mid
             and obs["measured_minus_command_ps"] == (None if mid is None else (mid-command)*1e12)
             and obs["measured_minus_nominal_ps"] == (None if mid is None else (mid-nominal)*1e12)
             and obs["expected_90_10_ps"] == expected_width and obs["measured_90_10_ps"] == width
             and obs["measured_minus_expected_90_10_ps"] == (None if width is None else width-expected_width),
             "Primary timing or slew readback differs from its measured thresholds")
        window = row["primary_track_window"]
        need(window["measured_edge_s"] == row["measured_edges_s"][0]
             and tuple(s["offset_ps"] for s in window["samples"]) == primary.case.OFFSETS_PS,
             "Missing 793925 primary track samples")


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
    primary.case.sample_primary_window(parsed.values, wave, diagnostics, source.score, measures["rows"])
    measure_command(parsed.values, wave, diagnostics, measures)
    save(directory/"measurements.json", measures)
    phase = dict(schema=sampler.case.SCHEMA, stage=case["stage"], case_index=case["case_index"], array_task_id=case["array_task_id"],
                 job_id=case["slurm_job_id"], array_id=case["array_id"], approval_sha256=case["approval_sha256"],
                 submission_sha256=case["submission_sha256"], portable_sha256=case["portable_sha256"],
                 winner_sha256=parent.PHASE_SHA, transient_sha256=parsed.sha256, scoring=score,
                 stage_case_pass=measures["stage_case_pass"], full_112gs_adc_pass=None,
                 measurements_sha256=digest(directory/"measurements.json"))
    save(directory/"phase_receipt.json", phase)

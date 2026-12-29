"""Run and measure a matched TT trial against the measured 852232 CML TG control."""
from bisect import bisect_left
from hashlib import sha256
import math
import os
from pathlib import Path
import sys

import study_design as design
import release_witness
from zero_patch import ZERO_NODES, zero_factor, CLEAR_NODES, clear_levels
from study_design import REF_HI, REF_LO

FIXTURE_NODES = (*design.CONTROL_NODES, *ZERO_NODES)


HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "SHA256SUMS.txt"
AUTH = HERE / "AUTHORIZATION.json"
SCHEMA = HERE.name.lower()
STAGE, ACCOUNT = design.STAGE, design.ACCOUNT
RC_MANIFEST = "337800b3ee139453361524b910ca69872cb9e2a6464712303ac12de240712d63"
RC_AUTH = "9724d7ed1c76db656470a93374bb0c8452ffa61525e8796447bd6b0f7c8dc3e8"
rc_package = Path(os.environ.get("PAM4_RC_PACKAGE", HERE.parent / "PAM4_TI112_RC_DEGEN_TT_20261128")).resolve(strict=True)
manifest = (rc_package / "SHA256SUMS.txt").read_bytes()
if sha256(manifest).hexdigest() != RC_MANIFEST:
    raise ValueError("Changed 794080 control package")
for line in manifest.decode("ascii").splitlines():
    pin, name = line.split("  ", 1)
    if Path(name).name != name or sha256((rc_package / name).read_bytes()).hexdigest() != pin:
        raise ValueError("Changed 794080 dependency: " + name)
sys.path.insert(0, str(rc_package))
import rc_case as rc
from rc_case import GRID_AUTH, GRID_MANIFEST, capture_transients, digest, grid, need, parent, read, save

need(rc.HERE == rc.design.HERE == rc_package and digest(rc.AUTH) == RC_AUTH,
     "794080 control or analyzer differs from the pinned package")


def check_index(index):
    need(type(index) is int and 0 <= index < 6, "Unknown TI112 study case")


def verify_intervention(spec):
    i = spec["index"]
    check_index(i)
    need(spec==design.case_spec(i) and spec["study_mode"] in design.MODES
         and spec["track_assist_ohm"] == design.TRACK_OHM and spec["cross_replica_units"]==3
         and spec["intervention_bank"]==0 and spec["active_bank_clocked_tg_units"]==0 and spec["active_bank_clocked_pmos_units"]==2 and spec["active_bank_parked_nmos_units"]==0 and
         spec["hold_dummy_nmos_width_nm"]==1500 and spec["hold_dummy_nmos_units"]==2 and spec["hold_dummy_nmos_gate"]==design.HOLD_GATE and spec["fir_taps"]==list(design.FIR_TAPS) and spec["fir_ui_s"]==design.FIR_UI and spec["fir_base_array"]=="855931" and spec["decision_base_array"]=="855954" and spec["center_base_array"]=="856046" and spec["coarse_base_array"]=="856102" and spec["single_base_array"]==design.SINGLE_BASE_ARRAY
         and spec["retx2_base_array"]=="856592" and spec["bridge_connection"]==design.BRIDGE_CONNECTION
         and spec["bridge_fF"]==design.BRIDGE_FF
         and spec["extra_hold_fF"]==design.EXTRA_HOLD_FF and spec["fir_scale"]==design.FIR_SCALE
         and spec["differential_scale"]==design.GAIN
         and spec["drive_limit_mV"]==design.DRIVE_LIMIT_MV and spec["input_unilateral"] is design.UNILATERAL
         and spec["unilateral_bank"]==design.U_BANK and spec["unilateral_gain"]==design.U_GAIN and spec["trim_bits"]==design.precharge_spec()["trim_bits"] and spec["trim_pq_aF"]==design.precharge_spec()["trim_pq_aF"]
         and spec["active_bank_parked_tg_units"]==0 and spec["active_bank_replica_units"]==0 and spec["active_bank_pmos_replica_units"]==2 and spec["qin_pmos_nm"]==design.QIN_PMOS_NM
         and spec["primary_tg_parallel"]==3, "Unbound primary intervention")


def control_pin(spec):
    i = spec["index"]
    verify_intervention(spec)
    index = spec["control_case_index"]
    need(type(index) is int and index == design.CONTROL_IDS[i], "Wrong 852232 TG control")
    _, native, pin = design._control(index)
    base = native["diagnostic"]["case"]
    need(base["study_mode"] == design.PARENT_MODE and spec["reference_sha256"]==design.REFERENCE_PINS[str(i)] and spec["delayed_bank"]==4 and spec["open_delay_ps"]==1.5 and base["unilateral_bank"] == 0 and base["input_unilateral"] is True and base["unilateral_gain"]==1. and base["index"] == index
         and spec["degeneration_ohm"] == 125
         and spec["assist_advance_ps"] == 6 and spec["assist_parked"] is False
         and spec["reference_span_scale"] == design.SPAN_SCALE == 1.02 and base["reference_span_scale"] == 1.02
         and spec["reference_hi_V"] == REF_HI and spec["reference_lo_V"] == REF_LO
         and spec["reference_common_V"] == base["reference_common_V"] == .45
         and spec["zero_window_ps"] == [] and base["zero_window_ps"] == [] and base["mask_dc_V"] == 0.
         and spec["control_trim_pq_aF"] == base["trim_pq_aF"] == design.precharge_spec()["control_trim_pq_aF"]
         and spec["trim_pq_aF"] == design.precharge_spec()["trim_pq_aF"] and spec["mask_dc_V"] == 0. and spec["zero_lane"] == 0 and spec == design.case_spec(i)
         and spec["secondary_main_parallel"] == base["secondary_main_parallel"] == 4
         and spec["secondary_low_parallel"] == base["secondary_low_parallel"] == 1
         and spec["diagnostic_only"] is True and spec["study_stage"] == STAGE
         and spec["study_account"] == ACCOUNT
         and spec["control_local_index"] == spec["control_global_index"] == index
         and spec["control_hardware_group"] == base["hardware_group"]
         and base["output_isolated"] is True and spec["output_isolated"] is (ACCOUNT=="first") and spec["shunt_ohm"]==6400. and spec["bitfork_base_array"]=="858007"
         and base["acquisition_lead_ps"] == spec["acquisition_lead_ps"] == 0
         and all(spec[k] == base[k] for k in ("stimulus", "source_ohm", "hold_fF", "load_per_cell_ohm",
                                              "degeneration_ohm", "parallel_cells", "primary_tg_parallel",
                                              "rc_control_case_index", "bypass_tau_ps", "bypass_fF")) and base["differential_scale"]==base["buffer_differential_gain"]==design.COARSE_GAIN
         and spec["buffer_differential_gain"]==design.GAIN and spec["shunt_ohm"]==design.SHUNT_OHM,
         "Trial differs from its measured TG control")
    return pin


def bound_input(index, expected_hash):
    check_index(index)
    portable, meta = design.build(index)
    diag, wave = meta["diagnostic"], meta["wave"]
    spec = design.case_spec(index)
    _, native, pin = design._control(spec["control_case_index"])
    baseline = native["diagnostic"]
    need(sha256(portable).hexdigest() == expected_hash == meta["portable_sha256"]
         and diag["case"] == spec and diag["study_mode"] == spec["study_mode"]
         and diag["control_sha256"] == control_pin(spec) == native["portable_sha256"] == pin
         and all(diag[k] == value for k, value in baseline.items()
                 if k not in ("case", "control_sha256", "study_mode", "study_account"))
         and diag["study_account"] == ACCOUNT and baseline["study_account"]==ACCOUNT
         and diag["winner_portable_sha256"] == parent.SLICE_SHA 
         and wave == native["wave"]
         and abs(wave["nominal_reference_span_V"]*1.02 - spec["actual_reference_span_V"]) < 1e-15
         and tuple(cv["expected_code"] for cv in wave["conversions"]) == parent.TARGETS
         and diag["secondary_main_pair"] == wave["dac_pair"] and diag["secondary_low_pair"] == wave["low_pair"]
         and admitted_probes(diag) <= {"time", *wave["saved_signals"]},
         "Trial input, TG control, original scoring or recorded circuit nodes differ")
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
    facts = dict(schema=grid.case.SCHEMA, campaign_schema=SCHEMA, stage="A", study_stage=STAGE,
                 execution_account=ACCOUNT, case_index=index,
                 array_task_id=index, array_id=ticket["job_id"], slurm_job_id=slurm_job,
                 approval_sha256=digest(root/"approval.json"), submission_sha256=digest(root/"submission.json"),
                 winner_sha256=parent.PHASE_SHA, portable_sha256=meta["portable_sha256"],
                 bench_sha256=digest(directory/"bench.scs"), settings=meta["diagnostic"], wave=meta["wave"])
    save(directory/"case.json", facts)
    source.common.run_classic(directory, facts["bench_sha256"],
        dict(format=SCHEMA, case_id=f"{SCHEMA}_{index}", case_sha256=digest(directory/"case.json"),
             design_source_sha256=digest(MANIFEST)),
        read(AUTH)["solver_timeout_seconds"], simulator, env, max_solver_file_bytes=parent.MAX_FILE)


def evidence(root, index, ticket, approval):
    check_index(index)
    directory = root / f"case-{index}"
    need(directory.resolve(strict=True) == directory, "Redirected case directory")
    facts, status = read(directory/"case.json"), read(directory/"run_status.json")
    spec = design.case_spec(index)
    _, meta = bound_input(index, approval["portable_sha256"][str(index)])
    need(ticket["state"] == "accepted" and ticket["root"] == str(root)
         and ticket["job_id"] == facts["array_id"] and facts["stage"] == "A"
         and facts["case_index"] == facts["array_task_id"] == index
         and facts["schema"] == grid.case.SCHEMA and facts["campaign_schema"] == status["format"] == SCHEMA
         and status["case_id"] == f"{SCHEMA}_{index}"
         and facts["settings"] == meta["diagnostic"] and facts["wave"] == meta["wave"]
         and facts["study_stage"] == STAGE and facts["execution_account"] == ACCOUNT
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
         "TI112 study case or solver receipt differs")
    return directory, facts, status


EDGES = ("master", "low", "main")
# Fixed offsets from the same native conversion across all arms.
WITNESS_PS = {"before_early": -18.0, "between_starts": -8.0, "after_standard": 3.0}
ISO_PAIR = ["ti_xfer_p0", "ti_xfer_n0"]
PATH_PAIRS = dict(cml_input="cml_input_pair", hold="primary_hold_pair", cml_output="cml_output_pair", handoff="handoff_pair",
                  secondary_low="secondary_low_pair", secondary_main="secondary_main_pair")
RESIDUALS = dict(cml_input_minus_hold=("cml_input","hold"), cml_minus_input=("cml_output","cml_input"),
                 cml_minus_hold=("cml_output", "hold"), handoff_minus_cml=("handoff", "cml_output"),
                 low_minus_handoff=("secondary_low", "handoff"), main_minus_handoff=("secondary_main", "handoff"))


def node_pairs(settings):
    native = ["inp", "inn"]
    pairs = {key: settings[field] for key, field in PATH_PAIRS.items()}
    need(settings["active_bank"] == settings["active_branch"] == 0
         and settings["study_stage"] == STAGE and settings["study_account"] == ACCOUNT
         and pairs == dict(cml_input=design.GATE_PAIR, hold=["ti_h1p0", "ti_h1n0"], handoff=native, secondary_low=["lp", "ln"],
                           secondary_main=["mp", "mn"],
                           cml_output=ISO_PAIR),
         "Unexpected aperture probe polarity, bank, stage or account")
    return pairs


def admitted_probes(settings):
    measured = {node for pair in node_pairs(settings).values() for node in pair}
    return set(release_witness.REQUIRED_NODES) | parent.stack()[1].scoring.required_nodes() | parent.probes(settings) | measured | set(FIXTURE_NODES) | set(WITNESS_NODES) | DECISION_NODES


def point_value(points, at):
    right = bisect_left([time for time, _ in points], at)
    if right == 0:
        return points[0][1]
    if right == len(points):
        return points[-1][1]
    (t0, v0), (t1, v1) = points[right-1:right+1]
    return v0 + (v1-v0)*(at-t0)/(t1-t0)


def witness_times(settings, conversion):
    master = settings["freeze_slots"][conversion]["master_s"]
    return {key: master + offset * 1e-12 for key, offset in WITNESS_PS.items()}


def verify_fixture(at, bracket, samples, controls, settings, slot_index, edge, wave):
    spec, mode = settings["case"], settings["study_mode"]
    i = spec["index"]
    verify_intervention(spec)
    entry = design.evidence()[str(design.CONTROL_IDS[i])]
    need(spec["control_case_index"] == design.CONTROL_IDS[i] and edge in (*EDGES, *WITNESS_PS)
         and settings["freeze_slots"] == entry["slots"]
         and type(slot_index) is int and 0 <= slot_index < 12
         and entry["slots"][slot_index]["conversion"] == slot_index,
         "Unbound acquisition fixture")
    need(mode == spec["study_mode"]
         and 0 < spec["buffer_differential_gain"] == design.GAIN <= 1 and spec["shunt_ohm"]==design.SHUNT_OHM,
         "Wrong transfer assigned to the measured switch path")
    if at is None:
        need(edge in EDGES and controls is None, "Missing fixture witness")
        return
    slot = settings["freeze_slots"][slot_index]
    if edge in WITNESS_PS:
        need(at == witness_times(settings, slot_index)[edge], "Misaligned fixed-time witness")
    else:
        t_ref = slot[{"master":"master_s","low":"low_s","main":"main_s"}[edge]]
        need(abs(at-t_ref) <= 0.25e-12, "Fixture and measured edge disagree")
    need(set(controls) == set(FIXTURE_NODES), "Missing fixture measurements")
    points = design.command_points(settings["freeze_slots"], mode)
    # Both arms continuously track the measured primary hold pair. Retained
    # master data are reserved for comparison and may not drive this fixture.
    for side, t in enumerate(bracket):
        alpha, command = [controls[k][side] for k in design.CONTROL_NODES]
        need(all(math.isfinite(x) and abs(x-point_value(p,t)) <= 1e-6
                 for x,p in zip((alpha,command),points)), "Wrong fixture timing, polarity or PWL amplitude")
        hold = [samples["hold"][k][side] for k in ("positive_V","negative_V")]
        gate = [samples["cml_input"][k][side] for k in ("positive_V","negative_V")]
        need(abs(alpha) <= 1e-6 and abs(command) <= 1e-6
             and all(abs(g-h) <= 1e-6 for g,h in zip(gate,hold,strict=True)),
             "Both arms must track both live hold rails with no command")
        drain = [samples["cml_output"][k][side] for k in ("positive_V", "negative_V")]
        handoff = [samples["handoff"][k][side] for k in ("positive_V", "negative_V")]
        check_zero(drain, handoff, controls, side, t, wave, spec["buffer_differential_gain"])


def check_zero(drain, handoff, rails, side, t, wave, gain):
    level, p, n = (rails[node][side] for node in ZERO_NODES)
    scale = wave["vdd_V"]
    need(scale == .9 and abs(level - scale*zero_factor(t, wave["period_s"])) <= 1e-6,
         "Wrong zero control at saved trace endpoint")
    need(buffer_matches(drain, (p,n), gain), "Native unmasked CML buffer differs")
    correction = 0.0
    need(abs(handoff[0]-p+correction) <= 1e-6 and abs(handoff[1]-n-correction) <= 1e-6,
         "Incorrect secondary differential or common mode during unmasked transfer")


def buffer_matches(drain, handoff, gain):
    """Compare each rail against a unity common-mode, scaled differential output."""
    if not 0 < gain <= 1:
        return False
    common = (drain[0] + drain[1]) / 2
    half_diff = gain * (drain[0] - drain[1]) / 2
    return (abs(handoff[0] - (common + half_diff)) <= 1e-6
            and abs(handoff[1] - (common - half_diff)) <= 1e-6)


def sample_record(at, bracket, samples, wave, settings, target, controls, slot_index, edge):
    """Reproduce the signed readings from the same saved sample(s) on both sides."""
    pairs = node_pairs(settings)
    need(target == settings["freeze_slots"][slot_index]["target_diff_V"],
         "Changed nominal scoring target")
    verify_fixture(at, bracket, samples, controls, settings, slot_index, edge, wave)
    strobe, lsb, ref = wave["strobe_s"], wave["lsb_V"], wave["input_cm_V"]
    need(all(math.isfinite(x) for x in (strobe, lsb, ref, target)) and min(strobe, lsb) > 0,
         "Invalid aperture scaling")
    nodes = dict.fromkeys(pairs)
    diff_residual = dict.fromkeys(RESIDUALS)
    cm_residual = dict.fromkeys(RESIDUALS)
    tracking = None
    if at is not None:
        left, right = bracket
        need(math.isfinite(at) and 0 <= left <= at <= right <= wave["stop_s"] + strobe * 1.01
             and right-left <= 1.01 * strobe, "Aperture lacks a valid saved-grid bracket")
        fraction = (at-left)/(right-left) if left < right else 0.0
        for key, pair in pairs.items():
            volts = samples[key]
            def interpolate(channel):
                v0, v1 = volts[channel]
                need(math.isfinite(v0) and math.isfinite(v1) and (left != right or v0 == v1),
                     "Invalid saved aperture samples")
                return v0 + fraction*(v1-v0)
            p, n = interpolate("positive_V"), interpolate("negative_V")
            diff, cm = p-n, (p+n)/2
            nodes[key] = dict(pair=pair, bracket_voltage=volts, positive_V=p, negative_V=n, diff_V=diff,
                              cm_V=cm, target_error_lsb=(diff-target)/lsb, cm_error_mV=1000*(cm-ref))
        for key, (a, b) in RESIDUALS.items():
            diff_residual[key] = (nodes[a]["diff_V"] - nodes[b]["diff_V"])/lsb
            cm_residual[key] = 1000*(nodes[a]["cm_V"] - nodes[b]["cm_V"])
        # The gate varies within 1 ps ramps. Test both measured endpoints above,
        # then interpolate the actual handoff rails, never a product of interpolants.
        tracking = True
    else:
        need(bracket is None and samples is None, "Missing aperture has a saved reading")
    return dict(time_s=at, strobe_s=strobe, trace_bracket_s=bracket, nodes=nodes, fixture_bracket=controls,
                residual_lsb=diff_residual, residual_cm_mV=cm_residual, buffer_transfer_readback=tracking,
                buffer_differential_gain=settings["case"]["buffer_differential_gain"])


CLOCK_NODES = ("track", "trackb", "ti_assist", "ti_assistb", "ti_zero", "rhi", "rlo", *CLEAR_NODES)
PLATE_PAIRS = {"secondary_main": ("mp", "mn"), "secondary_low": ("lp", "ln"), "handoff": ("inp", "inn"),
               "cml_output": tuple(ISO_PAIR), "history": tuple(ZERO_NODES[1:3])}
WITNESS_NODES = (*CLOCK_NODES, *(node for pair in PLATE_PAIRS.values() for node in pair))


def witness_schedule(wave, conversion):
    main = wave["main_track_close_s"] + conversion * wave["period_s"]
    # Main opens 504 ps after the previous main falling midpoint. Slot zero starts in track.
    opening = main - wave["period_s"] + 504e-12
    slot = wave["conversions"][conversion]
    last = next(t for t in slot["trials"] if t["bit"] == 0)
    extra = {"zero_"+str(ps): conversion*wave["period_s"] + ps*PS
             for ps in (1,1.5,2,3,3.5,4,37,37.5,38,38.5,39,39.5,40,55,65)}
    return dict(**extra, dac_67=slot["sample_s"], active_last_read=last["read_s"], readout_original=slot["end_s"],
                slot_start=conversion * wave["period_s"], opens_pre=opening-1e-12,
                opens_mid=opening, opens_post=opening+1e-12,
                early_pre=main-7e-12, early_mid=main-6e-12, early_post=main-5e-12,
                main_pre=main-1e-12, main_mid=main, main_post=main+1e-12)


def expected_clocks(t, wave, mode):
    period, close, scale = wave["period_s"], wave["main_track_close_s"], wave["vdd_V"]
    # Pick the acquisition whose rising ramp has most recently started.
    opening = close - period + 504e-12
    cycle = math.floor((t-opening+0.5e-12)/period)
    opening += period*cycle
    close += period*cycle

    def pulse(fall):
        return scale * max(0., min(1., .5+(t-opening)/1e-12, .5+(fall-t)/1e-12))

    main = pulse(close)
    assist = pulse(close-6e-12)
    return (main, scale-main, assist, scale-assist, scale*zero_factor(t, period), REF_HI, REF_LO, *clear_levels(t,wave))


def check_overlap(samples, index, vdd):
    """Test both polarities of every acquisition switch against the equalizer."""
    enabled = []
    for a,b in zip(CLEAR_NODES[::2],CLEAR_NODES[1::2],strict=True):
        v, vb = samples[a][index], samples[b][index]
        need(math.isfinite(v) and math.isfinite(vb) and abs(v+vb-vdd)<=.01*vdd,
             "Inconsistent local clock pair")
        enabled.append(max(v,vdd-vb))
    need(min(enabled[-1],max(enabled[:3])) <= .005*vdd, "Clear and acquisition overlap")


def clock_train(times, values, wave, mode):
    # Check the entire archived transient, including the long conversion between apertures.
    peaks = {}
    for index, t in enumerate(times):
        check_overlap(values,index,wave["vdd_V"])
        for node, expected in zip(CLOCK_NODES, expected_clocks(t, wave, mode), strict=True):
            observed = values[node][index]
            if node in ("rhi","rlo","ti_zero"):
                need(abs(observed-expected)<=1e-6, "Fixed rail outside tolerance on "+node)
            error = abs(observed-expected)
            need(math.isfinite(error), "Nonfinite clock sample")
            if node not in peaks or error > peaks[node]["max_error_V"]:
                peaks[node] = dict(time_s=t, measured_V=observed, expected_V=expected, max_error_V=error)
    result = dict(samples=len(times), first_s=times[0], last_s=times[-1],
                  max_gap_s=max(b-a for a,b in zip(times,times[1:])), rails=peaks)
    verify_clock_train(result, wave, mode)
    return result


def verify_clock_train(record, wave, mode):
    strobe, stop = wave["strobe_s"], wave["stop_s"]
    need(type(record["samples"]) is int and record["samples"] >= math.floor(stop/strobe)
         and record["first_s"] == 0 and abs(record["last_s"]-stop) <= 1.01*strobe
         and 0 < record["max_gap_s"] <= 1.01*strobe and mode in design.MODES
         and set(record["rails"]) == set(CLOCK_NODES), "Incomplete entire assist clock train")
    for index, node in enumerate(CLOCK_NODES):
        peak = record["rails"][node]
        t = peak["time_s"]
        need(0 <= t <= record["last_s"] and peak["expected_V"] == expected_clocks(t, wave, mode)[index]
             and peak["max_error_V"] == abs(peak["measured_V"]-peak["expected_V"])
             and peak["max_error_V"] <= (1e-6 if node in ("rhi","rlo","ti_zero") else .005*wave["vdd_V"]), "Clock train differs from circuit command: "+node)


def witness_record(at, bracket, volts, wave, conversion, mode):
    if at < 0:
        need(bracket is None and volts is None, "Pre-transient edge has a measurement")
        return None
    left, right = bracket
    need(0 <= left <= at <= right <= wave["stop_s"] + 1.01*wave["strobe_s"]
         and right-left <= 1.01*wave["strobe_s"] and set(volts) == set(WITNESS_NODES),
         "Invalid assist trace interval or node inventory")
    scale = wave["vdd_V"]
    need(mode in design.MODES and scale > 0, "Wrong assist command or supply")
    for side, t in enumerate(bracket):
        expected = expected_clocks(t, wave, mode)
        check_overlap(volts,side,scale)
        for node, value in zip(CLOCK_NODES, expected, strict=True):
            need(abs(volts[node][side]-value) <= (1e-6 if node in ("rhi","rlo","ti_zero") else .005*scale), "Clock witness differs from the bound command: " + node)
    fraction = (at-left)/(right-left) if right > left else 0.
    readings = {}
    for node in WITNESS_NODES:
        p, q = volts[node]
        need(math.isfinite(p) and math.isfinite(q) and (left != right or p == q), "Invalid saved witness samples")
        readings[node] = p + fraction*(q-p)
    nodes = {name: dict(diff_V=readings[p]-readings[n], cm_V=(readings[p]+readings[n])/2)
             for name,(p,n) in PLATE_PAIRS.items()}
    return dict(time_s=at, trace_bracket_s=bracket, bracket_voltage=volts,
                clock_V={k:readings[k] for k in CLOCK_NODES}, nodes=nodes)


def capture_witness(times, values, wave, conversion, mode):
    result = {}
    for name, at in witness_schedule(wave, conversion).items():
        bracket = volts = None
        if at >= 0:
            need(times[0] <= at <= times[-1], "Assist witness outside saved waveform")
            right = bisect_left(times, at)
            left = right if times[right] == at else right-1
            bracket = [times[left], times[right]]
            volts = {node: [values[node][left], values[node][right]] for node in WITNESS_NODES}
        result[name] = witness_record(at, bracket, volts, wave, conversion, mode)
    return result


def verify_witness(row, wave, mode):
    records = row["assist_witness"]
    schedule = witness_schedule(wave, row["conversion"])
    need(set(records) == set(schedule), "Incomplete assist witnesses")
    for name, at in schedule.items():
        entry = records[name]
        expected = witness_record(at, entry["trace_bracket_s"] if entry else None,
                                  entry["bracket_voltage"] if entry else None, wave, row["conversion"], mode)
        need(expected == entry, "Archived assist witness differs from its saved samples")


def decision_nodes(bit):
    stems = ("q{b}p", "q{b}n", "clk{b}", "trial{b}", "bit{b}", "bit{b}b",
             "XCMP{b}.x", "XCMP{b}.y", "c{b}z", "cb{b}z", "c{b}o", "cb{b}o",
             "b{b}p", "b{b}n", "qmid{b}p", "qmid{b}n", "qdecode{b}p", "qdecode{b}n")
    names = [name.format(b=bit) for name in stems]
    names += ["mp", "mn", "lp", "ln", "sensep", "sensen", "rhi", "rlo"]
    if bit == 1:
        names += ["clk1_boost", "XCMP1.tail", "trial2", "bit2", "bit2b", "c2z", "cb2z",
                  "c2o", "cb2o", "b2p", "b2n", "b3p", "b3n", "clk0", "qdecode2p", "qdecode2n"]
    if bit == 3:
        names += ["clk2","trial2"]
    return tuple(names)


DECISION_NODES = {node for bit in range(7) for node in decision_nodes(bit)}
PS = 1e-12


def decision_schedule(trial):
    compare = trial["compare_s"]
    schedule = dict(pre=trial["pre_s"], compare=compare, plus5=compare+5*PS, read=trial["read_s"])
    if trial["bit"] == 1:
        # Keep the earlier timing trial's observation instants on this native waveform.
        schedule.update(launch=trial["launch_s"], release=trial["trial_release_s"], next_compare=compare+50.5*PS,
                        plus10=compare+10*PS, plus16=compare+16*PS, plus24=compare+24*PS)
        delayed = compare+4*PS
        schedule.update(delayed_pre=trial["pre_s"]+4*PS, delayed_compare=delayed, delayed_plus5=delayed+5*PS)
    if trial["bit"] == 3:
        schedule.update(plus10=compare+10*PS, release=trial["trial_release_s"], next_compare=compare+71.5*PS)
    return schedule


def b2_reference_observation(volts, supply):
    """Decode full-rail commands and compare actual bottom plates with each reference."""
    def rail_state(enable, complement):
        if enable >= .8*supply and complement <= .2*supply:
            return "on"
        if enable <= .2*supply and complement >= .8*supply:
            return "off"
        return "transition"

    z = rail_state(volts["c2z"], volts["cb2z"])
    o = rail_state(volts["c2o"], volts["cb2o"])
    selected = {("on","off"): "Z", ("off","on"): "O"}.get((z,o))
    pos, neg = volts["b2p"], volts["b2n"]
    hi, lo = volts["rhi"], volts["rlo"]
    return dict(z_command=z, o_command=o, selected_full_rail=selected,
                bottom_diff_V=pos-neg, reference_span_V=hi-lo,
                z_pos_error_V=pos-hi, z_neg_error_V=neg-lo,
                o_pos_error_V=pos-lo, o_neg_error_V=neg-hi)


def decision_record(bit, at, bracket, ends, wave):
    t0, t1 = bracket
    need(0 <= t0 <= at <= t1 <= wave["stop_s"] + wave["strobe_s"] and t1-t0 <= wave["strobe_s"]*1.01
         and set(ends) == set(decision_nodes(bit)), "Incomplete SAR decision interval or node set")
    fraction = 0. if t0 == t1 else (at-t0)/(t1-t0)
    voltages = {}
    for node,target in (("rhi", REF_HI), ("rlo", REF_LO)):
        need(len(ends[node])==2 and all(abs(v-target)<=1e-6 for v in ends[node]),
             "SAR reference mismatch at decision endpoint")
    for node, (a,b) in ends.items():
        need(math.isfinite(a) and math.isfinite(b) and (t0 != t1 or a == b), "Invalid SAR saved voltage")
        voltages[node] = a+fraction*(b-a)
    if bit in (1,3):
        origin = math.floor(at/wave["period_s"])*wave["period_s"]
        pulses = (("clk1",453.5,568.),("clk1_boost",463.5,568.),("clk0",504.,568.),("trial1",440.5,499.5)) if bit == 1 else (("clk3",324.5,568.),("clk2",396.,568.))
        for node,mid_ps,fall_ps in pulses:
            for t,level in zip(bracket,ends[node],strict=True):
                offset_ps = (t-origin)/PS
                expected = wave["vdd_V"]*max(0.,min(1.,.5+offset_ps-mid_ps,.5+fall_ps-offset_ps))
                need(abs(level-expected) <= .005*wave["vdd_V"], "SAR timing probe disagrees with bound pulse")
    def diff(p,n):
        return voltages[p]-voltages[n]
    regen = wave["internal_regeneration_pairs"][str(bit)]
    need(regen == [f"XCMP{bit}.x", f"XCMP{bit}.y"], "Wrong comparator regeneration polarity")
    record = dict(time_s=at, trace_bracket_s=bracket, bracket_voltage_V=ends, voltage_V=voltages,
                mp_minus_mn_V=diff("mp","mn"), lp_minus_ln_V=diff("lp","ln"),
                sensep_minus_sensen_V=diff("sensep","sensen"), x_minus_y_V=diff(*regen),
                rawp_minus_rawn_V=diff(f"q{bit}p", f"q{bit}n"),
                bottomp_minus_bottomn_V=diff(f"b{bit}p", f"b{bit}n"))
    if bit in (1,2):
        record["b2_reference"] = b2_reference_observation(voltages, wave["vdd_V"])
    return record


def crossing_schedule(wave, conversion):
    origin = conversion*wave["period_s"]
    schedule = dict(compare_rise=("clk1",453.5,1), boost_rise=("clk1_boost",463.5,1))
    schedule.update(trial1_rise=("trial1",440.5,1),trial1_fall=("trial1",499.5,-1))
    for node, ps in (("clk3",324.5), ("clk2",396.), ("clk0",504.)):
        schedule[node+"_rise"] = (node,ps,1)
        if origin+569*PS <= wave["stop_s"]:
            schedule[node+"_fall"] = (node,568.,-1)
    # Both pulse ends stay fixed. The final transient ends before that last reset.
    if origin+569*PS <= wave["stop_s"]:
        schedule.update(compare_fall=("clk1",568.,-1), boost_fall=("clk1_boost",568.,-1))
    return {k:(node,origin+ps*PS,direction) for k,(node,ps,direction) in schedule.items()}


def crossing_record(node, expected, direction, bracket, levels, wave):
    left,right = bracket
    a,b = levels
    threshold = .5*wave["vdd_V"]
    need(0 <= left < right <= wave["stop_s"] and right-left <= 1.01*wave["strobe_s"]
         and all(math.isfinite(x) for x in levels) and direction*(b-a)>0
         and direction*(threshold-a)>=0 and direction*(b-threshold)>=0, "Invalid measured clock crossing")
    at = left+(right-left)*(threshold-a)/(b-a)
    need(abs(at-expected)<=.125*PS, "Measured compare/boost crossing outside timing tolerance")
    return dict(node=node, expected_s=expected, time_s=at, direction=direction,
                trace_bracket_s=bracket, bracket_voltage_V=levels, threshold_V=threshold)


def capture_crossings(times, values, wave, conversion):
    result = {}
    for label,(node,expected,direction) in crossing_schedule(wave,conversion).items():
        lo = max(1,bisect_left(times,expected-1.5*PS))
        hi = min(len(times),bisect_left(times,expected+1.5*PS)+1)
        threshold = .5*wave["vdd_V"]
        for right in range(lo,hi):
            left = right-1
            a,b = values[node][left],values[node][right]
            if direction*(a-threshold)<0 <= direction*(b-threshold):
                result[label] = crossing_record(node, expected, direction, [times[left],times[right]], [a,b], wave)
                break
        need(label in result, "Missing physical clock crossing: "+label)
    return result


def capture_decisions(times, values, wave, conversion):
    result = {}
    for trial in wave["conversions"][conversion]["trials"]:
        bit = trial["bit"]
        records = {}
        for key, at in decision_schedule(trial).items():
            right = bisect_left(times,at)
            need(right < len(times) and times[0] <= at, "Decision outside the saved transient")
            left = right if times[right] == at else right-1
            ends = {node:[values[node][left],values[node][right]] for node in decision_nodes(bit)}
            records[key] = decision_record(bit, at, [times[left], times[right]], ends, wave)
        if bit == 1:
            records["clock_crossings"] = capture_crossings(times,values,wave,conversion)
        result[f"b{bit}"] = records
    return result


def verify_decision_witness(data, wave, conversion):
    need(set(data) == {f"b{b}" for b in range(7)}, "Incomplete SAR decision inventory")
    trials = wave["conversions"][conversion]["trials"]
    need([t["bit"] for t in trials] == list(range(6,-1,-1)), "Unexpected SAR decision ordering")
    origin = conversion * wave["period_s"]
    need(abs(trials[5]["launch_s"]-origin-440.5*PS)<1e-19 and
         abs(trials[6]["compare_s"]-origin-504*PS)<1e-19, "Changed b1 trial or b0 compare")
    for trial, (compare, read, release) in zip(trials[3:6], ((324.5,364.5,366.5),(396.,440.,442.),(453.5,497.5,499.5)), strict=True):
        need(all(abs(trial[field] - origin - time*PS) < 1.e-19 for field,time in
                 (("compare_s",compare),("read_s",read),("trial_release_s",release))), "Changed SAR deadline")
    for trial in trials:
        bit = trial["bit"]
        got = data[f"b{bit}"]
        schedule = decision_schedule(trial)
        need(set(got) == set(schedule) | ({"clock_crossings"} if bit == 1 else set()),
             "Incomplete decision timeline")
        for label,at in schedule.items():
            w = got[label]
            need(w == decision_record(bit,at,w["trace_bracket_s"],w["bracket_voltage_V"],wave),
                 "SAR decision voltage or timing disagrees with its captured endpoints")
        if bit == 1:
            crossings = got["clock_crossings"]
            expected = crossing_schedule(wave,conversion)
            need(set(crossings) == set(expected), "Missing physical compare/boost clock evidence")
            for label,(node,at,sign) in expected.items():
                w = crossings[label]
                need(w == crossing_record(node,at,sign,w["trace_bracket_s"],w["bracket_voltage_V"],wave),
                     "Clock crossing differs from measured endpoints")


def capture_sample_path(rows, values, wave, settings, scorer):
    pairs = node_pairs(settings)
    names = {name for pair in pairs.values() for name in pair} | set(FIXTURE_NODES)
    times = scorer.validate_trace_arrays(values, names | set(WITNESS_NODES) | DECISION_NODES, wave["stop_s"], wave["strobe_s"])
    for row in rows:
        paths, witnesses = {}, {}
        points = dict(zip(EDGES, row["measured_edges_s"], strict=True))
        points.update(witness_times(settings, row["conversion"]))
        for edge, at in points.items():
            bracket, samples, controls = None, None, None
            if at is not None:
                need(times[0] <= at <= times[-1], "Aperture outside the saved waveform")
                right = bisect_left(times, at)
                left = right if times[right] == at else right-1
                bracket = [times[left], times[right]]
                controls = {k:[values[k][left],values[k][right]] for k in FIXTURE_NODES}
                samples = {key: {channel:[values[name][left], values[name][right]]
                                 for channel, name in zip(("positive_V", "negative_V"), pair, strict=True)}
                           for key, pair in pairs.items()}
            bucket = paths if edge in EDGES else witnesses
            bucket[edge] = sample_record(at, bracket, samples, wave, settings, row["target_diff_V"],
                                        controls, row["conversion"], edge)
        row["sample_path"] = paths
        row["track_witness"] = witnesses
        row["decision_witness"] = capture_decisions(times, values, wave, row["conversion"])
        row["assist_witness"] = capture_witness(times, values, wave, row["conversion"], settings["study_mode"])


def gap_evidence(values,wave,settings):
    rail = settings["master_clock_nodes"][4]
    times, levels = values["time"], values[rail]
    need(rail=="ti_phi1_4" and len(times)==len(levels), "Missing opposite bank clock")
    threshold = wave["vdd_V"]/2
    records = [[times[j-1], times[j], levels[j-1], levels[j]]
               for j in range(1,len(times)) if levels[j-1] < threshold <= levels[j]]
    verify_gap(records,wave,settings)
    return records


def verify_gap(records,wave,settings):
    need(settings["case"]["delayed_bank"]==4 and settings["case"]["open_delay_ps"]==1.5
         and len(records)==96 and abs(settings["bank_period_s"]*14e9-1)<1e-9,
         "Wrong opposite-bank phase plan")
    threshold=wave["vdd_V"]/2
    for k,(left,right,a,b) in enumerate(records):
        expected=settings["aperture_s"][0]+1.5e-12+k*settings["bank_period_s"]
        need(all(math.isfinite(v) for v in (left,right,a,b)) and a<threshold<=b
             and 0<=left<right<=wave["stop_s"] and right-left<=.251e-12
             and abs(left+(right-left)*(threshold-a)/(b-a)-expected)<=.125e-12,
             "Missing or misplaced opposite-bank opening")


def analyze(directory, facts, status):
    _, old, _, source, _, _ = parent.stack()
    source.base.run.__globals__["original"].verify_effective_scale((directory/"spectre.log").read_bytes())
    inventory = status["raw_inventory"]
    need(sum(item["bytes"] for item in inventory) <= parent.MAX_TOTAL, "Waveform inventory exceeds the case limit")
    review = source.base.review
    traces = [r for r in inventory if r["path"] in ("raw/tranResponse.tran", review.RAW_NAME)]
    wave, settings = facts["wave"], facts["settings"]
    selected = admitted_probes(settings)
    need(len(traces) == 1 and selected <= {"time", *wave["saved_signals"]}, "Missing admitted voltage probes")
    trace = traces[0]
    parsed = review.safe_raw(directory, status, trace["path"].removeprefix("raw/"),
                             parser=lambda p: review.parse_selected(p, required=selected, max_bytes=parent.MAX_FILE),
                             max_bytes=parent.MAX_FILE)
    need(parsed.sha256 == trace["sha256"] and parsed.sweep_names == ["time"]
         and all(parsed.unit(k) == ("s" if k == "time" else "V") for k in selected), "Wrong transient or units")
    score = old.scoring.score_full(parsed.values, wave, source.score)
    score["evaluation_authority"] = grid.case.SCHEMA
    measures = parent.observe(parsed.values, wave, settings, source.score, old.full_pass(score))
    capture_transients(measures["rows"], parsed.values, wave, settings, source.score)
    capture_sample_path(measures["rows"], parsed.values, wave, settings, source.score)
    measures["bank4_rise"] = gap_evidence(parsed.values,wave,settings)
    release_witness.attach(measures["rows"],parsed.values,wave,settings)
    release_witness.verify(measures["rows"],wave,settings)
    measures["assist_clock_train"] = clock_train(parsed.values["time"], parsed.values, wave, settings["study_mode"])
    save(directory/"measurements.json", measures)
    fields = ("schema", "stage", "case_index", "array_task_id", "array_id", "approval_sha256",
              "submission_sha256", "portable_sha256", "winner_sha256")
    phase = {k: facts[k] for k in fields}
    phase.update(job_id=facts["slurm_job_id"], transient_sha256=parsed.sha256, scoring=score,
                 stage_case_pass=measures["stage_case_pass"], full_112gs_adc_pass=None,
                 measurements_sha256=digest(directory/"measurements.json"))
    save(directory/"phase_receipt.json", phase)


def verify_sample_path(rows, facts):
    """Recompute every archived reading and cross-check nodes measured by the native scorer."""
    settings, wave = facts["settings"], facts["wave"]
    for row in rows:
        paths = row["sample_path"]
        witnesses = row["track_witness"]
        need(set(paths) == set(EDGES) and set(witnesses) == set(WITNESS_PS), "Incomplete aperture inventory")
        points = dict(zip(EDGES, row["measured_edges_s"], strict=True))
        points.update(witness_times(settings, row["conversion"]))
        for edge, at in points.items():
            path = paths[edge] if edge in EDGES else witnesses[edge]
            samples = None if at is None else {k: path["nodes"][k]["bracket_voltage"] for k in PATH_PAIRS}
            expected = sample_record(at, path["trace_bracket_s"], samples, wave, settings, row["target_diff_V"],
                                     path["fixture_bracket"], row["conversion"], edge)
            need(expected == path, "Aperture measurements differ from the saved-grid evidence")
            if edge in WITNESS_PS:
                continue
            shared = {"hold": "primary_hold_at_" + edge}
            if edge != "master":
                shared["handoff"] = "handoff_at_" + edge
            for key, label in shared.items():
                native = row[label]
                if at is None:
                    need(native is None, "Unmeasured native aperture has a voltage")
                else:
                    need(native is not None and all(math.isclose(path["nodes"][key][field], native[field],
                         abs_tol=1e-9, rel_tol=1e-10) for field in ("diff_V", "cm_V", "target_error_lsb", "cm_error_mV")),
                         "Archived aperture disagrees with the original measurement")


def verify_measurement_paths(measures, facts, phase):
    """Replay the added clock, common-mode and plate evidence against the native scorer."""
    wave, settings = facts["wave"], facts["settings"]
    mode = settings["study_mode"]
    verify_clock_train(measures["assist_clock_train"], wave, mode)
    verify_sample_path(measures["rows"], facts)
    native_cm = phase["scoring"]["common_mode_records"]
    need(len(measures["rows"]) == len(native_cm) == len(wave["conversions"]) == 12,
         "Incomplete conversion evidence")
    gain = settings["case"]["buffer_differential_gain"]
    for index, (row, record) in enumerate(zip(measures["rows"], native_cm, strict=True)):
        need(row["conversion"] == record["conversion"] == index, "Unmatched assist observation")
        verify_decision_witness(row["decision_witness"], wave, row["conversion"])
        verify_witness(row, wave, mode)
        observations = row["assist_witness"]
        for entry in observations.values():
            if entry is None:
                continue
            rails = entry["bracket_voltage"]
            for side in range(2):
                drain = [rails[n][side] for n in PLATE_PAIRS["cml_output"]]
                handoff = [rails[n][side] for n in PLATE_PAIRS["handoff"]]
                check_zero(drain, handoff, rails, side, entry["trace_bracket_s"][side], wave, gain)
        sample = observations["dac_67"]["nodes"]["secondary_main"]
        need(all(math.isclose(sample[k],row["sampled_dac"][k],abs_tol=1e-10,rel_tol=0)
                 for k in ("diff_V","cm_V")), "67 ps DAC disagrees with retained plate witness")
        for point, field in (("active_last_read", "active_last_read_change_mV"),
                             ("readout_original", "readout_565_change_mV")):
            change = 1000*(observations[point]["nodes"]["secondary_main"]["cm_V"]-sample["cm_V"])
            need(math.isclose(change, record[field], abs_tol=1e-6, rel_tol=0),
                 "Common-mode change differs from original bit or register read")


def verify_raw_readback(rows, raw_decisions, wave):
    """Bind the retained P/N samples to the original scorer's endpoint decisions."""
    need(len(rows) == len(raw_decisions) == len(wave["conversions"]) == 12, "Missing conversion readback")
    scorer = parent.stack()[3].score
    for conversion, (row, decision) in enumerate(zip(rows,raw_decisions,strict=True)):
        need(row["conversion"] == decision["conversion"] == conversion, "Unordered decision readback")
        bits = []
        for bit in range(6,-1,-1):
            v = row["decision_witness"][f"b{bit}"]["read"]["voltage_V"]
            bits.append(scorer.classify(v[f"q{bit}p"],v[f"q{bit}n"],wave["vdd_V"]))
        need(bits == decision["bits_msb_to_lsb"], "Saved decision rails disagree with original scorer")

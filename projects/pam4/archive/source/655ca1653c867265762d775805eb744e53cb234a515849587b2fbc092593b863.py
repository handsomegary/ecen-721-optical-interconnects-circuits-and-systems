"""Run and measure a matched TT trial against its sealed native RC control."""
from bisect import bisect_left
from functools import lru_cache
from hashlib import sha256
import math
import os
from pathlib import Path
import sys

import study_design as design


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
    need(type(index) is int and 0 <= index < 72, "Unknown TI112 study case")


def control_pin(spec):
    index = spec["control_case_index"]
    check_index(index)
    control = rc.design.case_spec(index)
    need(spec["control_stage"] == control["stage"] == "A"
         and spec["control_local_index"] == spec["control_global_index"] == index
         and spec["control_hardware_group"] == control["hardware_group"]
         and control["bypass_tau_ps"] == design.CONTROL_TAU_PS
         and spec["diagnostic_only"] is (STAGE == "A")
         and spec["study_stage"] == STAGE and spec["study_account"] == ACCOUNT
         and all(spec[k] == control[k] for k in ("stimulus", "source_ohm", "hold_fF", "load_per_cell_ohm",
                                                 "degeneration_ohm", "parallel_cells", "primary_tg_parallel",
                                                 "bypass_tau_ps", "bypass_fF")),
         "Unmatched measured RC control")
    return read(rc.AUTH)["portable_sha256"][str(index)]


@lru_cache(maxsize=24)
def native_metadata(index):
    return rc.design.build(index)[1]


def bound_input(index, expected_hash):
    check_index(index)
    portable, meta = design.build(index)
    diag, wave = meta["diagnostic"], meta["wave"]
    spec = design.case_spec(index)
    native = native_metadata(spec["control_case_index"])
    baseline = native["diagnostic"]
    expected_wave = dict(native["wave"])
    original_signals = expected_wave["saved_signals"]
    extra = [*diag["primary_mid_pair"], *diag["clamp_clock_pair"], diag["clamp_ref_node"]]
    need(len(wave["saved_signals"]) == len(set(wave["saved_signals"])) and
         set(wave["saved_signals"]) == set(original_signals) | set(extra), "Unexpected isolation probes")
    expected_wave["saved_signals"] = wave["saved_signals"]
    need(sha256(portable).hexdigest() == expected_hash == meta["portable_sha256"]
         and diag["case"] == spec and diag["study_mode"] == spec["study_mode"]
         and diag["control_sha256"] == control_pin(spec) == native["portable_sha256"]
         and all(diag[k] == value for k, value in baseline.items() if k not in ("case", "control_sha256"))
         and diag["winner_portable_sha256"] == parent.SLICE_SHA and wave == expected_wave
         and tuple(cv["expected_code"] for cv in wave["conversions"]) == parent.TARGETS
         and diag["secondary_main_pair"] == wave["dac_pair"] and diag["secondary_low_pair"] == wave["low_pair"]
         and admitted_probes(diag) <= {"time", *wave["saved_signals"]},
         "Trial input, native RC control, target, original scoring grid or circuit probes differ")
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
PATH_PAIRS = dict(hold="primary_hold_pair", cml_output="cml_output_pair", handoff="handoff_pair",
                  secondary_low="secondary_low_pair", secondary_main="secondary_main_pair")
RESIDUALS = dict(cml_minus_hold=("cml_output", "hold"), handoff_minus_cml=("handoff", "cml_output"),
                 low_minus_handoff=("secondary_low", "handoff"), main_minus_handoff=("secondary_main", "handoff"))


def node_pairs(settings):
    native = ["inp", "inn"]
    pairs = {key: settings[field] for key, field in PATH_PAIRS.items()}
    need(settings["active_bank"] == settings["active_branch"] == 0
         and settings["study_stage"] == STAGE and settings["study_account"] == ACCOUNT
         and pairs == dict(hold=["ti_h1p0", "ti_h1n0"], handoff=native, secondary_low=["lp", "ln"],
                           secondary_main=["mp", "mn"],
                           cml_output=["ti_xfer_p0", "ti_xfer_n0"] if STAGE == "A" else native),
         "Unexpected aperture probe polarity, bank, stage or account")
    pairs["primary_mid"] = settings["primary_mid_pair"]
    return pairs


def admitted_probes(settings):
    measured = {node for pair in node_pairs(settings).values() for node in pair}
    return parent.stack()[1].scoring.required_nodes() | parent.probes(settings) | measured | set(settings["clamp_clock_pair"]) | {settings["clamp_ref_node"]}


def sample_record(at, bracket, samples, wave, settings, target):
    """Reproduce the signed readings from the same saved sample(s) on both sides."""
    pairs = node_pairs(settings)
    strobe, lsb, ref = wave["strobe_s"], wave["lsb_V"], wave["input_cm_V"]
    need(all(math.isfinite(x) for x in (strobe, lsb, ref, target)) and min(strobe, lsb) > 0,
         "Invalid aperture scaling")
    nodes = dict.fromkeys(pairs)
    diff_residual = dict.fromkeys(RESIDUALS)
    cm_residual = dict.fromkeys(RESIDUALS)
    unity = None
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
        if STAGE == "B" or settings["case"]["output_resistance_ratio"] == 0:
            unity = all(abs(nodes["handoff"][k]-nodes["cml_output"][k]) <= 1e-6
                        for k in ("positive_V", "negative_V"))
            need(unity, "Direct CML-to-handoff readback differs")
    else:
        need(bracket is None and samples is None, "Missing aperture has a saved reading")
    return dict(time_s=at, strobe_s=strobe, trace_bracket_s=bracket, nodes=nodes,
                residual_lsb=diff_residual, residual_cm_mV=cm_residual, unity_readback=unity)


def capture_sample_path(rows, values, wave, settings, scorer):
    pairs = node_pairs(settings)
    names = {name for pair in pairs.values() for name in pair}
    times = scorer.validate_trace_arrays(values, names, wave["stop_s"], wave["strobe_s"])
    for row in rows:
        paths = {}
        for edge, at in zip(EDGES, row["measured_edges_s"], strict=True):
            bracket, samples = None, None
            if at is not None:
                need(times[0] <= at <= times[-1], "Aperture outside the saved waveform")
                right = bisect_left(times, at)
                left = right if times[right] == at else right-1
                bracket = [times[left], times[right]]
                samples = {key: {channel:[values[name][left], values[name][right]]
                                 for channel, name in zip(("positive_V", "negative_V"), pair, strict=True)}
                           for key, pair in pairs.items()}
            paths[edge] = sample_record(at, bracket, samples, wave, settings, row["target_diff_V"])
        row["sample_path"] = paths



def capture_clamp(rows, values, wave, settings):
    from bisect import bisect_right
    times = values["time"]
    clock, clock_bar = settings["clamp_clock_pair"]
    master = settings["master_clock_node"]
    reference = settings["clamp_ref_node"]
    names = [master, clock, clock_bar, reference]
    strobe = wave["strobe_s"]
    need(all(len(values[n]) == len(times) for n in names), "Incomplete control traces")
    def sample(at):
        if at is None:
            return None
        right = bisect_left(times, at)
        need(right < len(times), "Control aperture outside trace")
        left = right if times[right] == at else right-1
        need(left >= 0 and 0 <= times[right]-times[left] <= 1.01*strobe, "Invalid control bracket")
        mix = 0.0 if left == right else (at-times[left])/(times[right]-times[left])
        return {n:values[n][left]+mix*(values[n][right]-values[n][left]) for n in names}
    for row in rows:
        lo = bisect_left(times, row["intended_edges_s"][0] - settings["bank_period_s"]/2)
        hi = bisect_right(times, row["intended_edges_s"][0] + settings["bank_period_s"]/2 + 2e-12)
        need(hi-lo >= 2 and all(math.isfinite(values[n][j]) for n in names for j in range(lo,hi)),
             "Invalid clock trace coverage")
        # Evaluate simultaneous gate drive at samples and all piecewise-linear threshold crossings.
        def overlap(j):
            start, stop = 0., 1.
            for signal in (master,clock):
                a=values[signal][j]-0.45
                b=values[signal][j+1]-0.45
                if max(a,b)<=0:
                    return 0.
                if min(a,b)<0:
                    cross=a/(a-b)
                    if b>a: start=max(start,cross)
                    else: stop=min(stop,cross)
            return max(0.,stop-start)*(times[j+1]-times[j])
        expected_rise = row["intended_edges_s"][0] + settings["clamp_open_s"] - 38e-12
        expected_fall = expected_rise + settings["clamp_width_s"]
        def crossing(expected, rising):
            left = max(lo, bisect_left(times, expected-2e-12)-1)
            right = min(hi-1, bisect_right(times, expected+2e-12))
            hits=[]
            for j in range(left,right):
                a,b = values[clock][j],values[clock][j+1]
                crosses = a < 0.45 <= b if rising else b <= 0.45 < a
                if crosses:
                    hits.append(times[j]+(0.45-a)*(times[j+1]-times[j])/(b-a))
            need(len(hits)==1 and abs(hits[0]-expected)<=0.51e-12,"Missing or mistimed clamp pulse")
            return hits[0]
        row["clamp_observation"] = dict(rise_s=crossing(expected_rise,True), fall_s=crossing(expected_fall,False),
            clock_min_V=min(values[clock][lo:hi]), clock_max_V=max(values[clock][lo:hi]), commanded_enabled=settings["clamp_switch_enabled"],
            samples=hi-lo, master_and_clamp_high_s=sum(overlap(j) for j in range(lo,hi-1)),
            maximum_complement_error_V=max(abs(values[clock][j]+values[clock_bar][j]-0.9) for j in range(lo,hi)),
            aperture_V={edge:sample(at) for edge,at in zip(EDGES,row["measured_edges_s"],strict=True)})
        x = row["clamp_observation"]
        need(x["clock_min_V"]<0.05 and x["clock_max_V"]>0.85, "Clamp command did not swing to both rails")
        need(x["master_and_clamp_high_s"] < 1e-15 and x["maximum_complement_error_V"] < 0.01,
             "Observed clamp and primary clock overlap or noncomplementary commands")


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
    capture_clamp(measures["rows"], parsed.values, wave, settings)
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
        command=row["clamp_observation"]
        expected_rise=row["intended_edges_s"][0]+settings["clamp_open_s"]-38e-12
        need(command["commanded_enabled"] is settings["clamp_switch_enabled"]
             and command["clock_min_V"]<0.05 and command["clock_max_V"]>0.85
             and 0<=command["master_and_clamp_high_s"]<1e-15 and 0<=command["maximum_complement_error_V"]<0.01
             and abs(command["rise_s"]-expected_rise)<=0.51e-12
             and abs(command["fall_s"]-expected_rise-settings["clamp_width_s"])<=0.51e-12
             and set(command["aperture_V"])==set(EDGES), "Invalid measured clamp pulse")
        for edge,at in zip(EDGES,row["measured_edges_s"],strict=True):
            volts=command["aperture_V"][edge]
            if at is None:
                need(volts is None, "Missing edge has clamp voltages")
            else:
                names={settings["master_clock_node"],*settings["clamp_clock_pair"],settings["clamp_ref_node"]}
                need(set(volts)==names and all(math.isfinite(v) for v in volts.values()), "Missing clamp or reference probe")
        paths = row["sample_path"]
        need(set(paths) == set(EDGES), "Incomplete aperture inventory")
        for edge, at in zip(EDGES, row["measured_edges_s"], strict=True):
            path = paths[edge]
            samples = None if at is None else {k: path["nodes"][k]["bracket_voltage"] for k in node_pairs(settings)}
            expected = sample_record(at, path["trace_bracket_s"], samples, wave, settings, row["target_diff_V"])
            need(expected == path, "Aperture measurements differ from the saved-grid evidence")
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

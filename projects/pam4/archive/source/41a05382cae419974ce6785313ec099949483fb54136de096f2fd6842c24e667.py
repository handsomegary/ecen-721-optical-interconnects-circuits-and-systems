"""Bind each isolated CML input to its measured RC4ps control and original analyzer."""
from hashlib import sha256
import os
from pathlib import Path
import sys

import iso_design as design


HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "SHA256SUMS.txt"
AUTH = HERE / "AUTHORIZATION.json"
SCHEMA = "pam4_ti112_cml_input_iso_tt_20261129"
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
    need(type(index) is int and 0 <= index < 72, "Unknown CML input isolation case")


def control_pin(spec):
    index = spec["control_case_index"]
    check_index(index)
    control = rc.design.case_spec(index)
    need(spec["control_stage"] == control["stage"] == "A"
         and spec["control_local_index"] == spec["control_global_index"] == index
         and spec["control_hardware_group"] == control["hardware_group"]
         and control["bypass_tau_ps"] == 4 and spec["diagnostic_only"] is True
         and all(spec[k] == control[k] for k in ("stimulus", "source_ohm", "hold_fF", "load_per_cell_ohm",
                                                 "degeneration_ohm", "parallel_cells", "primary_tg_parallel",
                                                 "bypass_tau_ps", "bypass_fF")),
         "Incorrect diagnostic or unmatched 794080 RC4ps control")
    return read(rc.AUTH)["portable_sha256"][str(index)]


def bound_input(index, expected_hash):
    check_index(index)
    portable, meta = design.build(index)
    diag, wave = meta["diagnostic"], meta["wave"]
    spec = design.case_spec(index)
    expected_cm = {"follow": None, "nominal": diag["cml"]["target_common_mode_V"], "high": 0.815}
    need(sha256(portable).hexdigest() == expected_hash == meta["portable_sha256"]
         and diag["case"] == spec
         and spec["isolation_mode"] in expected_cm
         and spec["cml_input_cm_V"] == expected_cm[spec["isolation_mode"]]
         and diag["control_sha256"] == control_pin(spec)
         and diag["winner_portable_sha256"] == parent.SLICE_SHA
         and tuple(cv["expected_code"] for cv in wave["conversions"]) == parent.TARGETS
         and admitted_probes(diag) <= {"time", *wave["saved_signals"]},
         "Diagnostic input, 794080 control, waveform, SAR scorer or probes differ")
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
        dict(format=SCHEMA, case_id=f"ti112_cml_input_iso_{index}", case_sha256=digest(directory/"case.json"),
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
         "CML input isolation case or solver receipt differs")
    return directory, facts, status


EDGES = ("master", "low", "main")
GATE_TOLERANCE_V = 1e-6


def admitted_probes(settings):
    pair = settings["cml_input_pair"]
    need(pair == ["ti_iso_gp0", "ti_iso_gn0"] and settings["active_bank"] == 0,
         "Incorrect active CML gate pair")
    return parent.stack()[1].scoring.required_nodes() | parent.probes(settings) | set(pair)


def capture_gate_inputs(rows, values, wave, settings, scorer):
    """Sample the saved gate voltages at the clock crossings used by the original scorer."""
    p, n = settings["cml_input_pair"]
    times = scorer.validate_trace_arrays(values, {p, n}, wave["stop_s"], wave["strobe_s"])
    fixed_cm = settings["case"]["cml_input_cm_V"]
    for row in rows:
        law = {}
        for edge, at in zip(EDGES, row["measured_edges_s"], strict=True):
            point = None
            law[edge] = None
            if at is not None and times[0] <= at <= times[-1]:
                vp = scorer.interpolate(times, values[p], at)
                vn = scorer.interpolate(times, values[n], at)
                diff, cm = vp - vn, (vp + vn) / 2
                point = dict(diff_V=diff, cm_V=cm, target_error_lsb=(diff-row["target_diff_V"])/wave["lsb_V"],
                             cm_error_mV=1000*(cm-wave["input_cm_V"]))
                hold = row["primary_hold_at_" + edge]
                if hold is not None:
                    expected_cm = hold["cm_V"] if fixed_cm is None else fixed_cm
                    law[edge] = (abs(diff - hold["diff_V"]) <= GATE_TOLERANCE_V
                                 and abs(cm - expected_cm) <= GATE_TOLERANCE_V)
            row["cml_input_at_" + edge] = point
        row["cml_input_law_at_edge"] = law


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
    capture_gate_inputs(measures["rows"], parsed.values, wave, settings, source.score)
    save(directory/"measurements.json", measures)
    fields = ("schema", "stage", "case_index", "array_task_id", "array_id", "approval_sha256",
              "submission_sha256", "portable_sha256", "winner_sha256")
    phase = {k: facts[k] for k in fields}
    phase.update(job_id=facts["slurm_job_id"], transient_sha256=parsed.sha256, scoring=score,
                 stage_case_pass=measures["stage_case_pass"], full_112gs_adc_pass=None,
                 measurements_sha256=digest(directory/"measurements.json"))
    save(directory/"phase_receipt.json", phase)


def verify_gate_readback(directory):
    rows = read(directory/"measurements.json")["rows"]
    for row in rows:
        for edge in EDGES:
            gate, hold = row["cml_input_at_" + edge], row["primary_hold_at_" + edge]
            observed = row["cml_input_law_at_edge"][edge]
            if gate is None or hold is None:
                need(observed is None, "Missing aperture has a CML input law verdict")
            else:
                need(observed is True, f"CML input law mismatch at conversion {row['conversion']}, {edge}")

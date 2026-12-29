"""Run and score a single full-load sampler-balance case with the historical SAR7 scorer."""
from hashlib import sha256
import os
from pathlib import Path
import sys

import skew_design


HERE = Path(__file__).resolve().parent
AUTH = HERE / "AUTHORIZATION.json"
MANIFEST = HERE / "SHA256SUMS.txt"
SCHEMA = "pam4_ti112_sampler_balance_tt_20261127"
BASE_MANIFEST = "84bdc36fb9b832e811a445b660b0f701c0b8592babcc37b20678b5480b5d1792"
base_package = Path(os.environ.get("PAM4_TI112_PACKAGE", HERE.parent/"PAM4_TI112_FRONTEND_FIX_TT_20261126")).resolve(strict=True)
sealed = (base_package/"SHA256SUMS.txt").read_bytes()
if sha256(sealed).hexdigest() != BASE_MANIFEST:
    raise ValueError("Unexpected CML reference package")
for line in sealed.decode("ascii").splitlines():
    pin, name = line.split("  ", 1)
    if Path(name).name != name or sha256((base_package/name).read_bytes()).hexdigest() != pin:
        raise ValueError("Changed CML reference file: "+name)
sys.path.insert(0, str(base_package))
import ti_run as parent
from ti_run import digest, need, read, save

if Path(parent.__file__).resolve().parent != base_package or Path(parent.ti_design.__file__).resolve().parent != base_package:
    raise ValueError("Unexpected CML scoring module")


def global_index(stage, index):
    need(stage in ("A", "B") and type(index) is int and 0 <= index < 108, "Invalid long-grid array element")
    return index if stage == "A" else 108 + index


def bound_input(index, expected_pin):
    portable, meta = skew_design.build(index)
    diagnostics = meta["diagnostic"]
    wave = meta["wave"]
    need(sha256(portable).hexdigest() == meta["portable_sha256"] == expected_pin
         and diagnostics["case"] == skew_design.case_spec(index)
         and diagnostics["case"]["balanced_control_index"] == index % 108
         and diagnostics["winner_portable_sha256"] == parent.SLICE_SHA
         and tuple(cv["expected_code"] for cv in wave["conversions"]) == parent.TARGETS
         and (parent.stack()[1].scoring.required_nodes() | parent.probes(diagnostics))
             <= {"time", *wave["saved_signals"]}, "Unexpected input, original SAR7 or probe set")
    return portable, meta


def execute(root, stage, local, job, ticket, approval):
    index = global_index(stage, local)
    portable, meta = bound_input(index, approval["portable_sha256"][str(index)])
    source = parent.stack()[3]
    original = source.base.run.__globals__["original"]
    kit = original.model_preflight.verify_private_kit(Path(os.environ["PAM4_PDK_ROOT"]), "tt")
    simulator, env = source.common.environment()
    token = source.base.review.gm_center64.BASE.MODEL_TOKEN.encode("ascii")
    private_path = kit["model_root"].encode("utf-8")
    actual = portable.replace(token, private_path)
    need(portable.count(token) == 1 and actual.replace(private_path, token) == portable, "Invalid private TT staging")
    directory = root/f"case-{index}"
    directory.mkdir()
    with (directory/"bench.scs").open("xb") as stream:
        stream.write(actual)
    record = dict(schema=SCHEMA, stage=stage, case_index=index, array_task_id=local,
                  array_id=ticket["job_id"], slurm_job_id=job, approval_sha256=digest(root/"approval.json"),
                  submission_sha256=digest(root/f"submission-{stage}.json"), winner_sha256=parent.PHASE_SHA,
                  portable_sha256=meta["portable_sha256"], bench_sha256=digest(directory/"bench.scs"),
                  settings=meta["diagnostic"], wave=meta["wave"])
    save(directory/"case.json", record)
    source.common.run_classic(directory, record["bench_sha256"],
        dict(format=SCHEMA, case_id=f"ti112_sampler_balance_{stage}_{local}", case_sha256=digest(directory/"case.json"),
             design_source_sha256=digest(MANIFEST)), read(AUTH)["solver_timeout_seconds"], simulator, env,
        max_solver_file_bytes=parent.MAX_FILE)


def evidence(root, stage, local, ticket, approval):
    index = global_index(stage, local)
    directory = root/f"case-{index}"
    need(directory == directory.resolve(strict=True), "Redirected case directory")
    case = read(directory/"case.json")
    status = read(directory/"run_status.json")
    need(ticket["state"] == "accepted" and ticket["stage"] == case["stage"] == stage
         and ticket["root"] == str(root) and ticket["job_id"] == case["array_id"]
         and case["case_index"] == index and case["array_task_id"] == local
         and case["settings"]["case"] == skew_design.case_spec(index)
         and case["schema"] == status["format"] == SCHEMA and str(case["slurm_job_id"]).isdecimal()
         and status["slurm_job_id"] == case["slurm_job_id"]
         and ticket["approval_sha256"] == case["approval_sha256"] == digest(root/"approval.json")
         and case["submission_sha256"] == digest(root/f"submission-{stage}.json")
         and case["portable_sha256"] == approval["portable_sha256"][str(index)]
         and case["winner_sha256"] == parent.PHASE_SHA
         and status["case_sha256"] == digest(directory/"case.json") and status["design_source_sha256"] == digest(MANIFEST)
         and status["input_deck_sha256_before"] == status["input_deck_sha256_after"] == case["bench_sha256"]
         == digest(directory/"bench.scs") and status["spectre_log_sha256"] == digest(directory/"spectre.log")
         and status["status"] == "spectre_completed" and status["exit_code"] == 0, "Sampler case or solver receipt differs")
    return directory, case, status


def sample_secondary_bus(values, wave, diagnostics, scorer, rows):
    """Sample bus and instantaneous source on the same measured secondary edges as the hold/handoff."""
    nodes = set(diagnostics["source_pair"] + diagnostics["bus_pair"])
    grid = scorer.validate_trace_arrays(values, nodes, wave["stop_s"], wave["strobe_s"])
    for row in rows:
        for aperture, edge in zip(("low", "main"), row["measured_edges_s"][1:], strict=True):
            for tag, pair in (("source", diagnostics["source_pair"]), ("bus", diagnostics["bus_pair"])):
                key = tag + "_at_" + aperture
                if edge is None:
                    row[key] = None
                    continue
                pos, neg = (scorer.interpolate(grid, values[node], edge) for node in pair)
                diff, cm = pos - neg, (pos + neg) / 2
                row[key] = dict(diff_V=diff, target_error_lsb=(diff-row["target_diff_V"])/wave["lsb_V"],
                                cm_V=cm, cm_error_mV=1e3*(cm-wave["input_cm_V"]))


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
    score["evaluation_authority"] = SCHEMA
    measures = parent.observe(parsed.values, wave, diagnostics, source.score, old.full_pass(score))
    sample_secondary_bus(parsed.values, wave, diagnostics, source.score, measures["rows"])
    save(directory/"measurements.json", measures)
    phase = dict(schema=SCHEMA, stage=case["stage"], case_index=case["case_index"], array_task_id=case["array_task_id"],
                 job_id=case["slurm_job_id"], array_id=case["array_id"], approval_sha256=case["approval_sha256"],
                 submission_sha256=case["submission_sha256"], portable_sha256=case["portable_sha256"],
                 winner_sha256=parent.PHASE_SHA, transient_sha256=parsed.sha256, scoring=score,
                 stage_case_pass=measures["stage_case_pass"], full_112gs_adc_pass=None,
                 measurements_sha256=digest(directory/"measurements.json"))
    save(directory/"phase_receipt.json", phase)


def checked_output(directory, case, status):
    phase = read(directory/"phase_receipt.json")
    measures = read(directory/"measurements.json")
    fields = ("schema", "stage", "case_index", "array_task_id", "array_id", "approval_sha256",
              "submission_sha256", "portable_sha256", "winner_sha256")
    need(all(phase[k] == case[k] for k in fields), "Sampler phase identity differs")
    need(phase["job_id"] == case["slurm_job_id"] and phase["scoring"]["evaluation_authority"] == SCHEMA
         and phase["transient_sha256"] in {r["sha256"] for r in status["raw_inventory"]}
         and phase["measurements_sha256"] == digest(directory/"measurements.json")
         and measures["case"] == case["settings"]["case"]
         and [r["conversion"] for r in measures["rows"]] == list(range(12))
         and tuple(r["target_code"] for r in measures["rows"]) == parent.TARGETS
         and measures["stage_case_pass"] == phase["stage_case_pass"] == all(measures["checks"].values())
         and phase["full_112gs_adc_pass"] is measures["full_112gs_adc_pass"] is None, "Sampler phase receipt differs")
    return phase, measures


def retirement(directory, status):
    return dict(inventory=status["raw_inventory"], output_sha256={n:digest(directory/n) for n in parent.EVIDENCE})


def retire(directory, case, status):
    checked_output(directory, case, status)
    _, _, campaign, source, _, _ = parent.stack()
    original = status["raw_inventory"]
    proof = directory/"retirement_receipt.json"
    if not proof.exists():
        need(campaign.owned_raw(source.common, directory) == original, "Missing or changed RAW before analysis retirement")
    save(proof, retirement(directory, status))
    remaining = campaign.owned_raw(source.common, directory)
    need(all(r in original for r in remaining), "Changed RAW during retirement")
    campaign.retire_raw(source.common, directory, remaining, proof)
    save(directory/"raw_cleanup_complete.json", dict(retirement_sha256=digest(proof),
                                                     bytes_retired=sum(r["bytes"] for r in original)))


def checked(directory, case, status):
    phase, measures = checked_output(directory, case, status)
    proof = directory/"retirement_receipt.json"
    need(read(proof) == retirement(directory, status) and not (directory/"raw").exists()
         and read(directory/"raw_cleanup_complete.json") == dict(retirement_sha256=digest(proof),
               bytes_retired=sum(r["bytes"] for r in status["raw_inventory"])), "Incomplete grid retirement")
    return phase, measures


"""Bind differential-shunt inputs to measured 794080 controls and its original analyzer."""
from hashlib import sha256
import os
from pathlib import Path
import sys

import shunt_design as design


HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "SHA256SUMS.txt"
AUTH = HERE / "AUTHORIZATION.json"
SCHEMA = "pam4_ti112_diff_shunt_tt_20261129"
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
from rc_case import GRID_AUTH, GRID_MANIFEST, analyze, capture_transients, digest, grid, need, parent, read, save

need(rc.HERE == rc.design.HERE == rc_package and digest(rc.AUTH) == RC_AUTH,
     "794080 control or analyzer is not the pinned predecessor")


def check_index(index):
    need(type(index) is int and 0 <= index < 72, "Unknown differential-shunt case")


def control_pin(spec):
    index = spec["control_case_index"]
    check_index(index)
    control = rc.design.case_spec(index)
    need(spec["control_stage"] == control["stage"] == "A"
         and spec["control_local_index"] == spec["control_global_index"] == index
         and spec["control_hardware_group"] == control["hardware_group"]
         and spec["stimulus"] == control["stimulus"], "Incorrect 794080 case, group or stimulus")
    return read(rc.AUTH)["portable_sha256"][str(index)]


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
         "Physical input, 794080 control, waveform, SAR scorer or probes differ")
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
        dict(format=SCHEMA, case_id=f"ti112_diff_shunt_{index}", case_sha256=digest(directory/"case.json"),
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
         "differential-shunt physical case or solver receipt differs")
    return directory, facts, status

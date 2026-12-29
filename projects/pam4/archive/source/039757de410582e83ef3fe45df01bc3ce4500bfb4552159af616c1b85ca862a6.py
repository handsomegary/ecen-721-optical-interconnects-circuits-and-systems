"""Read-only prerequisite for TGPC. Verify the original 854329 diagnostic files."""
import argparse
import hashlib
import json
from pathlib import Path


JOB, CTRL = "854329", "852260"
SCHEMA = "pam4_ti112_cml_pcross_acct2_tt_20261216"
REPORT = "dab27359138d7971ea9d0b010d34d9c74a0f4be05170a5d38a383c2aa7778f44"
PAIRED = "a37bbb88f591d9976432df958e99c61626c807234df7d610ab973200ef51802b"
APPROVAL = "3a4de6b6ca98faf4ffc686b9dc833c6b2f55eae53014cf629b5ea1b0e4a3ddf7"
SUBMISSION = "93202f0d594b816a8b61ded2e8ea6c57970d61e38f4a1e8618c2220981f73ed9"
MANIFEST = "037c8df01b198d011d5fb4a90a0dad0632f5e398e33876c8f75807e41559ea0d"
AUTH = "cbc5f1725e0cd84328a139effff78bfdd2c5de213298dc0be63ed77dd425b7b5"
CONTROL_REPORT = "3a0cebd9f310b6aac952ceaa1f89038061d552164317d8d400c568b4ff909f5f"
CONTROL_PAIR = "0a2ac5ca90e9e7fb3127663a59ee3d2ff26ca9eb8af9c2f88c6180f2f1a39bec"
# SHA256 of sorted-key JSON [controls, portable_sha256, reference_pins] from AUTH.
INPUTS = "60802b001d4e7987e1c13366fb407b1f1569b6d598dff5d4a9eeb48081aaaf03"
CHECKS = dict(edges_pass=True, source_target_pass=True, handoff_diff_pass=False,
              handoff_cm_pass=True, primary_clock_train=True, original_slice_code_gates=False)
HISTORIES = ("plateau", "alternate", "multilevel")


def require(condition, label):
    if not condition:
        raise ValueError(label)


def pinned(path, expected):
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == expected, f"{path.parent.name}/{path.name} SHA256")
    return json.loads(raw)


def expect(record, **values):
    for key, value in values.items():
        require(type(record[key]) is type(value) and record[key] == value, f"Unexpected {key}")


def verify(root):
    approval = pinned(root / "approval.json", APPROVAL)
    receipt = pinned(root / "submission.json", SUBMISSION)
    report = pinned(root / "study_report.json", REPORT)
    pair = pinned(root / "paired_comparison.json", PAIRED)
    common = dict(stage="A", execution_account="second", manifest_sha256=MANIFEST)
    expect(approval, **common, approved=True, schema=SCHEMA, cases=6, max_concurrent_cpus=6,
           authorization_sha256=AUTH, predecessor_report_sha256=CONTROL_REPORT,
           predecessor_comparison_sha256=CONTROL_PAIR)
    expect(receipt, **common, state="accepted", job_id=JOB, root=approval["root"],
           array="0-5%6", dependency=None, approval_sha256=APPROVAL)
    expect(report, **common, schema=SCHEMA, study_stage="A", status="complete",
           accepted_arrays={"A": JOB}, planned_cases=6, completed_cases=6, dependency=None,
           approval_sha256=APPROVAL, authorization_sha256=AUTH, submission_sha256=SUBMISSION,
           control_report_sha256=CONTROL_REPORT, predecessor_comparison_sha256=CONTROL_PAIR)
    expect(pair, schema=SCHEMA + "_paired", trial_array=JOB, trial_sha256=REPORT,
           trial_mode="PCROSS", control_mode="TGCROSS", reference_mode="TGCROSS",
           reference_array=CTRL, control_case_indices=list(range(6)), control_sha256=CONTROL_REPORT,
           source_comparison_sha256=CONTROL_PAIR, matched_conversions=72, matched_apertures=144,
           fully_comparable_apertures=144, missing_apertures=[])
    for doc in (report, pair):
        expect(doc, execution_account="second", control_array=CTRL, diagnostic_only=True,
               stage_frontend_pass=None, full_112gs_adc_pass=None,
               diagnostic_groups_meeting_original_gates=[], passing_hardware_groups=[])
    require(len(report["hardware_groups"]) == 2, "Group count")
    for group in report["hardware_groups"]:
        expect(group, complete=True, stage_group_pass=False, diagnostic_only=True)
    require(len(report["cases"]) == 6 and len(pair["case_gates"]) == 12, "Case count")
    require(len(pair["slots"]) == 72, "Slot count")
    controls, jobs = {}, set()
    for i, case in enumerate(report["cases"]):
        family, history = i // 3, HISTORIES[i % 3]
        control = controls[str(i)] = {k: case[k] for k in (
            "control_case_index", "control_measurements_sha256", "control_phase_sha256", "control_sha256")}
        portable = approval["portable_sha256"][str(i)]
        reference = pair["reference_portable_sha256"][str(i)]
        expect(case, array_id=JOB, case_index=i, local_index=i, stage_case_pass=False,
               control_case_index=i, control_global_index=i, control_local_index=i,
               execution_account="second", state="measured", diagnostic_only=True,
               portable_sha256=portable, control_sha256=reference, checks=CHECKS)
        expect(case["design"], index=i, group_index=family, stimulus=history, study_mode="PCROSS",
               control_array=CTRL, reference_array=CTRL, reference_sha256=reference)
        require(case["job_id"].isdigit() and case["job_id"] not in jobs, "Element job ID")
        jobs.add(case["job_id"])
        folder = root / f"case-{i}"
        phase = pinned(folder / "phase_receipt.json", case["phase_sha256"])
        measurements = pinned(folder / "measurements.json", case["measurements_sha256"])
        expect(phase, case_index=i, array_task_id=i, array_id=JOB, job_id=case["job_id"],
               approval_sha256=APPROVAL, submission_sha256=SUBMISSION, portable_sha256=portable,
               measurements_sha256=case["measurements_sha256"], stage_case_pass=False,
               full_112gs_adc_pass=None)
        expect(measurements, case=case["design"], checks=CHECKS, stage_case_pass=False,
               full_112gs_adc_pass=None)
        require([row["conversion"] for row in measurements["rows"]] == list(range(12)), "Rows")
        for j, arm in enumerate(("TGCROSS", "PCROSS")):
            data, prefix = (case, "") if j else (control, "control_")
            expect(pair["case_gates"][2*i+j], arm=arm, family=family, history=history,
                   case_index=i, passed=False, original_gates=CHECKS,
                   portable_sha256=portable if j else reference,
                   phase_sha256=data[prefix+"phase_sha256"],
                   measurements_sha256=data[prefix+"measurements_sha256"])
        for n in range(12):
            expect(pair["slots"][12*i+n], join_key=[family, history, n], control_slot=[CTRL, i, n],
                   trial_case_index=i, control_case_index=i, reference_portable_sha256=reference)
    inputs = [controls, approval["portable_sha256"], pair["reference_portable_sha256"]]
    require(hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest() == INPUTS,
            "Original authorized input pins")
    return dict(pcross_evidence_verified=True, array=JOB, control=CTRL, completed_cases=6,
                passed_cases=0, matched_conversions=72, matched_apertures=144,
                fully_comparable_apertures=144, missing_apertures=0, diagnostic_only=True,
                stage_frontend_pass=None, full_112gs_adc_pass=None, report_sha256=REPORT,
                paired_sha256=PAIRED)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, required=True)
    try:
        print(json.dumps(verify(cli.parse_args().root), sort_keys=True))
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        cli.exit(1, f"PCROSS evidence check failed: {exc}\n")

"""Test case binding, the sealed scorer interface, recovery and electrical reporting."""
from contextlib import nullcontext
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import fanout_run as core


class CaseTests(unittest.TestCase):
    def test_lane_is_bound_to_accepted_array_task_and_cpu(self):
        env = dict(SLURM_JOB_ID="402", SLURM_ARRAY_JOB_ID="401", SLURM_ARRAY_TASK_ID="71", SLURM_CPUS_PER_TASK="1")
        with patch.dict(os.environ, env):
            accepted = dict(state="accepted", job_id="401")
            self.assertEqual(core.lane_job(accepted, 71), "402")
            for ticket, index in ((accepted, 0), (dict(accepted, job_id="400"), 71),
                                  (dict(accepted, state="submitting"), 71)):
                with self.subTest(ticket=ticket, index=index), self.assertRaises(ValueError):
                    core.lane_job(ticket, index)
            with patch.dict(os.environ, SLURM_CPUS_PER_TASK="2"), self.assertRaises(ValueError):
                core.lane_job(accepted, 71)

    def test_compiled_case_matches_original_scorer_and_measured_control(self):
        portable, meta = core.design.build(0)
        pin = sha256(portable).hexdigest()
        self.assertEqual(core.case.bound_input(0, pin)[1]["diagnostic"], meta["diagnostic"])
        with self.assertRaises(ValueError):
            core.case.bound_input(0, "0" * 64)
        bad = dict(meta, diagnostic=dict(meta["diagnostic"], control_sha256="0" * 64))
        with patch.object(core.design, "build", return_value=(portable, bad)), self.assertRaises(ValueError):
            core.case.bound_input(0, pin)
        for index in (True, -1, 72):
            with self.subTest(index=index), self.assertRaises(ValueError):
                core.case.check_index(index)

    def test_residuals_are_signed_same_aperture_and_missing_is_retained(self):
        row = dict(primary_hold_at_low={"target_error_lsb":-5}, handoff_at_low={"target_error_lsb":-12},
                   primary_hold_at_main={"target_error_lsb":4}, handoff_at_main={"target_error_lsb":9},
                   odd_handoff_at_low={"target_error_lsb":-2}, odd_handoff_at_main=None)
        self.assertEqual(core.with_handoff_residual(row)["handoff_minus_primary_hold_lsb"], {"low":-7,"main":5})
        self.assertEqual(core.with_handoff_residual(row)["odd_minus_selected_handoff_lsb"], {"low":10, "main":None})
        self.assertNotIn("handoff_minus_primary_hold_lsb", row)
        row["primary_hold_at_main"] = None
        self.assertIsNone(core.with_handoff_residual(row)["handoff_minus_primary_hold_lsb"]["main"])
        row["handoff_at_low"] = {"target_error_lsb":float("nan")}
        with self.assertRaises(ValueError):
            core.with_handoff_residual(row)

    def test_odd_segment_uses_selected_measured_edge_and_original_lsb(self):
        wave = dict(stop_s=2e-10, strobe_s=1e-10, input_cm_V=0.5, lsb_V=0.01)
        values = dict(time=[0, 1e-10, 2e-10], op=[0.5, 0.7, 0.9], on=[0.5]*3,
                      sp=[0.55]*3, sn=[0.45]*3, bp=[0.56]*3, bn=[0.44]*3)
        config = dict(odd_handoff_pair=["op","on"], source_pair=["sp","sn"], bus_pair=["bp","bn"])
        row = dict(target_diff_V=0.1, measured_edges_s=[0, 0.75e-10, None],
                   handoff_at_low={"target_error_lsb":2}, handoff_at_main=None)
        core.case.capture_secondary_nodes([row], values, wave, config, core.parent.stack()[3].score)
        self.assertAlmostEqual(row["odd_handoff_at_low"]["diff_V"], 0.15)
        self.assertAlmostEqual(row["odd_handoff_at_low"]["target_error_lsb"], 5.0)
        self.assertAlmostEqual(row["odd_handoff_at_low"]["cm_error_mV"], 75.0)
        self.assertAlmostEqual(row["source_at_low"]["target_error_lsb"], 0.0)
        self.assertAlmostEqual(row["bus_at_low"]["target_error_lsb"], 2.0)
        self.assertEqual(row["handoff_at_low"], {"target_error_lsb":2})
        self.assertIsNone(row["odd_handoff_at_main"])


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        temp = Path(tempfile.gettempdir()).resolve()
        self.root = temp/("pam4-fanout-core-" + uuid4().hex)
        self.root.mkdir()
        self.assertEqual(self.root.resolve().parent, temp)
        self.addCleanup(shutil.rmtree, self.root)
        self.approval = dict(manifest_sha256="a"*64, authorization_sha256="b"*64)
        (self.root/"approval.json").write_text(json.dumps(self.approval), encoding="ascii")
        self.ticket = dict(job_id="101", approval_sha256=core.digest(self.root/"approval.json"))
        self.enterContext(patch.object(core, "verify_approval", return_value=self.approval))
        self.enterContext(patch.object(core.queue, "checked_receipt", return_value=self.ticket))
        self.enterContext(patch.object(core.parent, "case_lock", return_value=nullcontext()))

    def test_report_groups_have_three_histories_and_pending_pass_is_null(self):
        d = core.report(self.root)
        self.assertEqual((d["planned_cases"], d["completed_cases"], len(d["hardware_groups"])), (72, 0, 24))
        for i, group in enumerate(d["hardware_groups"]):
            self.assertEqual(group["histories"], dict(zip(("plateau","alternate","multilevel"), range(3*i, 3*i+3))))
            self.assertIsNone(group["stage_group_pass"])
        self.assertEqual(d["status"], "in_progress")
        self.assertIsNone(d["stage_frontend_pass"])
        self.assertIsNone(d["full_112gs_adc_pass"])
        self.assertEqual(len({row["control_global_index"] for row in d["cases"]}), 72)
        controls = core.read(core.grid.case.AUTH)["portable_sha256"]
        for row in d["cases"]:
            index = core.grid.case.global_index(row["control_stage"], row["control_local_index"])
            self.assertEqual((row["control_global_index"], row["control_sha256"]), (index, controls[str(index)]))

    def test_missing_solver_run_cannot_start_in_recover(self):
        with patch.object(core.case, "execute") as execute, self.assertRaises(ValueError):
            core.run(self.root, 0, recover=True)
        execute.assert_not_called()

    def test_recovery_after_phase_receipt_preserves_analysis_and_solver(self):
        directory = self.root/"case-1"
        directory.mkdir()
        (directory/"phase_receipt.json").write_text("{}", encoding="ascii")
        facts, status = {}, {}
        self.enterContext(patch.object(core.case, "evidence", return_value=(directory, facts, status)))
        with patch.object(core.case, "execute") as execute, patch.object(core.case, "analyze") as analyze, \
                patch.object(core.grid.case, "retire") as retire, patch.object(core.grid.case, "checked",
                    return_value=({"array_id":"101", "stage_case_pass":False}, {})):
            result = core.run(self.root, 1, recover=True)
            self.assertFalse(result["stage_case_pass"])
            execute.assert_not_called()
            analyze.assert_not_called()
            retire.assert_called_once_with(directory, facts, status)
            (directory/"raw_cleanup_complete.json").touch()
            core.run(self.root, 1, recover=True)
            self.assertEqual(retire.call_count, 1)

    def test_unreceipted_completed_case_is_not_counted(self):
        directory = self.root/"case-1"
        directory.mkdir()
        (directory/"raw_cleanup_complete.json").touch()
        with self.assertRaisesRegex(ValueError, "without accepted submission"):
            core.report(self.root)

    def test_serialized_measurements_keep_original_slice_and_group_result(self):
        (self.root/"submission.json").write_text("{}", encoding="ascii")
        for i in range(3):
            directory = self.root/f"case-{i}"
            directory.mkdir()
            for name in ("raw_cleanup_complete.json", "retirement_receipt.json", "phase_receipt.json"):
                (directory/name).write_text("{}", encoding="ascii")

        def evidence(root, index, ticket, approval):
            return root/f"case-{index}", {"settings":{"control_sha256":"control"}}, {}

        def checked(directory, facts, status):
            passed = directory.name != "case-2"
            phase = dict(stage_case_pass=passed, array_id="101", job_id="102", portable_sha256="trial",
                         measurements_sha256="measured", scoring={"counts":{"resolved_raw_trials":78},
                         "gate":{"passed":passed}, "codes":[{"comparator_code":None}]})
            rows = [dict(conversion=i, **{point:{"target_error_lsb":float(i), "cm_error_mV":0}
                                          for point in core.POINTS}) for i in range(12)]
            return phase, dict(rows=rows, checks={"handoff_diff_pass":passed}, clock_train={"measured_count":763})

        with patch.object(core.case, "evidence", side_effect=evidence), patch.object(core.grid.case, "checked",
                side_effect=checked):
            report = core.report(self.root)
        self.assertEqual(report["completed_cases"], 3)
        self.assertFalse(report["hardware_groups"][0]["stage_group_pass"])
        self.assertEqual(report["cases"][2]["rows"][1]["handoff_minus_primary_hold_lsb"], {"low":0.0,"main":0.0})
        self.assertEqual(report["cases"][2]["slice_counts"]["resolved_raw_trials"], 78)
        self.assertEqual(report["cases"][2]["codes"], [{"comparator_code":None}])

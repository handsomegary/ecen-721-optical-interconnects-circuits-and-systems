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

import dummy_run as core


class CaseTests(unittest.TestCase):
    def test_lane_is_bound_to_accepted_array_task_and_cpu(self):
        env = dict(SLURM_JOB_ID="402", SLURM_ARRAY_JOB_ID="401", SLURM_ARRAY_TASK_ID="71", SLURM_CPUS_PER_TASK="1")
        with patch.dict(os.environ, env):
            accepted = dict(state="accepted", job_id="401")
            self.assertEqual(core.drive.lane_job(accepted, 71), "402")
            for ticket, index in ((accepted, 0), (dict(accepted, job_id="400"), 71),
                                  (dict(accepted, state="submitting"), 71)):
                with self.subTest(ticket=ticket, index=index), self.assertRaises(ValueError):
                    core.drive.lane_job(ticket, index)
            with patch.dict(os.environ, SLURM_CPUS_PER_TASK="2"), self.assertRaises(ValueError):
                core.drive.lane_job(accepted, 71)

    def test_compiled_case_matches_original_scorer_and_793925_control(self):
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
                   primary_hold_at_main={"target_error_lsb":4}, handoff_at_main={"target_error_lsb":9})
        self.assertEqual(core.drive.with_handoff_residual(row)["handoff_minus_primary_hold_lsb"], {"low":-7,"main":5})
        self.assertNotIn("handoff_minus_primary_hold_lsb", row)
        row["primary_hold_at_main"] = None
        self.assertIsNone(core.drive.with_handoff_residual(row)["handoff_minus_primary_hold_lsb"]["main"])
        row["handoff_at_low"] = {"target_error_lsb":float("nan")}
        with self.assertRaises(ValueError):
            core.drive.with_handoff_residual(row)


class PrimaryWindowTests(unittest.TestCase):
    def setUp(self):
        self.scorer = core.parent.stack()[3].score
        times = [i*1e-12 for i in range(40)]
        self.values = {"time":times}
        self.settings = {k: [n+"p", n+"n"] for k,n in
            (("source_pair","src"), ("bus_pair","bus"), ("primary_hold_pair","hold"))}
        for j, (p, n) in enumerate(self.settings.values(), start=1):
            self.values[p] = [0.4 + j*i*0.001 for i in range(40)]
            self.values[n] = [0.4 for i in range(40)]
        self.wave = dict(stop_s=times[-1], strobe_s=1e-12, lsb_V=0.001)

    def capture(self, edge, wave=None):
        row = dict(target_diff_V=0.002, measured_edges_s=[edge,None,None])
        core.case.sample_primary_window(self.values, self.wave if wave is None else wave,
                                        self.settings, self.scorer, [row])
        return row["primary_track_window"]

    def test_fractional_measured_midpoint_and_actual_trace_sampling(self):
        window = self.capture(5.25e-12)
        self.assertEqual(window["strobe_s"], 1e-12)
        self.assertEqual(window["measured_edge_s"], 5.25e-12)
        self.assertEqual([s["offset_ps"] for s in window["samples"]], [-3, -1.5, -.5, 0, .5, 1.5, 3])
        for s in window["samples"]:
            t_ps = 5.25 + s["offset_ps"]
            self.assertAlmostEqual(s["time_s"]*1e12, t_ps)
            left,right = s["trace_bracket_s"]
            self.assertLess(left,s["time_s"])
            self.assertGreater(right,s["time_s"])
            self.assertAlmostEqual((right-left)*1e12,1)
            self.assertAlmostEqual(s["source_target_lsb"], t_ps-2)
            self.assertAlmostEqual(s["bus_target_lsb"], 2*t_ps-2)
            self.assertAlmostEqual(s["hold_target_lsb"], 3*t_ps-2)
            self.assertAlmostEqual(s["hold_minus_bus_lsb"], t_ps)
            self.assertAlmostEqual(s["hold_cm_V"], 0.4 + .0015*t_ps)

    def test_primary_matches_793925_and_late_events_follow_measured_edge(self):
        for edge in (5.25e-12, 12e-12, 32.25e-12, None):
            with self.subTest(edge=edge):
                row = dict(target_diff_V=0.002, measured_edges_s=[edge,None,None])
                control = dict(row)
                core.case.primary.case.sample_primary_window(self.values, self.wave, self.settings, self.scorer, [control])
                core.case.sample_primary_window(self.values, self.wave, self.settings, self.scorer, [row])
                self.assertEqual(row["primary_track_window"], control["primary_track_window"])
                window = row["post_master_window"]
                self.assertEqual(window["measured_edge_s"], edge)
                self.assertEqual(window["strobe_s"], self.wave["strobe_s"])
                self.assertEqual([x["offset_ps"] for x in window["samples"]], [8,12,14.5,17,27])
                for sample in window["samples"]:
                    ts = None if edge is None else edge + sample["offset_ps"] * 1e-12
                    self.assertEqual(ts, sample["time_s"])
                    if ts is None or ts > self.values["time"][-1]:
                        self.assertIsNone(sample["trace_bracket_s"])
                        self.assertTrue(all(sample[k] is None for k in core.case.VALUE_FIELDS))
                    else:
                        lo, hi = sample["trace_bracket_s"]
                        self.assertLessEqual(lo,ts)
                        self.assertLessEqual(ts,hi)
                        self.assertAlmostEqual(sample["bus_target_lsb"], 2*ts*1e12-2)
                        self.assertAlmostEqual(sample["hold_minus_bus_lsb"], ts*1e12)
                        self.assertAlmostEqual(sample["hold_cm_V"], 0.4+.0015*ts*1e12)

    def test_missing_edge_or_invalid_support_preserves_unknowns(self):
        window = self.capture(None)
        for s in window["samples"]:
            self.assertIsNone(s["time_s"])
            self.assertIsNone(s["trace_bracket_s"])
            self.assertTrue(all(s[k] is None for k in core.case.VALUE_FIELDS))
        samples = self.capture(1e-12)["samples"]
        self.assertLess(samples[0]["time_s"],0)
        self.assertIsNone(samples[0]["hold_diff_V"])
        self.assertEqual(samples[3]["trace_bracket_s"], [1e-12,1e-12])
        with self.assertRaises(ValueError):
            self.capture(float("nan"))
        with self.assertRaises(ValueError):
            self.capture(1e-12, dict(self.wave, lsb_V=0))
        self.values["busn"][9] = float("nan")
        with self.assertRaises(ValueError):
            self.capture(5e-12)


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        temp = Path(tempfile.gettempdir()).resolve()
        self.root = temp/("pam4-dummy-core-" + uuid4().hex)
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
                patch.object(core.sampler.case, "retire") as retire, patch.object(core.sampler.case, "checked",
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
                                          for point in core.sampler.POINTS}) for i in range(12)]
            return phase, dict(rows=rows, checks={"handoff_diff_pass":passed}, clock_train={"measured_count":763})

        with patch.object(core.case, "evidence", side_effect=evidence), patch.object(core.sampler.case, "checked",
                side_effect=checked):
            report = core.report(self.root)
        self.assertEqual(report["completed_cases"], 3)
        self.assertFalse(report["hardware_groups"][0]["stage_group_pass"])
        self.assertEqual(report["cases"][2]["rows"][1]["handoff_minus_primary_hold_lsb"], {"low":0.0,"main":0.0})
        self.assertEqual(report["cases"][2]["slice_counts"]["resolved_raw_trials"], 78)
        self.assertEqual(report["cases"][2]["codes"], [{"comparator_code":None}])

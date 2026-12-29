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

import acquisition_run as core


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
        for field in ("aperture_s", "track_close_s", "source_targets_V"):
            altered = dict(meta["diagnostic"])
            altered[field] = [n + 1e-12 for n in altered[field]]
            with self.subTest(field=field), patch.object(core.design, "build", return_value=(portable, dict(meta, diagnostic=altered))):
                with self.assertRaisesRegex(ValueError, "Changed nominal aperture"):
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


class PrimaryCommandTests(unittest.TestCase):
    def test_commanded_clock_uses_measured_trace_and_retains_absolute_gate(self):
        ui, nominal, strobe = 1/112e9, 38e-12, .25e-12
        times = [i*strobe for i in range(4001)]
        names = [f"clock{i}" for i in range(8)]
        centers = [nominal, nominal+64*ui]
        settings = dict(aperture_s=centers, slot_s=ui, bank_period_s=8*ui, master_clock_nodes=names,
                        master_clock_node=names[0])
        wave = dict(period_s=64*ui, vdd_V=.9, strobe_s=strobe)
        for shift, slew in ((-2, 1), (.375, 1), (2, 1), (0, .5), (0, 2), (0, 4)):
            with self.subTest(shift=shift, slew=slew):
                values = {"time": times}
                settings["case"] = dict(primary_phase_shift_ps=shift, primary_turnoff_slew_ps=slew)
                for i, name in enumerate(names):
                    center = nominal + i*ui + shift*1e-12
                    relative = [((t-center+4*ui) % (8*ui))-4*ui for t in times]
                    values[name] = [0.9 * min(1.0, max(0.0, 0.5-dt/(slew*1e-12))) for dt in relative]
                train = core.parent.primary_sequence(values, settings, wave)
                measures = dict(clock_train=train, rows=[dict(intended_edges_s=[t]) for t in centers])
                core.case.measure_command(values, wave, settings, measures)
                self.assertTrue(measures["command_clock_train"]["actual_clock_train_pass"])
                self.assertEqual(measures["clock_train"]["actual_clock_train_pass"], abs(shift) <= .5)
                self.assertEqual(settings["aperture_s"], centers)
                for row, expected in zip(measures["rows"], centers, strict=True):
                    observed = row["primary_command"]
                    self.assertEqual(observed["nominal_master_s"], expected)
                    self.assertAlmostEqual(observed["measured_minus_nominal_ps"], shift, delta=.03)
                    self.assertAlmostEqual(observed["measured_minus_command_ps"], 0, delta=.03)
                    self.assertAlmostEqual(observed["expected_90_10_ps"], .8*slew)
                    self.assertAlmostEqual(observed["measured_90_10_ps"], .8*slew, delta=2*strobe*1e12)
                    for crossing in observed["falling_crossings"].values():
                        a, b = crossing["trace_bracket_s"]
                        self.assertLessEqual(a, crossing["time_s"])
                        self.assertLessEqual(crossing["time_s"], b)
                        self.assertAlmostEqual((b-a)*1e12, strobe*1e12)
                    self.assertEqual(observed["falling_crossings"]["50pct"]["time_s"], observed["measured_master_s"])
                    row["measured_edges_s"] = [observed["measured_master_s"]]
                    row["primary_track_window"] = dict(measured_edge_s=row["measured_edges_s"][0],
                        samples=[dict(offset_ps=n) for n in core.case.primary.case.OFFSETS_PS])
                core.case.verify_command_output(measures, settings, wave)
                measures["rows"][1]["primary_command"]["measured_90_10_ps"] = -1
                with self.assertRaisesRegex(ValueError, "readback differs"):
                    core.case.verify_command_output(measures, settings, wave)

    def test_absent_or_ambiguous_crossing_is_unknown(self):
        times = [i*1e-12 for i in range(9)]
        for levels in ([1]*9, [1, 1, 1, 0, 1, 0, 0, 0, 0]):
            self.assertEqual(core.case.crossing(times, levels, 4e-12, .5), (None, None))
        cases = {"case": {"primary_phase_shift_ps": 0, "primary_turnoff_slew_ps": 1},
                 "master_clock_node": "clock", "aperture_s": [4e-12]}
        measures = dict(rows=[dict(intended_edges_s=[4e-12])], clock_train={})
        core.case.measure_command(dict(time=times, clock=[1]*9), dict(vdd_V=1, strobe_s=1e-12), cases, measures)
        row = measures["rows"][0]["primary_command"]
        for key in ("measured_master_s", "measured_minus_command_ps", "measured_90_10_ps",
                    "measured_minus_expected_90_10_ps"):
            self.assertIsNone(row[key])
        self.assertTrue(all(e == dict(time_s=None, trace_bracket_s=None) for e in row["falling_crossings"].values()))


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        temp = Path(tempfile.gettempdir()).resolve()
        self.root = temp/("pam4-acquisition-core-" + uuid4().hex)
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
        self.assertEqual(d["experiment_stage"], core.case.EXPERIMENT_STAGE)
        for group in d["hardware_groups"]:
            index = group["histories"]["plateau"]
            self.assertIs(group["timing_eligible"], abs(core.design.case_spec(index)["primary_phase_shift_ps"]) <= .5)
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
        (directory/"measurements.json").write_text("{}", encoding="ascii")
        self.enterContext(patch.object(core.case, "verify_command_output"))
        facts, status = {"settings": {}, "wave": {}}, {}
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
            return phase, dict(rows=rows, checks={"handoff_diff_pass":passed}, clock_train={"measured_count":763},
                               command_clock_train={"measured_count":763})

        with patch.object(core.case, "evidence", side_effect=evidence), patch.object(core.sampler.case, "checked",
                side_effect=checked):
            report = core.report(self.root)
        self.assertEqual(report["completed_cases"], 3)
        self.assertFalse(report["hardware_groups"][0]["stage_group_pass"])
        self.assertEqual(report["cases"][2]["rows"][1]["handoff_minus_primary_hold_lsb"], {"low":0.0,"main":0.0})
        self.assertEqual(report["cases"][2]["slice_counts"]["resolved_raw_trials"], 78)
        self.assertEqual(report["cases"][2]["codes"], [{"comparator_code":None}])

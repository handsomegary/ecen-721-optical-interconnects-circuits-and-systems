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

import iso_run as core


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
                   primary_hold_at_main={"target_error_lsb":4}, handoff_at_main={"target_error_lsb":9})
        self.assertEqual(core.with_handoff_residual(row)["handoff_minus_primary_hold_lsb"], {"low":-7,"main":5})
        self.assertNotIn("handoff_minus_primary_hold_lsb", row)
        row["primary_hold_at_main"] = None
        self.assertIsNone(core.with_handoff_residual(row)["handoff_minus_primary_hold_lsb"]["main"])
        row["handoff_at_low"] = {"target_error_lsb":float("nan")}
        with self.assertRaises(ValueError):
            core.with_handoff_residual(row)

    def transient_fixture(self, edges):
        times = [i * 1e-12 for i in range(6)]
        values = dict(time=times, g=[0.5]*6, op=[0.5,0.6,1.1,0.7,0.3,0.2],
                      hp=[0.5,0.6,0.6,0.6,0.5,0.5], bp=[0.625]*6, sp=[1.0]*6)
        wave = dict(stop_s=times[-1], strobe_s=1e-12, input_cm_V=0.5, lsb_V=0.1)
        pairs = {label + "_pair":[p,"g"] for label,p in (("source","sp"),("bus","bp"),("primary_hold","hp"),("handoff","op"))}
        row = dict(target_diff_V=0.1, measured_edges_s=edges)
        core.case.capture_transients([row], values, wave, pairs, core.parent.stack()[3].score)
        return row

    def test_extrema_include_sampled_interior_and_interpolated_edges(self):
        row = self.transient_fixture([0.5e-12, 2.5e-12, 4e-12])
        early, late = row["rc_transient"]["master_to_low"], row["rc_transient"]["low_to_main"]
        self.assertEqual((early["sample_count"], late["sample_count"]), (4, 3))
        self.assertAlmostEqual(early["handoff_min_lsb"], -0.5)
        self.assertAlmostEqual(early["handoff_max_lsb"], 5.0)
        self.assertEqual(early["handoff_max_time_s"], 2e-12)
        self.assertAlmostEqual(early["handoff_peak_to_peak_lsb"], 5.5)
        self.assertAlmostEqual(early["peak_abs_handoff_minus_hold_lsb"], 5.0)
        self.assertAlmostEqual(early["signed_handoff_minus_hold_at_peak_lsb"], 5.0)
        self.assertEqual(early["peak_abs_handoff_minus_hold_time_s"], 2e-12)
        self.assertEqual(early["end"], late["start"])
        self.assertAlmostEqual(late["start"]["handoff_target_error_lsb"], 3.0)
        self.assertAlmostEqual(late["handoff_min_lsb"], -3.0)
        self.assertAlmostEqual(late["end"]["bus_target_error_lsb"], 0.25)
        self.assertAlmostEqual(row["bus_at_main"]["target_error_lsb"], 0.25)
        self.assertAlmostEqual(row["source_at_main"]["target_error_lsb"], 4.0)

    def test_invalid_intervals_are_unknown_without_dropping_valid_interval(self):
        for start in (None, -1e-12, 3.1e-12, 3e-12, float("nan")):
            row = self.transient_fixture([start, 3e-12, 4e-12])
            self.assertIsNone(row["rc_transient"]["master_to_low"])
            self.assertIsNotNone(row["rc_transient"]["low_to_main"])
        row = self.transient_fixture([1e-12, None, 4e-12])
        self.assertIsNone(row["rc_transient"]["master_to_low"])
        self.assertIsNone(row["rc_transient"]["low_to_main"])
        self.assertIsNone(row["bus_at_low"])
        self.assertIsNotNone(row["bus_at_main"])

    def gate_fixture(self, fixed_cm, edges, *, invert=False, cm_offset=0):
        times = [i * 1e-12 for i in range(5)]
        diffs = [-0.25, -0.125, 0, 0.125, 0.25]
        common = [0.5, 0.55, 0.6, 0.65, 0.7]
        p, n = [], []
        for diff, cm in zip(diffs, common):
            cm = (cm if fixed_cm is None else fixed_cm) + cm_offset
            sign = -1 if invert else 1
            p.append(cm + sign * diff / 2)
            n.append(cm - sign * diff / 2)
        row = dict(conversion=2, measured_edges_s=edges, target_diff_V=0.125)
        for edge, at in zip(core.case.EDGES, edges):
            hold = None
            if at is not None and times[0] <= at <= times[-1]:
                sample = at / 1e-12
                hold = dict(diff_V=(sample - 2) * 0.125, cm_V=0.5 + sample * 0.05)
            row["primary_hold_at_" + edge] = hold
        wave = dict(stop_s=times[-1], strobe_s=1e-12, input_cm_V=0.625, lsb_V=0.125)
        settings = dict(cml_input_pair=["gp", "gn"], case=dict(cml_input_cm_V=fixed_cm))
        core.case.capture_gate_inputs([row], dict(time=times, gp=p, gn=n), wave, settings, core.parent.stack()[3].score)
        return row

    def test_gate_readback_records_both_polarities_at_measured_interpolated_edges(self):
        for fixed_cm in (None, 0.625, 0.815):
            with self.subTest(fixed_cm=fixed_cm):
                row = self.gate_fixture(fixed_cm, [0.5e-12, 2e-12, 3.5e-12])
                self.assertEqual(row["cml_input_law_at_edge"], dict(master=True, low=True, main=True))
                for edge, diff, follow_cm in (("master", -0.1875, 0.525), ("low", 0, 0.6), ("main", 0.1875, 0.675)):
                    point = row["cml_input_at_" + edge]
                    cm = follow_cm if fixed_cm is None else fixed_cm
                    self.assertAlmostEqual(point["diff_V"], diff)
                    self.assertAlmostEqual(point["target_error_lsb"], (diff-0.125)/0.125)
                    self.assertAlmostEqual(point["cm_V"], cm)
                    self.assertAlmostEqual(point["cm_error_mV"], 1000*(cm-0.625))

    def test_gate_readback_distinguishes_missing_edge_input_reversal_and_cm_violation(self):
        missing = self.gate_fixture(None, [None, 6e-12, 2e-12])
        self.assertEqual(missing["cml_input_law_at_edge"], dict(master=None, low=None, main=True))
        self.assertIsNone(missing["cml_input_at_master"])
        self.assertIsNone(missing["cml_input_at_low"])
        self.assertIsNotNone(missing["cml_input_at_main"])
        reversed_pair = self.gate_fixture(0.815, [0.5e-12, 2e-12, 3.5e-12], invert=True)
        self.assertEqual(reversed_pair["cml_input_law_at_edge"], dict(master=False, low=True, main=False))
        for offset, valid in ((0.5e-6, True), (2e-6, False)):
            row = self.gate_fixture(None, [0, 2e-12, 4e-12], cm_offset=offset)
            self.assertEqual(row["cml_input_law_at_edge"], dict.fromkeys(core.case.EDGES, valid))
        for row in (missing, reversed_pair):
            with patch.object(core.case, "read", return_value={"rows": [row]}):
                if row is missing:
                    core.case.verify_gate_readback(Path("."))
                else:
                    with self.assertRaisesRegex(ValueError, "conversion 2, master"):
                        core.case.verify_gate_readback(Path("."))


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        temp = Path(tempfile.gettempdir()).resolve()
        self.root = temp/("pam4-cml-input-iso-core-" + uuid4().hex)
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
        self.assertTrue(d["diagnostic_only"])
        self.assertEqual(d["passing_hardware_groups"], [])
        self.assertEqual(d["diagnostic_groups_meeting_original_gates"], [])
        self.assertIsNone(d["stage_frontend_pass"])
        self.assertIsNone(d["full_112gs_adc_pass"])
        controls = core.read(core.case.rc.AUTH)["portable_sha256"]
        for row in d["cases"]:
            index = row["control_local_index"]
            spec = core.case.rc.design.case_spec(index)
            self.assertEqual(row["control_stage"], "A")
            self.assertEqual(row["design"]["control_hardware_group"], spec["hardware_group"])
            self.assertEqual(row["design"]["stimulus"], spec["stimulus"])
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
                patch.object(core.case, "verify_gate_readback") as verify_gates, \
                patch.object(core.grid.case, "retire") as retire, patch.object(core.grid.case, "checked",
                    return_value=({"array_id":"101", "stage_case_pass":False}, {})):
            result = core.run(self.root, 1, recover=True)
            self.assertFalse(result["stage_case_pass"])
            execute.assert_not_called()
            analyze.assert_not_called()
            verify_gates.assert_called_once_with(directory)
            retire.assert_called_once_with(directory, facts, status)
            (directory/"raw_cleanup_complete.json").touch()
            core.run(self.root, 1, recover=True)
            self.assertEqual(retire.call_count, 1)

    def test_gate_law_mismatch_preserves_raw_on_recovery(self):
        directory = self.root/"case-1"
        directory.mkdir()
        (directory/"phase_receipt.json").write_text("{}", encoding="ascii")
        row = CaseTests().gate_fixture(0.815, [0, 2e-12, 4e-12], invert=True)
        (directory/"measurements.json").write_text(json.dumps({"rows": [row]}), encoding="ascii")
        with patch.object(core.case, "evidence", return_value=(directory, {}, {})), \
                patch.object(core.grid.case, "retire") as retire, self.assertRaisesRegex(ValueError, "CML input law"):
            core.run(self.root, 1, recover=True)
        retire.assert_not_called()

    def test_unreceipted_completed_case_is_not_counted(self):
        directory = self.root/"case-1"
        directory.mkdir()
        (directory/"raw_cleanup_complete.json").touch()
        with self.assertRaisesRegex(ValueError, "without accepted submission"):
            core.report(self.root)

    def test_serialized_measurements_keep_original_slice_and_group_result(self):
        (self.root/"submission.json").write_text("{}", encoding="ascii")
        for i in range(72):
            directory = self.root/f"case-{i}"
            directory.mkdir()
            for name in ("raw_cleanup_complete.json", "retirement_receipt.json", "phase_receipt.json"):
                (directory/name).write_text("{}", encoding="ascii")

        def evidence(root, index, ticket, approval):
            return root/f"case-{index}", {"settings":{"control_sha256":"control"}}, {}

        def checked(directory, facts, status):
            passed = directory.name != "case-5"
            phase = dict(stage_case_pass=passed, array_id="101", job_id="102", portable_sha256="trial",
                         measurements_sha256="measured", scoring={"counts":{"resolved_raw_trials":78},
                         "gate":{"passed":passed}, "codes":[{"comparator_code":None}]})
            rows = [dict(conversion=i, **{point:{"target_error_lsb":float(i), "cm_error_mV":0}
                                          for point in core.POINTS}) for i in range(12)]
            return phase, dict(rows=rows, checks={"handoff_diff_pass":passed}, clock_train={"measured_count":763})

        with patch.object(core.case, "evidence", side_effect=evidence), patch.object(core.grid.case, "checked",
                side_effect=checked):
            report = core.report(self.root)
        self.assertEqual(report["completed_cases"], 72)
        self.assertEqual(report["status"], "complete")
        self.assertTrue(report["hardware_groups"][0]["stage_group_pass"])
        self.assertFalse(report["hardware_groups"][1]["stage_group_pass"])
        groups = report["hardware_groups"]
        self.assertEqual(report["diagnostic_groups_meeting_original_gates"],
                         [g["hardware_group"] for i, g in enumerate(groups) if i != 1])
        self.assertTrue(all(g["diagnostic_only"] for g in groups))
        self.assertTrue(all(c["diagnostic_only"] for c in report["cases"]))
        self.assertEqual(report["passing_hardware_groups"], [])
        self.assertIsNone(report["stage_frontend_pass"])
        self.assertIsNone(report["full_112gs_adc_pass"])
        self.assertEqual(report["cases"][2]["rows"][1]["handoff_minus_primary_hold_lsb"], {"low":0.0,"main":0.0})
        self.assertEqual(report["cases"][2]["slice_counts"]["resolved_raw_trials"], 78)
        self.assertEqual(report["cases"][2]["codes"], [{"comparator_code":None}])


if __name__ == "__main__":
    unittest.main()

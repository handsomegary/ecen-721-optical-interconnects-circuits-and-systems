"""Test case binding, the sealed scorer interface, recovery and electrical reporting."""
from contextlib import nullcontext
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import study_run as core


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

    def path_fixture(self, *, edges=(0.5e-12, 2e-12, None), bad_unity=False, gap=False):
        scorer = core.parent.stack()[3].score
        times = [j*1e-12 for j in (0, 1, 2, 4 if gap else 3, 5 if gap else 4)]
        wave = dict(stop_s=times[-1], strobe_s=1e-12, input_cm_V=0.5, lsb_V=0.1)
        settings = dict(active_bank=0, active_branch=0, study_stage=core.case.STAGE,
                        study_account=core.case.ACCOUNT, case={"output_resistance_ratio":0},
                        primary_hold_pair=["ti_h1p0","ti_h1n0"], handoff_pair=["inp","inn"],
                        cml_output_pair=["ti_xfer_p0","ti_xfer_n0"] if core.case.STAGE == "A" else ["inp","inn"],
                        secondary_main_pair=["mp","mn"], secondary_low_pair=["lp","ln"])
        values = dict(time=times)
        for name, base, slope in (("inp", 0.6, 0.1), ("inn", 0.45, 0), ("ti_h1p0",0.7,0.1), ("ti_h1n0",0.45,0),
                                  ("lp",0.55,0.1), ("ln",0.45,0), ("mp",0.5,0.1), ("mn",0.45,0),
                                  ("ti_xfer_p0",0.65 if bad_unity else 0.6,0.1), ("ti_xfer_n0",0.45,0)):
            values[name] = [base + slope*j for j in range(len(times))]
        row = dict(target_diff_V=0.2, measured_edges_s=list(edges))
        core.case.capture_sample_path([row], values, wave, settings, scorer)
        for edge, at in zip(core.case.EDGES, edges):
            for name, label in (("hold","primary_hold"), ("handoff","handoff")):
                if name == "handoff" and edge == "master":
                    continue
                row[label + "_at_" + edge] = None
                if at is not None:
                    p, n = [scorer.interpolate(times, values[k], at) for k in settings[label+"_pair"]]
                    row[label + "_at_" + edge] = dict(diff_V=p-n, cm_V=(p+n)/2,
                        cm_error_mV=1000*((p+n)/2-wave["input_cm_V"]), target_error_lsb=(p-n-0.2)/wave["lsb_V"])
        return row, dict(wave=wave, settings=settings)

    def test_all_node_pairs_and_common_mode_use_same_bracket(self):
        row, facts = self.path_fixture()
        core.case.verify_sample_path([row], facts)
        master = row["sample_path"]["master"]
        self.assertEqual(master["trace_bracket_s"], [0,1e-12])
        self.assertEqual(row["sample_path"]["low"]["trace_bracket_s"], [2e-12,2e-12])
        self.assertAlmostEqual(master["nodes"]["handoff"]["positive_V"], 0.65)
        self.assertAlmostEqual(master["nodes"]["handoff"]["cm_V"], 0.55)
        self.assertAlmostEqual(master["residual_lsb"]["cml_minus_hold"], -1)
        self.assertAlmostEqual(master["residual_lsb"]["handoff_minus_cml"], 0)
        self.assertAlmostEqual(master["residual_lsb"]["low_minus_handoff"], -0.5)
        self.assertAlmostEqual(master["residual_lsb"]["main_minus_handoff"], -1)
        self.assertAlmostEqual(master["residual_cm_mV"]["low_minus_handoff"], -25)
        self.assertTrue(master["unity_readback"])
        missing = row["sample_path"]["main"]
        self.assertIsNone(missing["trace_bracket_s"])
        self.assertIsNone(missing["unity_readback"])
        self.assertTrue(all(x is None for x in missing["nodes"].values()))

    def test_reject_changed_evidence_guard_grid_and_direct_readback(self):
        row, facts = self.path_fixture()
        for key in ("residual_lsb", "residual_cm_mV"):
            changed = deepcopy(row)
            changed["sample_path"]["master"][key]["cml_minus_hold"] += 1
            with self.assertRaises(ValueError):
                core.case.verify_sample_path([changed], facts)
        row["sample_path"]["low"]["nodes"]["secondary_main"]["bracket_voltage"]["positive_V"][1] += 0.1
        with self.assertRaisesRegex(ValueError, "samples"):
            core.case.verify_sample_path([row], facts)
        with self.assertRaisesRegex(ValueError, "bracket"):
            self.path_fixture(gap=True, edges=(0.5e-12,2.5e-12,None))
        with self.assertRaisesRegex(ValueError, "outside"):
            self.path_fixture(edges=(-1e-12,2e-12,None))
        if core.case.STAGE == "A":
            with self.assertRaisesRegex(ValueError, "readback"):
                self.path_fixture(bad_unity=True)

    def test_finite_output_resistance_allows_actual_drop_only_in_diagnostic(self):
        row, facts = self.path_fixture()
        at = row["sample_path"]["master"]
        samples = {key:deepcopy(node["bracket_voltage"]) for key,node in at["nodes"].items()}
        samples["cml_output"]["positive_V"] = [v + 0.02 for v in samples["cml_output"]["positive_V"]]
        settings = dict(facts["settings"], case=dict(output_resistance_ratio=0.5))
        args = at["time_s"], at["trace_bracket_s"], samples, facts["wave"], settings, row["target_diff_V"]
        if core.case.STAGE == "A":
            measured = core.case.sample_record(*args)
            self.assertIsNone(measured["unity_readback"])
            self.assertAlmostEqual(measured["residual_lsb"]["handoff_minus_cml"], -0.2)
        else:
            with self.assertRaisesRegex(ValueError, "readback"):
                core.case.sample_record(*args)


    def test_secondary_opening_measurement_rejects_wrong_or_missing_pulse(self):
        wave=dict(period_s=570e-12,strobe_s=0.25e-12)
        times = [i*wave["strobe_s"] for i in range(40)]
        settings=dict(track_clock_node="track",low_track_clock_node="lowtrack",
                      secondary_main_open_s=4e-12,secondary_low_open_s=4e-12)
        volts=[max(0.,min(.9,.45+(t-4e-12)/1e-12*.9)) for t in times]
        values=dict(time=times,track=volts,lowtrack=volts)
        sample=core.case.opening_capture(values,wave,settings,0)
        self.assertAlmostEqual(sample["main"]["error_ps"],0)
        with self.assertRaises(ValueError):
            core.case.opening_capture(dict(values,track=[.9]*40),wave,settings,0)
        with self.assertRaises(ValueError):
            core.case.opening_capture(values,wave,dict(settings,secondary_low_open_s=3.25e-12),0)


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        temp = Path(tempfile.gettempdir()).resolve()
        self.root = temp/("pam4-study-core-" + uuid4().hex)
        self.root.mkdir()
        self.assertEqual(self.root.resolve().parent, temp)
        self.addCleanup(shutil.rmtree, self.root)
        self.approval = dict(manifest_sha256="a"*64, authorization_sha256="b"*64)
        (self.root/"approval.json").write_text(json.dumps(self.approval), encoding="ascii")
        self.ticket = dict(job_id="101", approval_sha256=core.digest(self.root/"approval.json"))
        (self.root/core.pair_gate.RECEIPT).write_text("{}", encoding="ascii")
        self.enterContext(patch.object(core.case,"verify_openings"))
        self.decision = self.enterContext(patch.object(core.pair_gate, "decision", return_value={"action":"RUN"}))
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
        self.assertEqual(d["diagnostic_only"], core.case.STAGE == "A")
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

    def test_skip_records_original_allocation_and_never_solves(self):
        self.decision.return_value = {"action": "SKIP"}
        (self.root/"submission.json").write_text("{}", encoding="ascii")
        self.ticket["state"] = "accepted"
        with patch.dict(os.environ, SLURM_JOB_ID="492", SLURM_ARRAY_JOB_ID="101",
                        SLURM_ARRAY_TASK_ID="0", SLURM_CPUS_PER_TASK="1"), patch.object(core.case,"execute") as execute:
            first = core.run(self.root, 0)
            self.assertEqual(core.run(self.root, 0, recover=True),first)
            self.assertEqual(core.report(self.root)["skipped_cases"],1)
            self.assertFalse((self.root/"case-0").exists())
            execute.assert_not_called()
        for i in range(1, 72):
            core.skipped(self.root, i, self.ticket, self.decision.return_value, str(492+i))
        complete = core.report(self.root)
        self.assertEqual((complete["status"],complete["skipped_cases"],complete["completed_cases"]),("skipped",72,0))
        self.assertIsNone(complete["stage_frontend_pass"])
        self.assertFalse(complete["passing_hardware_groups"])

    def test_gate_conflict_does_not_launch(self):
        self.ticket["state"] = "accepted"
        for action in ("MAYBE", "SKIP"):
            self.decision.return_value = {"action":action}
            (self.root/"case-0").mkdir(exist_ok=True)
            with patch.object(core.case,"execute") as execute, self.assertRaises(ValueError):
                core.run(self.root,0,recover=True)
            execute.assert_not_called()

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
                patch.object(core.case, "verify_sample_path") as verify_gates, \
                patch.object(core.grid.case, "retire") as retire, patch.object(core.grid.case, "checked",
                    return_value=({"array_id":"101", "stage_case_pass":False}, {"rows":[]})):
            (directory/"measurements.json").write_text('{"rows":[]}', encoding="ascii")
            result = core.run(self.root, 1, recover=True)
            self.assertFalse(result["stage_case_pass"])
            execute.assert_not_called()
            analyze.assert_not_called()
            self.assertEqual(verify_gates.call_count, 2)
            verify_gates.assert_called_with([], facts)
            retire.assert_called_once_with(directory, facts, status)
            (directory/"raw_cleanup_complete.json").touch()
            core.run(self.root, 1, recover=True)
            self.assertEqual(retire.call_count, 1)

    def test_corrupt_sample_path_preserves_raw_on_recovery(self):
        directory = self.root/"case-1"
        directory.mkdir()
        (directory/"phase_receipt.json").touch()
        row, facts = CaseTests().path_fixture()
        row["sample_path"]["master"]["residual_lsb"]["cml_minus_hold"] += 3
        (directory/"measurements.json").write_text(json.dumps({"rows":[row]}), encoding="ascii")
        with patch.object(core.case, "evidence", return_value=(directory, facts, {})), \
                patch.object(core.grid.case, "retire") as retire, self.assertRaisesRegex(ValueError, "saved-grid"):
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
                side_effect=checked), patch.object(core.case, "verify_sample_path"):
            report = core.report(self.root)
        self.assertEqual(report["completed_cases"], 72)
        self.assertEqual(report["status"], "complete")
        self.assertTrue(report["hardware_groups"][0]["stage_group_pass"])
        self.assertFalse(report["hardware_groups"][1]["stage_group_pass"])
        groups = report["hardware_groups"]
        winners = [g["hardware_group"] for i, g in enumerate(groups) if i != 1]
        diagnostic = core.case.STAGE == "A"
        self.assertEqual(report["diagnostic_groups_meeting_original_gates"], winners if diagnostic else [])
        self.assertTrue(all(g["diagnostic_only"] is diagnostic for g in groups))
        self.assertTrue(all(c["diagnostic_only"] is diagnostic for c in report["cases"]))
        self.assertEqual(report["passing_hardware_groups"], [] if diagnostic else winners)
        self.assertIs(report["stage_frontend_pass"], None if diagnostic else True)
        self.assertIsNone(report["full_112gs_adc_pass"])
        self.assertEqual(report["cases"][2]["rows"][1]["handoff_minus_primary_hold_lsb"], {"low":0.0,"main":0.0})
        self.assertEqual(report["cases"][2]["slice_counts"]["resolved_raw_trials"], 78)
        self.assertEqual(report["cases"][2]["codes"], [{"comparator_code":None}])


if __name__ == "__main__":
    unittest.main()

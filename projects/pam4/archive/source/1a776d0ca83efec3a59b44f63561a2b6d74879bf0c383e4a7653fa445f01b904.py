"""Regression tests for split-array lane identity, integrity and three-history qualification."""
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

import skew_run as run


def write(path, data):
    path.write_text(json.dumps(data), encoding="ascii")


def rows(value):
    return [dict(conversion=i, target_code=t, target_diff_V=float(t), edges_pass=True, source_target_pass=True,
                 measured_edges_s=[1.0,2.0,3.0],
                 **{node:{"target_error_lsb":value,"cm_error_mV":value*2} for node in run.POINTS})
            for i,t in enumerate(run.parent.TARGETS)]


def planned(start, stop):
    return {i:run.skew_design.case_spec(i) for i in range(start,stop)}


class SkewIdentityTests(unittest.TestCase):
    def test_partition_has_unique_global_ids_with_disjoint_locks(self):
        self.assertEqual([run.case.global_index(s,i) for s in ("A","B") for i in range(108)], list(range(216)))
        for stage, local in (("C",1),("B",-1),("B",108),("A",True)):
            with self.assertRaises(ValueError):
                run.case.global_index(stage,local)

    def test_live_array_stage_lane_and_cpu_must_match(self):
        env = dict(SLURM_JOB_ID="901",SLURM_ARRAY_JOB_ID="900",SLURM_ARRAY_TASK_ID="3",SLURM_CPUS_PER_TASK="1")
        ticket = dict(stage="B",state="accepted",job_id="900")
        with patch.dict(os.environ,env):
            self.assertEqual(run.lane_job("B",3,ticket),"901")
            for stage, local, job in (("A",3,"900"),("B",4,"900"),("B",3,"800")):
                with self.assertRaises(ValueError):
                    run.lane_job(stage,local,dict(ticket,job_id=job))
            with patch.dict(os.environ, SLURM_CPUS_PER_TASK="6"), self.assertRaises(ValueError):
                run.lane_job("B",3,ticket)

    def test_group_requires_all_histories_on_one_configuration(self):
        designs = planned(0,6)
        done = {0:True,1:True,3:True,4:False,5:True}
        a,b = run.groups(designs,done)
        self.assertIsNone(a["stage_group_pass"])
        self.assertFalse(b["stage_group_pass"])
        done[2] = True
        self.assertTrue(run.groups(designs,done)[0]["stage_group_pass"])
        designs[2] = dict(designs[2],stimulus="plateau")
        with self.assertRaises(ValueError):
            run.groups(designs,done)

    def test_case_bound_against_hash_and_wave_protocol(self):
        data = b"unit fixture"
        pin = sha256(data).hexdigest()
        with patch.object(run.skew_design,"build",return_value=(data,{"diagnostic":{},"wave":{},"portable_sha256":pin})):
            with self.assertRaises(ValueError):
                run.case.bound_input(0,"0"*64)


class SamplerMeasurementsTests(unittest.TestCase):
    def test_bus_and_source_follow_measured_secondary_edges(self):
        # Synthetic time axis explicitly distinguishes the two apertures.
        class Scorer:
            @staticmethod
            def validate_trace_arrays(values, nodes, stop, step):
                return values["time"]

            @staticmethod
            def interpolate(grid, point, edge):
                return point[grid.index(edge)]

        values = dict(time=[0,1,2], sp=[.7,.8,.9], sn=[.7,.7,.7], bp=[.7,.75,.8], bn=[.7,.7,.7])
        observed = [dict(measured_edges_s=[0,1,2],target_diff_V=.05),
                    dict(measured_edges_s=[0,None,None],target_diff_V=.05)]
        run.case.sample_secondary_bus(values, dict(stop_s=2,strobe_s=1,lsb_V=.01,input_cm_V=.7),
                                      dict(source_pair=["sp","sn"],bus_pair=["bp","bn"]),Scorer,observed)
        self.assertAlmostEqual(observed[0]["source_at_low"]["target_error_lsb"],5.)
        self.assertAlmostEqual(observed[0]["bus_at_main"]["target_error_lsb"],5.)
        self.assertAlmostEqual(observed[0]["bus_at_main"]["cm_error_mV"],50.)
        self.assertIsNone(observed[1]["source_at_low"])
        self.assertIsNone(observed[1]["bus_at_main"])

    def test_signed_worst_and_pairing_with_missing_aperture(self):
        ma,mb = rows(1.),rows(-2.)
        ma[3]["primary_hold_at_master"]["target_error_lsb"] = -12.5
        ma[1]["handoff_at_low"] = None
        ma[1]["measured_edges_s"][1] = None
        ma[1]["edges_pass"] = False
        a = dict(case_index=0,design=run.skew_design.case_spec(0),rows=ma,measurements_sha256="a",
                 balanced_control_sha256="control")
        b = dict(case_index=108,design=run.skew_design.case_spec(108),rows=mb,measurements_sha256="b",
                 balanced_control_sha256="control")
        peaks = run.worst_by_node(ma)
        self.assertEqual(peaks["primary_hold_at_master"]["target_error_lsb"],
                         dict(measured_slots=12, conversion=3, signed_error=-12.5))
        self.assertEqual(peaks["handoff_at_low"]["target_error_lsb"]["measured_slots"],11)
        pair = run.mirror_comparison(a,b)
        one = pair["comparisons"][1]
        self.assertIsNone(one["signed_error_B_minus_A"]["handoff_at_low"]["cm_error_mV"])
        self.assertIsNone(one["measured_edges_A_s"][1])
        self.assertFalse(one["both_edge_checks_pass"])
        self.assertEqual(pair["comparisons"][3]["signed_error_B_minus_A"]["primary_hold_at_master"]["target_error_lsb"],10.5)
        with self.assertRaises(ValueError):
            run.mirror_comparison(a, dict(b, balanced_control_sha256="foreign"))
        with self.assertRaises(ValueError):
            run.mirror_comparison(b,a)
        mb[2]["target_code"] = 133
        with self.assertRaises(ValueError):
            run.mirror_comparison(a,b)

    def test_nonfinite_record_aborts_summary(self):
        points = rows(0.)
        points[0]["bus_at_low"]["target_error_lsb"] = float("nan")
        with self.assertRaises(ValueError):
            run.worst_by_node(points)


class SkewReportTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.gettempdir()) / ("pam4_skew_unit_"+uuid4().hex)
        self.root.mkdir()
        self.addCleanup(shutil.rmtree, self.root)
        write(self.root/"approval.json",{})
        self.approval = dict(authorization_sha256="grant",manifest_sha256="manifest")
        self.enterContext(patch.object(run,"verify_approval",return_value=self.approval))
        for stage, job in (("A","1100"),("B","2200")):
            write(self.root/f"submission-{stage}.json",dict(stage=stage,state="accepted",job_id=job,root=str(self.root),
                  approval_sha256=run.digest(self.root/"approval.json")))
        self.enterContext(patch.object(run.skew_submit,"checked_receipt",side_effect=lambda root,s,**kw:run.read(root/f"submission-{s}.json")))

    def test_unrun_report_preserves_all_cases_and_global_ids(self):
        all_cases = run.report(self.root)
        self.assertEqual((all_cases["planned_cases"],all_cases["completed_cases"]),(216,0))
        self.assertIsNone(all_cases["stage_frontend_pass"])
        self.assertIsNone(all_cases["full_112gs_adc_pass"])
        self.assertEqual(len(all_cases["hardware_groups"]),72)
        b = run.report(self.root,"B")
        self.assertEqual((b["cases"][0]["case_index"],b["cases"][0]["local_index"]),(108,0))
        self.assertEqual(b["accepted_arrays"],{"B":"2200"})

    def test_partial_three_real_reports_qualify_frontend_only(self):
        root = self.root
        def evidence(root,stage,local,ticket,approval):
            i=run.case.global_index(stage,local)
            return root/f"case-{i}",dict(index=i,settings={"balanced_control_sha256":"control"}),{}
        def checked(directory,facts,status):
            spec = run.skew_design.case_spec(facts["index"])
            return (dict(job_id="2201",array_id="2200",stage_case_pass=True,measurements_sha256="measurement",
                         scoring=dict(counts={},gate={},codes=[])),dict(case=spec,checks={},rows=rows(0.),clock_train={}))
        with patch.object(run.case,"evidence",side_effect=evidence), patch.object(run.case,"checked",side_effect=checked):
            for i in range(108,111):
                self.assertIsNone(run.report(root,"B")["stage_frontend_pass"])
                folder=root/f"case-{i}"
                folder.mkdir()
                for name in ("raw_cleanup_complete","phase_receipt","retirement_receipt"):
                    write(folder/(name+".json"),{})
            result=run.report(root,"B")
            self.assertTrue(result["stage_frontend_pass"])
            self.assertEqual(result["passing_hardware_groups"],[run.skew_design.case_spec(108)["hardware_group"]])
            self.assertIsNone(result["full_112gs_adc_pass"])
            self.assertEqual(result["completed_cases"],3)
            (root/"submission-B.json").unlink()
            with self.assertRaises(ValueError):
                run.report(root,"B")

    def test_recover_missing_result_never_starts_solver(self):
        with patch.object(run.parent,"case_lock",return_value=nullcontext()), patch.object(run.case,"execute") as solver:
            with self.assertRaisesRegex(ValueError,"No existing solver"):
                run.run(self.root,"B",3,recover=True)
            solver.assert_not_called()

    def test_recover_measured_case_reuses_existing_outputs(self):
        d = self.root/"case-108"
        d.mkdir()
        write(d/"raw_cleanup_complete.json",{})
        write(d/"phase_receipt.json",{})
        with patch.object(run.parent,"case_lock",return_value=nullcontext()), patch.object(run.case,"execute") as solver, \
             patch.object(run.case,"evidence",return_value=(d,{},{})), \
             patch.object(run.case,"checked",return_value=({"stage_case_pass":False,"array_id":"2200"},{})), \
             patch.object(run.case,"analyze") as analyze:
            answer=run.run(self.root,"B",0,recover=True)
            self.assertEqual((answer["case_index"],answer["local_index"]),(108,0))
            self.assertIs(answer["stage_case_pass"],False)
            self.assertIsNone(answer["full_112gs_adc_pass"])
            solver.assert_not_called()
            analyze.assert_not_called()

    def test_receipt_rejects_wrong_stage_or_swapped_measurements(self):
        spec = run.skew_design.case_spec(108)
        measured = dict(case=spec,checks={"original_slice_code_gates":False},stage_case_pass=False,full_112gs_adc_pass=None,
                        rows=[dict(conversion=i,target_code=c) for i,c in enumerate(run.parent.TARGETS)])
        path = self.root/"measurements.json"
        write(path,measured)
        facts = dict(schema=run.case.SCHEMA,stage="B",case_index=108,array_task_id=0,array_id="2200",slurm_job_id="2201",
                     approval_sha256="ap",submission_sha256="su",portable_sha256="p",winner_sha256="w",
                     settings=dict(case=spec))
        phase = {k:facts[k] for k in ("schema","stage","case_index","array_task_id","array_id","approval_sha256",
                                       "submission_sha256","portable_sha256","winner_sha256")}
        phase.update(job_id="2201",scoring={"evaluation_authority":run.case.SCHEMA},transient_sha256="wave",
                     measurements_sha256=run.digest(path),stage_case_pass=False,full_112gs_adc_pass=None)
        status={"raw_inventory":[{"sha256":"wave"}]}
        write(self.root/"phase_receipt.json",phase)
        self.assertEqual(run.case.checked_output(self.root,facts,status),(phase,measured))
        for change in ({"stage":"A"},{"array_task_id":108},{"submission_sha256":"foreign"}):
            write(self.root/"phase_receipt.json",dict(phase,**change))
            with self.assertRaises(ValueError):
                run.case.checked_output(self.root,facts,status)
        write(self.root/"phase_receipt.json",phase)
        altered=deepcopy(measured)
        altered["rows"][0]["target_code"]=127
        write(path,altered)
        with self.assertRaises(ValueError):
            run.case.checked_output(self.root,facts,status)


if __name__=="__main__":
    unittest.main()


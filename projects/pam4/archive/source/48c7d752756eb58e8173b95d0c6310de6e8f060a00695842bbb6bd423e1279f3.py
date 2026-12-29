"""Reproduce the reported time anomaly with a modified copy of retained control brackets.

The voltage values in this test are fixtures, never solver evidence for PONLY.
"""
from copy import deepcopy
from unittest.mock import Mock,patch
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import recover as app
import release_r1 as rev


class RecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src,cls.runner,cls.comparison,cls.old=app.modules()
        cls.control=cls.runner.control_report_path().parent/"case-1"
        cls.facts=app.read(cls.control/"case.json")
        cls.measured=app.read(cls.control/"measurements.json")
        cls.elapsed=cls.facts["wave"]
        cls.original=cls.facts["settings"]
        cls.settings=dict(cls.original,study_mode="PONLY",case=cls.runner.design.case_spec(1))

    def fixture(self, t=rev.SAVED):
        rows=deepcopy(self.measured["rows"])
        samples={}
        for row in rows:
            points=row.pop("release_witness")["points"]
            for pt in points.values():
                for i,t0 in enumerate(pt["trace_bracket_s"]):
                    z={k:pt["bracket_voltage"][k][i] for k in rev.REQUIRED_NODES}
                    self.assertEqual(samples.setdefault(t0,z),z)
        a=rows[2]["assist_witness"]["zero_38.5"]
        initial=a["trace_bracket_s"][0]
        self.assertLess(abs(initial-rev.NOMINAL),1e-18)
        a["trace_bracket_s"][0]=t
        samples[t]=samples.pop(initial)
        period=self.elapsed["period_s"]
        samples[t][rev.PHI]=.9*(38.5-(t-2*period)/rev.PS)
        left,right=a["trace_bracket_s"]
        f=(a["time_s"]-left)/(right-left)
        p,n=[samples[left][k]+f*(samples[right][k]-samples[left][k]) for k in rev.PAIRS["cml_output"]]
        a["nodes"]["cml_output"].update(diff_V=p-n,cm_V=(p+n)/2)
        ordered=sorted(samples)
        x={k:[samples[t][k] for t in ordered] for k in rev.REQUIRED_NODES}
        return rows,dict(x,time=ordered)

    def test_native_modules_and_pins(self):
        self.assertIs(self.runner.case.release_witness,self.old)
        self.assertIs(self.comparison.release_witness,self.old)
        self.assertEqual(app.read(self.src/"AUTHORIZATION.json")["portable_sha256"]["1"],app.PIN)
        self.assertEqual(app.read(app.HERE/"AUTHORIZATION.json")["allowed_solver_runs"],0)
        self.assertEqual(app.sha(app.HERE/"release_r1.py"),app.read(app.HERE/"AUTHORIZATION.json")["analyzer_sha256"])

    def test_control_replay_unchanged(self):
        for i in range(6):
            folder=self.control.parent/f"case-{i}"
            rows=app.read(folder/"measurements.json")["rows"]
            facts=app.read(folder/"case.json")
            original=deepcopy(rows)
            self.old.verify(rows,facts["wave"],facts["settings"])
            rev.verify(rows,facts["wave"],facts["settings"])
            self.assertEqual(original,rows)

    def test_reported_pair_uses_actual_time(self):
        rows,values=self.fixture()
        with self.assertRaisesRegex(ValueError,"invalid saved bracket at 38.25"):
            self.old.attach(deepcopy(rows),values,self.elapsed,self.settings)
        before=deepcopy(rows)
        rev.attach(rows,values,self.elapsed,self.settings)
        rev.verify(rows,self.elapsed,self.settings)
        info=app.exception_record(rows)
        self.assertEqual(info["original_sample_s"],rev.SAVED)
        self.assertAlmostEqual(info["offset_s"]/1e-18,6.76536,places=5)
        for key,index in (("38.25",1),("38.5",0)):
            point=rows[2]["release_witness"]["points"][key]
            left,right=point["trace_bracket_s"]
            self.assertEqual(point["trace_bracket_s"][index],rev.SAVED)
            x,y=point["bracket_voltage"][rev.PHI]
            self.assertEqual(point["phi_V"],x+(y-x)*((point["time_s"]-left)/(right-left)))
        for row in rows:
            row.pop("release_witness")
        self.assertEqual(rows,before)

    def test_no_exception_on_control_or_other_case(self):
        rows,values=self.fixture()
        spec=self.settings["case"]
        for settings in (self.original,dict(self.settings,case=dict(spec,index=0)),
                         dict(self.settings,study_account="second"),dict(self.settings,study_mode="PCROSS")):
            with self.assertRaises(ValueError):
                rev.attach(deepcopy(rows),values,self.elapsed,settings)
        for key in ("38","41","38.75"):
            self.assertFalse(rev._saved_grid(key,rev.BRACKETS["38.25"],2.5e-13,True))
        self.assertFalse(rev._eligible(self.settings,self.elapsed,dict(rows[2],conversion=1)))
        self.assertFalse(rev._eligible(self.settings,self.elapsed,dict(rows[2],target_code=0)))

    def test_changed_shift_neighbor_or_width_rejected(self):
        for t in (rev.SAVED+1.e-21,rev.NOMINAL-6.e-18,rev.NOMINAL+2.e-18,rev.NOMINAL+1.e-14):
            rows,values=self.fixture(t)
            with self.assertRaises(ValueError):
                rev.attach(rows,values,self.elapsed,self.settings)
        self.assertFalse(rev._saved_grid("38.25",[rev.NOMINAL-5.e-13,rev.SAVED],2.5e-13,True))
        self.assertFalse(rev._saved_grid("38.25",list(reversed(rev.BRACKETS["38.25"])),2.5e-13,True))
        with self.assertRaises(ValueError):
            app.exception_record(self.measured["rows"])

    def test_actual_phase_still_required(self):
        rows,values=self.fixture()
        values[rev.PHI][values["time"].index(rev.SAVED)]+=2.e-6
        with self.assertRaisesRegex(ValueError,"unexpected master phase"):
            rev.attach(rows,values,self.elapsed,self.settings)

    def test_shared_sample_and_deltas_replayed(self):
        rows,values=self.fixture()
        rev.attach(rows,values,self.elapsed,self.settings)
        for trial in (0,1,2):
            copy=deepcopy(rows)
            witness=copy[2]["release_witness"]
            if trial==0:
                witness["points"]["38.5"]["trace_bracket_s"][0]+=1e-24
            elif trial==1:
                witness["points"]["38.5"]["bracket_voltage"]["ti_busp"][0]+=1e-3
            else:
                witness["deltas_lsb"]["38_to_41"]["hold"]+=.001
            with self.assertRaises(ValueError):
                rev.verify(copy,self.elapsed,self.settings)

    def test_incomplete_or_changed_trace_rejected(self):
        item=dict(path=app.RAW,bytes=152384600,sha256="c"*64)
        status=dict(raw_inventory=[item],status="spectre_completed",exit_code=0,solver_completion_errors=0)
        self.assertEqual(app.trace(status),item)
        for s in (dict(status,exit_code=1),dict(status,solver_completion_errors=1),
                  dict(status,raw_inventory=[item,item]),dict(status,raw_inventory=[]),
                  dict(status,raw_inventory=[dict(item,bytes=100)])):
            with self.assertRaises(ValueError):
                app.trace(s)

    def test_second_approval_exact(self):
        expected=app.read(app.HERE/"APPROVAL_TEMPLATE.json")
        self.assertIs(expected["approved"],False)
        actual=dict(expected,approved=True)
        app.require_approval(actual,expected)
        for item in (expected,dict(actual,approved=1),dict(actual,allow_solver=True),dict(actual,index=0),
                     dict(actual,job_id="854329"),dict(actual,other=True)):
            with self.assertRaises(ValueError):
                app.require_approval(item,expected)

    def test_stop_before_retirement_on_analysis_failure(self):
        with TemporaryDirectory() as td:
            d=Path(td).resolve()
            p=d/app.RAW
            p.parent.mkdir()
            p.write_bytes(b"fixture")
            runner=Mock()
            runner.case_lock.return_value=nullcontext()
            runner.case.analyze.side_effect=ValueError("invalid witness")
            with self.assertRaisesRegex(ValueError,"invalid witness"):
                app.recover(runner,d.parent,d,{}, {},dict(trace_sha256=app.sha(p)))
            runner.run.assert_not_called()
            self.assertTrue(p.is_file())

    def test_wrong_root_or_approval_cannot_start(self):
        with TemporaryDirectory() as td:
            root=Path(td).resolve()
            with self.assertRaises(ValueError):
                app.inputs(self.src,self.runner,root)
            path=root/"result"
            app.save(path,b"old")
            app.save(path,b"old")
            with self.assertRaises(ValueError):
                app.save(path,b"new")
            self.assertEqual(path.read_bytes(),b"old")

    def test_proof_must_precede_retirement_and_use_recovery_only(self):
        with TemporaryDirectory() as td:
            root=Path(td).resolve()
            d=root/"case-1"
            side=root/"receipts"
            side.mkdir()
            p=d/app.RAW
            p.parent.mkdir(parents=True)
            p.write_bytes(b"fixture")
            runner=Mock()
            runner.case_lock.return_value=nullcontext()
            def analyze(directory, facts, status):
                (directory/"phase_receipt.json").write_bytes(b"fixture")
            runner.case.analyze.side_effect=analyze
            def finish(selected,index,recover):
                self.assertTrue(selected==root and index==1 and recover is True)
                self.assertEqual(app.read(side/"witness_r1.json"),dict(exception=True))
                for fn in ["raw_cleanup_complete.json","retirement_receipt.json"]:
                    (d/fn).write_bytes(b"fixture")
                return dict(array_id="854307",case_index=1,state="measured")
            runner.run.side_effect=finish
            with patch.object(app,"SIDE",side),patch.object(app,"proof",return_value=dict(exception=True)):
                self.assertEqual(app.recover(runner,root,d,{}, {},dict(trace_sha256=app.sha(p)))["solver_runs"],0)
            runner.run.assert_called_once_with(root,1,recover=True)
            runner.case.execute.assert_not_called()

    def test_replay_rejects_changed_pair(self):
        with TemporaryDirectory() as td:
            root=Path(td).resolve()
            side=root/"receipts"
            side.mkdir()
            app.save(side/"witness_r1.json",app.encode({"verified":True}))
            app.save(side/"recovery_r1.json",app.encode(dict(evidence_sha256=app.sha(side/"witness_r1.json"))))
            run,cmp=Mock(),Mock()
            run.report.return_value=dict(status="complete",accepted_arrays={"A":"854307"},completed_cases=6,
                                           planned_cases=6,stage_frontend_pass=None,full_112gs_adc_pass=None)
            cmp.compare.return_value=dict(trial_array="854307",control_array="852232",matched_conversions=72,
                matched_apertures=144,fully_comparable_apertures=144,missing_apertures=[],
                stage_frontend_pass=None,full_112gs_adc_pass=None)
            with patch.object(app,"SIDE",side),patch.object(app,"proof",return_value={"verified":True}):
                args=run,cmp,root,root,{}, {},{}
                app.collect(*args)
                self.assertTrue(app.collect(*args,replay=True)["replay_identical"])
                self.assertEqual(app.sha(root/"study_report.json"),app.sha(root/"study_report.replay_r1.json"))
                cmp.compare.return_value["tampered"]=True
                with self.assertRaisesRegex(ValueError,"Conflicting output"):
                    app.collect(*args,replay=True)

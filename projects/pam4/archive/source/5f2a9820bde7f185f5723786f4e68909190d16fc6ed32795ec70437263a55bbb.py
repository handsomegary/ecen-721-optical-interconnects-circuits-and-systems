"""Reproduce the reported time anomaly with a modified copy of retained control brackets.

The voltage values in this test are fixtures, never solver evidence for PONLY.
"""
from copy import deepcopy
from unittest.mock import Mock,patch
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import recover_r2 as app
import release_r2 as rev
r1 = app.prior.r1


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src,cls.runner,cls.comparison,cls.old=app.modules()
        cls.control=cls.runner.control_report_path().parent/"case-2"
        cls.facts=app.read(cls.control/"case.json")
        cls.measured=app.read(cls.control/"measurements.json")
        cls.elapsed=cls.facts["wave"]
        cls.original=cls.facts["settings"]
        cls.settings=dict(cls.original,study_mode="PONLY",case=cls.runner.design.case_spec(2))

    def fixture(self, t=r1.SAVED):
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

    def switch(self, observed):
        return rev.Dispatch(self.old,r1,self.runner.design,observed)

    def test_original_control_and_no_exception(self):
        verify = self.switch({2:{}}).verify
        verify(self.measured["rows"],self.elapsed,self.original)
        self.switch({}).verify(self.measured["rows"],self.elapsed,self.settings)
        with self.assertRaisesRegex(ValueError,"not the single"):
            rev.saved_audit(self.measured["rows"],self.elapsed,self.settings,self.runner.design,2)

    def test_native_error_and_exact_replay_all_candidates(self):
        for i,delta in [(2,6.76536e-18),(4,2.1e-18),(5,6.7e-18)]:
            mode = dict(self.settings,case=self.runner.design.case_spec(i))
            rows,x = self.fixture(rev.NOMINAL+delta)
            with self.assertRaisesRegex(ValueError,"invalid saved bracket at 38.25"):
                self.old.attach(deepcopy(rows),x,self.elapsed,mode)
            observed = rev.scan(x,self.elapsed,mode,self.runner.design,i)
            gate = self.switch({i:observed})
            gate.attach(rows,x,self.elapsed,mode)
            gate.verify(rows,self.elapsed,mode)
            self.assertEqual(observed["original_sample_s"],rev.NOMINAL+delta)
            self.assertEqual(len(observed["points_sha256"]),64)
            self.assertEqual(observed["observed_points"],108)
            self.assertEqual(rows[2]["release_witness"]["points"]["38.25"]["trace_bracket_s"][1],rev.NOMINAL+delta)
            with self.assertRaisesRegex(ValueError,"invalid saved bracket"):
                self.switch({}).verify(rows,self.elapsed,mode)
            with self.assertRaisesRegex(ValueError,"invalid saved bracket"):
                gate.verify(rows,self.elapsed,self.original)

    def test_r1_scoped(self):
        rows,x = self.fixture()
        settings = dict(self.settings,case=self.runner.design.case_spec(1))
        r1.attach(rows,x,self.elapsed,settings)
        gate = self.switch({2:{}})
        gate.verify(rows,self.elapsed,settings)
        with self.assertRaises(ValueError):
            gate.attach(rows,x,self.elapsed,settings)
        with self.assertRaisesRegex(ValueError,"invalid saved bracket"):
            gate.verify(rows,self.elapsed,self.original)
        with self.assertRaises(ValueError):
            self.switch({1:{}})

    def test_bound_and_direction(self):
        for offset in [-5.e-18,7.e-18,0.3e-18]:
            rows,x = self.fixture(rev.NOMINAL+offset)
            with self.assertRaises(ValueError):
                rev.scan(x,self.elapsed,self.settings,self.runner.design,2)

    def test_time_voltage_and_score_binding(self):
        rows,x = self.fixture()
        gate = self.switch({2:rev.scan(x,self.elapsed,self.settings,self.runner.design,2)})
        for key in ("srcp","time",rev.PHI):
            changed = deepcopy(x)
            j = x["time"].index(r1.SAVED)
            changed[key][j] += 1e-21 if key=="time" else 2.e-6
            with self.assertRaises(ValueError):
                gate.attach(deepcopy(rows),changed,self.elapsed,self.settings)
        gate.attach(rows,x,self.elapsed,self.settings)
        with self.assertRaises(ValueError):
            gate.verify(rows[:-1],self.elapsed,self.settings)
        altered = deepcopy(rows)
        altered[2]["release_witness"]["points"]["38.5"]["bracket_voltage"]["srcp"][0] += 1.e-8
        with self.assertRaisesRegex(ValueError,"shared sample"):
            gate.verify(altered,self.elapsed,self.settings)
        rows[2]["release_witness"]["points"]["38.25"]["phi_V"] += 1.e-8
        with self.assertRaisesRegex(ValueError,"changed measurement"):
            gate.verify(rows,self.elapsed,self.settings)

    def test_wrong_spec_and_extra_glitch(self):
        rows,x = self.fixture()
        with self.assertRaises(ValueError):
            rev.scan(x,self.elapsed,self.settings,self.runner.design,5)
        with self.assertRaises(ValueError):
            rev.scan(x,self.elapsed,self.original,self.runner.design,2)
        x["time"][0] += 4.e-18
        with self.assertRaises(ValueError):
            rev.scan(x,self.elapsed,self.settings,self.runner.design,2)

    def test_both_reporters_use_dispatch(self):
        run,cmp=Mock(),Mock()
        app.bind(run,cmp,self.old,{})
        self.assertIs(run.case.release_witness,cmp.release_witness)
        self.assertIsInstance(cmp.release_witness,rev.Dispatch)

    def test_require_failure_and_unique_approval(self):
        with TemporaryDirectory() as td:
            d=Path(td).resolve()
            log=d/"cml_ponly-854307_2.err"
            log.write_bytes(b"other failure\n")
            with self.assertRaises(ValueError):
                app.failure(d,2)
            log.write_bytes(app.ERROR+b"\n")
            self.assertEqual(app.failure(d,2),{log.name:app.sha(log)})
            base=dict(index=2,approved=False,allow_solver=False,trace={"sha256":"a"})
            record=dict(base,approved=True,samples=27404,exception={"index":2})
            app.save(d/"approval_r2.json",app.encode(record))
            self.assertEqual(app.approved(d,base),record)
            for change in (dict(index=4),dict(allow_solver=True),dict(trace={"sha256":"b"})):
                with self.assertRaises(ValueError):
                    app.approved(d,dict(base,**change))
            with self.assertRaises(ValueError):
                app.save(d/"approval_r2.json",app.encode(base))

    def test_approved_recovery_checks_before_retirement(self):
        with TemporaryDirectory() as td:
            root = Path(td).resolve()
            d = root/"case-2"
            d.mkdir()
            run,cmp = Mock(),Mock()
            run.case_lock.side_effect=lambda r,i:nullcontext()
            exc = {"index":2}
            base = dict(index=2,approved=False,allow_solver=False)
            approval = dict(base,samples=27404,exception=exc)
            def analyze(directory,*rest):
                app.save(directory/"measurements.json",b"{}")
                app.save(directory/"phase_receipt.json",b"{}")
            run.case.analyze.side_effect = analyze
            evidence = dict(index=2,phase_sha256="phase",stage_case_pass=False)
            def finish(selected,index,recover):
                self.assertEqual((selected,index,recover),(root,2,True))
                self.assertEqual(app.read(app.side_dir(2)/"witness_r2.json"),evidence)
                for n in ("raw_cleanup_complete.json","retirement_receipt.json"):
                    app.save(d/n,b"fixture")
                return dict(case_index=2,array_id="854307",state="measured",phase_sha256="phase",
                            stage_case_pass=False,stage_frontend_pass=None,full_112gs_adc_pass=None)
            run.run.side_effect=finish
            with patch.object(app,"SIDE",root/"receipts"),patch.object(app,"base_inputs",return_value=(d,{},{},base)),\
                 patch.object(app,"preflight",return_value=approval) as scan,patch.object(app,"proof",return_value=evidence):
                args=(run,cmp,self.old,root,2,{})
                self.assertFalse(app.recover(*args,True)["approved"])
                with self.assertRaises(ValueError):
                    app.recover(*args,False)
                p=app.side_dir(2)/"approval_r2.json"
                p.write_bytes(app.encode(dict(approval,approved=True)))
                scan.return_value=dict(approval,samples=1)
                with self.assertRaises(ValueError):
                    app.recover(*args,False)
                run.case.analyze.assert_not_called()
                scan.return_value=approval
                result=app.recover(*args,False)
                self.assertEqual(result["solver_runs"],0)
                self.assertEqual(app.recover(*args,False),result)
                run.case.execute.assert_not_called()
                run.case.analyze.assert_called_once()
                run.run.assert_called_once_with(root,2,recover=True)

    def test_combined_replay_and_changed_pair(self):
        with TemporaryDirectory() as td:
            root = Path(td).resolve()
            side = root/"receipts"
            for i in (2,4,5):
                (side/f"case-{i}").mkdir(parents=True)
            run,cmp=Mock(),Mock()
            run.report.return_value=dict(status="complete",accepted_arrays={"A":"854307"},completed_cases=6,
                                          planned_cases=6,stage_frontend_pass=None,full_112gs_adc_pass=None)
            cmp.compare.return_value=dict(trial_array="854307",control_array="852232",matched_conversions=72,
                matched_apertures=144,fully_comparable_apertures=143,missing_apertures=[{}],
                stage_frontend_pass=None,full_112gs_adc_pass=None)
            with patch.object(app,"SIDE",side),patch.object(app,"base_inputs",return_value=(root,{},{},{})),\
                 patch.object(app,"approved",return_value=dict(exception={})),patch.object(app,"proof"),\
                 patch.object(app,"retirement",return_value={"witness":"test"}):
                args=run,cmp,self.old,root,{"witness":"prior"}
                result=app.collect(*args)
                self.assertEqual(result["r2_cases"],[2,4,5])
                self.assertEqual(result["missing"],1)
                self.assertTrue(app.collect(*args,replay=True)["replay_identical"])
                self.assertEqual(app.sha(root/"study_report.json"),app.sha(root/"study_report.replay_r2.json"))
                cmp.compare.return_value["tampered"]=True
                with self.assertRaisesRegex(ValueError,"Conflicting output"):
                    app.collect(*args,replay=True)

    def test_full_axis_preflight_and_digest(self):
        from types import SimpleNamespace
        _,x=self.fixture()
        times = [j*rev.DT for j in range(27404)]
        values = {n:[0.0]*len(times) for n in rev.REQUIRED_NODES}
        for j,t in enumerate(x["time"]):
            slot = round(t/rev.DT)
            times[slot] = t
            for n in values:
                values[n][slot] = x[n][j]
        values["time"] = times
        with TemporaryDirectory() as td:
            root = Path(td).resolve()
            (root/"raw").mkdir()
            p=root/"raw"/"tranResponse.tran"
            p.write_bytes(b"fixture")
            trace = dict(path="raw/tranResponse.tran",bytes=p.stat().st_size,sha256=app.sha(p))
            parsed = SimpleNamespace(sha256=app.sha(p),values=values,sweep_names=["time"],
                                     unit=lambda k:"s" if k=="time" else "V")
            run = Mock()
            run.design = self.runner.design
            source = Mock()
            run.case.parent.stack.return_value = [None,None,None,source]
            source.base.review.safe_raw.return_value = parsed
            args = (run,root,dict(wave=self.elapsed,settings=self.settings),{},dict(trace=trace,index=2))
            obs=app.preflight(*args)
            self.assertEqual(obs["exception"],rev.scan(x,self.elapsed,self.settings,self.runner.design,2))
            self.assertEqual(obs["samples"],27404)
            parsed.unit=lambda k:"V"
            with self.assertRaisesRegex(ValueError,"units"):
                app.preflight(*args)
            p.write_bytes(b"different")
            with self.assertRaisesRegex(ValueError,"RAW differs"):
                app.preflight(*args)

    def test_retirement_hash_binds_each_receipt(self):
        with TemporaryDirectory() as td:
            root=Path(td).resolve()
            for kind in ("approval_r2","witness_r2","retirement_receipt","raw_cleanup_complete"):
                app.save(root/(kind+".json"),b"{}\n")
            proof=dict(index=2,stage_case_pass=False,phase_sha256="phase")
            (root/"witness_r2.json").write_bytes(app.encode(proof))
            record=dict(array_id="854307",case_index=2,stage_case_pass=False,phase_sha256="phase",
                        state="measured",solver_runs=0,analysis_only=True,slurm_result="FAILED",
                        stage_frontend_pass=None,full_112gs_adc_pass=None,
                        raw_cleanup_sha256=app.sha(root/"raw_cleanup_complete.json"),
                        retirement_sha256=app.sha(root/"retirement_receipt.json"),
                        evidence_sha256=app.sha(root/"witness_r2.json"))
            app.save(root/"recovery_r2.json",app.encode(record))
            self.assertEqual(set(app.retirement(root,root,"r2",proof)),{"approval","witness","recovery"})
            (root/"retirement_receipt.json").write_bytes(b"changed")
            with self.assertRaises(ValueError):
                app.retirement(root,root,"r2",proof)

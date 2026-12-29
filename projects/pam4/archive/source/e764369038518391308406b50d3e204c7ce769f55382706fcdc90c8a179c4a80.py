"""Synthetic witness and recovery tests. Never reads a live simulation root."""
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import json, math
from unittest.mock import patch
import recover_limit as r
import release_limit as f

src,run,comparison,native=r.modules()
from test_release_guard import fixture
from test_bound_direct import fixture as synthetic

# Independent synthetic timestamp for tests, never an observation.
SAMPLE = 20736*f.DT+4.8645e-18


def example():
    _,rows,v,w,s=fixture("LIMIT",3,0.)
    s["case"]=run.design.case_spec(3)
    v["time"][20736]=SAMPLE
    # Ten synthetic off-grid samples outside the release observations.
    for j in range(700,710):
        v["time"][j]+=2.3e-18
    witness=rows[9]["track_witness"]["after_standard"]
    witness["trace_bracket_s"]=v["time"][20735:20737]
    for role in ("hold","cml_input","cml_output"):
        p,n=f.PAIRS[role]
        witness["nodes"][role]["bracket_voltage"]=dict(positive_V=v[p][20735:20737],negative_V=v[n][20735:20737])
    for ch in f.PAIRS["bus"]:
        v[ch][20735]-=.01
        v[ch][20736]+=.02
    return rows,v,w,s


def approval(v,w,s):
    return dict(r.template(),approved=True,samples=27404,axis=f.axis(v["time"]),
                exception=f.scan(v,w,s,run.design,3))


def setup():
    rows,v,w,s=example()
    proc=f.Dispatch(native,run.design,approval(v,w,s))
    return proc,rows,v,w,s


class WitnessTests(unittest.TestCase):
    def test_native_rejection_and_actual_endpoint(self):
        proc,rows,v,w,s=setup()
        before=deepcopy(rows)
        with self.assertRaisesRegex(ValueError,"invalid saved bracket at 41$"):
            native.attach(rows,v,w,s)
        self.assertEqual(rows,before)
        proc.attach(rows,v,w,s)
        proc.verify(rows,w,s)
        self.assertEqual([i for i,t in enumerate(rows) if "grid_exception" in t["release_witness"]],[9])
        a=rows[9]["release_witness"]
        x=a["grid_exception"]
        self.assertEqual(x["original_sample_s"],SAMPLE)
        self.assertEqual(x["offset_s"],SAMPLE-20736*f.DT)
        self.assertEqual(x["trace_bracket_s"],[v["time"][20735],v["time"][20736]])
        p=a["points"]["41"]
        self.assertEqual(p["time_s"],9*w["period_s"]+41*f.PS)
        self.assertEqual(p["trace_bracket_s"],v["time"][20735:20737])
        expected=.69+.03*(p["time_s"]-v["time"][20735])/(SAMPLE-v["time"][20735])
        self.assertAlmostEqual(p["nodes"]["bus"]["cm_V"],expected,14)
        self.assertGreater(abs(expected-(.69+.03*(p["time_s"]-v["time"][20735])/f.DT)),1e-9)
        for row in rows:
            row.pop("release_witness")
        self.assertEqual(rows,before)

    def test_timestamp_never_replaced(self):
        for t in (f.NOMINAL,f.NOMINAL-7.e-18,f.NOMINAL+3.57e-18,f.NOMINAL-.9e-18):
            rows,v,w,s=example()
            v["time"][20736]=t
            with self.assertRaises(ValueError):
                approval(v,w,s)

    def test_exact_window_and_independent_pair(self):
        for shift in (-4.865,4.863,4.867,6.0):
            rows,v,w,s=example()
            v["time"][20736]=f.NOMINAL+shift*1e-18
            with self.assertRaises(ValueError):
                approval(v,w,s)
        proc,rows,v,w,s=setup()
        rows[9]["track_witness"]["after_standard"]["nodes"]["hold"]["bracket_voltage"]["positive_V"][1]+=.0003
        with self.assertRaises(ValueError):
            proc.attach(rows,v,w,s)

    def test_axis_neighbor_not_in_observed_windows(self):
        rows,v,w,s=example()
        grant=approval(v,w,s)
        v["time"][20737]+=0.4e-18
        self.assertEqual(grant["exception"],approval(v,w,s)["exception"])
        with self.assertRaises(ValueError):
            f.Dispatch(native,run.design,grant).attach(rows,v,w,s)
        grant["axis"]["adjacent_s"][1]+=2.e-18
        with self.assertRaises(ValueError):
            f.Dispatch(native,run.design,grant)

    def test_no_other_bracket_can_move(self):
        for q in (20735,20737,2445,4725,152):
            rows,v,w,s=example()
            v["time"][700]=700*f.DT
            v["time"][q]+=5e-18
            with self.assertRaises(ValueError):
                approval(v,w,s)

    def test_changed_inventory_and_axis(self):
        proc,rows,v,w,s=setup()
        v["time"][701]+=2e-18
        with self.assertRaises(ValueError):
            proc.attach(rows,v,w,s)
        v["time"][701]=701*f.DT
        self.assertNotEqual(f.axis(v["time"]), proc.approved["axis"])
        with self.assertRaises(ValueError):
            proc.attach(rows,v,w,s)
        with self.assertRaises(ValueError):
            f.axis(v["time"][:-1])

    def test_survey_localizes_without_granting(self):
        rows,v,w,s=example()
        info=f.survey(v["time"],w,s,run.design,3)
        self.assertEqual(info["observed_points"],108)
        hit,=info["affected_endpoints"]
        self.assertEqual((hit["conversion"],hit["target"],hit["key"],hit["grid_index"],hit["endpoint"]),(9,1,"41",20736,"right"))
        self.assertEqual(hit["neighbors_s"],[v["time"][20735], v["time"][20737]])
        v["time"][20736]=f.NOMINAL
        v["time"][20735]+=3.5e-18
        other,=f.survey(v["time"],w,s,run.design,3)["affected_endpoints"]
        self.assertEqual((other["grid_index"],other["endpoint"]),(20735,"left"))
        with self.assertRaises(ValueError):
            approval(v,w,s)

    def test_actual_time_and_inventory_are_per_trace(self):
        rows,v,w,s=example()
        old=approval(v,w,s)
        for j in range(700,710):
            v["time"][j]=j*f.DT
        v["time"][20736]=f.NOMINAL+4.8655e-18
        rows[9]["track_witness"]["after_standard"]["trace_bracket_s"][1]=v["time"][20736]
        new=approval(v,w,s)
        self.assertEqual(len(new["axis"]["off_grid"]),1)
        with self.assertRaises(ValueError):
            f.Dispatch(native,run.design,old).attach(rows,v,w,s)
        with self.assertRaises(ValueError):
            f.Dispatch(native,run.design,dict(old,axis=new["axis"]))
        f.Dispatch(native,run.design,new).attach(rows,v,w,s)
        self.assertEqual(rows[9]["release_witness"]["grid_exception"]["original_sample_s"],v["time"][20736])

    def test_sibling_preserves_original_guard(self):
        proc,*_=setup()
        _,rows,v,w,s=fixture("LIMIT",1,6.202e-18)
        s["case"]=run.design.case_spec(1)
        native.attach(rows,v,w,s)
        proc.verify(rows,w,s)
        self.assertEqual(rows[2]["release_witness"]["grid_exception"]["grid_index"],4725)
        rows[2]["release_witness"]["grid_exception"]["grid_index"]=2445
        with self.assertRaises(ValueError):
            proc.verify(rows,w,s)

    def test_exact_case_only(self):
        rows,v,w,s=example()
        for key,val in (("index",4),("index",3.),("study_account","first"),("stimulus","alternate"),("drive_limit_mV",None),("coarse_base_array","856046"),
                        ("hold_fF",2.5),("decision_base_array","855931"),("trim_pq_aF",{}),("fir_base_array","855925"),("study_mode","FIR2")):
            changed=deepcopy(s)
            changed["case"][key]=val
            with self.assertRaises(ValueError):
                approval(v,w,changed)
        s["freeze_slots"][9]["target_code"]=0
        with self.assertRaises(ValueError):
            approval(v,w,s)

    def test_assist_rails_clock_and_preflight_binding(self):
        for node in ("assist","srcp","ti_freeze_gp",f.PHI):
            proc,rows,v,w,s=setup()
            if node=="assist":
                rows[9]["track_witness"]["after_standard"]["trace_bracket_s"][1]=f.NOMINAL
            else:
                v[node][20736]+=2e-6
            with self.assertRaises(ValueError):
                proc.attach(rows,v,w,s)
            self.assertFalse(any("release_witness" in r for r in rows))

    def test_archived_measurements_are_reconstructed(self):
        proc,rows,v,w,s=setup()
        proc.attach(rows,v,w,s)
        for key in ("hash","time","point","tag","slot"):
            c=deepcopy(rows)
            obs=c[9]["release_witness"]
            if key=="hash": obs["points"]["41"]["bracket_voltage"]["srcp"][0]+=.001
            elif key=="time": obs["points"]["41"]["trace_bracket_s"][0]=f.NOMINAL
            elif key=="point": obs["points"]["41"]["nodes"]["bus"]["diff_V"]+=.001
            elif key=="tag": del obs["grid_exception"]
            else: c.pop()
            with self.assertRaises(ValueError):
                proc.verify(c,w,s)

    def test_untouched_control_and_siblings(self):
        proc,*_=setup()
        for mode,i in [("TGCROSS",4)]+[("LIMIT",i) for i in (0,1,2,4,5)]:
            _,rows,v,w,s=fixture(mode,i,0.)
            native.attach(rows,v,w,s)
            before=deepcopy(rows)
            proc.verify(rows,w,s)
            self.assertEqual(rows,before)
            with self.assertRaises(ValueError):
                proc.attach(rows,v,w,s)


class RecoveryTests(unittest.TestCase):
    def test_approval(self):
        rows,v,w,s=example()
        expected=dict(approval(v,w,s),approved=False)
        ok=dict(expected,approved=True)
        r.require_approval(ok,expected)
        for k,val in (("approved",1),("allow_solver",True),("job_id","855948"),("index",0),
                      ("analysis_only",False),("axis",{}),("exception",{})):
            with self.assertRaises(ValueError):
                r.require_approval(dict(ok,**{k:val}),expected)

    def test_missing_native_failure_and_overwrite(self):
        with TemporaryDirectory() as d:
            root=Path(d).resolve()
            with self.assertRaises((FileNotFoundError,ValueError)):
                r.failure(root)
            e=root/"cml_limit-856177_3.err"
            r.save(e,b"study_case.py\nrelease_witness.py\n"+r.ERROR+b"\n")
            self.assertEqual(r.failure(root),{e.name:r.sha(e)})
            with self.assertRaises(ValueError):
                r.save(e,b"other")
            with self.assertRaises(ValueError):
                r.check_paths(src,root)

    def test_contrasts_from_native_analyzer(self):
        import bound_direct
        report=synthetic("LIMIT")
        report["accepted_arrays"]={"A":r.JOB}
        for c in report["cases"]:
            c["array_id"]=r.JOB
        baseline=deepcopy(report)
        payload=r.direct_bytes(report,"e"*64)
        self.assertEqual(report,baseline)
        out=json.loads(payload)
        self.assertEqual(out["matched_slots_per_reference"],72)
        self.assertEqual(out["reference_sha256"],bound_direct.reference()[1])
        self.assertIsNone(out["stage_frontend_pass"])
        self.assertIsNone(out["full_112gs_adc_pass"])
        self.assertEqual(payload,r.direct_bytes(report,"e"*64))
        report["cases"][4]["stage_case_pass"]=False
        with self.assertRaises(ValueError):
            r.direct_bytes(report,"e"*64)

    def test_native_rails_in_memory(self):
        """Perturb one synthetic copy of a control bracket. Never edit the control."""
        ctrl=run.control_report_path().parent/"case-3"
        m=r.read(ctrl/"measurements.json")
        phase=r.read(ctrl/"phase_receipt.json")
        _,meta=run.design.build(3)
        wave,s=meta["wave"],meta["diagnostic"]
        m["case"]=s["case"]
        codes=deepcopy(phase["scoring"])
        gates=deepcopy(m["checks"])
        row=m["rows"][9]
        a=row["track_witness"]["after_standard"]
        t=[a["trace_bracket_s"][0],SAMPLE]
        raw={k:a["nodes"][k]["bracket_voltage"] for k in run.case.PATH_PAIRS}
        row["track_witness"]["after_standard"]=run.case.sample_record(
            a["time_s"],t,raw,wave,s,row["target_diff_V"],a["fixture_bracket"],9,"after_standard")
        pts=row["release_witness"]["points"]
        def sample(k,at):
            return (t if k=="41" else pts[k]["trace_bracket_s"]),pts[k]["bracket_voltage"]
        row["release_witness"]=f._record(row,wave,s,sample)
        actual=f.saved_audit(m["rows"],wave,s,run.design,3)
        times=example()[1]["time"]
        times[20735]=t[0]
        proc=f.Dispatch(native,run.design,dict(r.template(),approved=True,axis=f.axis(times),exception=actual))
        with patch.object(run.case,"release_witness",proc):
            run.verify_measurements(m,dict(wave=wave,settings=s),phase)
        self.assertEqual(codes,phase["scoring"])
        self.assertEqual(gates,m["checks"])
        self.assertEqual(actual["grid_index"],20736)
        self.assertEqual(actual["observed_points"],108)

    def test_approval_does_not_authorize_another_trace(self):
        rows,v,w,s=example()
        approved=approval(v,w,s)
        for k,val in (("approved",False),("index",4),("allow_solver",True),("analysis_only",False),("job_id","855948")):
            with self.assertRaises(ValueError):
                f.Dispatch(native,run.design,dict(approved,**{k:val}))
        with TemporaryDirectory() as d,patch.object(r,"SIDE",Path(d).resolve()):
            with self.assertRaises(FileNotFoundError):
                r.approved(r.template())
            r.save(r.SIDE/"approval_limit.json",r.encode(approved))
            self.assertEqual(r.approved(r.template()),approved)
            with self.assertRaises(ValueError):
                r.approved(dict(r.template(),trace={"sha256":"e"*64}))

    def test_native_reader_bind_and_survey_no_write(self):
        from types import SimpleNamespace
        rows,v,w,s=example()
        calls=[]
        with TemporaryDirectory() as d:
            case=Path(d).resolve()
            (case/"raw").mkdir()
            p=case/"raw"/"data"
            data=b"synthetic"
            p.write_bytes(data)
            h=r.sha(p)
            fake=SimpleNamespace(sha256=h,sweep_names=["time"],unit=lambda n:"s" if n=="time" else "V",values=v)
            def safe_raw(od,st,name,parser,max_bytes):
                calls.append((od,name))
                return parser(od/"raw"/name)
            review=SimpleNamespace(safe_raw=safe_raw,parse_selected=lambda p,required,max_bytes:fake)
            parent=SimpleNamespace(MAX_FILE=100,stack=lambda:(None,None,None,SimpleNamespace(base=SimpleNamespace(review=review))))
            mockrun=SimpleNamespace(case=SimpleNamespace(parent=parent),design=run.design)
            base=dict(r.template(),trace=dict(path="raw/data",bytes=len(data),sha256=h))
            args=mockrun,case,dict(wave=w,settings=s),{},base
            survey=r.preflight(*args,survey_only=True)
            grant=r.preflight(*args)
            self.assertTrue(survey["read_only"])
            self.assertFalse(grant["approved"])
            self.assertEqual(survey["axis"],grant["axis"])
            self.assertEqual(grant["exception"],approval(v,w,s)["exception"])
            self.assertEqual(sorted(x.name for x in case.rglob("*")),["data","raw"])
            p.write_bytes(b"tampered")
            with self.assertRaises(ValueError):
                r.preflight(*args)
            self.assertEqual(len(calls),2)

    def test_conflicting_native_account_and_case(self):
        rows,v,w,s=example()
        ok=approval(v,w,s)
        for attr,newval in (("job_id","856171"),("job_id","855954"),("index",1)):
            with self.assertRaises(ValueError):
                f.Dispatch(native,run.design,dict(ok,**{attr:newval}))
        with self.assertRaises(ValueError):
            r.require_approval(dict(ok,native={"approval.json":"x"}),dict(ok,native=r.NATIVE))

    def test_collect_replay_retains_original_reports(self):
        from contextlib import ExitStack
        from types import SimpleNamespace
        report=synthetic("LIMIT")
        report["accepted_arrays"]={"A":r.JOB}
        for c in report["cases"]:
            c["array_id"]=r.JOB
        pair=dict(trial_array=r.JOB,control_array="852260",matched_conversions=72,
                  matched_apertures=144,stage_frontend_pass=None,full_112gs_adc_pass=None,
                  fully_comparable_apertures=144,missing_apertures=[])
        with TemporaryDirectory() as d, ExitStack() as stack:
            root=Path(d).resolve()
            side=root/"proofs"
            side.mkdir()
            def compare(path,digest,control):
                self.assertEqual(r.sha(path),digest)
                self.assertEqual(r.read(path),report)
                return pair
            report["passing_hardware_groups"]=[]
            mockrun=SimpleNamespace(grid=SimpleNamespace(case=SimpleNamespace(checked=lambda *args:None)),
                    report=lambda root:report,control_report_path=lambda:root/"control")
            stack.enter_context(patch.object(r,"SIDE",side))
            for key,val in (("base_inputs",(root,{}, {}, {})),("approved",{}),("bind",None),
                            ("proof",dict(stage_case_pass=True)),("retirement",{})):
                stack.enter_context(patch.object(r,key,return_value=val))
            def collect(replay):
                return r.collect(mockrun,SimpleNamespace(compare=compare),native,root,replay)
            with self.assertRaises(ValueError):
                collect(True)
            result=collect(False)
            self.assertEqual(result["solver_runs"],0)
            self.assertTrue(collect(True)["replay_identical"])
            for key in ("study_report","paired_comparison","bound_contrasts"):
                self.assertEqual(r.sha(root/(key+".json")),r.sha(root/(key+".replay_limit.json")))
            p=root/"bound_contrasts.json"
            p.write_bytes(b"conflict")
            with self.assertRaises(ValueError):
                collect(True)
            self.assertEqual(p.read_bytes(),b"conflict")

    def test_proof_failure_cannot_retire(self):
        from contextlib import ExitStack
        rows,v,w,s=example()
        grant=approval(v,w,s)
        key_data=r.template()
        with TemporaryDirectory() as d, ExitStack() as stack:
            root=Path(d).resolve()
            side=root/"proofs"
            side.mkdir()
            stack.enter_context(patch.object(r,"SIDE",side))
            r.save(side/"approval_limit.json",r.encode(grant))
            stack.enter_context(patch.object(r,"base_inputs",return_value=(root,{}, {},key_data)))
            stack.enter_context(patch.object(r,"preflight",return_value=dict(grant,approved=False)))
            stack.enter_context(patch.object(r,"bind"))
            stack.enter_context(patch.object(r,"proof",side_effect=ValueError("synthetic proof failure")))
            analyze=stack.enter_context(patch.object(run.case,"analyze"))
            retire=stack.enter_context(patch.object(run.grid.case,"retire"))
            with self.assertRaisesRegex(ValueError,"synthetic proof failure"):
                r.recover(run,comparison,native,root)
            analyze.assert_called_once()
            retire.assert_not_called()
            self.assertEqual([p.name for p in side.iterdir()],["approval_limit.json"])

    def test_invalid_evidence_blocks_all_writes(self):
        with TemporaryDirectory() as d:
            root=Path(d).resolve()
            with patch.object(r,"SIDE",root/"proofs"), patch.object(run,"case_lock",return_value=__import__("contextlib").nullcontext()), patch.object(r,"base_inputs",side_effect=ValueError), patch.object(run.case,"analyze") as analyze, patch.object(run.grid.case,"retire") as retire:
                with self.assertRaises(ValueError):
                    r.recover(run,comparison,native,root)
                self.assertFalse(analyze.called or retire.called or any(root.iterdir()))


if __name__=="__main__":
    unittest.main()

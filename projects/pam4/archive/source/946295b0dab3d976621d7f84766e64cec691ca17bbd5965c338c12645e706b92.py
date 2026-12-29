"""Synthetic witness and recovery tests. Never reads a live simulation root."""
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import json, math
from unittest.mock import patch
import recover_bit as r
import release_bit as f

src,run,comparison,native=r.modules()
from test_release_guard import fixture
from test_bit_direct import fixture as synthetic

# Independent synthetic timestamp for tests, never an observation.
SAMPLE = 2445*f.DT-4.1e-18


def example():
    _,rows,v,w,s=fixture("BIT20",4,0.)
    s["case"]=run.design.case_spec(4)
    v["time"][2445]=SAMPLE
    # Ten synthetic off-grid samples outside the release observations.
    for j in range(700,710):
        v["time"][j]+=2.3e-18
    rows[1]["assist_witness"]["zero_40"]["trace_bracket_s"][0]=SAMPLE
    for ch in f.PAIRS["bus"]:
        v[ch][2445]-=.01
        v[ch][2446]+=.02
    return rows,v,w,s


def approval(v,w,s):
    return dict(r.template(),approved=True,samples=27404,axis=f.axis(v["time"]),
                exception=f.scan(v,w,s,run.design,4))


def setup():
    rows,v,w,s=example()
    proc=f.Dispatch(native,run.design,approval(v,w,s))
    return proc,rows,v,w,s


class WitnessTests(unittest.TestCase):
    def test_native_rejection_and_actual_endpoint(self):
        proc,rows,v,w,s=setup()
        before=deepcopy(rows)
        with self.assertRaisesRegex(ValueError,"invalid saved bracket at 40$"):
            native.attach(rows,v,w,s)
        self.assertEqual(rows,before)
        proc.attach(rows,v,w,s)
        proc.verify(rows,w,s)
        self.assertEqual([i for i,t in enumerate(rows) if "grid_exception" in t["release_witness"]],[1])
        a=rows[1]["release_witness"]
        x=a["grid_exception"]
        self.assertEqual(x["original_sample_s"],SAMPLE)
        self.assertEqual(x["offset_s"],SAMPLE-2445*f.DT)
        self.assertEqual(x["neighbors_s"],[v["time"][2444],v["time"][2446]])
        p=a["points"]["40"]
        self.assertEqual(p["time_s"],w["period_s"]+40e-12)
        self.assertEqual(p["trace_bracket_s"],v["time"][2445:2447])
        expected=.69+.03*(p["time_s"]-SAMPLE)/(v["time"][2446]-SAMPLE)
        self.assertAlmostEqual(p["nodes"]["bus"]["cm_V"],expected,14)
        self.assertGreater(abs(expected-(.69+.03*(p["time_s"]-f.NOMINAL)/f.DT)),1e-9)
        for row in rows:
            row.pop("release_witness")
        self.assertEqual(rows,before)

    def test_timestamp_never_replaced(self):
        for t in (f.NOMINAL,f.NOMINAL-7.e-18,f.NOMINAL+3.57e-18,f.NOMINAL-.9e-18):
            rows,v,w,s=example()
            v["time"][2445]=t
            with self.assertRaises(ValueError):
                approval(v,w,s)

    def test_no_other_bracket_can_move(self):
        for q in (2444,2446,4725,152):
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
        info=f.survey(v["time"],w,s,run.design,4)
        self.assertEqual(info["observed_points"],108)
        hit,=info["affected_endpoints"]
        self.assertEqual((hit["conversion"],hit["target"],hit["key"],hit["grid_index"],hit["endpoint"]),(1,0,"40",2445,"left"))
        self.assertEqual(hit["neighbors_s"],[v["time"][2444], v["time"][2446]])
        v["time"][2445]=f.NOMINAL
        v["time"][2446]+=3.5e-18
        other,=f.survey(v["time"],w,s,run.design,4)["affected_endpoints"]
        self.assertEqual((other["grid_index"],other["endpoint"]),(2446,"right"))
        with self.assertRaises(ValueError):
            approval(v,w,s)

    def test_actual_time_and_inventory_are_per_trace(self):
        rows,v,w,s=example()
        old=approval(v,w,s)
        for j in range(700,710):
            v["time"][j]=j*f.DT
        v["time"][2445]=f.NOMINAL-6.6e-18
        rows[1]["assist_witness"]["zero_40"]["trace_bracket_s"][0]=v["time"][2445]
        new=approval(v,w,s)
        self.assertEqual(len(new["axis"]["off_grid"]),1)
        with self.assertRaises(ValueError):
            f.Dispatch(native,run.design,old).attach(rows,v,w,s)
        with self.assertRaises(ValueError):
            f.Dispatch(native,run.design,dict(old,axis=new["axis"]))
        f.Dispatch(native,run.design,new).attach(rows,v,w,s)
        self.assertEqual(rows[1]["release_witness"]["grid_exception"]["original_sample_s"],v["time"][2445])

    def test_sibling_preserves_original_guard(self):
        proc,*_=setup()
        _,rows,v,w,s=fixture("BIT20",1,6.202e-18)
        s["case"]=run.design.case_spec(1)
        native.attach(rows,v,w,s)
        proc.verify(rows,w,s)
        self.assertEqual(rows[2]["release_witness"]["grid_exception"]["grid_index"],4725)
        rows[2]["release_witness"]["grid_exception"]["grid_index"]=2445
        with self.assertRaises(ValueError):
            proc.verify(rows,w,s)

    def test_exact_case_only(self):
        rows,v,w,s=example()
        for key,val in (("index",3),("index",4.),("study_account","first"),("stimulus","plateau"),
                        ("hold_fF",2.5),("decision_base_array","855931"),("trim_pq_aF",{}),("fir_base_array","855925"),("study_mode","FIR2")):
            changed=deepcopy(s)
            changed["case"][key]=val
            with self.assertRaises(ValueError):
                approval(v,w,changed)
        s["freeze_slots"][1]["target_code"]=1
        with self.assertRaises(ValueError):
            approval(v,w,s)

    def test_assist_rails_clock_and_preflight_binding(self):
        for node in ("assist","srcp","ti_freeze_gp",f.PHI):
            proc,rows,v,w,s=setup()
            if node=="assist":
                rows[1]["assist_witness"]["zero_40"]["trace_bracket_s"][0]=f.NOMINAL
            else:
                v[node][2445]+=2e-6
            with self.assertRaises(ValueError):
                proc.attach(rows,v,w,s)
            self.assertFalse(any("release_witness" in r for r in rows))

    def test_archived_measurements_are_reconstructed(self):
        proc,rows,v,w,s=setup()
        proc.attach(rows,v,w,s)
        for key in ("hash","time","point","tag","slot"):
            c=deepcopy(rows)
            obs=c[1]["release_witness"]
            if key=="hash": obs["points"]["40"]["bracket_voltage"]["srcp"][0]+=.001
            elif key=="time": obs["points"]["40"]["trace_bracket_s"][0]=f.NOMINAL
            elif key=="point": obs["points"]["40"]["nodes"]["bus"]["diff_V"]+=.001
            elif key=="tag": del obs["grid_exception"]
            else: c.pop()
            with self.assertRaises(ValueError):
                proc.verify(c,w,s)

    def test_untouched_control_and_siblings(self):
        proc,*_=setup()
        for mode,i in [("TGCROSS",4)]+[("BIT20",i) for i in (0,1,2,3,5)]:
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
            e=root/"cml_bit20-856046_4.err"
            r.save(e,b"study_case.py\nrelease_witness.py\n"+r.ERROR+b"\n")
            self.assertEqual(r.failure(root),{e.name:r.sha(e)})
            with self.assertRaises(ValueError):
                r.save(e,b"other")
            with self.assertRaises(ValueError):
                r.check_paths(src,root)

    def test_contrasts_from_native_analyzer(self):
        import bit_direct
        report=synthetic("BIT20")
        report["accepted_arrays"]={"A":r.JOB}
        for c in report["cases"]:
            c["array_id"]=r.JOB
        baseline=deepcopy(report)
        payload=r.direct_bytes(report,"e"*64)
        self.assertEqual(report,baseline)
        out=json.loads(payload)
        self.assertEqual(out["matched_slots_per_reference"],72)
        self.assertEqual(out["reference_sha256"],bit_direct.reference()[1])
        self.assertIsNone(out["stage_frontend_pass"])
        self.assertIsNone(out["full_112gs_adc_pass"])
        self.assertEqual(payload,r.direct_bytes(report,"e"*64))
        report["cases"][4]["stage_case_pass"]=False
        with self.assertRaises(ValueError):
            r.direct_bytes(report,"e"*64)

    def test_native_rails_in_memory(self):
        """Perturb one synthetic copy of a control bracket. Never edit the control."""
        ctrl=run.control_report_path().parent/"case-4"
        m=r.read(ctrl/"measurements.json")
        phase=r.read(ctrl/"phase_receipt.json")
        _,meta=run.design.build(4)
        wave,s=meta["wave"],meta["diagnostic"]
        m["case"]=s["case"]
        codes=deepcopy(phase["scoring"])
        gates=deepcopy(m["checks"])
        row=m["rows"][1]
        a=row["assist_witness"]["zero_40"]
        t=[SAMPLE,a["trace_bracket_s"][1]]
        row["assist_witness"]["zero_40"]=run.case.witness_record(a["time_s"],t,a["bracket_voltage"],wave,1,"BIT20")
        pts=row["release_witness"]["points"]
        def sample(k,at):
            return (t if k=="40" else pts[k]["trace_bracket_s"]),pts[k]["bracket_voltage"]
        row["release_witness"]=f._record(row,wave,s,sample)
        actual=f.saved_audit(m["rows"],wave,s,run.design,4)
        proc=f.Dispatch(native,run.design,dict(r.template(),approved=True,axis=f.axis(example()[1]["time"]),exception=actual))
        with patch.object(run.case,"release_witness",proc):
            run.verify_measurements(m,dict(wave=wave,settings=s),phase)
        self.assertEqual(codes,phase["scoring"])
        self.assertEqual(gates,m["checks"])
        self.assertEqual(actual["grid_index"],2445)
        self.assertEqual(actual["observed_points"],108)

    def test_approval_does_not_authorize_another_trace(self):
        rows,v,w,s=example()
        approved=approval(v,w,s)
        for k,val in (("approved",False),("index",3),("allow_solver",True),("analysis_only",False),("job_id","855948")):
            with self.assertRaises(ValueError):
                f.Dispatch(native,run.design,dict(approved,**{k:val}))
        with TemporaryDirectory() as d,patch.object(r,"SIDE",Path(d).resolve()):
            with self.assertRaises(FileNotFoundError):
                r.approved(r.template())
            r.save(r.SIDE/"approval_bit.json",r.encode(approved))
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
        for attr,newval in (("job_id","856040"),("job_id","855954"),("index",1)):
            with self.assertRaises(ValueError):
                f.Dispatch(native,run.design,dict(ok,**{attr:newval}))
        with self.assertRaises(ValueError):
            r.require_approval(dict(ok,native={"approval.json":"x"}),dict(ok,native=r.NATIVE))

    def test_collect_replay_retains_original_reports(self):
        from contextlib import ExitStack
        from types import SimpleNamespace
        report=synthetic("BIT20")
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
            for key in ("study_report","paired_comparison","bit_contrasts"):
                self.assertEqual(r.sha(root/(key+".json")),r.sha(root/(key+".replay_bit.json")))
            p=root/"bit_contrasts.json"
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
            r.save(side/"approval_bit.json",r.encode(grant))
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
            self.assertEqual([p.name for p in side.iterdir()],["approval_bit.json"])

    def test_invalid_evidence_blocks_all_writes(self):
        with TemporaryDirectory() as d:
            root=Path(d).resolve()
            with patch.object(r,"SIDE",root/"proofs"), patch.object(run,"case_lock",return_value=__import__("contextlib").nullcontext()), patch.object(r,"base_inputs",side_effect=ValueError), patch.object(run.case,"analyze") as analyze, patch.object(run.grid.case,"retire") as retire:
                with self.assertRaises(ValueError):
                    r.recover(run,comparison,native,root)
                self.assertFalse(analyze.called or retire.called or any(root.iterdir()))


if __name__=="__main__":
    unittest.main()

"""Synthetic witness and recovery tests. Never reads a live simulation root."""
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import json, math
from unittest.mock import patch
import recover_f4 as r
import release_f4 as f

src,run,comparison,native=r.modules()
from test_release_guard import fixture
from test_ff_direct import synthetic


def example():
    _,rows,v,w,s=fixture("FIR4",4,0.)
    s["case"]=run.design.case_spec(4)
    v["time"][2445]=f.ACTUAL
    # Ten synthetic off-grid samples outside the release observations.
    for j in range(700,710):
        v["time"][j]+=2.3e-18
    rows[1]["assist_witness"]["zero_40"]["trace_bracket_s"][0]=f.ACTUAL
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
        self.assertEqual(x["original_sample_s"],f.ACTUAL)
        self.assertEqual(x["offset_s"],f.ACTUAL-2445*f.DT)
        self.assertEqual(x["neighbors_s"],[v["time"][2444],v["time"][2446]])
        p=a["points"]["40"]
        self.assertEqual(p["time_s"],w["period_s"]+40e-12)
        self.assertEqual(p["trace_bracket_s"],v["time"][2445:2447])
        expected=.69+.03*(p["time_s"]-f.ACTUAL)/(v["time"][2446]-f.ACTUAL)
        self.assertAlmostEqual(p["nodes"]["bus"]["cm_V"],expected,14)
        self.assertGreater(abs(expected-(.69+.03*(p["time_s"]-f.NOMINAL)/f.DT)),1e-9)
        for row in rows:
            row.pop("release_witness")
        self.assertEqual(rows,before)

    def test_timestamp_never_replaced(self):
        for t in (f.NOMINAL,math.nextafter(f.ACTUAL,0),f.NOMINAL+3.57e-18,f.NOMINAL-3e-18):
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
        with self.assertRaises(ValueError):
            f.axis(v["time"])
        with self.assertRaises(ValueError):
            f.axis(v["time"][:-1])

    def test_exact_case_only(self):
        rows,v,w,s=example()
        for key,val in (("index",3),("index",4.),("study_account","first"),("stimulus","plateau"),
                        ("hold_fF",2.5),("fir_base_array","855925"),("study_mode","FIR2")):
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
        for mode,i in [("TGCROSS",4)]+[("FIR4",i) for i in (0,1,2,3,5)]:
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
            e=root/"cml_fir4-855954_4.err"
            r.save(e,b"study_case.py\nrelease_witness.py\n"+r.ERROR+b"\n")
            self.assertEqual(r.failure(root),{e.name:r.sha(e)})
            with self.assertRaises(ValueError):
                r.save(e,b"other")
            with self.assertRaises(ValueError):
                r.check_paths(src,root)

    def test_contrasts_from_native_analyzer(self):
        import ff_direct
        report=synthetic("FIR4")
        report["accepted_arrays"]={"A":r.JOB}
        for c in report["cases"]:
            c["array_id"]=r.JOB
        baseline=deepcopy(report)
        payload=r.direct_bytes(report,"e"*64)
        self.assertEqual(report,baseline)
        out=json.loads(payload)
        self.assertEqual(out["matched_slots_per_reference"],72)
        self.assertEqual(out["reference_sha256"],ff_direct.reference()[1])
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
        t=[f.ACTUAL,a["trace_bracket_s"][1]]
        row["assist_witness"]["zero_40"]=run.case.witness_record(a["time_s"],t,a["bracket_voltage"],wave,1,"FIR4")
        pts=row["release_witness"]["points"]
        def sample(k,at):
            return (t if k=="40" else pts[k]["trace_bracket_s"]),pts[k]["bracket_voltage"]
        row["release_witness"]=f._record(row,wave,s,sample)
        actual=f.saved_audit(m["rows"],wave,s,run.design,4)
        proc=f.Dispatch(native,run.design,dict(r.template(),approved=True,exception=actual))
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
            r.save(r.SIDE/"approval_f4.json",r.encode(approved))
            self.assertEqual(r.approved(r.template()),approved)
            with self.assertRaises(ValueError):
                r.approved(dict(r.template(),trace={"sha256":"e"*64}))

    def test_invalid_evidence_blocks_all_writes(self):
        with TemporaryDirectory() as d:
            root=Path(d).resolve()
            with patch.object(r,"SIDE",root/"proofs"), patch.object(run,"case_lock",return_value=__import__("contextlib").nullcontext()), patch.object(r,"base_inputs",side_effect=ValueError), patch.object(run.case,"analyze") as analyze, patch.object(run.grid.case,"retire") as retire:
                with self.assertRaises(ValueError):
                    r.recover(run,comparison,native,root)
                self.assertFalse(analyze.called or retire.called or any(root.iterdir()))


if __name__=="__main__":
    unittest.main()

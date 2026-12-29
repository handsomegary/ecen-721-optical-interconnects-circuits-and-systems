"""Recovery admission, native timer propagation and no-duplicate selection regressions."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import recovery as r


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(tempfile.gettempdir()).resolve()/("ti112_timeout_test_"+uuid4().hex)
        self.root.mkdir()
        self.addCleanup(shutil.rmtree,self.root)

    def line(self,indices,state="FAILED",rc="1:0",elapsed=3601,nodes=1):
        return f"828138_{indices}|{state}|{rc}|{elapsed}|{nodes}|native|{r.OLD_LABEL}"

    def test_accounting_handles_native_compression_and_rejects_incomplete(self):
        rows=[self.line(i) for i in range(12)]
        rows.append(self.line("[12-71%6]","CANCELLED by 1234","0:0",0,0))
        states=r.accounting("\n".join(rows),"native")
        self.assertEqual(set(states),set(range(72)))
        self.assertEqual(states[71],dict(state="CANCELLED",exit="0:0",elapsed=0,nodes=0))
        for invalid in (rows[:-1],rows+[rows[0]], [self.line(0,"RUNNING"),*rows[1:]]):
            with self.assertRaises(ValueError):
                r.accounting("\n".join(invalid),"native")

    def test_reuse_and_pilot_form_exactly_one_complete_inventory(self):
        states={i:"timeout" if i<6 else "reuse" if i<12 else "never_started" for i in range(72)}
        plan=r.classify_plan(states)
        self.assertEqual(plan["pilot"],[0])
        self.assertEqual(plan["reuse"],list(range(6,12)))
        self.assertEqual(plan["retry"],list(range(1,6))+list(range(12,72)))
        self.assertEqual(sorted(sum(plan.values(),[])),list(range(72)))
        with self.assertRaises(ValueError):
            r.classify_plan({i:"reuse" for i in range(72)})

    def test_missing_original_must_be_terminal_never_allocated(self):
        good=dict(state="CANCELLED",exit="0:0",elapsed=0,nodes=0)
        self.assertEqual(r.classify(self.root,70,good),"never_started")
        for changes in ({"state":"FAILED"},{"elapsed":1},{"nodes":1}):
            with self.assertRaises(ValueError):
                r.classify(self.root,70,dict(good,**changes))

    def test_genuine_timeout_classifier_preserves_source_and_other_failures(self):
        d=self.root/"case-0";d.mkdir()
        auth=r.read(r.case.AUTH)
        (d/"bench.scs").write_bytes(b"synthetic input")
        bench=r.digest(d/"bench.scs")
        f=dict(array_id="828138",case_index=0,array_task_id=0,approval_sha256=auth["old_approval"],
               submission_sha256=auth["old_submission"],portable_sha256=auth["portable_sha256"]["0"],
               slurm_job_id="101",bench_sha256=bench)
        (d/"case.json").write_bytes(r.raw(f))
        s=dict(case_sha256=r.digest(d/"case.json"),slurm_job_id="101",design_source_sha256=auth["old_manifest"],
               input_deck_sha256_before=bench,input_deck_sha256_after=bench,exit_code=124,timeout=True,
               status="spectre_failed_or_source_changed")
        terminal=dict(state="FAILED",elapsed=3600,nodes=1,exit="1:0")
        (d/"run_status.json").write_bytes(r.raw(s))
        self.assertEqual(r.classify(self.root,0,terminal),"timeout")
        for delta in (dict(timeout=False),dict(exit_code=1),dict(input_deck_sha256_after="changed"),
                      dict(status="spectre_evidence_incomplete")):
            (d/"run_status.json").write_bytes(r.raw(dict(s,**delta)))
            with self.assertRaises(ValueError):
                r.classify(self.root,0,terminal)
        (d/"run_status.json").write_bytes(r.raw(dict(s,timeout=False,exit_code=0,status="spectre_completed")))
        self.assertEqual(r.classify(self.root,0,terminal),"reuse")

    def test_subprocess_receives_9000_and_timeout_receipt_preserves_input(self):
        # Exercise real execute + real native run_classic through to the process call; use no real simulator.
        case=r.case
        source=case.parent.stack()[3]
        token=source.base.review.gm_center64.BASE.MODEL_TOKEN.encode("ascii")
        stub=b"fixture:"+token+b"\n"
        meta=dict(portable_sha256="0"*64,diagnostic={},wave={})
        original=source.base.run.__globals__["original"]
        for name in ("approval","submission"):
            (self.root/(name+".json")).write_bytes(b"{}")
        resource=SimpleNamespace(RUSAGE_CHILDREN=1,getrusage=lambda key:SimpleNamespace(ru_maxrss=1))
        runner=Mock(side_effect=subprocess.TimeoutExpired(["offline"],9000))
        def json_write(path,obj):
            with path.open("xb") as buf:buf.write(r.raw(obj))
        with patch.object(case,"save",side_effect=json_write), \
             patch.dict(source.common.run_classic.__globals__,{"write_new":json_write}), \
             patch.object(case,"bound_input",return_value=(stub,meta)), \
             patch.object(original.model_preflight,"verify_private_kit",return_value={"model_root":"fixture-dir"}), \
             patch.object(source.common,"environment",return_value=("offline",{})), \
             patch.dict(sys.modules,{"resource":resource}), \
             patch.dict(os.environ,{"SLURM_JOB_ID":"1000","PAM4_PDK_ROOT":str(self.root)}), \
             patch.object(subprocess,"run",runner):
            with self.assertRaisesRegex(ValueError,"Solver failed"):
                case.execute(self.root,0,"1000",{"job_id":"999"},{"portable_sha256":{"0":"0"*64}})
        self.assertEqual(runner.call_count,1)
        self.assertEqual(runner.call_args.kwargs["timeout"],9000)
        status=r.read(self.root/"case-0"/"run_status.json")
        self.assertTrue(status["timeout"]);self.assertEqual(status["exit_code"],124)
        self.assertEqual(status["input_deck_sha256_before"],status["input_deck_sha256_after"])

    def test_fixed_root_wave_selection_and_slurm_wall(self):
        pilot=self.root/"ecen720_28nm"/"runs"/r.queue.PREFIX/"pilot"
        pilot.mkdir(parents=True)
        self.assertEqual(r.queue.validate_root(pilot,self.root),pilot)
        other=pilot.parent.with_name(r.queue.PREFIX+".different")/"pilot"
        other.mkdir(parents=True)
        with self.assertRaises(ValueError):r.queue.validate_root(other,self.root)
        with patch.object(r,"check_plan",return_value={"pilot":[2],"retry":[3,5]}):
            self.assertEqual(r.queue.selection(pilot,1),"2%1")
            self.assertEqual(r.queue.selection(pilot.with_name("retry"),6),"3,5%6")
            with self.assertRaises(ValueError):r.queue.selection(pilot,6)
        _,argv=r.queue.submission_argv(r.HERE,pilot,"a"*64,"2%1",None)
        self.assertIn("--time=03:00:00",argv);self.assertIn("--cpus-per-task=1",argv)
        self.assertIn("--mem=8G",argv);self.assertIn("--no-requeue",argv)
        self.assertIn("03:00:00",(r.HERE/"study.sbatch").read_text())

    def test_no_fanout_until_exact_pilot_measured(self):
        retry=self.root/"retry"
        with patch.object(r,"check_plan",return_value={"pilot":[2]}):
            for state,total in (("incomplete",0),("not_run",0),("incomplete",1)):
                with patch.object(r.core,"report",return_value={"completed_cases":total,"cases":[{}, {},{"state":state}]}):
                    with self.assertRaises(ValueError):r.ready(retry)
            with patch.object(r.core,"report",return_value={"completed_cases":1,"cases":[{},{},{"state":"measured"}]}):
                r.ready(retry)

    def test_immutable_plan_reentry_refuses_changes(self):
        path=self.root/"plan.json"
        r.immutable(path,b"original")
        r.immutable(path,b"original")
        with self.assertRaises(ValueError):r.immutable(path,b"different")
        self.assertEqual(path.read_bytes(),b"original")


if __name__=="__main__":
    unittest.main()

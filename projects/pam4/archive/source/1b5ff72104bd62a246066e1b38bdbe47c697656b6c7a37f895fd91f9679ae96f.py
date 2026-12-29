from copy import deepcopy
from pathlib import Path
from tempfile import gettempdir
from uuid import uuid4
import shutil
import unittest
import pair_gate as g

class Release(unittest.TestCase):
    def fixture(self):
        report=dict(accepted_arrays={"A":"828138"},completed_cases=72,status="complete",diagnostic_only=True,
            stage_frontend_pass=None,approval_sha256=g.queue.PARENT_APPROVAL,submission_sha256=g.queue.PARENT_TICKET,
            manifest_sha256=g.queue.PARENT_SEAL,execution_account="second")
        summary=dict(array_id="828138",control_array="827610",control_sha256=g.CONTROL,trial_to_control_slots=864,
            unique_control_slots=288,invalid_slot_count=0,diagnostic_only=True,passing_hardware_groups=[],stage_frontend_pass=None,
            original_gate_counts={m:{"cases_detail":[]} for m in g.MODES},by_family={})
        for i in range(0,72,9):
            family=g.design.case_spec(i)["control_hardware_group"]+"_R0_TARGET_BOTH_ACQ_STRONG"
            arms={}
            for mode in g.MODES:
                passing=(i==0 and mode=="ANTI")
                arms[mode]={"registered":{"available":36,"outside_one":0 if passing else 2},
                            "conversions":36,"outside_native_common_mode_gate":0 if passing else 6}
                for h in g.HISTORIES:
                    checks={k:True for k in g.CHECKS};checks["original_slice_code_gates"]=passing
                    summary["original_gate_counts"][mode]["cases_detail"].append(dict(family=family,history=h,checks=checks,
                        stage_case_pass=passing,slice_gate={"passed":passing}))
            summary["by_family"][family]={"arms":arms,"joint_eligible":36}
        return report,summary
    def test_select_qualified_only(self):
        r,s=self.fixture();v=g.evaluate(r,s)
        self.assertEqual(sum(g.eligible(v,i) for i in range(72)),9)
        for mode in ("PARK","SYNC"):
            alt=deepcopy(s)
            for row in alt["original_gate_counts"][mode]["cases_detail"][:3]:
                row["stage_case_pass"]=row["slice_gate"]["passed"]=row["checks"]["original_slice_code_gates"]=True
            self.assertEqual(g.evaluate(r,alt)["action"],"SKIP")
        r["completed_cases"]=71
        with self.assertRaises(ValueError):g.evaluate(r,s)
    def test_immutable_receipt(self):
        folder=Path(gettempdir()).resolve()/("ti112-transplant-"+uuid4().hex)
        folder.mkdir()
        self.addCleanup(shutil.rmtree,folder)
        path=folder/"gate.json"
        g.publish(path,{"x":1});g.publish(path,{"x":1})
        with self.assertRaises(ValueError):g.publish(path,{"x":2})

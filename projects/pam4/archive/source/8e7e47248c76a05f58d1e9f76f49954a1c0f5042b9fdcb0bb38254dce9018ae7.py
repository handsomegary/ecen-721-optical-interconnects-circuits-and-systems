import importlib.util
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import replace_child as child


def module(path,name):
    spec=importlib.util.spec_from_file_location(name,path)
    m=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Admission(unittest.TestCase):
    def test_unstarted_terminal_accounting(self):
        owner="example"
        row="810137_[0-71%6]|CANCELLED by 10|0|0|example|pam4-ti112-gain-neut-acct1"
        child.never_started(row,owner)
        for bad in (row.replace("[0-71%6]","[0-69]"),row.replace("|0|0|","|0|1|"),
                    row.replace("CANCELLED by 10","FAILED"),row+"\n"+row,
                    row.replace("example","other"),row.replace("pam4-ti112","different")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                child.never_started(bad,owner)

    def test_fresh_submission_uses_original_parallel_limit_and_actual_ids(self):
        with patch.object(child,"pin",return_value="a"*64):
            args=child.argv()
            self.assertIn("--array=0-71%6",args)
            self.assertIn("--cpus-per-task=1",args)
            self.assertIn("--time=02:00:00",args)
            self.assertFalse(any(x.startswith("--dependency=") for x in args))
            reply=dict(argv=args,stdout="900321\n",stderr="",returncode=0)
            t=child.receipt(reply)
            self.assertEqual(t["job_id"],"900321")
            self.assertEqual(t["original_array"],"810137")
            self.assertEqual(t["dependency"],None)
            for stdout in ("810137","809675","error","900321\n900322"):
                with self.assertRaises(ValueError):
                    child.receipt(dict(reply,stdout=stdout))

    def test_hybrid_gate_preserves_original_numeric_decision_and_source_ids(self):
        p=Path(os.environ.get("PAM4_CHILD_PACKAGE",Path(__file__).resolve().parent.parent/"PAM4_TI112_GAIN_NEUT_ACCT1_TT_20261203"))
        if not (p/"pair_gate.py").is_file():
            self.skipTest("set PAM4_CHILD_PACKAGE to the original accepted 810137 stage")
        g=module(p/"pair_gate.py","native_child_gate")
        with patch.dict(sys.modules,{"pair_gate":g}):
            fixture=module(p/"test_pair_gate.py","original_child_tests").fixture
        for supports in (True,False):
            factors,native=fixture()
            v,f=factors["variable"],factors["fixed"]
            if not supports:
                for case in f["cases"]:
                    for row in case["rows"]:
                        row["handoff_at_low"]["target_error_lsb"]=80
            expected=g.evaluate(v,f,native)
            info=dict(repair_array="999123",phase_sha256="3"*64,repair_approval_sha256="4"*64,
                      repair_submission_sha256="5"*64)
            f["accepted_arrays"]["repair_3"]=info["repair_array"]
            for i,c in enumerate(f["cases"]):
                c["case_index"]=i
            recovered=f["cases"][3]
            recovered.update(array_id=info["repair_array"],phase_sha256=info["phase_sha256"],
                             repair_approval_sha256=info["repair_approval_sha256"],repair_submission_sha256=info["repair_submission_sha256"])
            self.assertEqual(child.replay(g,v,f,native,info),expected)
            self.assertEqual(recovered["array_id"],info["repair_array"])
            recovered["array_id"]="809675"
            with self.assertRaisesRegex(ValueError,"wrong allocation ID"):
                child.replay(g,v,f,native,info)


if __name__=="__main__":
    unittest.main()

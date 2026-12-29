import json
from contextlib import contextmanager
import errno
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock
from uuid import uuid4
import shutil

import native_repair as nr


class Repair(unittest.TestCase):
    def setUp(self):
        self.root=Path(tempfile.gettempdir()).resolve()/("native-repair-"+uuid4().hex)
        self.root.mkdir()
        self.addCleanup(shutil.rmtree,self.root)

    def test_allocation_and_mixed_terminal_coverage(self):
        states=dict.fromkeys(range(72),("COMPLETED","0:0"))
        self.assertTrue(nr.parent_terminal(states,False))
        self.assertFalse(nr.parent_terminal(states,True))
        states[3]=("FAILED","1:0")
        self.assertTrue(nr.parent_terminal(states,True))
        self.assertFalse(nr.parent_terminal(states,False))
        self.assertFalse(nr.parent_terminal(dict(states,extra=("COMPLETED","0:0")),True))
        states[5]=("FAILED","1:0")
        self.assertFalse(nr.parent_terminal(states,True))
        cmd=nr.fallback_cmd("f"*64)
        self.assertIn("--array=3%1",cmd)
        self.assertIn("--cpus-per-task=1",cmd)
        response=dict(argv=cmd,returncode=0,stdout="908001;example\n",stderr="")
        self.assertEqual(nr.ticket_for(response,"f"*64)["job_id"],"908001")
        for altered in (dict(response,returncode=1),dict(response,stdout="accepted"),dict(response,argv=["sbatch"])):
            with self.assertRaises(ValueError):
                nr.ticket_for(altered,"f"*64)

    def test_require_presolver_trace_and_no_case(self):
        ticket=dict(job_id=nr.NEUT,argv=["--error="+str(self.root/"a-%A_%a.err")])
        log=self.root/("a-"+nr.NEUT+"_3.err")
        evidence=b"neutral_gate.py\nfcntl.flock(...)\nOSError: [Errno 37] No locks available"
        log.write_bytes(evidence)
        self.assertEqual(nr.check_failure(self.root,ticket,3),evidence)
        with self.assertRaises(ValueError):
            nr.check_failure(self.root,ticket,4)
        log.write_bytes(b"other failure")
        with self.assertRaises(ValueError):
            nr.check_failure(self.root,ticket,3)
        log.write_bytes(evidence)
        (self.root/"case-3").mkdir()
        with self.assertRaises(ValueError):
            nr.check_failure(self.root,ticket,3)

    def test_requeue_sends_exact_failed_element_once(self):
        cmd=Mock(return_value=dict(argv=["scontrol","requeue","809675_3"],returncode=0,stdout="",stderr=""))
        with patch.object(nr,"original",return_value=(self.root,None,{})),patch.object(nr,"gate_receipt"),patch.object(
                nr,"accounting",return_value={3:("FAILED","1:0")}),patch.object(nr,"check_failure",return_value=b"trace"),patch.object(
                nr,"control",return_value=([{"JobState":"FAILED"}], {})),patch.object(nr,"call",cmd),patch.object(nr,"RETRY",self.root/"new"):
            nr.requeue(nr.NEUT)
            nr.requeue(nr.NEUT)
        cmd.assert_called_once_with(["scontrol","requeue","809675_3"],check=False)
        self.assertEqual(nr.read(self.root/"native_recovery_20261203/failure-3.json")["trace"],"trace")

    def test_ambiguous_intent_disallows_duplicate_submit(self):
        path=self.root/"intent.json"
        nr.publish(path,{"a":1},exclusive=True)
        with self.assertRaises(ValueError):
            nr.publish(path,{"a":1},exclusive=True)
        nr.publish(path,{"a":1})
        with self.assertRaises(ValueError):
            nr.publish(path,{"a":2})

    def test_expired_controller_skips_scheduler_mutation(self):
        with patch.object(nr,"original",return_value=(self.root,None,{})),patch.object(nr,"gate_receipt"),patch.object(
                nr,"accounting",return_value={i:("FAILED","1:0") for i in range(5)}),patch.object(
                nr,"check_failure",return_value=b"trace"),patch.object(nr,"control",return_value=([], {})),patch.object(nr,"call") as spawn:
            nr.requeue(nr.SWITCH)
        spawn.assert_not_called()
        self.assertEqual(len(list(self.root.glob("native_recovery_20261203/requeue-*.json"))),5)

    def test_only_rearm_invalid_pending_dependency_after_all_original_pass(self):
        states=dict.fromkeys(range(72),("COMPLETED","0:0"))
        api=Mock()
        api.report.return_value=dict(completed_cases=72,status="complete")
        row=dict(JobState="PENDING",Reason="DependencyNeverSatisfied",Dependency="afterok:809675(failed)")
        with patch.object(nr,"original",return_value=(self.root,None,{})),patch.object(nr,"accounting",return_value=states),patch.object(
                nr,"neutral_api",return_value=(self.root,None,None,api)),patch.object(nr,"control",return_value=([row], {})),patch.object(
                nr,"call",return_value=dict(returncode=0)) as spawn:
            nr.rearm()
            nr.rearm()
            spawn.assert_called_once_with(["scontrol","update","JobId=810137","Dependency=afterok:809675"],check=False)
            states[3]=("FAILED","1:0")
            with self.assertRaises(ValueError):
                nr.rearm()

    def test_olympus_missing_element_receipt_is_idempotent(self):
        argv = ["scontrol", "--oneliner", "show", "job", "809675_3"]
        observed = dict(argv=argv, returncode=1, stdout="Job 809675_3 not found\n", stderr="")
        with patch.object(nr, "call", return_value=observed) as scheduler, \
             patch.object(nr, "original", return_value=(self.root, None, {})), \
             patch.object(nr, "gate_receipt"), patch.object(nr, "RETRY", self.root/"new"), \
             patch.object(nr, "accounting", return_value={3: ("FAILED", "1:0")}), \
             patch.object(nr, "check_failure", return_value=b"trace"):
            nr.requeue(nr.NEUT)
            nr.requeue(nr.NEUT)
        scheduler.assert_called_once_with(argv, check=False)
        directory = self.root/"native_recovery_20261203"
        self.assertEqual(nr.read(directory/"requeue-3.json"), dict(
            response=dict(returncode=None, reason="controller_record_expired"), lookup=observed))
        self.assertEqual(nr.read(directory/"failure-3.json")["accounting"], ["FAILED", "1:0"])
        self.assertFalse((directory/"intent-3.json").exists())

    def test_ambiguous_or_unrelated_lookup_is_an_error(self):
        for rc, stdout, stderr in [
            (1, "Job 809675_30 not found", ""), (1, "Job 809675 not found", ""),
            (2, "Job 809675_3 not found", ""), (0, "", ""),
            (1, "Job 809675_3 not found", "connection refused"), (1, "", "permission denied"),
            (1, "", "Invalid job id specified\ncontroller unreachable"),
            (1, "Job 809675_3 not found\nconnection timed out", ""),
        ]:
            with self.subTest(rc=rc, stdout=stdout, stderr=stderr), patch.object(
                    nr, "call", return_value=dict(returncode=rc, stdout=stdout, stderr=stderr)), \
                    self.assertRaises(ValueError):
                nr.control(nr.NEUT, 3, {})

    def test_legacy_controller_expiry_and_addressable_identity(self):
        for msg in ("slurm_load_jobs error: Invalid job id specified", "Invalid job id specified"):
            with patch.object(nr, "call", return_value=dict(returncode=1, stdout="", stderr=msg)):
                self.assertEqual(nr.control(nr.NEUT, 3, {})[0], [])
        stdout = "ArrayJobId=809675 ArrayTaskId=3 JobName=neutral UserId=owner(9) JobState=FAILED"
        reply = dict(returncode=0, stdout=stdout, stderr="")
        with patch.object(nr, "call", return_value=reply), patch.object(nr.getpass, "getuser", return_value="owner"):
            ticket = dict(argv=["--job-name=neutral"])
            rows, evidence = nr.control(nr.NEUT, 3, ticket)
            self.assertEqual((rows[0]["JobState"], evidence), ("FAILED", reply))
            with self.assertRaisesRegex(ValueError, "element mismatch"):
                nr.control(nr.NEUT, 4, ticket)

    def test_expiry_allows_case3_fallback_only_after_other_71_complete(self):
        states = dict.fromkeys(range(72), ("COMPLETED", "0:0"))
        states.update({3: ("FAILED", "1:0"), 71: ("RUNNING", "0:0")})
        lookup = dict(returncode=1, stdout="Job 809675_3 not found\n", stderr="")
        queued = dict(returncode=0, stdout="810137|pam4-child|PENDING\n", stderr="")
        context = self.root, {}, None, None
        with patch.object(nr, "accounting", return_value=states), patch.object(nr, "gate_receipt"), \
             patch.object(nr, "check_failure"), patch.object(nr, "call", side_effect=[lookup, queued]) as scheduler:
            with self.assertRaisesRegex(ValueError, "71 original successes"):
                nr.eligible_fallback(context)
            scheduler.assert_not_called()
            states[71] = ("COMPLETED", "0:0")
            nr.eligible_fallback(context)
        self.assertEqual([c.args[0][0] for c in scheduler.call_args_list], ["scontrol", "squeue"])

    def test_accounting_ignores_pending_ranges_but_rejects_unknown_identity(self):
        with patch.object(nr,"call",return_value={"stdout":"77_3|FAILED|1:0\n77_[4-71%6]|PENDING|0:0\n"}):
            self.assertEqual(nr.accounting("77"),{3:("FAILED","1:0")})
        with patch.object(nr,"call",return_value={"stdout":"77_3|FAILED|1:0\n78_9|COMPLETED|0:0\n"}):
            with self.assertRaises(ValueError):
                nr.accounting("77")

    def test_retry_only_flaky_lock_acquisition(self):
        attempts=[]
        body=[]
        @contextmanager
        def acquire(root,idx):
            attempts.append(idx)
            if len(attempts)==1:
                raise OSError(errno.ENOLCK,"unavailable")
            yield
        api=Mock()
        api.parent.case_lock=acquire
        with patch.object(nr.time,"sleep") as wait:
            with self.assertRaises(OSError):
                with nr.recovery_lock(api,self.root,3):
                    body.append(1)
                    raise OSError(errno.ENOLCK,"body failure")
            wait.assert_called_once_with(1)
        self.assertEqual((attempts,body),([3,3],[1]))

    def test_real_replacement_id_remains_in_mixed_report(self):
        api=Mock()
        cases=[dict(case_index=i,design={},state="measured",array_id=nr.NEUT,stage_case_pass=False) for i in range(72)]
        cases[3]=dict(case_index=3,design={},state="not_run")
        api.report.return_value=dict(status="in_progress",completed_cases=71,skipped_cases=0,cases=cases,
                                     stage_frontend_pass=None)
        api.grid.groups.return_value=[dict(hardware_group="G",stage_group_pass=False)]
        api.worst_by_node.return_value={}
        phase=dict(array_id="909909",job_id="909910",portable_sha256="c"*64,stage_case_pass=False,
                   scoring=dict(counts={},gate=False,codes=[]),measurements_sha256="a"*64)
        measured=dict(rows=[],checks={},clock_train={})
        for n in ("phase_receipt.json","retirement_receipt.json","approval.json","submission.json"):
            (self.root/n).write_text(n)
        original_states=dict.fromkeys(range(72),("COMPLETED","0:0"))
        original_states[3]=("FAILED","1:0")
        with patch.object(nr,"RETRY",self.root),patch.object(nr,"repair_inputs",return_value=(
                (self.root,None,None,api),{},dict(job_id="909909"))),patch.object(nr,"finish_measurement",
                return_value=(self.root,phase,measured)),patch.object(nr,"accounting",side_effect=[
                original_states,{3:("COMPLETED","0:0") }]):
            nr.merge()
        final=nr.read(self.root/"merged_neutral_report.json")
        self.assertEqual(final["accepted_arrays"],{"A":nr.NEUT,"repair_3":"909909"})
        self.assertEqual(final["cases"][3]["array_id"],"909909")
        self.assertEqual(sum(c["array_id"]==nr.NEUT for c in final["cases"]),71)
        self.assertEqual(nr.read(self.root/"merged_neutral_receipt.json")["native_report_sha256"],
                         nr.pin(self.root/"merged_neutral_report.json"))


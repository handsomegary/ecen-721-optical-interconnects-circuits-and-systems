"""Exercise the two-array admission and restart paths using a fake Slurm interface."""
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
import os
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

import skew_submit as s


class SamplerSubmitTests(unittest.TestCase):
    def setUp(self):
        temp = Path(tempfile.gettempdir()).resolve()/("ti112-skew-submit-" + uuid4().hex)
        temp.mkdir()
        self.addCleanup(shutil.rmtree,temp)
        self.home = temp/"second"
        self.root = self.home/"ecen720_28nm"/"runs"/(s.PREFIX+"test")
        self.root.mkdir(parents=True)
        self.pkg = self.home/"package"
        self.pkg.mkdir()
        (self.pkg/"SHA256SUMS.txt").write_bytes(b"fixture")
        self.grid_package = self.home/"grid1"
        self.grid_package.mkdir()
        self.first = temp/"first"
        self.first.mkdir()
        self.first_hash = sha256(str(self.first).encode()).hexdigest()
        historical = self.home/"ecen720_28nm"/"runs"/s.PROOF_RUN
        historical.mkdir()
        self.proof = historical/"approval.json"
        self.home_hash = sha256(str(self.home).encode()).hexdigest()
        self.binding = dict(schema="sar7_b0_balanced_tt_20261121", approved=True, root=str(historical),
                            second_account_fingerprint=self.home_hash, source_account_fingerprint=self.first_hash)
        s.io.atomic(self.proof,self.binding)
        self.approval = dict(second_account_proof_sha256=s.io.sha(self.proof), approved=True, root=str(self.root), manifest_sha256=s.io.sha(self.pkg/"SHA256SUMS.txt"),
                             second_account_fingerprint=sha256(str(self.home).encode()).hexdigest(),
                             max_concurrent_cpus=6, stages={"A":108,"B":108})
        s.io.atomic(self.root/"approval.json",self.approval)
        stack = self.enterContext(ExitStack())
        stack.enter_context(patch.object(s, "HERE", self.pkg))
        stack.enter_context(patch.object(s, "GRID_SOURCE_PACKAGE", self.grid_package))
        stack.enter_context(patch.object(s, "SECOND_APPROVAL_SHA", s.io.sha(self.proof)))
        stack.enter_context(patch.object(s, "FIRST_HOME_SHA", self.first_hash))
        stack.enter_context(patch.object(s.io, "local_identity", return_value=("tester",self.home)))
        stack.enter_context(patch.dict(os.environ, {"SBATCH_DEPENDENCY":"afterok:77","SQUEUE_STATES":"R",
                                                    "PAM4_TI112_PACKAGE":str(self.grid_package)},clear=True))
        self.rows = ""
        self.calls = []
        self.stages = []
        self.acks = {"A":"810110;olympus\n", "B":"810220\n"}
        def verified(root,deep=False):
            self.assertTrue(deep)
            return self.approval
        self.sender = s.Submitter(SimpleNamespace(verify_approval=verified), self.root, runner=self.fake)

    def test_original_proof_binds_live_second_home_and_can_be_restored(self):
        self.assertEqual(s.second_account("tester",self.home),self.home_hash)
        with patch.object(s.io,"local_identity",return_value=("first",self.first)):
            with self.assertRaisesRegex(ValueError,"First account"):
                s.second_account("first",self.first)
        restored = self.home/"restored-approval.json"
        restored.write_bytes(self.proof.read_bytes())
        self.proof.unlink()
        with patch.dict(os.environ, {"PAM4_SECOND_ACCOUNT_PROOF":str(restored)}):
            self.assertEqual(s.second_account("tester",self.home),self.home_hash)
            s.io.atomic(restored,{"modified":True})
            with self.assertRaisesRegex(ValueError,"changed original"):
                s.second_account("tester",self.home)

    def test_rejects_mixed_account_staging(self):
        with patch.dict(os.environ, {"PAM4_TI112_PACKAGE":str(self.first)}):
            with self.assertRaisesRegex(ValueError,"source packages"):
                s.second_account("tester",self.home)

    def test_rejects_another_owner_or_other_home_binding(self):
        with self.assertRaisesRegex(ValueError, "effective identity"):
            s.second_account("wrong",self.home)
        self.binding["second_account_fingerprint"]=self.first_hash
        s.io.atomic(self.proof,self.binding)
        with patch.object(s,"SECOND_APPROVAL_SHA",s.io.sha(self.proof)):
            with self.assertRaisesRegex(ValueError,"does not bind"):
                s.second_account("tester",self.home)

    def fake(self, argv, **kwargs):
        self.calls.append(argv)
        env = kwargs["env"]
        self.assertNotIn("SBATCH_DEPENDENCY",env)
        self.assertNotIn("SQUEUE_STATES",env)
        if argv[0]=="squeue":
            self.assertIn("--array",argv)
            self.assertIn("tester",argv)
            return SimpleNamespace(returncode=0, stdout=self.rows.encode(), stderr=b"")
        self.assertEqual(argv[0],"sbatch")
        stage = env["PAM4_SKEW_STAGE"]
        self.stages.append(stage)
        self.assertEqual(env["PAM4_SKEW_ROOT"],str(self.root))
        self.assertEqual(env["PAM4_SKEW_PACKAGE"],str(self.pkg))
        self.assertEqual(env["PAM4_TI112_PACKAGE"],str(self.grid_package))
        registry,mirror = s.paths(self.root,self.sender.guard,stage)
        self.assertFalse(mirror.exists())
        self.assertEqual(s.io.read(registry)["state"],"submitting")
        response = self.acks[stage]
        if isinstance(response, BaseException):
            raise response
        return SimpleNamespace(returncode=0, stdout=response.encode(),stderr=b"")

    def test_full_account_queues_both_arrays_and_reuses_accepted_ids(self):
        self.rows = "".join(f"{i}|other|RUNNING|1|tester\n" for i in range(100,106))
        result = self.sender.submit()
        self.assertEqual(result,dict(status="accepted",jobs={"A":"810110","B":"810220"},dependency="afterok:810110",
                                      initial_throttles={"A":6,"B":6},cases=216))
        self.assertEqual(self.stages,["A","B"])
        first,second = [c for c in self.calls if c[0]=="sbatch"]
        for argv in (first,second):
            for flag in ("--parsable","--array=0-107%6","--nodes=1","--ntasks=1","--cpus-per-task=1","--mem=8G",
                         "--time=02:00:00","--qos=olympus-academic","--export=ALL","--no-requeue"):
                self.assertIn(flag,argv)
            self.assertEqual(argv[-1],str(self.pkg/"skew.sbatch"))
        self.assertFalse(any(x.startswith("--dependency") for x in first))
        self.assertIn("--dependency=afterok:810110",second)
        self.assertIn("--kill-on-invalid-dep=yes",second)
        self.assertEqual(s.checked_receipt(self.root,"A")["job_id"],"810110")
        receipt = s.checked_receipt(self.root,"B")
        self.assertEqual(receipt["parent_submission_sha256"],s.io.sha(self.root/"submission-A.json"))
        count = len(self.calls)
        self.assertEqual(self.sender.submit()["status"],"already_accepted")
        self.assertEqual(len(self.calls),count)

    def test_partial_a_acceptance_retries_only_b_and_allows_reduced_throttle(self):
        original = self.sender.conflicts
        def queue(stage_a):
            if stage_a:
                raise RuntimeError("interruption between A and B")
            return original(stage_a)
        with patch.object(self.sender,"conflicts",queue), self.assertRaisesRegex(RuntimeError,"interruption"):
            self.sender.submit()
        self.assertFalse((self.sender.guard/"submission-B.json").exists())
        self.assertEqual(s.checked_receipt(self.root,"A")["job_id"],"810110")
        self.rows = "810110_107|pam4-ti112-balance-a|RUNNING|1|tester\n"
        result = self.sender.submit(2)
        self.assertEqual(self.stages,["A","B"])
        self.assertEqual(result["initial_throttles"],{"A":6,"B":2})
        self.assertEqual(s.checked_receipt(self.root,"B")["dependency"],"afterok:810110")
        self.assertIn("--array=0-107%2",self.calls[-1])

    def test_prequeue_failure_and_conflicts_do_not_consume_a_new_admission(self):
        self.rows = "5|other|RUNNING|1|stranger\n"
        with self.assertRaises(ValueError):
            self.sender.submit()
        self.rows = "5|pam4-another|PENDING|1|tester\n2|other|RUNNING|1|tester\n"
        self.assertEqual(self.sender.submit()["existing_project_jobs"],["5"])
        self.assertFalse(self.stages)
        self.rows = "5|pam4-another|COMPLETED|1|tester\n"
        self.assertEqual(self.sender.submit(1)["initial_throttles"],{"A":1,"B":1})

    def test_late_unrelated_pam4_preserves_accepted_a_and_defers_b(self):
        original = self.sender.conflicts
        def queue(stage_a):
            if stage_a:
                self.rows = "810110_1|pam4-ti112-balance-a|RUNNING|1|tester\n7|pam4-other|PENDING|1|tester\n"
            return original(stage_a)
        with patch.object(self.sender,"conflicts",queue):
            result = self.sender.submit()
        self.assertEqual(result["jobs"],{"A":"810110"})
        self.assertEqual(result["existing_project_jobs"],["7"])
        self.rows = "810110_108|pam4-ti112-balance-a|PENDING|1|tester\n"
        self.assertEqual(self.sender.submit()["existing_project_jobs"],["810110_108"])
        self.rows = "810110_1|different|RUNNING|1|tester\n"
        with self.assertRaisesRegex(ValueError,"stage-A array"):
            self.sender.submit()
        self.assertEqual(self.stages,["A"])

    def test_lost_acknowledgement_or_duplicate_ids_prevent_resubmission(self):
        self.acks["B"] = TimeoutError("lost acknowledgement")
        with self.assertRaises(TimeoutError):
            self.sender.submit()
        self.assertEqual(s.checked_receipt(self.root,"A")["job_id"],"810110")
        self.assertEqual(s.io.read(self.sender.guard/"submission-B.json")["state"],"ambiguous")
        self.assertFalse((self.root/"submission-B.json").exists())
        with self.assertRaisesRegex(ValueError,"reconciliation"):
            self.sender.submit()
        with self.assertRaisesRegex(ValueError,"reconciliation"):
            s.checked_receipt(self.root,"B")
        self.assertEqual(self.stages,["A","B"])

    def test_identical_a_b_ids_are_rejected(self):
        self.acks["B"]=self.acks["A"]
        with self.assertRaisesRegex(ValueError,"Ambiguous"):
            self.sender.submit()
        self.assertFalse((self.root/"submission-B.json").exists())

    def test_registry_only_accepted_receipt_is_repaired_without_new_sbatch(self):
        self.sender.submit()
        (self.root/"submission-A.json").unlink()
        with self.assertRaisesRegex(ValueError,"published"):
            s.checked_receipt(self.root,"A")
        self.assertEqual(self.sender.submit()["status"],"already_accepted")
        self.assertEqual(s.checked_receipt(self.root,"B")["job_id"],"810220")
        self.assertEqual(self.stages,["A","B"])

    def test_missing_registry_and_changed_mirror_need_reconciliation(self):
        self.sender.submit()
        s.io.atomic(self.root/"submission-A.json",{})
        with self.assertRaisesRegex(ValueError,"Conflicting"):
            self.sender.submit()
        (self.sender.guard/"submission-A.json").unlink()
        with self.assertRaisesRegex(ValueError,"Missing account"):
            self.sender.submit()
        self.assertEqual(self.stages,["A","B"])

    def test_crash_with_durable_intent_blocks_duplicate_sbatch(self):
        self.acks["A"] = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.sender.submit()
        self.assertEqual(s.io.read(self.sender.guard/"submission-A.json")["state"],"submitting")
        with self.assertRaisesRegex(ValueError,"requires Slurm reconciliation"):
            self.sender.submit()
        self.assertEqual(self.stages,["A"])

    def test_binds_b_to_exact_accepted_a_receipt(self):
        self.sender.submit()
        for path in s.paths(self.root,self.sender.guard,"A"):
            changed = s.io.read(path)
            changed["accepted_utc"]="changed"
            s.io.atomic(path,changed)
        with self.assertRaisesRegex(ValueError,"Inconsistent"):
            s.checked_receipt(self.root,"B")
        with self.assertRaisesRegex(ValueError,"Inconsistent"):
            self.sender.submit()
        self.assertEqual(self.stages,["A","B"])

    def test_wrong_account_binding_throttle_and_new_root_blocked(self):
        for n in (0,7,True,1.5):
            with self.assertRaisesRegex(ValueError,"Throttle"):
                self.sender.submit(n)
        self.approval["second_account_fingerprint"]="bad"
        with self.assertRaisesRegex(ValueError,"admission binding"):
            self.sender.submit()
        self.assertFalse(self.stages)
        self.approval["second_account_fingerprint"]=sha256(str(self.home).encode()).hexdigest()
        self.sender.submit()
        new=self.root.with_name(s.PREFIX+"other")
        new.mkdir()
        self.approval["root"]=str(new)
        s.io.atomic(new/"approval.json",self.approval)
        with self.assertRaisesRegex(ValueError,"Inconsistent"):
            s.Submitter(self.sender.core,new,runner=self.fake).submit()
        self.assertEqual(self.stages,["A","B"])

    def test_readers_retry_during_positive_receipt_publication(self):
        self.sender.submit()
        registry,mirror=s.paths(self.root,self.sender.guard,"B")
        record=s.io.read(mirror)
        mirror.unlink()
        with patch.object(s.time,"sleep",side_effect=lambda _:s.io.atomic(mirror,record)) as wait:
            self.assertEqual(s.checked_receipt(self.root,"B",wait_seconds=5)["job_id"],"810220")
        wait.assert_called_once()
        self.assertEqual(registry.read_bytes(),mirror.read_bytes())

    def test_orphan_b_is_not_used_for_a_fresh_chain(self):
        self.sender.guard.mkdir(parents=True)
        s.io.atomic(self.sender.guard/"submission-B.json",dict(state="accepted"))
        with self.assertRaisesRegex(ValueError,"Orphan"):
            self.sender.submit()
        self.assertFalse(self.stages)


if __name__=="__main__":
    unittest.main()

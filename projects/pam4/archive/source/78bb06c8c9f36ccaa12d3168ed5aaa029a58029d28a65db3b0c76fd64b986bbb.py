"""Exercise admission and durable receipt recovery without a live queue."""
import os
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

import dummy_submit as s


class ArraySubmitTests(unittest.TestCase):
    def setUp(self):
        directory = Path(tempfile.gettempdir()).resolve()/("ti112-dummy-queue-" + uuid4().hex)
        directory.mkdir()
        self.addCleanup(shutil.rmtree, directory)
        self.home = directory/"second"
        self.root = self.home/"ecen720_28nm"/"runs"/(s.PREFIX+"test")
        self.root.mkdir(parents=True)
        package = self.home/"package"
        package.mkdir()
        (package/"SHA256SUMS.txt").write_bytes(b"test manifest")
        self.enterContext(patch.object(s, "HERE", package))
        self.enterContext(patch.object(s.predecessor, "HERE", package))
        self.enterContext(patch.object(s.predecessor.predecessor, "HERE", package))
        self.enterContext(patch.object(s.io, "local_identity", return_value=("tester", self.home)))
        self.enterContext(patch.object(s.sampler, "second_account", return_value="fixture_identity"))
        self.enterContext(patch.dict(os.environ, {"SBATCH_DEPENDENCY": "afterok:1", "SQUEUE_USERS": "other"}))
        self.approval = dict(approved=True, cases=72, root=str(self.root), second_account_fingerprint="fixture_identity",
                             second_account_proof_sha256=s.SECOND_APPROVAL_SHA, max_concurrent_cpus=6,
                             manifest_sha256=s.io.sha(package/"SHA256SUMS.txt"))
        s.io.atomic(self.root/"approval.json", self.approval)
        self.rows = ""
        self.ack = "811234;olympus\n"
        self.calls = []
        self.core = SimpleNamespace(verify_approval=self.verify)
        self.sender = s.Submitter(self.core, self.root, self.fake)
        self.registry, self.mirror = s.receipt_paths(self.root, self.sender.guard)

    def verify(self, root, deep):
        self.assertTrue(deep)
        return s.io.read(root/"approval.json")

    def fake(self, argv, **kwargs):
        self.calls.append(argv)
        env = kwargs["env"]
        self.assertNotIn("SBATCH_DEPENDENCY", env)
        self.assertNotIn("SQUEUE_USERS", env)
        if argv[0] == "squeue":
            self.assertIn("tester", argv)
            self.assertIn("--array", argv)
            return SimpleNamespace(returncode=0, stdout=self.rows.encode(), stderr=b"")
        self.assertEqual(argv[0], "sbatch")
        self.assertFalse(self.mirror.exists())
        self.assertEqual(s.io.read(self.registry)["state"], "submitting")
        self.assertEqual(env["PAM4_DUMMY_ROOT"], str(self.root))
        self.assertEqual(env["PAM4_DUMMY_PACKAGE"], str(s.HERE))
        if isinstance(self.ack, Exception):
            raise self.ack
        return SimpleNamespace(returncode=0, stdout=self.ack.encode(), stderr=b"")

    def test_queues_independent_array_even_with_unrelated_jobs(self):
        self.rows = "200|other|RUNNING|6|tester\n"
        result = self.sender.submit()
        self.assertEqual(result, dict(status="accepted", job_id="811234", cases=72, initial_throttle=6,
                                     array="0-71%6", dependency=None))
        argv = self.calls[-1]
        for flag in ("--parsable", "--array=0-71%6", "--cpus-per-task=1", "--nodes=1", "--ntasks=1",
                     "--mem=8G", "--time=02:00:00", "--qos=olympus-academic", "--no-requeue"):
            self.assertIn(flag, argv)
        self.assertFalse(any(word.startswith("--dependency") for word in argv))
        self.assertEqual(argv[-1], str(s.HERE/"dummy.sbatch"))
        self.assertEqual(self.mirror.read_bytes(), self.registry.read_bytes())
        self.assertEqual(s.checked_receipt(self.root)["job_id"], result["job_id"])
        self.assertEqual(self.sender.submit()["status"], "already_accepted")
        self.assertEqual(len(self.calls), 2)

    def test_competing_pam4_deferred_before_creating_intent(self):
        self.rows = "510_0|pam4-ti112-balance-b|PENDING|1|tester\n"
        self.assertEqual(self.sender.submit(), dict(status="deferred_existing_project", existing_project_jobs=["510_0"]))
        self.assertFalse(self.registry.exists())
        self.rows = "510_0|pam4-ti112-balance-b|COMPLETED|1|tester\n"
        self.assertEqual(self.sender.submit(3)["array"], "0-71%3")

    def test_queue_owner_and_throttle(self):
        self.rows = "15|other|RUNNING|1|stranger\n"
        with self.assertRaises(ValueError):
            self.sender.submit()
        for throttle in (7, 0, True):
            with self.assertRaises(ValueError):
                self.sender.submit(throttle)
        self.assertFalse(self.registry.exists())

    def test_ambiguous_reply_blocks_second_sbatch(self):
        self.ack = "accepted 811234\n"
        with self.assertRaises(ValueError):
            self.sender.submit()
        self.assertEqual(s.io.read(self.registry)["state"], "ambiguous")
        self.assertFalse(self.mirror.exists())
        with self.assertRaises(ValueError):
            self.sender.submit()
        self.assertEqual(len(self.calls), 2)

    def test_lost_transport_saved_for_reconciliation(self):
        self.ack = TimeoutError("fixture")
        with self.assertRaises(TimeoutError):
            self.sender.submit()
        self.assertEqual(s.io.read(self.registry)["command"]["exception"], "TimeoutError")
        with self.assertRaises(ValueError):
            s.checked_receipt(self.root)

    def test_only_latest_accepted_registry_can_restore_a_mirror(self):
        self.sender.submit()
        self.mirror.unlink()
        self.assertEqual(self.sender.submit()["status"], "already_accepted")
        self.assertEqual(self.mirror.read_bytes(), self.registry.read_bytes())
        self.mirror.write_bytes(b"{}")
        with self.assertRaises(ValueError):
            self.sender.submit()
        self.registry.unlink()
        with self.assertRaises(ValueError):
            self.sender.submit()
        self.assertEqual(len(self.calls), 2)

    def test_rejects_second_run_and_other_accounts(self):
        self.sender.submit()
        other = self.root.with_name(s.PREFIX+"other")
        other.mkdir()
        s.io.atomic(other/"approval.json", dict(self.approval, root=str(other)))
        with self.assertRaises(ValueError):
            s.Submitter(self.core, other, self.fake).submit()
        with patch.object(s.sampler, "second_account", side_effect=ValueError("different account")):
            with self.assertRaises(ValueError):
                s.Submitter(self.core, self.root, self.fake)
        self.assertEqual(len(self.calls), 2)

    def test_registry_and_submit_script_are_specific_to_dummy_switches(self):
        self.assertNotEqual(s.REGISTRY, s.predecessor.REGISTRY)
        self.assertEqual(self.sender.guard, self.home/"ECEN721"/s.predecessor.sampler.GUARD)
        unrelated = self.sender.guard/s.predecessor.REGISTRY
        unrelated.parent.mkdir(exist_ok=True, parents=True)
        s.io.atomic(unrelated, {"state": "accepted", "job_id": "793925"})
        result = self.sender.submit()
        self.assertEqual(s.io.read(unrelated)["job_id"], "793925")
        self.assertNotEqual(result["job_id"], "793925")
        self.assertEqual(self.calls[-1][-1], str(s.HERE/"dummy.sbatch"))
        self.assertEqual(s.io.read(self.registry)["schema"], "ti112_primary_dummy_submission_20261129")

    def test_only_full_72_case_approval_can_dispatch(self):
        s.io.atomic(self.root/"approval.json", dict(self.approval, cases=71))
        with self.assertRaises(ValueError):
            self.sender.submit()
        self.assertFalse(self.calls)

    def test_wrong_approval_is_not_submitted(self):
        s.io.atomic(self.root/"approval.json", dict(self.approval, second_account_proof_sha256="incorrect"))
        with self.assertRaises(ValueError):
            self.sender.submit()
        self.assertFalse(self.calls)


if __name__ == "__main__":
    unittest.main()

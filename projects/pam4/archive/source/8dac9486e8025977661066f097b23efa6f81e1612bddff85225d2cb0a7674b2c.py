"""Exercise admission and durable receipt recovery without a live queue."""
import os
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

import iso_submit as s


class AccountBindingTests(unittest.TestCase):
    def test_requires_original_first_account_proof_and_package_under_home(self):
        parent = SimpleNamespace(FIRST_ADMISSION=s.FIRST_ADMISSION, first_account=lambda owner, home: ("proof", owner, home))
        home = Path.cwd()
        with patch.dict(sys.modules, {"iso_case": SimpleNamespace(parent=parent)}):
            with patch.object(s, "HERE", home/"staging"):
                self.assertEqual(s.first_account("owner", home), ("proof", "owner", home))
                with self.assertRaises(ValueError):
                    s.first_account("owner", home/"other")
                parent.FIRST_ADMISSION = "wrong"
                with self.assertRaises(ValueError):
                    s.first_account("owner", home)


class ArraySubmitTests(unittest.TestCase):
    def setUp(self):
        directory = Path(tempfile.gettempdir()).resolve()/("ti112-cml-input-iso-queue-" + uuid4().hex)
        directory.mkdir()
        self.addCleanup(shutil.rmtree, directory)
        self.home = directory/"first"
        self.root = self.home/"ecen720_28nm"/"runs"/(s.PREFIX+"test")
        self.root.mkdir(parents=True)
        package = self.home/"package"
        package.mkdir()
        (package/"SHA256SUMS.txt").write_bytes(b"test manifest")
        self.enterContext(patch.object(s, "HERE", package))
        self.enterContext(patch.object(s.io, "local_identity", return_value=("tester", self.home)))
        self.enterContext(patch.object(s, "first_account", return_value="fixture_identity"))
        self.enterContext(patch.dict(os.environ, {"SBATCH_DEPENDENCY": "afterok:1", "SQUEUE_USERS": "other"}))
        self.approval = dict(approved=True, root=str(self.root), first_account_fingerprint="fixture_identity",
                             first_account_admission_sha256=s.FIRST_ADMISSION, max_concurrent_cpus=6, cases=72,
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
        self.assertEqual(env["PAM4_ISO_ROOT"], str(self.root))
        self.assertEqual(env["PAM4_ISO_PACKAGE"], str(s.HERE))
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
        self.assertEqual(argv[-1], str(s.HERE/"iso.sbatch"))
        self.assertEqual(self.mirror.read_bytes(), self.registry.read_bytes())
        self.assertEqual(s.checked_receipt(self.root)["job_id"], result["job_id"])
        self.assertEqual(self.sender.submit()["status"], "already_accepted")
        self.assertEqual(len(self.calls), 2)

    def test_receipt_and_slurm_comment_are_specific_to_cml_input_iso(self):
        self.sender.submit()
        ticket = s.checked_receipt(self.root)
        self.assertEqual(self.registry.name, "cml-input-iso-submission-20261129.json")
        self.assertEqual(self.sender.guard, self.home/"ECEN721"/s.grid.GUARD)
        self.assertEqual(ticket["comment"], "ti112cmlinputiso:" + s.io.sha(self.root/"approval.json"))
        self.assertIn("--comment=" + ticket["comment"], self.calls[-1])
        self.assertIn("--job-name=pam4-ti112-cml-input-iso", self.calls[-1])

    def test_optional_exact_dependency_ignores_only_the_predecessor(self):
        self.rows = "796891_71|pam4-ti112-diff-shunt|COMPLETING|1|tester\n"
        self.assertEqual(self.sender.submit()["status"], "deferred_existing_project")
        self.rows += "810010_0|pam4-other|RUNNING|1|tester\n"
        self.assertEqual(self.sender.submit(afterok="796891")["existing_project_jobs"], ["810010_0"])
        self.rows = self.rows.splitlines(keepends=True)[0]
        result = self.sender.submit(afterok="796891")
        self.assertEqual(result["dependency"], "afterok:796891")
        self.assertIn("--dependency=afterok:796891", self.calls[-1])
        self.assertIn("--kill-on-invalid-dep=yes", self.calls[-1])
        self.assertEqual(s.checked_receipt(self.root)["dependency"], result["dependency"])
        self.assertEqual(self.sender.submit()["status"], "already_accepted")
        self.assertEqual(self.sender.submit(afterok="796891")["status"], "already_accepted")
        packet = s.io.read(self.mirror)
        with self.assertRaises(ValueError):
            s.accepted(dict(packet, dependency=None), self.root, packet["approval_sha256"])

    def test_foreign_predecessor_is_rejected_before_query(self):
        for foreign in ("796129", "794080"):
            with self.subTest(foreign=foreign), self.assertRaises(ValueError):
                self.sender.submit(afterok=foreign)
        self.assertFalse(self.calls)
        self.sender.submit()
        with self.assertRaisesRegex(ValueError, "different dependency"):
            self.sender.submit(afterok="796891")
        self.assertEqual(len(self.calls), 2)

    def test_measured_control_cannot_be_reused_as_new_array_id(self):
        self.ack = "794080;olympus\n"
        with self.assertRaisesRegex(ValueError, "Ambiguous Slurm reply"):
            self.sender.submit()
        self.assertEqual(s.io.read(self.registry)["state"], "ambiguous")
        self.assertFalse(self.mirror.exists())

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
        with patch.object(s, "first_account", side_effect=ValueError("different account")):
            with self.assertRaises(ValueError):
                s.Submitter(self.core, self.root, self.fake)
        self.assertEqual(len(self.calls), 2)

    def test_wrong_approval_is_not_submitted(self):
        for field, value in (("first_account_admission_sha256", "incorrect"),
                             ("first_account_fingerprint", "other"), ("cases", 71),
                             ("max_concurrent_cpus", 7)):
            with self.subTest(field=field):
                s.io.atomic(self.root/"approval.json", dict(self.approval, **{field: value}))
                with self.assertRaises(ValueError):
                    self.sender.submit()
        self.assertFalse(self.calls)


if __name__ == "__main__":
    unittest.main()

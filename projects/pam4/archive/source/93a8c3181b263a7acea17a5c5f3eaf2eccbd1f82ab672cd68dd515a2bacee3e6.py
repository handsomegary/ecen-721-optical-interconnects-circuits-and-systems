"""Exercise both sealed publishers and their cross-root dependency with a synthetic Slurm."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

import acquisition_submit as queue


class AcquisitionSubmission(unittest.TestCase):
    def setUp(self):
        temporary = Path(tempfile.gettempdir()).resolve()/("ti112-acquisition-"+uuid4().hex)
        temporary.mkdir()
        self.addCleanup(shutil.rmtree, temporary)
        self.home = temporary/"second"
        self.guard = self.home/"ECEN721"/queue.sampler.GUARD
        self.packages, self.roots = {}, {}
        self.calls, self.rows, self.acks = [], "", {"A": "881234;olympus\n", "B": "881300\n"}
        for stage in ("A", "B"):
            package = self.home/("unzip-"+stage)/queue.PACKAGES[stage]
            root = self.home/"ecen720_28nm"/"runs"/(queue.PREFIXES[stage]+"test")
            self.packages[stage], self.roots[stage] = package, root
            package.mkdir(parents=True)
            root.mkdir(parents=True)
            pins = {str(i): sha256(f"{stage}{i}".encode()).hexdigest() for i in range(72)}
            auth = dict(stage=stage, execution_account="second", portable_sha256=pins)
            if stage == "B":
                auth["predecessor_manifest_sha256"] = queue.io.sha(self.packages["A"]/"SHA256SUMS.txt")
            queue.io.atomic(package/"AUTHORIZATION.json", auth)
            auth_sha = queue.io.sha(package/"AUTHORIZATION.json")
            (package/"SHA256SUMS.txt").write_bytes((auth_sha+"  AUTHORIZATION.json\n").encode())
            queue.io.atomic(root/"approval.json", dict(
                stage=stage, root=str(root), approved=True, cases=72, max_concurrent_cpus=6,
                second_account_fingerprint="second", second_account_proof_sha256=queue.SECOND_APPROVAL_SHA,
                authorization_sha256=auth_sha, manifest_sha256=queue.io.sha(package/"SHA256SUMS.txt"), portable_sha256=pins))
        self.enterContext(patch.object(queue.io, "local_identity", return_value=("tester", self.home)))
        self.enterContext(patch.object(queue.dummy, "second_account", return_value="second"))
        self.enterContext(patch.dict(os.environ, dict(PAM4_PHASE_PACKAGE=str(self.packages["A"]),
                                                       SBATCH_DEPENDENCY="afterok:2", SQUEUE_USERS="other")))
        self.core = SimpleNamespace(verify_approval=self.verify)

    def verify(self, root, deep):
        self.assertTrue(deep)
        return queue.io.read(root/"approval.json")

    def command(self, argv, **kwargs):
        self.calls.append(argv)
        env = kwargs["env"]
        self.assertNotIn("SBATCH_DEPENDENCY", env)
        self.assertNotIn("SQUEUE_USERS", env)
        if argv[0] == "squeue":
            self.assertIn("--array", argv)
            self.assertIn("tester", argv)
            return SimpleNamespace(returncode=0, stdout=self.rows.encode(), stderr=b"")
        self.assertEqual(argv[0], "sbatch")
        stage = queue.package_stage(queue.HERE)
        self.assertEqual(env["PAM4_ACQUISITION_ROOT"], str(self.roots[stage]))
        self.assertEqual(env["PAM4_ACQUISITION_PACKAGE"], str(self.packages[stage]))
        if stage == "B":
            self.assertEqual(env["PAM4_PHASE_PACKAGE"], str(self.packages["A"]))
        self.assertEqual(queue.io.read(self.registry(stage))["state"], "submitting")
        self.assertFalse(self.mirror(stage).exists())
        reply = self.acks[stage]
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(returncode=0, stdout=reply.encode(), stderr=b"")

    def registry(self, stage):
        return self.guard/queue.REGISTRIES[stage]

    def mirror(self, stage):
        return self.roots[stage]/"submission.json"

    def submit(self, stage, throttle=6, **overrides):
        options = dict(predecessor_root=self.roots["A"] if stage == "B" else None)
        options.update(overrides)
        with patch.object(queue, "HERE", self.packages[stage]):
            return queue.Submitter(self.core, self.roots[stage], self.command, **options).submit(throttle)

    def receipt(self, stage):
        with patch.object(queue, "HERE", self.packages[stage]):
            return queue.checked_receipt(self.roots[stage])

    def test_two_independent_seals_and_one_chained_queue_submission(self):
        self.rows = "77|other-project|RUNNING|40|tester\n"
        self.assertIsNone(self.submit("A")["dependency"])
        first = self.calls[-1]
        self.rows += "881234_71|pam4-ti112-primary-phase|PENDING|1|tester\n"
        self.assertEqual(self.submit("B", 3)["dependency"], "afterok:881234")
        second = self.calls[-1]
        for stage, argv in (("A", first), ("B", second)):
            for flag in ("--nodes=1", "--ntasks=1", "--cpus-per-task=1", "--mem=8G", "--time=02:00:00",
                         "--partition=adademic", "--qos=olympus-academic", "--account=all", "--no-requeue",
                         "--job-name="+queue.JOB_NAMES[stage]):
                self.assertIn(flag, argv)
            self.assertEqual(argv[-1], str(self.packages[stage]/"acquisition.sbatch"))
            self.assertEqual(self.mirror(stage).read_bytes(), self.registry(stage).read_bytes())
            self.assertEqual(self.receipt(stage)["schema"], queue.SCHEMAS[stage])
            self.assertEqual(self.submit(stage)["status"], "already_accepted")
        self.assertIn("--array=0-71%6", first)
        self.assertIn("--array=0-71%3", second)
        self.assertFalse(any(flag.startswith(("--dependency", "--kill-on-invalid-dep")) for flag in first))
        self.assertIn("--dependency=afterok:881234", second)
        self.assertIn("--kill-on-invalid-dep=yes", second)
        packet = self.receipt("B")
        self.assertEqual(packet["predecessor_root"], str(self.roots["A"]))
        self.assertEqual(packet["parent_array_id"], self.receipt("A")["job_id"])
        self.assertEqual(packet["parent_submission_sha256"], queue.io.sha(self.registry("A")))
        self.assertEqual(packet["parent_approval_sha256"], queue.io.sha(self.roots["A"]/"approval.json"))
        self.assertEqual(packet["parent_manifest_sha256"], queue.io.sha(self.packages["A"]/"SHA256SUMS.txt"))
        self.assertEqual(len(self.calls), 4)

    def test_wrong_root_missing_registry_and_wrong_predecessor_are_rejected(self):
        for bad in (None, self.roots["A"], self.roots["B"]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.submit("B", predecessor_root=bad)
        with self.assertRaises(ValueError):
            self.submit("A", predecessor_root=self.roots["A"])
        self.assertFalse(self.calls)
        self.submit("A")
        self.registry("A").unlink()
        with self.assertRaises(ValueError):
            self.submit("B")
        with self.assertRaises(ValueError):
            self.submit("A")
        self.assertEqual(len(self.calls), 2)

    def test_other_pam4_job_defers_b_and_foreign_owner_or_wrong_name_fails(self):
        self.submit("A")
        self.rows = "881234|pam4-ti112-primary-phase|RUNNING|1|tester\n700_3|other-pam4|PENDING|1|tester\n"
        self.assertEqual(self.submit("B"), dict(status="deferred_existing_project", existing_project_jobs=["700_3"]))
        for row in ("881234|stale-id|RUNNING|1|tester", "77|other|RUNNING|1|someone-else"):
            self.rows = row+"\n"
            with self.assertRaises(ValueError):
                self.submit("B")
        self.assertFalse(self.registry("B").exists())

    def test_truncated_or_altered_phase_records_cannot_be_dependencies(self):
        self.submit("A")
        original = self.registry("A").read_bytes()
        self.mirror("A").write_bytes(b"{}")
        with self.assertRaises(ValueError):
            self.submit("B")
        self.mirror("A").write_bytes(original)
        bad = queue.io.read(self.mirror("A"))
        bad["job_id"] = "98654"
        for path in (self.registry("A"), self.mirror("A")):
            queue.io.atomic(path, bad)
        with self.assertRaises(ValueError):
            self.submit("B")
        self.assertFalse(self.registry("B").exists())

    def test_conflicting_or_mutated_authorization_cannot_release_b(self):
        self.submit("A")
        self.submit("B")
        target = self.packages["A"]/"SHA256SUMS.txt"
        original = target.read_bytes()
        target.write_bytes(original+b"unexpected\n")
        with self.assertRaises(ValueError):
            self.receipt("B")
        target.write_bytes(original)
        approval = self.roots["A"]/"approval.json"
        queue.io.atomic(approval, dict(queue.io.read(approval), second_account_fingerprint="other"))
        with self.assertRaises(ValueError):
            self.receipt("B")
        self.assertEqual(len(self.calls), 4)

    def test_wrong_edge_flags_even_in_both_receipt_copies_fail(self):
        self.submit("A")
        self.submit("B")
        packet = self.receipt("B")
        packet["argv"].remove("--kill-on-invalid-dep=yes")
        packet["command"]["argv"] = packet["argv"]
        for path in (self.mirror("B"), self.registry("B")):
            queue.io.atomic(path, packet)
        with self.assertRaises(ValueError):
            self.receipt("B")
        with self.assertRaises(ValueError):
            self.submit("B")
        self.assertEqual(len(self.calls), 4)

    def test_ambiguous_phase_ack_retries_neither_array(self):
        self.acks["A"] = TimeoutError("lost acknowledgement")
        with self.assertRaises(TimeoutError):
            self.submit("A")
        self.assertEqual(queue.io.read(self.registry("A"))["state"], "ambiguous")
        for stage in ("A", "B"):
            with self.assertRaises(ValueError):
                self.submit(stage)
        self.assertEqual(len(self.calls), 2)

    def test_edge_cannot_accept_same_id_as_predecessor(self):
        self.submit("A")
        self.acks["B"] = self.acks["A"]
        with self.assertRaises(ValueError):
            self.submit("B")
        self.assertEqual(queue.io.read(self.registry("B"))["state"], "ambiguous")
        with self.assertRaises(ValueError):
            self.submit("B")
        self.assertFalse(self.mirror("B").exists())
        self.assertEqual(len(self.calls), 4)

    def test_can_restore_mirror_only_for_original_accepted_root(self):
        self.submit("A")
        self.mirror("A").unlink()
        self.assertEqual(self.submit("A")["status"], "already_accepted")
        self.assertEqual(self.mirror("A").read_bytes(), self.registry("A").read_bytes())
        original = self.roots["A"]
        another = original.with_name(queue.PREFIXES["A"]+"another")
        another.mkdir()
        queue.io.atomic(another/"approval.json", dict(queue.io.read(original/"approval.json"), root=str(another)))
        self.roots["A"] = another
        with self.assertRaises(ValueError):
            self.submit("A")
        self.assertEqual(len(self.calls), 2)

    def test_bad_throttle_or_approval_stops_before_queue(self):
        for throttle in (0, 7, True):
            with self.assertRaises(ValueError):
                self.submit("A", throttle)
        path = self.roots["A"]/"approval.json"
        original = queue.io.read(path)
        for wrong in (dict(stage="B"), dict(approved=False), dict(cases=71),
                      dict(second_account_proof_sha256="wrong"), dict(portable_sha256={})):
            queue.io.atomic(path, dict(original, **wrong))
            with self.assertRaises(ValueError):
                self.submit("A")
        self.assertFalse(self.calls)


if __name__ == "__main__":
    unittest.main()

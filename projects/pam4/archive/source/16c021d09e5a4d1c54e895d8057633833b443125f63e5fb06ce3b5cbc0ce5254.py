"""Exercise first-account submission and durable acknowledgment with a fake scheduler."""
from hashlib import sha256
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

import submit_study as queue
import study_run as run


class FirstAccountSubmission(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.gettempdir()).resolve()/("cml-b2-transfer-" + uuid4().hex)
        self.home.mkdir()
        self.addCleanup(shutil.rmtree, self.home)
        self.root = self.home/"ecen720_28nm"/"runs"/(queue.ROOT_NAME)
        self.package = self.home/queue.PACKAGE
        for directory in (self.root, self.package):
            directory.mkdir(parents=True)
        self.registry = self.home/"ECEN721"/queue.provider.GUARD/queue.REGISTRY
        self.mirror = self.root/"submission.json"
        who = dict(execution_account="first", first_account_fingerprint="local-fixture",
                   first_account_admission_sha256="a"*64)
        pins = {str(i): sha256(str(i).encode()).hexdigest() for i in range(queue.CASES)}
        self.decision = {"execute":True, "report_sha256":"1"*64, "comparison_sha256":"2"*64}
        self.admission = self.enterContext(patch.object(queue.admission,"verified_decision",return_value=self.decision))
        auth = self.package/"AUTHORIZATION.json"
        queue.io.atomic(auth, dict(stage=queue.STAGE, execution_account="first", portable_sha256=pins))
        manifest = self.package/"SHA256SUMS.txt"
        manifest.write_bytes((queue.io.sha(auth) + "  AUTHORIZATION.json\n").encode())
        queue.io.atomic(self.root/"approval.json", dict(approved=True, stage=queue.STAGE, root=str(self.root),
                        admission_834782=self.decision, admission_sha256=queue.evidence_sha256(self.decision),
                        cases=queue.CASES, max_concurrent_cpus=5, portable_sha256=pins, manifest_sha256=queue.io.sha(manifest),
                        authorization_sha256=queue.io.sha(auth), **who))
        self.enterContext(patch.object(queue, "HERE", self.package))
        self.enterContext(patch.object(queue.io, "local_identity", return_value=("tester", self.home)))
        self.enterContext(patch.object(queue, "account_fields", return_value=who))
        self.calls = []
        self.rows = ""
        self.ack = "900100;cluster\n"
        self.core = SimpleNamespace(verify_approval=lambda root, deep: self.assertTrue(deep))

    def scheduler(self, argv, **kwargs):
        self.calls.append(argv)
        if argv[0] == "squeue":
            return SimpleNamespace(returncode=0, stdout=self.rows.encode(), stderr=b"")
        self.assertEqual(argv[0], "sbatch")
        self.assertEqual(queue.io.read(self.registry)["state"], "submitting")
        self.assertEqual(kwargs["env"]["PAM4_STUDY_PACKAGE"], str(self.package))
        self.assertEqual(kwargs["env"]["PAM4_STUDY_ROOT"], str(self.root))
        return SimpleNamespace(returncode=0, stdout=self.ack.encode(), stderr=b"")

    def submit(self, lanes=5):
        return queue.Submitter(self.core, self.root, self.scheduler).submit(lanes)

    def test_independent_admission_restores_mirror_without_second_submit(self):
        self.rows = "1121|other-project|RUNNING|12|tester\n"
        self.assertEqual(self.submit()["job_id"], "900100")
        receipt = queue.checked_receipt(self.root)
        self.assertIsNone(receipt["dependency"])
        self.assertEqual(receipt["execution_account"], "first")
        for flag in ("--array=0-23%5", "--cpus-per-task=1", "--mem=8G", "--time=03:00:00",
                     "--qos=olympus-academic", "--job-name=pam4-ti112-cml-b2-transfer-acct1"):
            self.assertIn(flag, receipt["argv"])
        self.assertFalse(any(x.startswith("--dependency") for x in receipt["argv"]))
        self.mirror.unlink()
        self.assertEqual(self.submit()["status"], "already_accepted")
        self.assertEqual(self.mirror.read_bytes(), self.registry.read_bytes())
        self.assertEqual([c[0] for c in self.calls], ["squeue", "sbatch"])

    def test_missing_negative_or_changed_evidence_cannot_submit(self):
        self.admission.side_effect = FileNotFoundError("awaiting 834782")
        with self.assertRaises(FileNotFoundError):
            self.submit()
        self.admission.side_effect = None
        for decision in (dict(self.decision, execute=False), dict(self.decision, comparison_sha256="3"*64)):
            self.admission.return_value = decision
            with self.assertRaises(ValueError):
                self.submit()
        self.assertEqual(self.calls, [])
        self.assertFalse(self.registry.exists())

    def test_existing_acceptance_is_bound_to_evidence(self):
        self.submit()
        receipt = queue.checked_receipt(self.root)
        self.assertEqual(receipt["admission_sha256"],queue.evidence_sha256(self.decision))
        self.admission.return_value = dict(self.decision, report_sha256="4"*64)
        with self.assertRaises(ValueError):
            queue.checked_receipt(self.root)
        with self.assertRaises(ValueError):
            self.submit()
        self.assertEqual([call[0] for call in self.calls], ["squeue","sbatch"])

    def test_project_overlap_defers_and_sixth_cpu_rejected(self):
        self.rows = "900120_3|pam4-one-case|PENDING|1|tester\n"
        self.assertEqual(self.submit()["existing_project_jobs"], ["900120_3"])
        with self.assertRaises(ValueError):
            self.submit(6)
        self.assertEqual([c[0] for c in self.calls], ["squeue"])
        self.assertFalse(self.registry.exists())

    def test_approval_template_preserves_approved_bytes_and_fixed_root(self):
        path = self.root / "approval.json"
        approved = queue.io.read(path)
        raw = path.read_bytes()
        with patch.object(run, "approval_record", return_value=dict(approved, approved=False)):
            self.assertEqual(run.approval_template(self.root), approved)
            self.assertEqual(path.read_bytes(), raw)
            queue.io.atomic(path, dict(approved, cases=2))
            with self.assertRaises(ValueError):
                run.approval_template(self.root)
        alternative = self.root.with_name(queue.PREFIX + "different")
        alternative.mkdir()
        with self.assertRaises(ValueError):
            queue.validate_root(alternative, self.home)


    def test_mismatched_account_and_ambiguous_ack_fail_closed(self):
        auth_path = self.root/"approval.json"
        good = queue.io.read(auth_path)
        queue.io.atomic(auth_path, dict(good, execution_account="second"))
        with self.assertRaises(ValueError):
            self.submit()
        self.assertEqual(self.calls, [])
        queue.io.atomic(auth_path, good)
        self.ack = "900100\n900101\n"
        with self.assertRaises(ValueError):
            self.submit()
        self.assertEqual(queue.io.read(self.registry)["state"], "ambiguous")
        with self.assertRaises(ValueError):
            self.submit()
        self.assertFalse(self.mirror.exists())
        self.assertEqual([c[0] for c in self.calls], ["squeue", "sbatch"])

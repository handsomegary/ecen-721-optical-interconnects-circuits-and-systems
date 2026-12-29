"""Exercise second-account submission and durable acknowledgment with a fake scheduler."""
from hashlib import sha256
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

import submit_study as queue


class SecondAccountSubmission(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.gettempdir()).resolve()/("cml-tgpc-" + uuid4().hex)
        self.home.mkdir()
        self.addCleanup(shutil.rmtree, self.home)
        self.root = self.home/"ecen720_28nm"/"runs"/(queue.ROOT_NAME)
        self.package = self.home/queue.PACKAGE
        for directory in (self.root, self.package):
            directory.mkdir(parents=True)
        self.registry = self.home/"ECEN721"/queue.provider.GUARD/queue.REGISTRY
        self.mirror = self.root/"submission.json"
        who = dict(execution_account="second", second_account_fingerprint="local-fixture",
                   second_account_proof_sha256="a"*64)
        pins = {str(i): sha256(str(i).encode()).hexdigest() for i in range(queue.CASES)}
        auth = self.package/"AUTHORIZATION.json"
        queue.io.atomic(auth, dict(stage=queue.STAGE, execution_account="second", portable_sha256=pins))
        manifest = self.package/"SHA256SUMS.txt"
        manifest.write_bytes((queue.io.sha(auth) + "  AUTHORIZATION.json\n").encode())
        queue.io.atomic(self.root/"approval.json", dict(approved=True, stage=queue.STAGE, root=str(self.root),
                        cases=queue.CASES, max_concurrent_cpus=6, portable_sha256=pins, manifest_sha256=queue.io.sha(manifest),
                        authorization_sha256=queue.io.sha(auth), **who))
        self.enterContext(patch.object(queue, "HERE", self.package))
        self.enterContext(patch.object(queue.io, "local_identity", return_value=("tester", self.home)))
        self.enterContext(patch.object(queue, "account_fields", return_value=who))
        import study_design
        self.prev=self.root.parent/"pam4_ti112_cml_pcross_acct2_tt_20261216.from852260"
        self.prev.mkdir()
        for key,name in (("PCROSS_REPORT","study_report.json"),("PCROSS_PAIR","paired_comparison.json")):
            path=self.prev/name
            path.write_bytes(name.encode())
            self.enterContext(patch.object(study_design,key,queue.io.sha(path)))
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

    def submit(self, lanes=6):
        return queue.Submitter(self.core, self.root, self.scheduler).submit(lanes)

    def test_independent_admission_restores_mirror_without_second_submit(self):
        self.rows = ""
        self.assertEqual(self.submit()["job_id"], "900100")
        receipt = queue.checked_receipt(self.root)
        self.assertIsNone(receipt["dependency"])
        self.assertEqual(receipt["execution_account"], "second")
        for flag in ("--array=0-5%6", "--cpus-per-task=1", "--mem=8G", "--time=03:00:00",
                     "--qos=olympus-academic", "--job-name=pam4-ti112-cml-tgpc-acct2"):
            self.assertIn(flag, receipt["argv"])
        self.assertFalse(any(x.startswith("--dependency") for x in receipt["argv"]))
        self.mirror.unlink()
        self.assertEqual(self.submit()["status"], "already_accepted")
        self.assertEqual(self.mirror.read_bytes(), self.registry.read_bytes())
        self.assertEqual([c[0] for c in self.calls], ["squeue", "sbatch"])

    def test_project_overlap_defers_and_seventh_cpu_rejected(self):
        self.rows = "900120_3|pam4-one-case|PENDING|1|tester\n"
        self.assertEqual(self.submit()["existing_project_jobs"], ["900120_3"])
        with self.assertRaises(ValueError):
            self.submit(7)
        self.assertEqual([c[0] for c in self.calls], ["squeue"])
        self.assertFalse(self.registry.exists())

    def test_mismatched_account_and_ambiguous_ack_fail_closed(self):
        auth_path = self.root/"approval.json"
        good = queue.io.read(auth_path)
        queue.io.atomic(auth_path, dict(good, execution_account="first"))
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

    def test_cli_defaults_to_six_independent_cases(self):
        args = queue.arguments(["--root", str(self.root)])
        self.assertEqual((queue.CASES, queue.MAX_LANES, args.max_parallel), (6, 6, 6))
        self.assertEqual(queue.ROOT_NAME, queue.PACKAGE.lower() + ".from852260")
        self.assertEqual(self.root, queue.validate_root(args.root, self.home))
        self.assertIn("SLURM_ARRAY_TASK_ID < 6", Path(__file__).with_name("study.sbatch").read_text())
        for array, dependency in (("0-5%6", "afterok:852260"), ("0-23%6", None), ("0-5%7", None)):
            with self.assertRaises(ValueError):
                queue.submission_argv(self.package, self.root, "0"*64, array, dependency)
        self.assertFalse(self.calls)

    def test_reduced_throttle_and_existing_receipt_are_respected(self):
        first = self.submit(3)
        self.assertEqual(first["array"], "0-5%3")
        self.assertEqual(first["cases"], 6)
        self.assertIsNone(first["dependency"])
        self.assertEqual(self.submit()["array"], "0-5%3")
        self.assertEqual([call[0] for call in self.calls], ["squeue", "sbatch"])

    def test_missing_or_changed_854329_stops_before_intent(self):
        for name in ("study_report.json","paired_comparison.json"):
            path=self.prev/name
            old=path.read_bytes()
            path.unlink()
            with self.assertRaisesRegex(ValueError,"854329"):
                self.submit()
            path.write_bytes(old+b" ")
            with self.assertRaisesRegex(ValueError,"854329"):
                self.submit()
            path.write_bytes(old)
        self.assertFalse(self.registry.exists())
        self.assertFalse(self.mirror.exists())
        self.assertEqual([row[0] for row in self.calls],["squeue"]*4)

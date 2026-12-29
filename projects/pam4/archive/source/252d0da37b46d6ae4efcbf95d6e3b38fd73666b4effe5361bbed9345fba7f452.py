"""Exercise integration admission with temporary receipts and a simulated Slurm CLI."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

import ti_submit as submit


PACKAGE = Path(__file__).resolve().parent


class IntegrationAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.gettempdir()).resolve() / ("ti112-submit-" + uuid4().hex)
        self.tmp.mkdir()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home = self.tmp / "first"
        self.root = self.home / "ecen720_28nm" / "runs" / (submit.PREFIX + "test")
        self.root.mkdir(parents=True)
        self.pkg = self.tmp / "pkg"
        self.pkg.mkdir()
        (self.pkg / "SHA256SUMS.txt").write_bytes(b"test manifest\n")
        (self.pkg / "AUTHORIZATION.json").write_text("{}")
        self.approval = dict(approved=True, root=str(self.root),
                             first_account_fingerprint=sha256(str(self.home).encode()).hexdigest(),
                             max_concurrent_cpus=6, manifest_sha256=submit.io.sha(self.pkg / "SHA256SUMS.txt"),
                             authorization_sha256=submit.io.sha(self.pkg / "AUTHORIZATION.json"),
                             portable_sha256={str(i): sha256(bytes([i])).hexdigest() for i in range(submit.CASES)})
        self.core = SimpleNamespace(__file__=str(self.pkg / "ti_run.py"), verify_approval=self.verify)
        self.write_approval()
        self.rows = ""
        self.commands = []
        self.acknowledgement = "801234;olympus\n"
        self.now = "2026-11-21T23:00:00+00:00"
        self.gate_error = None
        override = patch.object(submit, "HERE", self.pkg)
        override.start()
        self.addCleanup(override.stop)

    def verify(self, root):
        self.assertEqual(root, self.root)
        if self.gate_error is not None:
            raise ValueError(self.gate_error)
        return self.approval

    def write_approval(self):
        (self.root / "approval.json").write_text(json.dumps(self.approval))

    def fake_slurm(self, argv, **kwargs):
        self.commands.append(argv)
        kind = argv[0]
        if kind == "squeue":
            self.assertIn("--array", argv)
            self.assertIn("tester", argv)
            return SimpleNamespace(returncode=0, stdout=self.rows.encode(), stderr=b"")
        self.assertEqual(kind, "sbatch")
        receipt = submit.io.read(self.root / "submission.json")
        self.assertEqual(receipt["state"], "submitting")
        self.assertEqual(receipt["approval_sha256"], submit.io.sha(self.root / "approval.json"))
        self.assertEqual(kwargs["env"]["PAM4_TI112_ROOT"], str(self.root))
        self.assertEqual(kwargs["env"]["PAM4_TI112_PACKAGE"], str(self.pkg))
        if isinstance(self.acknowledgement, Exception):
            raise self.acknowledgement
        return SimpleNamespace(returncode=0, stdout=self.acknowledgement.encode(), stderr=b"")

    def dispatch(self, max_parallel=6):
        sender = submit.Submitter(self.core, self.root, runner=self.fake_slurm,
                                  identity=lambda: ("tester", self.home))
        sender.clock = lambda: self.now
        return sender.submit(max_parallel)

    def submitted(self):
        return [cmd for cmd in self.commands if cmd[0] == "sbatch"]

    def test_six_one_cpu_lanes_one_packet(self):
        result = self.dispatch()
        self.assertEqual(result, dict(status="accepted", job_id="801234", cases=18, lanes=6))
        self.assertEqual(len(self.submitted()), 1)
        options = set(self.submitted()[0])
        self.assertTrue({"--array=0-17%6", "--ntasks=1", "--cpus-per-task=1", "--mem=8G", "--no-requeue",
                         "--time=02:00:00", "--qos=olympus-academic"} <= options)
        self.assertEqual(self.submitted()[0][-1], str(self.pkg / "ti.sbatch"))
        self.assertEqual(self.dispatch(), dict(status="already_accepted", job_id="801234"))
        self.assertEqual(len(self.submitted()), 1)

    def test_launcher_visits_all_indices_once(self):
        script = (PACKAGE / "ti.sbatch").read_text(encoding="utf-8")
        self.assertIn("#SBATCH --array=0-17%6", script)
        self.assertIn("#SBATCH --cpus-per-task=1", script)
        self.assertIn('--index "$SLURM_ARRAY_TASK_ID"', script)
        self.assertNotIn('for case_id', script)
        self.assertRegex(script, r'(?m)^set -e')
        self.assertNotIn("sbatch ", script)

    def test_lost_ack_blocks_retry_even_from_another_root(self):
        self.acknowledgement = TimeoutError("lost acknowledgement")
        with self.assertRaises(TimeoutError):
            self.dispatch()
        self.assertEqual(submit.io.read(self.root / "submission.json")["state"], "ambiguous")
        with self.assertRaisesRegex(ValueError, "reconciliation"):
            self.dispatch()
        self.root = self.root.with_name(submit.PREFIX + "another")
        self.root.mkdir()
        self.approval["root"] = str(self.root)
        self.write_approval()
        with self.assertRaisesRegex(ValueError, "reconciliation"):
            self.dispatch()
        self.assertEqual(len(self.submitted()), 1)

    def test_malformed_ack_is_retained(self):
        self.acknowledgement = "801234\nunexpected\n"
        with self.assertRaisesRegex(ValueError, "[Aa]mbiguous"):
            self.dispatch()
        self.assertEqual(submit.io.read(self.root / "submission.json")["state"], "ambiguous")

    def test_capacity_and_queue_owner(self):
        for title in ("frontend-ti112", "other-SAR7"):
            self.rows = f"800192_0|{title}|PENDING|1|tester|olympus-academic|Priority\n"
            with self.subTest(title=title):
                self.assertEqual(self.dispatch()["status"], "deferred_capacity")
        self.rows = "".join(f"{i}|other|PENDING|1|tester|olympus-academic|Priority\n" for i in range(100, 106))
        self.assertEqual(self.dispatch()["status"], "deferred_capacity")
        self.rows = "800111|other|RUNNING|1|different|olympus-academic|Priority\n"
        with self.assertRaises(ValueError):
            self.dispatch()
        self.assertFalse((self.root / "submission.json").exists())
        self.assertEqual(self.submitted(), [])

    def test_reject_wrong_account_cpu_and_matrix(self):
        fields = {"first_account_fingerprint": "1" * 64, "max_concurrent_cpus": 7,
                  "portable_sha256": {str(i): "0" * 64 for i in range(12)}}
        for key, invalid in fields.items():
            with self.subTest(key=key), patch.dict(self.approval, {key: invalid}):
                self.write_approval()
                with self.assertRaises(ValueError):
                    self.dispatch()
        self.assertEqual(self.submitted(), [])

    def test_refused_run_approval_cannot_submit(self):
        self.gate_error = "integration time budget expired"
        with self.assertRaisesRegex(ValueError, "expired"):
            self.dispatch()
        self.assertEqual(self.commands, [])

    def test_first_account_priority_and_runtime_throttle(self):
        self.rows = "800111|priority|RUNNING|3|tester|olympus-academic|Priority\n"
        self.assertEqual(self.dispatch(5)["lanes"], 3)
        self.assertIn("--array=0-17%3", self.submitted()[0])

    def test_dependent_priority_chain_keeps_one_slot(self):
        self.rows = "".join(f"{i}|priority|PENDING|1|tester|olympus-academic|Dependency\n"
                            for i in range(100,110))
        self.assertEqual(self.dispatch()["lanes"],5)

    def test_requested_single_slot_visits_every_case(self):
        self.assertEqual(self.dispatch(1)["lanes"], 1)
        self.assertIn("--array=0-17%1", self.submitted()[0])

    def test_refuse_out_of_range_throttle_before_scheduler(self):
        for limit in (0,7):
            with self.assertRaisesRegex(ValueError, "Parallel limit"):
                self.dispatch(limit)
        self.assertEqual(self.commands, [])


if __name__ == "__main__":
    unittest.main()

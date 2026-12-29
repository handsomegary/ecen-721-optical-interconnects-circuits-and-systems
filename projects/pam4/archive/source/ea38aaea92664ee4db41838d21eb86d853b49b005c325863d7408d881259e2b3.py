"""Exercise queue admission against the original simulated Slurm and receipt fixture."""

from types import SimpleNamespace
import unittest
from unittest.mock import patch

import queue_submit as overlay
import test_ti_submit as original_tests


class QueueAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.fixture = original_tests.IntegrationAdmissionTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.sender = overlay.QueueSubmitter(
            self.fixture.core, self.fixture.root, runner=self.fixture.fake_slurm,
            identity=lambda: ("tester", self.fixture.home))

    @staticmethod
    def row(index, job, state="PENDING", owner="tester"):
        return f"{index}|{job}|{state}|1|{owner}|olympus-academic|Priority\n"

    def test_full_account_queues_original_array_and_keeps_retry_idempotent(self):
        self.fixture.rows = "".join(self.row(i, "other", "RUNNING" if i < 106 else "PENDING")
                                    for i in range(100, 117))
        self.assertEqual(self.sender.submit(), dict(status="accepted", job_id="801234", cases=18, lanes=6))
        command, = self.fixture.submitted()
        self.assertIn("--array=0-17%6", command)
        self.assertIn("--qos=olympus-academic", command)
        self.assertIn("--cpus-per-task=1", command)
        self.assertEqual(command[-1], str(self.fixture.pkg / "ti.sbatch"))
        self.assertEqual(self.sender.submit(), dict(status="already_accepted", job_id="801234"))
        self.assertEqual(len(self.fixture.submitted()), 1)

    def test_partially_busy_account_keeps_requested_throttle(self):
        self.fixture.rows = "".join(self.row(i, "other", "RUNNING") for i in range(100, 104))
        self.assertEqual(self.sender.submit(5)["lanes"], 5)
        self.assertIn("--array=0-17%5", self.fixture.submitted()[0])

    def test_live_project_jobs_still_block_even_under_load(self):
        self.fixture.rows = (self.row(100, "other") + self.row(101, "PAM4-sAR7", "RUNNING")
                             + self.row(102, "TI112-fix"))
        result = self.sender.submit()
        self.assertEqual(result["status"], "deferred_capacity")
        self.assertEqual(result["existing_project_jobs"], ["101", "102"])
        self.assertFalse(self.sender.receipt.exists())
        self.assertEqual(self.fixture.submitted(), [])

    def test_terminal_project_job_does_not_block(self):
        self.fixture.rows = self.row(100, "pam4-ti112-fix", "COMPLETED")
        self.assertEqual(self.sender.submit(1)["lanes"], 1)

    def test_bad_snapshot_fails_closed(self):
        for snapshot in ("invalid", self.row(100, "other", owner="different"),
                         self.row(100, "other") * 2):
            with self.subTest(snapshot=snapshot):
                self.fixture.rows = snapshot
                with self.assertRaises(ValueError):
                    self.sender.submit()
        self.assertFalse(self.sender.receipt.exists())
        self.assertEqual(self.fixture.submitted(), [])

    def test_failed_squeue_does_not_write_intent(self):
        self.sender.runner = lambda *args, **kwargs: SimpleNamespace(returncode=1, stdout=b"", stderr=b"failed")
        with self.assertRaisesRegex(ValueError, "query account queue"):
            self.sender.submit()
        self.assertEqual([c["argv"][0] for c in self.sender.commands], ["squeue"])
        self.assertFalse(self.sender.receipt.exists())

    def test_unresolved_registry_or_receipt_blocks_submission(self):
        for file in (self.sender.registry, self.sender.receipt):
            with self.subTest(file=file.name):
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text("{}", encoding="ascii")
                with self.assertRaisesRegex(ValueError, "reconciliation"):
                    self.sender.submit()
                file.unlink()
        self.assertEqual(self.fixture.commands, [])

    def test_wrong_approval_blocks_before_scheduler(self):
        self.fixture.gate_error = "test approval differs"
        with self.assertRaisesRegex(ValueError, "approval differs"):
            self.sender.submit()
        self.assertEqual(self.fixture.commands, [])

    def test_entrypoint_requires_exact_original_root_and_approval(self):
        with patch.object(overlay, "QueueSubmitter") as sender:
            with self.assertRaisesRegex(ValueError, "original run root"):
                overlay.submit_approved(self.fixture.root, 6)
            root = self.fixture.root.with_name(overlay.RUN_NAME)
            root.mkdir()
            (root / "approval.json").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "approved"):
                overlay.submit_approved(root, 6)
            sender.assert_not_called()

    def test_changed_original_manifest_fails_before_import(self):
        with self.assertRaisesRegex(ValueError, "sealed"):
            overlay.checked_package(self.fixture.pkg)


if __name__ == "__main__":
    unittest.main()

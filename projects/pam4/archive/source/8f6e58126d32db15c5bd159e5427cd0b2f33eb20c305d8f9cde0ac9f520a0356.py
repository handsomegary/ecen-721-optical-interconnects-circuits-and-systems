"""Incident recovery tests using the original submitter and an in-memory Slurm queue."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4


def grid_package():
    if "PAM4_GRID_PACKAGE" in os.environ:
        return Path(os.environ["PAM4_GRID_PACKAGE"]).resolve(strict=True)
    name = "PAM4_TI112_LONG_TT_20261127"
    for parent in Path(__file__).resolve().parents:
        for directory in (parent / name, parent / "outputs" / name):
            if (directory / "grid_submit.py").is_file():
                return directory
    raise RuntimeError("Set PAM4_GRID_PACKAGE to the original 20261127 long TT package")


sys.path.insert(0, str(grid_package()))
import grid_submit as grid
import recover_grid as retry


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.gettempdir()).resolve() / ("ti112-recovery-test-" + uuid4().hex)
        tmp.mkdir()
        self.addCleanup(shutil.rmtree, tmp)
        self.home = tmp / "first"
        runs = self.home / "ecen720_28nm" / "runs"
        self.old = runs / retry.OLD_NAME
        self.new = runs / retry.NEW_NAME
        self.old.mkdir(parents=True)
        self.new.mkdir()
        self.guard = self.home / "ECEN721" / grid.GUARD
        self.archive = self.guard / "incident-789957-789958"
        self.enterContext(patch.object(grid.io, "local_identity", return_value=("tester", self.home)))
        manifest_sha = grid.io.sha(grid.HERE / "SHA256SUMS.txt")
        approval = dict(approved=True, first_account_fingerprint=sha256(str(self.home).encode()).hexdigest(),
                        stages={"A": 108, "B": 108}, root=str(self.old), manifest_sha256=manifest_sha,
                        max_concurrent_cpus=6)
        grid.io.atomic(self.old / "approval.json", approval)
        grid.io.atomic(self.new / "approval.json", {**approval, "root": str(self.new)})
        (self.new / "NOT_SUBMITTED.txt").write_text("Previous attempt stopped before admission.\n")
        self.calls = []
        self.rows = ""
        self.responses = {"A": "789957\n", "B": "789958\n"}
        self.core = SimpleNamespace(verify_approval=self.approval)
        self.stock_old = grid.Submitter(self.core, self.old, runner=self.scheduler)
        self.stock_new = grid.Submitter(self.core, self.new, runner=self.scheduler)
        self.stock_old.submit()
        self.old_bytes = {stage: (self.old / f"submission-{stage}.json").read_bytes() for stage in grid.STAGES}
        self.calls.clear()
        self.responses = {"A": "990001\n", "B": "990002\n"}
        self.evidence = Mock(return_value={"failed_before_start": 108, "cancelled": 108})
        original_pins = {stage: sha256(data).hexdigest() for stage, data in self.old_bytes.items()}
        self.enterContext(patch.object(retry, "OLD_SHA", original_pins))
        self.enterContext(patch.object(retry, "APPROVAL_SHA", grid.io.sha(self.old / "approval.json")))
        self.enterContext(patch.object(retry, "MANIFEST_SHA", manifest_sha))

    def approval(self, root, deep=False):
        self.assertTrue(deep)
        return grid.io.read(root / "approval.json")

    def scheduler(self, argv, **kwargs):
        if argv[0] == "squeue":
            self.assertIn("tester", argv)
            return SimpleNamespace(returncode=0, stdout=self.rows.encode(), stderr=b"")
        self.assertEqual(argv[0], "sbatch")
        env = kwargs["env"]
        stage = env["PAM4_GRID_STAGE"]
        self.calls.append((stage, list(argv), env["PAM4_GRID_ROOT"]))
        output = self.responses[stage]
        if isinstance(output, BaseException):
            raise output
        return SimpleNamespace(returncode=0, stdout=output.encode(), stderr=b"")

    def run_recovery(self, mode="submit"):
        return retry.recover(self.stock_new, mode, collect=self.evidence)

    def assert_original_intact(self, *, archived=False):
        for stage, original in self.old_bytes.items():
            name = f"submission-{stage}.json"
            self.assertEqual((self.old / name).read_bytes(), original)
            directory = self.archive if archived else self.guard
            self.assertEqual((directory / name).read_bytes(), original)

    def test_check_reads_only_and_submit_archives_both_receipts(self):
        def snapshot():
            return {p.relative_to(self.home): p.read_bytes() for p in self.home.rglob("*") if p.is_file()}

        before = snapshot()
        self.assertEqual(self.run_recovery("check")["status"], "ready")
        self.assertEqual(snapshot(), before)
        self.assertFalse(self.calls)
        result = self.run_recovery()
        self.assertEqual(result["status"], "accepted")
        self.assertEqual(result["jobs"], {"A": "990001", "B": "990002"})
        self.assertEqual([stage for stage, _, _ in self.calls], ["A", "B"])
        for stage, argv, root in self.calls:
            self.assertEqual(root, str(self.new))
            self.assertIn("--array=0-107%6", argv)
            self.assertIn("--cpus-per-task=1", argv)
            self.assertIn("--qos=olympus-academic", argv)
            self.assertEqual(argv[-1], str(grid.HERE / "grid.sbatch"))
            dependencies = [arg for arg in argv if arg.startswith("--dependency=")]
            self.assertEqual(dependencies, ["--dependency=afterok:990001"] if stage == "B" else [])
        self.assert_original_intact(archived=True)
        self.assertEqual(grid.checked_receipt(self.new, "A")["job_id"], "990001")
        self.assertEqual(grid.checked_receipt(self.new, "B")["parent_submission_sha256"],
                         grid.io.sha(self.new / "submission-A.json"))
        self.assertEqual(self.run_recovery()["status"], "already_accepted")
        self.assertEqual(len(self.calls), 2)

    def test_missing_incident_proof_never_rotates_or_submits(self):
        self.evidence.side_effect = ValueError("sacct incomplete")
        with self.assertRaises(ValueError):
            self.run_recovery()
        self.assertFalse(self.calls)
        self.assert_original_intact()

    def test_wrong_new_approval_preserves_old_generation(self):
        changed = grid.io.read(self.new / "approval.json")
        changed["max_concurrent_cpus"] = 7
        grid.io.atomic(self.new / "approval.json", changed)
        with self.assertRaises(ValueError):
            self.run_recovery()
        self.assertFalse(self.calls)
        self.assert_original_intact()

    def test_nonempty_new_run_rejected_even_with_correct_approval(self):
        (self.new / "case-0").mkdir()
        with self.assertRaises(ValueError):
            self.run_recovery()
        self.assertFalse(self.calls)
        self.assert_original_intact()

    def test_solver_trace_in_old_run_invalidates_the_incident(self):
        (self.old / "A-789957_0.out").write_text("original job started\n")
        with self.assertRaises(ValueError):
            self.run_recovery()
        self.assertFalse(self.calls)
        self.assert_original_intact()

    def test_changed_old_receipt_rejected_even_if_registry_and_mirror_agree(self):
        for path in (self.guard / "submission-B.json", self.old / "submission-B.json"):
            changed = grid.io.read(path)
            changed["accepted_utc"] = "changed"
            grid.io.atomic(path, changed)
        with self.assertRaises(ValueError):
            self.run_recovery()
        self.assertFalse(self.calls)
        self.assertFalse((self.new / "submission-A.json").exists())

    def test_conflict_defers_without_issuing_either_stage(self):
        self.rows = "808|pam4-conflict|PENDING|1|tester\n"
        self.assertEqual(self.run_recovery()["status"], "deferred_existing_project")
        self.assertFalse(self.calls)
        self.rows = ""
        self.assertEqual(self.run_recovery()["jobs"], {"A": "990001", "B": "990002"})

    def test_partial_acceptance_recovers_only_missing_stage(self):
        original = self.stock_new.issue

        def interrupt_before_b(stage, *args, **kwargs):
            if stage == "B":
                raise KeyboardInterrupt
            return original(stage, *args, **kwargs)

        with patch.object(self.stock_new, "issue", side_effect=interrupt_before_b):
            with self.assertRaises(KeyboardInterrupt):
                self.run_recovery()
        self.assertEqual([stage for stage, _, _ in self.calls], ["A"])
        self.assertEqual(grid.checked_receipt(self.new, "A")["job_id"], "990001")
        self.rows = "990001_3|pam4-ti112-grid-a|RUNNING|1|tester\n"
        self.assertEqual(self.run_recovery()["jobs"]["B"], "990002")
        self.assertEqual([stage for stage, _, _ in self.calls], ["A", "B"])
        self.assert_original_intact(archived=True)

    def test_lost_acknowledgement_never_repeats_sbatch(self):
        self.responses["A"] = TimeoutError("Slurm acknowledgement lost")
        with self.assertRaises(TimeoutError):
            self.run_recovery()
        self.assertEqual(grid.io.read(self.guard / "submission-A.json")["state"], "ambiguous")
        with self.assertRaises(ValueError):
            self.run_recovery()
        self.assertEqual([stage for stage, _, _ in self.calls], ["A"])
        self.assertFalse((self.new / "submission-A.json").exists())

    def test_missing_new_mirror_is_repaired_from_durable_receipt(self):
        self.run_recovery()
        mirror = self.new / "submission-A.json"
        original = mirror.read_bytes()
        mirror.unlink()
        self.assertEqual(self.run_recovery()["status"], "already_accepted")
        self.assertEqual(mirror.read_bytes(), original)
        self.assertEqual(len(self.calls), 2)
        self.assert_original_intact(archived=True)

    def test_acknowledgement_naming_incident_job_cannot_admit_b(self):
        self.responses["A"] = "789957\n"
        with self.assertRaises(ValueError):
            self.run_recovery()
        self.assertEqual([stage for stage, _, _ in self.calls], ["A"])
        with self.assertRaises(ValueError):
            self.run_recovery()
        self.assertEqual([stage for stage, _, _ in self.calls], ["A"])

    def test_rotation_interruption_blocks_ordinary_submit_for_all_roots(self):
        with patch.object(self.stock_new, "issue", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.run_recovery()
        third = self.new.with_name(grid.PREFIX + "third")
        third.mkdir()
        grid.io.atomic(third / "approval.json", {**grid.io.read(self.new / "approval.json"), "root": str(third)})
        other = grid.Submitter(self.core, third, runner=self.scheduler)
        for sender in (self.stock_old, self.stock_new, other):
            with self.subTest(root=sender.root), self.assertRaises(ValueError):
                sender.submit()
        self.assertFalse(self.calls)
        self.assertEqual(self.run_recovery()["jobs"], {"A": "990001", "B": "990002"})
        self.assert_original_intact(archived=True)


if __name__ == "__main__":
    unittest.main()

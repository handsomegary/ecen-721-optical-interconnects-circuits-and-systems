"""Verify real predecessor bindings and dependent Slurm submission with a fake scheduler."""

from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

import load_submit as s


class LoadSubmitTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(tempfile.gettempdir()).resolve()/("pam4-load-submit-"+uuid4().hex)
        self.temp.mkdir()
        self.addCleanup(shutil.rmtree, self.temp)
        self.home = self.temp/"first"
        self.owner = "tester"
        runs = self.home/"ecen720_28nm"/"runs"
        self.parent = runs/s.PARENT_RUN
        self.root = runs/(s.PREFIX+"test")
        self.pkg = self.temp/"pkg"
        for path in (self.parent, self.root, self.pkg):
            path.mkdir(parents=True)
        (self.pkg/"SHA256SUMS.txt").write_bytes(b"successor fixture")
        self.home_sha = sha256(str(self.home).encode()).hexdigest()
        parent_approval = dict(root=str(self.parent), approved=True, first_account_fingerprint=self.home_sha,
                               manifest_sha256=s.PARENT_MANIFEST_SHA, parent_array_id=s.ANCESTOR_ARRAY,
                               parent_approval_sha256=s.ANCESTOR_APPROVAL_SHA,
                               parent_submission_sha256=sha256(b"CML accepted receipt fixture").hexdigest(),
                               dependency="afterok:"+s.ANCESTOR_ARRAY)
        self.write(self.parent/"approval.json", parent_approval)
        self.parent_approval_sha = s.io.sha(self.parent/"approval.json")
        self.packet = dict(schema="ti112_hold_memory_submit_20261126", state="accepted", root=str(self.parent),
                           job_id=s.PARENT_ARRAY, array="0-5%6", initial_throttle=6, parent_array_id=s.ANCESTOR_ARRAY,
                           dependency=parent_approval["dependency"],
                           parent_submission_sha256=parent_approval["parent_submission_sha256"],
                           approval_sha256=self.parent_approval_sha, manifest_sha256=s.PARENT_MANIFEST_SHA)
        self.parent_registry = self.home/"ECEN721"/".ti112_hold_memory_788760_20261126"/"submission.json"
        self.parent_registry.parent.mkdir(parents=True)
        for f in (self.parent/"submission.json", self.parent_registry):
            self.write(f, self.packet)
        self.approval = dict(root=str(self.root), approved=True, parent_root=str(self.parent),
                             parent_array_id=s.PARENT_ARRAY, parent_approval_sha256=self.parent_approval_sha,
                             parent_submission_sha256=s.io.sha(self.parent_registry),
                             manifest_sha256=s.io.sha(self.pkg/"SHA256SUMS.txt"), max_concurrent_cpus=3,
                             first_account_fingerprint=self.home_sha)
        self.write(self.root/"approval.json", self.approval)
        self.rows = ""
        self.calls = []
        self.response = "801234;olympus\n"
        for item in (patch.object(s, "HERE", self.pkg), patch.object(s, "REPORTED_APPROVAL_PREFIX", self.parent_approval_sha[:8]),
                     patch.object(s, "REPORTED_APPROVAL_SUFFIX", self.parent_approval_sha[-4:]),
                     patch.object(s, "verified_hold_approval", return_value=parent_approval),
                     patch.dict(os.environ, {"PAM4_HOLD_ROOT": str(self.parent)}),
                     patch.object(s.io, "local_identity", return_value=(self.owner, self.home))):
            item.start()
            self.addCleanup(item.stop)
        self.core = SimpleNamespace(verify_approval=lambda root: self.approval)
        self.sender = s.Submitter(self.core, self.root, self.fake, lambda: (self.owner,self.home))

    @staticmethod
    def write(path, obj):
        path.write_bytes((json.dumps(obj, sort_keys=True)+"\n").encode())

    def fake(self, argv, **kwargs):
        self.calls.append(argv)
        if argv[0] == "squeue":
            self.assertIn("--array", argv)
            self.assertIn(self.owner, argv)
            return SimpleNamespace(returncode=0, stdout=self.rows.encode(), stderr=b"")
        self.assertEqual(argv[0], "sbatch")
        self.assertEqual(s.io.read(self.root/"submission.json")["state"], "submitting")
        self.assertEqual(kwargs["env"]["PAM4_LOAD_ROOT"], str(self.root))
        self.assertEqual(kwargs["env"]["PAM4_HOLD_ROOT"], str(self.parent))
        if isinstance(self.response, BaseException):
            raise self.response
        return SimpleNamespace(returncode=0, stdout=self.response.encode(), stderr=b"")

    @staticmethod
    def row(job, name, state="PENDING", owner="tester"):
        return f"{job}|{name}|{state}|1|{owner}\n"

    def test_fully_occupied_account_admits_one_array_after_whole_predecessor(self):
        self.rows = "".join(self.row(500+i, "other", "RUNNING" if i<6 else "PENDING") for i in range(19))
        self.rows += "".join(self.row(f"788760_{i}", "pam4-ti112-fix") for i in range(18))
        self.rows += "".join(self.row(f"789270_{i}", "pam4-ti112-hold") for i in range(6))
        self.assertEqual(self.sender.submit(), dict(status="accepted", job_id="801234", cases=3, lanes=3,
                                                      dependency="afterok:789270"))
        self.assertEqual(len(self.calls), 2)
        argv = self.calls[1]
        for flag in ("--dependency=afterok:789270", "--kill-on-invalid-dep=yes", "--array=0-2%3",
                     "--qos=olympus-academic", "--ntasks=1", "--cpus-per-task=1", "--time=02:00:00"):
            self.assertIn(flag, argv)
        self.assertEqual(argv[-1], str(self.pkg/"load.sbatch"))
        self.assertEqual(self.sender.submit(), dict(status="already_accepted", job_id="801234"))
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.sender.registry.read_bytes(), self.sender.receipt.read_bytes())

    def test_lower_throttle_and_missing_parent_queue_row(self):
        self.assertEqual(self.sender.submit(2)["lanes"], 2)
        self.assertIn("--array=0-2%2", self.calls[1])

    def test_other_pam4_job_is_a_conflict(self):
        self.rows = self.row("788760_17","pam4-ti112-fix") + self.row("788760_18","pam4-ti112-fix")
        self.rows += self.row(7001,"PAM4_SAR7") + self.row(7002,"pam4-ti112-hold", "COMPLETED")
        self.assertEqual(self.sender.submit()["existing_project_jobs"], ["788760_18","7001"])
        self.assertFalse(self.sender.receipt.exists())
        self.assertEqual(len(self.calls), 1)

    def test_ambiguous_sbatch_and_partial_ledger_refuse_retries(self):
        self.response = TimeoutError("lost acknowledgement")
        with self.assertRaises(TimeoutError):
            self.sender.submit()
        self.assertEqual(s.io.read(self.sender.receipt)["state"], "ambiguous")
        with self.assertRaisesRegex(ValueError, "reconciliation"):
            self.sender.submit()
        self.sender.receipt.unlink()
        with self.assertRaisesRegex(ValueError, "reconciliation"):
            self.sender.submit()
        self.assertEqual(len(self.calls), 2)

    def test_changed_parent_approval_or_mismatched_ledgers(self):
        self.write(self.parent_registry, dict(self.packet, job_id="1"))
        with self.assertRaisesRegex(ValueError, "reconciliation"):
            self.sender.submit()
        self.write(self.parent/"approval.json", {})
        with self.assertRaisesRegex(ValueError, "predecessor approval"):
            self.sender.submit()
        self.assertEqual(self.calls, [])

    def test_wrong_parent_or_incomplete_array_refused_even_when_ledgers_match(self):
        for change in (dict(array="0-4%6"),dict(state="submitting"),dict(job_id="789271"),
                       dict(dependency="afterok:788761"),dict(parent_submission_sha256="f"*64),
                       dict(approval_sha256="f"*64)):
            with self.subTest(change=change):
                for f in (self.parent/"submission.json", self.parent_registry):
                    self.write(f, dict(self.packet, **change))
                with self.assertRaisesRegex(ValueError, "Unexpected predecessor"):
                    self.sender.submit()
        self.assertEqual(self.calls, [])

    def test_changed_successor_approval_binding(self):
        self.approval["parent_submission_sha256"] = "0"*64
        with self.assertRaisesRegex(ValueError, "diagnostic admission binding"):
            self.sender.submit()
        self.assertEqual(self.calls, [])

    def test_wrong_owner_or_invalid_throttle(self):
        self.rows = self.row("788760_1", "pam4-ti112-fix", owner="different")
        for n in (0,4):
            with self.assertRaisesRegex(ValueError, "Throttle"):
                self.sender.submit(n)
        self.assertEqual(self.calls, [])
        with self.assertRaises(ValueError):
            self.sender.submit()
        self.assertEqual(len(self.calls), 1)

    def test_parent_identity_must_match_queue_name(self):
        self.rows = self.row("788760_0", "other")
        with self.assertRaisesRegex(ValueError, "accepted predecessor"):
            self.sender.submit()
        self.assertFalse(self.sender.registry.exists())


    def test_live_unrelated_pam4_or_unexpected_sibling_is_blocked(self):
        self.rows = self.row("789270_5","pam4-ti112-hold") + self.row("789270_6","pam4-ti112-hold")
        self.rows += self.row(500,"pam4-phase-clock")
        self.assertEqual(self.sender.submit()["existing_project_jobs"], ["789270_6","500"])
        self.assertFalse(self.sender.receipt.exists())

    def test_full_parent_approval_is_reconstructed_before_dispatch(self):
        with patch.object(s, "verified_hold_approval", side_effect=ValueError("hold input matrix differs")) as check:
            with self.assertRaisesRegex(ValueError, "hold input matrix"):
                self.sender.submit()
            check.assert_called_once_with(self.parent)
        self.assertEqual(self.calls, [])

    def test_unrelated_hold_run_cannot_satisfy_dependency(self):
        with patch.dict(os.environ, {"PAM4_HOLD_ROOT":str(self.root)}):
            with self.assertRaisesRegex(ValueError, "Wrong hold predecessor"):
                self.sender.submit()
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()

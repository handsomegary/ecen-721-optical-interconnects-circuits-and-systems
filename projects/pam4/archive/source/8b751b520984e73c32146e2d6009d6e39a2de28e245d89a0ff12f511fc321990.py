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

# The release keeps its original package basenames underneath a separate revision directory.
local_outputs = Path(__file__).resolve().parent.parent.parent
local_grid = local_outputs/"PAM4_TI112_LONG_TT_20261127"
if local_grid.is_dir():
    os.environ.setdefault("PAM4_GRID_PACKAGE",str(local_grid))

import submit_study as queue


class StudySubmission(unittest.TestCase):
    def setUp(self):
        temporary = Path(tempfile.gettempdir()).resolve()/("ti112-study-"+uuid4().hex)
        temporary.mkdir()
        self.addCleanup(shutil.rmtree, temporary)
        self.home = temporary/queue.ACCOUNT
        self.guard = self.home/"ECEN721"/queue.provider.GUARD
        self.packages, self.roots = {}, {}
        if queue.ACCOUNT == "first":
            self.proof = dict(execution_account="first", first_account_fingerprint="first",
                              first_account_admission_sha256="first-account-proof")
        else:
            self.proof = dict(execution_account="second", second_account_fingerprint="second",
                              second_account_proof_sha256="second-account-proof")
        self.calls, self.rows, self.acks = [], "", {"A": "881234;olympus\n", "B": "881300\n"}
        self.retry = self.home/"ecen720_28nm"/"runs"/"iso-fixture"
        self.retry.mkdir(parents=True)
        self.retry_package = self.home/"PAM4_TI112_ISO_RETRY_ACCT1_TT_20261201"
        self.retry_package.mkdir()
        bridge = self.retry_package/"submit_retry.py"
        bridge.write_bytes(b'from pathlib import Path\nimport json\ndef validate_root(root,home):\n'
                           b'    root=Path(root)\n    if root != home/"ecen720_28nm"/"runs"/"iso-fixture": raise ValueError("wrong root")\n'
                           b'    return root\ndef checked_receipt(root):\n    return json.loads((root/"submission.json").read_bytes())\n')
        (self.retry_package/"SHA256SUMS.txt").write_bytes((queue.io.sha(bridge)+"  submit_retry.py\n").encode())
        self.retry_pin = queue.io.sha(self.retry_package/"SHA256SUMS.txt")
        queue.io.atomic(self.retry/"submission.json",dict(execution_account="first",indices=list(range(10,72)),
                        manifest_sha256=self.retry_pin,legacy_b_root=None,dependency=None,job_id="880100",approval_sha256="0"*64))
        self.enterContext(patch.dict(os.environ,PAM4_ISO_RETRY_PACKAGE=str(self.retry_package)))
        for stage in ("A", "B"):
            package = self.home/("unzip-"+stage)/queue.PACKAGES[stage]
            root = self.home/"ecen720_28nm"/"runs"/(queue.PREFIXES[stage]+"test")
            self.packages[stage], self.roots[stage] = package, root
            package.mkdir(parents=True)
            root.mkdir(parents=True)
            pins = {str(i): sha256(f"{stage}{i}".encode()).hexdigest() for i in range(72)}
            auth = dict(stage=stage, execution_account=queue.ACCOUNT, portable_sha256=pins, retry_predecessor_required=True,
                        retry_submit_sha256=queue.io.sha(bridge), retry_manifest_sha256=self.retry_pin)
            if stage == "B":
                auth["predecessor_manifest_sha256"] = queue.io.sha(self.packages["A"]/"SHA256SUMS.txt")
            queue.io.atomic(package/"AUTHORIZATION.json", auth)
            auth_sha = queue.io.sha(package/"AUTHORIZATION.json")
            (package/"SHA256SUMS.txt").write_bytes((auth_sha+"  AUTHORIZATION.json\n").encode())
            queue.io.atomic(root/"approval.json", dict(
                stage=stage, root=str(root), approved=True, cases=72, max_concurrent_cpus=6,
                **self.proof,
                authorization_sha256=auth_sha, manifest_sha256=queue.io.sha(package/"SHA256SUMS.txt"), portable_sha256=pins))
        self.enterContext(patch.object(queue.io, "local_identity", return_value=("tester", self.home)))
        self.enterContext(patch.object(queue, "account_fields", return_value=self.proof))
        self.enterContext(patch.dict(os.environ, dict(PAM4_STUDY_PREDECESSOR_PACKAGE=str(self.packages["A"]),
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
        self.assertEqual(env["PAM4_STUDY_ROOT"], str(self.roots[stage]))
        self.assertEqual(env["PAM4_STUDY_PACKAGE"], str(self.packages[stage]))
        if stage == "B":
            self.assertEqual(env["PAM4_STUDY_PREDECESSOR_PACKAGE"], str(self.packages["A"]))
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
        options = dict(predecessor_root=self.roots["A"] if stage == "B" else self.retry)
        options.update(overrides)
        with patch.object(queue, "HERE", self.packages[stage]):
            return queue.Submitter(self.core, self.roots[stage], self.command, **options).submit(throttle)

    def receipt(self, stage):
        with patch.object(queue, "HERE", self.packages[stage]):
            return queue.checked_receipt(self.roots[stage])

    def test_two_independent_seals_and_one_chained_queue_submission(self):
        self.rows = "77|other-project|RUNNING|40|tester\n880100_10|pam4-ti112-iso-retry-acct1|RUNNING|1|tester\n"
        self.assertEqual(self.submit("A")["dependency"], "afterok:880100")
        first = self.calls[-1]
        self.rows += f"881234_71|{queue.JOB_NAMES['A']}|PENDING|1|tester\n"
        self.assertEqual(self.submit("B", 3)["dependency"], "afterok:881234")
        second = self.calls[-1]
        for stage, argv in (("A", first), ("B", second)):
            for flag in ("--nodes=1", "--ntasks=1", "--cpus-per-task=1", "--mem=8G", "--time=02:00:00",
                         "--partition=adademic", "--qos=olympus-academic", "--account=all", "--no-requeue",
                         "--job-name="+queue.JOB_NAMES[stage]):
                self.assertIn(flag, argv)
            self.assertEqual(argv[-1], str(self.packages[stage]/"study.sbatch"))
            self.assertEqual(self.mirror(stage).read_bytes(), self.registry(stage).read_bytes())
            self.assertEqual(self.receipt(stage)["schema"], queue.SCHEMAS[stage])
            self.assertEqual(self.submit(stage)["status"], "already_accepted")
        self.assertIn("--array=0-71%6", first)
        self.assertIn("--array=0-71%3", second)
        self.assertIn("--dependency=afterok:880100",first)
        self.assertIn("--kill-on-invalid-dep=yes",first)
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
        self.rows = f"881234|{queue.JOB_NAMES['A']}|RUNNING|1|tester\n700_3|other-pam4|PENDING|1|tester\n"
        self.assertEqual(self.submit("B"), dict(status="deferred_existing_project", existing_project_jobs=["700_3"]))
        for row in ("881234|stale-id|RUNNING|1|tester", "77|other|RUNNING|1|someone-else"):
            self.rows = row+"\n"
            with self.assertRaises(ValueError):
                self.submit("B")
        self.assertFalse(self.registry("B").exists())

    def test_truncated_or_altered_transfer_records_cannot_be_dependencies(self):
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
        queue.io.atomic(approval, dict(queue.io.read(approval), **{queue.ACCOUNT+"_account_fingerprint":"other"}))
        with self.assertRaises(ValueError):
            self.receipt("B")
        self.assertEqual(len(self.calls), 4)

    def test_wrong_aperture_flags_even_in_both_receipt_copies_fail(self):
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

    def test_ambiguous_transfer_ack_retries_neither_array(self):
        self.acks["A"] = TimeoutError("lost acknowledgement")
        with self.assertRaises(TimeoutError):
            self.submit("A")
        self.assertEqual(queue.io.read(self.registry("A"))["state"], "ambiguous")
        for stage in ("A", "B"):
            with self.assertRaises(ValueError):
                self.submit(stage)
        self.assertEqual(len(self.calls), 2)

    def test_aperture_cannot_accept_same_id_as_predecessor(self):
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
                      dict(execution_account="other"), dict(portable_sha256={})):
            queue.io.atomic(path, dict(original, **wrong))
            with self.assertRaises(ValueError):
                self.submit("A")
        self.assertFalse(self.calls)

    def test_incomplete_static_pin_inventory_rejected_even_with_matching_approval(self):
        package, root = self.packages["A"], self.roots["A"]
        auth = queue.io.read(package/"AUTHORIZATION.json")
        approval = queue.io.read(root/"approval.json")
        for pins in ({"0": "a"*64}, {str(i): "non-digest" for i in range(72)}):
            auth["portable_sha256"] = pins
            queue.io.atomic(package/"AUTHORIZATION.json", auth)
            checksum = queue.io.sha(package/"AUTHORIZATION.json")
            (package/"SHA256SUMS.txt").write_bytes((checksum+"  AUTHORIZATION.json\n").encode())
            approval.update(portable_sha256=pins, authorization_sha256=checksum,
                            manifest_sha256=queue.io.sha(package/"SHA256SUMS.txt"))
            queue.io.atomic(root/"approval.json", approval)
            with self.assertRaisesRegex(ValueError, "portable input"):
                self.submit("A")
        self.assertFalse(self.calls)

    def test_retry_already_behind_legacy_study_cannot_open_new_chain(self):
        ticket = queue.io.read(self.retry/"submission.json")
        queue.io.atomic(self.retry/"submission.json",dict(ticket,legacy_b_root="original-b",dependency="afterok:123"))
        with self.assertRaisesRegex(ValueError, "fallback"):
            self.submit("A")
        self.assertFalse(self.calls)

    def test_changed_retry_manifest_rejects_both_stages_before_dispatch(self):
        self.submit("A")
        manifest = self.retry_package/"SHA256SUMS.txt"
        manifest.write_bytes(manifest.read_bytes()+b"changed")
        with self.assertRaisesRegex(ValueError, "identify"):
            self.submit("B")
        self.assertEqual(len(self.calls),2)

    def test_original_seal_in_shared_account_registry_prevents_second_submission(self):
        self.guard.mkdir(parents=True, exist_ok=True)
        queue.io.atomic(self.registry("A"),dict(state="accepted",manifest_sha256="old package"))
        with self.assertRaises(ValueError):
            self.submit("A")
        self.assertFalse(self.calls)

    def test_other_account_predecessor_package_rejected(self):
        self.submit("A")
        foreign = "second" if queue.ACCOUNT == "first" else "first"
        other = self.home/queue.PACKAGES_BY_ACCOUNT[foreign]["A"]
        shutil.copytree(self.packages["A"], other)
        with patch.dict(os.environ, PAM4_STUDY_PREDECESSOR_PACKAGE=str(other)), self.assertRaises(ValueError):
            self.submit("B")
        self.assertEqual(len(self.calls), 2)

    def test_worker_reuses_linked_receipts_after_parent_leaves_queue(self):
        self.submit("A")
        self.rows = f"881234_71|{queue.JOB_NAMES['A']}|RUNNING|1|tester\n"
        self.submit("B")
        self.rows = ""
        self.assertEqual(self.receipt("B")["dependency"], "afterok:881234")
        self.assertEqual(self.submit("B")["status"], "already_accepted")
        self.assertEqual(len(self.calls), 4)


if __name__ == "__main__":
    unittest.main()

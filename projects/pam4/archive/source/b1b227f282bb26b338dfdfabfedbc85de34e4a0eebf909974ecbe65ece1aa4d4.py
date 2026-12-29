#!/usr/bin/env python3
"""Mock-only lease tests: no real Slurm query, update, submission or solver."""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import shutil
from types import SimpleNamespace
from datetime import datetime, timezone
import unittest
import uuid
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("tested_c2_slot_lease", HERE / "c2_slot_lease.py")
lease = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lease)
OWNER = dict(name="tester", uid=1234)


def records(throttle, owner="tester", uid=1234, array="761525"):
    # Real show-job can return one allocated record plus the pending master/range.
    return (f"JobId=761526 ArrayJobId={array} ArrayTaskId=1 UserId={owner}({uid}) JobState=RUNNING\n"
            f"JobId={array} ArrayJobId={array} ArrayTaskId=2-40%{throttle} UserId={owner}({uid}) JobState=PENDING\n")


def completed_records():
    return "".join(f"761525_{index}|pam4-c2-paired|tester|COMPLETED|0:0|2026-11-16T21:59:38|2026-11-17T23:00:00\n"
                   for index in range(95))


class CompletedSlurm:
    def __init__(self, original):
        self.original = original
        self.completed = True
        self.output = completed_records()
        self.returncode = 0
        self.stderr = b""
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append(list(argv))
        if argv == lease.COMPLETION_COMMAND:
            env = kwargs.pop('env')
            assert env['TZ'] == 'America/Chicago' and env['LC_ALL'] == 'C' and env['SLURM_TIME_FORMAT'] == 'standard'
            assert kwargs == dict(capture_output=True, text=False, timeout=10, check=False)
            return SimpleNamespace(returncode=self.returncode, stdout=self.output.encode('utf-8'), stderr=self.stderr)
        if self.completed and argv == ["scontrol", "--oneliner", "show", "job", "761525"]:
            return SimpleNamespace(returncode=1, stdout=b"", stderr=b"slurm_load_jobs error: Invalid job id specified\n")
        return self.original(argv, **kwargs)


class FakeSlurm:
    def __init__(self, throttle=5):
        self.throttle = throttle
        self.calls = []
        self.fail_update = None
        self.wrong_after_update = None
        self.owner = "tester"
        self.uid = 1234
        self.array = "761525"

    def __call__(self, argv, **kwargs):
        self.calls.append(list(argv))
        assert kwargs == dict(capture_output=True, text=False, timeout=10, check=False)
        if argv == ["scontrol", "--oneliner", "show", "job", "761525"]:
            return SimpleNamespace(returncode=0, stdout=records(self.throttle, self.owner, self.uid, self.array), stderr="")
        if argv[:3] == ["scontrol", "update", "JobId=761525"] and argv[3] in ("ArrayTaskThrottle=4", "ArrayTaskThrottle=5"):
            value = int(argv[3].split("=")[1])
            if self.fail_update == value:
                return SimpleNamespace(returncode=9, stdout="", stderr="mock update refused")
            self.throttle = self.wrong_after_update if self.wrong_after_update is not None else value
            self.wrong_after_update = None
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        raise AssertionError("Unexpected command: " + repr(argv))


class FinishedElementSlurm(FakeSlurm):
    """Model the observed partial update: state changes although the CLI returns1."""
    def __init__(self, reply=None, post_reply=None, binary=False):
        super().__init__()
        self.reply = reply or (1, "", "761525_17: Job has already finished\n")
        self.post_reply = post_reply
        self.binary = binary
        self.just_updated = False

    def __call__(self, argv, **kwargs):
        result = super().__call__(argv, **kwargs)
        if argv[1] == "update":
            self.just_updated = True
            result = SimpleNamespace(returncode=self.reply[0], stdout=self.reply[1], stderr=self.reply[2])
        elif self.just_updated:
            self.just_updated = False
            if self.post_reply is not None:
                result = self.post_reply(result)
        if self.binary:
            result = SimpleNamespace(returncode=result.returncode,
                stdout=result.stdout.encode("utf-8") if isinstance(result.stdout, str) else result.stdout,
                stderr=result.stderr.encode("utf-8") if isinstance(result.stderr, str) else result.stderr)
        return result


class LeaseTests(unittest.TestCase):
    def setUp(self):
        # mkdir with inherited permissions also works in Windows AppContainer tests;
        # Python3.14 TemporaryDirectory's private ACL excludes that sandbox SID.
        self.temp = HERE / ("test_lease_" + uuid.uuid4().hex)
        self.temp.mkdir()
        self.assertEqual(self.temp.resolve().parent, HERE.resolve())
        self.addCleanup(shutil.rmtree, self.temp)
        self.root = self.temp / (lease.ROOT_PREFIX + "mock")
        self.root.mkdir()
        self.approval = self.root / "approval.json"
        self.approval.write_text('{"approved":true}\n', encoding="utf-8")
        self.binding = dict(root=str(self.root.resolve()), package_manifest_sha256="a" * 64,
                            authorization_sha256="b" * 64, authorization_source_sha256=lease.AUTH_SOURCE_SHA256,
                            approval=str(self.approval.resolve()), approval_sha256=lease.sha(self.approval), owner=OWNER.copy())
        self.slurm = FakeSlurm()
        self.subject = lease.Lease(self.root, self.approval, runner=self.slurm,
                                   binding=lambda root, approval: self.binding.copy())

    def events(self):
        return [json.loads(line) for line in self.subject.log_path.read_text(encoding="utf-8").splitlines()]

    def test_multi_record_pending_range_and_explicit_agree(self):
        result = lease.parse_array_status(records(5), OWNER)
        self.assertEqual(result["throttle"], 5)
        self.assertEqual(len(result["records"]), 2)
        self.assertEqual(lease.parse_array_status(records(4).replace("JobState=PENDING", "ArrayTaskThrottle=4 JobState=PENDING"), OWNER)["throttle"], 4)
        self.assertEqual(lease.parse_array_status("JobId=761525 UserId=tester(1234) ArrayTaskThrottle=5\n", OWNER)["throttle"], 5)

    def test_reject_unknown_conflicting_and_wrong_identity(self):
        samples = [records(5).replace("%5", ""), records(5).replace("JobState=PENDING", "ArrayTaskThrottle=4 JobState=PENDING"),
                   records(5, array="999"), records(5, owner="other"), records(5, uid=999),
                   records(5).replace("%5", "%5%4"), records(5) + "JobId=999 UserId=tester(1234)\n",
                   records(5).replace("%5", "%0"), records(5).replace("JobState=PENDING", "JobId=1 JobState=PENDING")]
        for output in samples:
            with self.subTest(output=output), self.assertRaises(lease.LeaseError):
                lease.parse_array_status(output, OWNER)

    def test_begin_intent_is_immutable_before_mutation_and_commands_are_exact(self):
        original = self.slurm.__call__
        def runner(argv, **kwargs):
            if argv[1] == "update":
                self.assertEqual(self.subject.read_lease()["temporary_throttle"], 4)
                self.assertEqual(self.events()[-1]["event"], "begin_intent")
            return original(argv, **kwargs)
        self.subject.runner = runner
        result = self.subject.begin()
        self.assertEqual(result["event"], "begin_verified")
        self.assertEqual(self.slurm.throttle, 4)
        self.assertEqual(self.subject.hash_path.read_text().strip(), lease.sha(self.subject.path))
        self.assertEqual([call[1] for call in self.slurm.calls], ["--oneliner", "update", "--oneliner"])
        self.assertTrue(all(event["array_job_id"] == "761525" for event in self.events()))
        before = self.subject.path.read_bytes()
        with self.assertRaises(lease.LeaseError):
            self.subject.begin()
        self.assertEqual(self.subject.path.read_bytes(), before)

    def test_begin_never_changes_preexisting4_or_external_value(self):
        for current in (4, 3, 6):
            self.slurm.throttle = current
            with self.subTest(current=current), self.assertRaises(lease.LeaseError):
                self.subject.begin()
            self.assertFalse(self.subject.path.exists())
        self.assertTrue(all(call[1] == "--oneliner" for call in self.slurm.calls))

    def test_failed_begin_immediately_cleans_up_owned4(self):
        calls = 0
        def runner(argv, **kwargs):
            nonlocal calls
            result = self.slurm(argv, **kwargs)
            if argv[1] == "--oneliner":
                calls += 1
                if calls == 2:
                    return SimpleNamespace(returncode=7, stdout="", stderr="mock verification failure")
            return result
        self.subject.runner = runner
        with self.assertRaisesRegex(lease.LeaseError, "restoration completed"):
            self.subject.begin()
        self.assertEqual(self.slurm.throttle, 5)
        self.assertEqual([c[3] for c in self.slurm.calls if c[1] == "update"], ["ArrayTaskThrottle=4", "ArrayTaskThrottle=5"])
        self.assertEqual(self.events()[-1]["outcome"], "restored_or_already5")

    def test_failed_begin_does_not_override_external_value(self):
        self.slurm.wrong_after_update = 3
        with self.assertRaisesRegex(lease.LeaseError, "restoration failed"):
            self.subject.begin()
        self.assertEqual(self.slurm.throttle, 3)
        self.assertEqual([c[3] for c in self.slurm.calls if c[1] == "update"], ["ArrayTaskThrottle=4"])
        self.assertEqual(self.events()[-1]["outcome"], "NOT_RESTORED")

    def test_restore_verified_and_idempotent_does_not_rewrite_intent(self):
        self.subject.begin()
        before = self.subject.path.read_bytes()
        self.assertEqual(self.subject.restore()["outcome"], "restored5")
        count = len(self.slurm.calls)
        self.assertEqual(self.subject.restore()["outcome"], "already5_no_update")
        self.assertEqual(len(self.slurm.calls) - count, 1)
        self.assertEqual(self.subject.path.read_bytes(), before)
        self.assertEqual(self.slurm.throttle, 5)

    def test_restore_refuses_tampered_or_different_owner_packet(self):
        self.subject.begin()
        self.subject.path.write_bytes(self.subject.path.read_bytes() + b" ")
        count = len(self.slurm.calls)
        with self.assertRaisesRegex(lease.LeaseError, "digest differs"):
            self.subject.restore()
        self.assertEqual(len(self.slurm.calls), count)
        self.subject.hash_path.write_text(lease.sha(self.subject.path) + "\n")
        self.subject.binding["owner"] = dict(name="other", uid=999)
        with self.assertRaisesRegex(lease.LeaseError, "another packet"):
            self.subject.restore()
        self.assertEqual(len(self.slurm.calls), count)

    def test_restore_external_value_and_fresh_owner_never_overridden(self):
        self.subject.begin()
        self.slurm.throttle = 6
        count = len(self.slurm.calls)
        with self.assertRaisesRegex(lease.LeaseError, "no override"):
            self.subject.restore()
        self.assertEqual(len(self.slurm.calls) - count, 1)
        self.slurm.throttle = 4
        self.slurm.owner = "other"
        with self.assertRaisesRegex(lease.LeaseError, "owner"):
            self.subject.restore()
        self.assertEqual(self.slurm.throttle, 4)

    def test_status_fresh_read_only_and_require_active(self):
        self.subject.begin()
        count = len(self.slurm.calls)
        self.assertTrue(self.subject.status(True)["active"])
        self.slurm.throttle = 5
        self.assertFalse(self.subject.status()["active"])
        with self.assertRaisesRegex(lease.LeaseError, "not active"):
            self.subject.status(True)
        self.assertTrue(all(call[1] == "--oneliner" for call in self.slurm.calls[count:]))

    def test_update_failure_is_recorded_and_does_not_submit_anything(self):
        self.slurm.fail_update = 4
        with self.assertRaisesRegex(lease.LeaseError, "restoration completed"):
            self.subject.begin()
        commands = [event for event in self.events() if event["event"] == "command"]
        self.assertTrue(any(event["returncode"] == 9 and event["stderr"] == "mock update refused" for event in commands))
        self.assertEqual(self.slurm.throttle, 5)

    def test_restore_failure_is_visible_and_can_be_retried_without_new_lease(self):
        self.subject.begin()
        original = self.subject.path.read_bytes()
        self.slurm.fail_update = 5
        with self.assertRaisesRegex(lease.LeaseError, "nonzero"):
            self.subject.restore()
        self.assertEqual(self.events()[-1]["event"], "restore_NOT_RESTORED")
        self.assertEqual(self.slurm.throttle, 4)
        self.slurm.fail_update = None
        self.assertEqual(self.subject.restore()["outcome"], "restored5")
        self.assertEqual(self.subject.path.read_bytes(), original)

    def test_packet_binding_requires_full_approval_and_fresh_authorization_before_slurm(self):
        package = self.root / "fakepackage"
        package.mkdir()
        (package / "SHA256SUMS.txt").write_text("mockmanifest\n")
        auth = dict(source_note_sha256=lease.AUTH_SOURCE_SHA256, starts_utc="2026-11-18T19:45:00Z", no_expiry=True)
        (package / "AUTHORIZATION.json").write_text(json.dumps(auth))
        core = SimpleNamespace(verify=lambda: ("case", {"portable_sha256": "d" * 64}),
                               approval_record=lambda root, meta, approved: {"approved": approved})
        with patch.object(lease, "__file__", str(package / "c2_slot_lease.py")), patch.object(lease.importlib, "import_module", return_value=core), patch.object(lease, "owner_identity", return_value=OWNER):
            result = lease.packet_binding(self.root, self.approval)
            self.assertEqual(result["authorization_source_sha256"], lease.AUTH_SOURCE_SHA256)
            self.approval.write_text('{"approved":false}')
            with self.assertRaisesRegex(lease.LeaseError, "Approval"):
                lease.packet_binding(self.root, self.approval)
            self.approval.write_text('{"approved":true}')
            auth["source_note_sha256"] = "0" * 64
            (package / "AUTHORIZATION.json").write_text(json.dumps(auth))
            with self.assertRaisesRegex(lease.LeaseError, "authorization"):
                lease.packet_binding(self.root, self.approval)
        self.assertEqual(self.slurm.calls, [])

    def test_complete_proof_requires_exact95_owner_identity_and_ended_success(self):
        now = datetime(2026, 11, 18, 17, tzinfo=timezone.utc)
        proof = lease.parse_completed_array(completed_records(), OWNER, now)
        self.assertEqual(proof['completed_tasks'], 95)
        self.assertEqual(proof['task_indices'], list(range(95)))
        self.assertEqual(proof['identity_source_sha256'], lease.C2_IDENTITY_SOURCE_SHA256)
        bad = [completed_records().replace('761525_94|', '761525_93|'),
               completed_records().splitlines()[0]+'\n',
               completed_records().replace('761525_94|', '761525_95|'),
               completed_records().replace('761525_94|', '761526_94|'),
               completed_records().replace('761525_94|', '761525_94.batch|'),
               completed_records().replace('|tester|', '|other|', 1),
               completed_records().replace('pam4-c2-paired', 'other-job', 1),
               completed_records().replace('2026-11-16T21:59:38', '2026-11-16T22:03:00', 1),
               completed_records().replace('COMPLETED', 'RUNNING', 1),
               completed_records().replace('COMPLETED', 'PREEMPTED', 1),
               completed_records().replace('|0:0|', '|1:0|', 1),
               completed_records().replace('2026-11-17T23:00:00', 'Unknown', 1),
               completed_records().replace('2026-11-17T23:00:00', '2026-11-19T23:00:00', 1),
               completed_records()+'\n', '']
        for text in bad:
            with self.subTest(text=text[:100]), self.assertRaises(lease.LeaseError):
                lease.parse_completed_array(text, OWNER, now)

    def test_purged_controller_only_independent_completion_can_begin_no_change(self):
        rpc = CompletedSlurm(self.slurm); self.subject.runner = rpc
        result = self.subject.begin()
        self.assertEqual(result['mode'], 'c2_completed_no_mutation')
        self.assertEqual(result['c2_updates'], 0)
        self.assertEqual(self.subject.read_lease()['mode'], 'c2_completed_no_mutation')
        before = self.subject.path.read_bytes()
        status = self.subject.status(require_ready=True)
        self.assertTrue(status['ready']); self.assertFalse(status['active'])
        with self.assertRaisesRegex(lease.LeaseError, 'not active'):
            self.subject.status(require_active=True)
        closed = self.subject.restore()
        self.assertEqual(closed['event'], 'lease_closed_c2_completed')
        self.assertEqual(closed['outcome'], 'restore_not_applicable_c2_completed')
        self.assertEqual(before, self.subject.path.read_bytes())
        self.assertFalse(any('update' in call for call in rpc.calls))
        self.assertGreaterEqual(sum(call == lease.COMPLETION_COMMAND for call in rpc.calls), 4)

    def test_completion_failures_or_empty_accounting_never_create_lease(self):
        rpc = CompletedSlurm(self.slurm); self.subject.runner = rpc
        for rc, output, stderr in ((1, completed_records(), b'permission denied'),
                                   (0, '', b''), (0, completed_records(), b'warning'),
                                   (0, completed_records().replace('COMPLETED', 'PENDING', 1), b'')):
            rpc.returncode, rpc.output, rpc.stderr = rc, output, stderr
            with self.subTest(rc=rc, stderr=stderr), self.assertRaises(lease.LeaseError):
                self.subject.begin()
            self.assertFalse(self.subject.path.exists())
        self.assertFalse(any('update' in call for call in rpc.calls))

    def test_successful_but_wrong_controller_identity_never_uses_completion_fallback(self):
        self.slurm.owner = 'other'
        rpc = CompletedSlurm(self.slurm); rpc.completed = False; self.subject.runner = rpc
        with self.assertRaisesRegex(lease.LeaseError, 'owner'):
            self.subject.begin()
        self.assertNotIn(lease.COMPLETION_COMMAND, rpc.calls)
        self.assertFalse(self.subject.path.exists())

    def test_active_c2_ending_while_sar_pending_gets_fresh_ready_and_no_false_restore5(self):
        rpc = CompletedSlurm(self.slurm); rpc.completed = False; self.subject.runner = rpc
        self.subject.begin()
        self.assertEqual(self.slurm.throttle, 4)
        self.assertTrue(self.subject.status(require_ready=True)['active'])
        original = self.subject.path.read_bytes()
        rpc.completed = True
        self.assertTrue(self.subject.status(require_ready=True)['ready'])
        result = self.subject.restore()
        self.assertEqual(result['event'], 'lease_closed_c2_completed')
        self.assertEqual(result['c2_updates'], 0)
        updates = [call for call in rpc.calls if 'update' in call]
        self.assertEqual(updates, [['scontrol','update','JobId=761525','ArrayTaskThrottle=4']])
        self.assertEqual(original, self.subject.path.read_bytes())

    def test_completed_no_change_receipt_still_demands_fresh_complete_status_and_close(self):
        rpc = CompletedSlurm(self.slurm); self.subject.runner = rpc; self.subject.begin()
        rpc.output = completed_records().replace('COMPLETED', 'RUNNING', 1)
        with self.assertRaises(lease.LeaseError): self.subject.status(require_ready=True)
        with self.assertRaises(lease.LeaseError): self.subject.restore()
        self.assertFalse(any('update' in call for call in rpc.calls))

    def test_finished_element_warning_grammar_is_complete_exact_and_only_rc1(self):
        line = "761525_17: Job has already finished"
        for text in (line, line + "\n", line + "\n761525_18: Job has already finished\n"):
            with self.subTest(accepted=text):
                self.assertTrue(lease.finished_element_warnings(1, "", text))
        rejected = [
            (2, "", line), (9, "", line), (-15, "", line), (1, "notice", line),
            (1, " ", line), (1, "", "999_17: Job has already finished"),
            (1, "", line + "\nAccess denied"), (1, "", line + "\r\n"),
            (1, "", line + "\r761525_18: Job has already finished"),
            (1, "", ""), (1, "", "\n"), (1, "", line + "\n\n"),
            (1, "", " " + line), (1, "", line + " "),
            (1, "", "prefix " + line), (1, "", "761525_17: Success"),
            (1, "", "Job has already finished for job761525_17"),
        ]
        for rc, out, err in rejected:
            with self.subTest(returncode=rc, stdout=out, stderr=err):
                self.assertFalse(lease.finished_element_warnings(rc, out, err))

    def test_observed_rc1_binary_begin_and_restore_require_fresh_target_and_keep_actual_receipts(self):
        self.slurm = FinishedElementSlurm(binary=True)
        self.subject.runner = self.slurm
        result = self.subject.begin()
        self.assertEqual(result["event"], "begin_verified")
        self.assertEqual(result["current"]["throttle"], 4)
        self.assertEqual([call[1] for call in self.slurm.calls], ["--oneliner", "update", "--oneliner"])
        original = self.subject.path.read_bytes()
        self.assertEqual(self.subject.restore()["outcome"], "restored5")
        warnings = [event for event in self.events() if event["event"] == "verified_with_finished_element_warnings"]
        self.assertEqual(len(warnings), 2)
        self.assertEqual([event["target_throttle"] for event in warnings], [4, 5])
        for event in warnings:
            self.assertEqual(event["returncode"], 1)
            self.assertEqual(event["stdout"], "")
            self.assertEqual(event["stderr"], "761525_17: Job has already finished\n")
            self.assertEqual(event["current"]["throttle"], event["target_throttle"])
        commands = [event for event in self.events() if event["event"] == "command"]
        self.assertEqual(sum(event["returncode"] == 1 for event in commands), 2)
        self.assertEqual(self.slurm.throttle, 5)
        count = len(self.slurm.calls)
        self.assertEqual(self.subject.restore()["outcome"], "already5_no_update")
        self.assertEqual(len(self.slurm.calls) - count, 1)
        self.assertEqual(self.subject.path.read_bytes(), original)

    def test_unrecognized_update_or_any_nonzero_read_never_gets_finished_warning_exception(self):
        line = "761525_17: Job has already finished\n"
        cases = [
            (2, "", line), (1, "notice\n", line), (1, "", "999_17: Job has already finished\n"),
            (1, "", line + "Permission denied\n"), (1, "", ""),
            (1, "", b"761525_17: Job has already finished\r\n"),
        ]
        for rc, out, err in cases:
            with self.subTest(returncode=rc, stdout=out, stderr=err):
                slurm = FinishedElementSlurm(reply=(rc, out, err), binary=True)
                self.subject.runner = slurm
                previous = len(self.events()) if self.subject.log_path.exists() else 0
                with self.assertRaises(lease.LeaseError):
                    self.subject.verified_update(4)
                new_events = self.events()[previous:]
                self.assertFalse(any(event["event"] == "verified_with_finished_element_warnings" for event in new_events))
                self.assertTrue(all(call[1] == "update" for call in slurm.calls))
        # A query is never an update, even with the exact known finished-element text.
        def failed_read(argv, **kwargs):
            self.assertEqual(argv, ["scontrol", "--oneliner", "show", "job", "761525"])
            self.assertFalse(kwargs["text"])
            return SimpleNamespace(returncode=1, stdout=records(4).encode("utf-8"), stderr=line.encode("utf-8"))
        self.subject.runner = failed_read
        with self.assertRaisesRegex(lease.LeaseError, "nonzero"):
            self.subject.query()

    def test_known_warning_does_not_pass_wrong_failed_or_unowned_postquery(self):
        def reply(rc=0, out=None, err=""):
            return lambda original: SimpleNamespace(returncode=rc, stdout=out if out is not None else original.stdout, stderr=err)
        cases = [
            ("read_rc1", reply(rc=1, out="", err="761525_17: Job has already finished\n")),
            ("read_failure", reply(rc=7, out="", err="temporary read failure")),
            ("wrong_target", reply(out=records(5))),
            ("external_target", reply(out=records(3))),
            ("wrong_owner", reply(out=records(4, owner="other"))),
            ("wrong_uid", reply(out=records(4, uid=999))),
            ("other_array", reply(out=records(4, array="999"))),
            ("malformed", reply(out="ArrayTaskThrottle=4\n")),
            ("partial_conflict", reply(out=records(4).replace("JobState=RUNNING", "ArrayTaskThrottle=5 JobState=RUNNING"))),
        ]
        for label, post_reply in cases:
            with self.subTest(failure=label):
                slurm = FinishedElementSlurm(post_reply=post_reply, binary=True)
                self.subject.runner = slurm
                previous = len(self.events()) if self.subject.log_path.exists() else 0
                with self.assertRaises(lease.LeaseError):
                    self.subject.verified_update(4)
                self.assertEqual([call[1] for call in slurm.calls], ["update", "--oneliner"])
                self.assertFalse(any(event["event"] == "verified_with_finished_element_warnings" for event in self.events()[previous:]))

    def test_batch_trap_resources_and_own_payload_lf(self):
        batch = (HERE / "sar7_b1_rawdrive.sbatch").read_text(encoding="utf-8")
        for token in ("#SBATCH --cpus-per-task=1", "#SBATCH --mem=6G", "#SBATCH --time=00:12:00", "#SBATCH --no-requeue", "#SBATCH --signal=B:TERM@60", "trap restore_c2_on_exit EXIT", "trap 'exit 143' TERM", "original_rc=$?", "restore_rc=$?", 'exit "$original_rc"', "status --require-ready"):
            self.assertIn(token, batch)
        self.assertNotIn("exec /usr/bin", batch)
        self.assertNotIn("c2_slot_lease.py\" begin", batch)
        self.assertNotIn("scontrol ", batch)
        for name in ("c2_slot_lease.py", "sar7_b1_rawdrive.sbatch", "test_c2_slot_lease.py"):
            self.assertNotIn(b"\r", (HERE / name).read_bytes(), name)


if __name__ == "__main__":
    unittest.main()

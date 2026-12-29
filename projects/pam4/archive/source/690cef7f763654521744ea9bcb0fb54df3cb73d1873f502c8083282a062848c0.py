"""Exercise admission, receipts and dependency failures without contacting a scheduler."""

from hashlib import sha256
import json
from pathlib import Path
import shutil
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import submit


def queue_row(job, name, qos=submit.QOS):
    return f'{job}|{name}|RUNNING|1|tester|{qos}\n'


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(__file__).resolve().parent/('test_admission_'+uuid4().hex)
        self.temp.mkdir()
        self.addCleanup(shutil.rmtree, self.temp)
        self.home = self.temp/'second'
        self.root = self.home/'ecen720_28nm'/'runs'/(submit.PREFIX+'fixture')
        self.root.mkdir(parents=True)
        self.pkg = self.temp/'package'
        self.pkg.mkdir()
        for name in ('transfer.sbatch', 'SHA256SUMS.txt', 'AUTHORIZATION.json'):
            (self.pkg/name).write_bytes(name.encode())
        (self.root/'history_audit.json').write_bytes(b'{}')
        patcher = patch.object(submit, 'HERE', self.pkg)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.approval = dict(approved=True, root=str(self.root), max_concurrent_cpus=6, batch_ends_utc=submit.ENDS,
            source_account_fingerprint='1'*64, second_account_fingerprint=sha256(str(self.home).encode()).hexdigest(),
            portable_sha256={str(i): sha256(str(i).encode()).hexdigest() for i in range(7)},
            manifest_sha256=submit.digest(self.pkg/'SHA256SUMS.txt'),
            authorization_sha256=submit.digest(self.pkg/'AUTHORIZATION.json'),
            history_audit_sha256=submit.digest(self.root/'history_audit.json'))
        (self.root/'approval.json').write_text(json.dumps(self.approval), encoding='ascii')
        self.core = SimpleNamespace(__file__=str(self.pkg/'transfer.py'), verify_approval=lambda root: self.approval,
                                    winner=Mock(return_value=None))
        self.rows = ''
        self.history = ''.join(f'769634_{i}|COMPLETED|0:0|tester\n' for i in range(6))
        self.sbatch = []
        self.ambiguous = False
        self.clock = lambda: '2026-11-21T17:00:00+00:00'

    def scheduler(self, argv, **opts):
        self.assertEqual(opts['timeout'], 15)
        if argv[0] == 'squeue':
            out = self.rows
        elif argv[0] == 'sacct':
            self.assertIn('--jobs=769634', argv)
            out = self.history
        else:
            self.assertEqual(argv[0], 'sbatch')
            receipt = submit.common.read(self.root/'submission.json')
            phase = opts['env']['PAM4_TRANSFER_PHASE']
            self.assertEqual(receipt['jobs'][phase]['state'], 'submitting')
            self.sbatch.append(argv)
            if self.ambiguous and phase == 'variants':
                raise TimeoutError('simulated lost acknowledgement')
            job = str(8000 + len(self.sbatch))
            self.rows += queue_row(job, 'pam4-sar7-transfer-'+phase)
            out = job+'\n'
        return SimpleNamespace(stdout=out.encode(), stderr=b'', returncode=0)

    def dispatch(self):
        return submit.Submitter(self.core, self.root, identity=lambda: ('tester', self.home),
                                runner=self.scheduler, clock=self.clock).submit()

    def test_control_then_strict_variants_dependency_and_durable_ids(self):
        result = self.dispatch()
        self.assertEqual(result, dict(status='accepted', control_job_id='8001',
                                      variants_array_id='8002', dependency='afterok:8001'))
        self.assertFalse(any(x.startswith('--array') for x in self.sbatch[0]))
        self.assertIn('--array=1-6%6', self.sbatch[1])
        self.assertIn('--dependency=afterok:8001', self.sbatch[1])
        self.assertIn('--kill-on-invalid-dep=yes', self.sbatch[1])
        for cmd in self.sbatch:
            self.assertTrue({'--cpus-per-task=1', '--time=00:30:00', '--mem=6G', '--qos='+submit.QOS} <= set(cmd))
        receipt = submit.common.read(self.root/'submission.json')
        self.assertEqual(receipt['jobs']['variants']['state'], 'accepted')
        self.assertEqual(receipt['approval_sha256'], submit.digest(self.root/'approval.json'))
        with self.assertRaisesRegex(ValueError, 'Prior packet'):
            self.dispatch()

    def test_incomplete_failed_or_wrong_owner_predecessor_never_launches(self):
        for text in (self.history.splitlines()[0], self.history.replace('0:0', '1:0', 1),
                     self.history.replace('tester', 'other', 1), self.history.replace('COMPLETED', 'RUNNING', 1)):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.history = text
                self.dispatch()
        self.assertEqual(self.sbatch, [])
        self.assertFalse((self.root/'submission.json').exists())

    def test_same_role_homes_or_unapproved_runs_are_refused(self):
        self.approval['source_account_fingerprint'] = self.approval['second_account_fingerprint']
        with self.assertRaisesRegex(ValueError, 'identity'):
            self.dispatch()
        self.assertEqual(self.sbatch, [])

    def test_overlap_waits_without_an_intent_and_same_root_can_later_send(self):
        self.rows = queue_row('769634_5', 'pam4-sar7-near-pool')
        with self.assertRaisesRegex(ValueError, 'Existing SAR7'):
            self.dispatch()
        self.assertFalse((self.root/'submission.json').exists())
        self.rows = ''.join(queue_row(str(i), 'unrelated') for i in range(4))
        self.assertEqual(self.dispatch()['status'], 'deferred_qos_capacity')
        self.assertFalse((self.root/'submission.json').exists())
        self.rows = queue_row('3', 'unrelated', 'other-qos')
        self.assertEqual(self.dispatch()['status'], 'accepted')

    def test_partial_ambiguous_cannot_resubmit_any_phase(self):
        self.ambiguous = True
        with self.assertRaises(TimeoutError):
            self.dispatch()
        receipt = submit.common.read(self.root/'submission.json')
        self.assertEqual(receipt['jobs']['control']['state'], 'accepted')
        self.assertEqual(receipt['jobs']['variants']['state'], 'ambiguous')
        with self.assertRaisesRegex(ValueError, 'Prior packet'):
            self.dispatch()
        self.assertEqual(len(self.sbatch), 2)

    def test_preexisting_and_late_winner_stop_further_submissions(self):
        self.core.winner.return_value = {'candidate_id': 1}
        self.assertEqual(self.dispatch()['status'], 'stopped_verified_winner')
        self.assertEqual(self.sbatch, [])
        self.core.winner.side_effect = [None, None, {'candidate_id': 1}]
        self.assertEqual(self.dispatch()['status'], 'stopped_verified_winner')
        self.assertEqual(len(self.sbatch), 1)
        self.assertEqual(submit.common.read(self.root/'submission.json')['jobs']['variants']['state'], 'stopped')

    def test_expired_packet_has_no_submission(self):
        self.clock = lambda: '2026-11-25T00:00:00+00:00'
        with self.assertRaisesRegex(ValueError, 'window'):
            self.dispatch()
        self.assertEqual(self.sbatch, [])

    def test_dispatch_batch_uses_physical_case_indices(self):
        text = (Path(__file__).resolve().parent/'transfer.sbatch').read_text(encoding='ascii')
        self.assertIn('index=0', text)
        self.assertIn('^[1-6]$', text)
        self.assertIn('--index "$index"', text)
        self.assertIn('exec timeout --kill-after=5s', text)


if __name__ == '__main__':
    unittest.main()

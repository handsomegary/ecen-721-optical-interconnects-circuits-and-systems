"""Scheduler admission tests using local, synthetic queue/accounting records."""

from pathlib import Path
import shutil
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

import pool_submit as submit


HERE = Path(__file__).resolve().parent
STAMP = '2026-11-21T10:00:00+00:00'


class Scheduler:
    def __init__(self):
        self.calls = []
        self.rows = ''
        self.expired = False
        self.control_error = None
        self.records = ''.join(f'769628_{i}|COMPLETED|0:0|second\n' for i in range(5))
        self.submit_error = None
        self.before_submit = lambda: None

    def __call__(self, argv, **kwargs):
        self.calls.append((argv, kwargs))
        code, out, err = 0, '', ''
        if argv[0] == 'squeue':
            out = self.rows
        elif argv[0] == 'scontrol':
            if self.control_error:
                code, err = 1, self.control_error
            elif self.expired:
                code, err = 1, 'slurm_load_jobs error: Invalid job id specified\n'
            else:
                out = 'JobId=769630 ArrayJobId=769628 ArrayTaskId=1 JobState=COMPLETED\n'
        elif argv[0] == 'sacct':
            out = self.records
        elif argv[0] == 'sbatch':
            self.before_submit()
            if self.submit_error:
                raise self.submit_error
            out = '800001;test\n'
        else:
            raise AssertionError('Unexpected scheduler command')
        return SimpleNamespace(returncode=code, stdout=out.encode(), stderr=err.encode())

    @property
    def submissions(self):
        return [(a, kw) for a, kw in self.calls if a[0] == 'sbatch']


class PoolSubmitTests(unittest.TestCase):
    def setUp(self):
        self.temp = HERE/('pool_submit_test_' + uuid4().hex)
        self.temp.mkdir()
        self.addCleanup(shutil.rmtree, self.temp)
        self.home = self.temp/'second_home'
        self.runs = self.home/'ecen720_28nm'/'runs'
        self.runs.mkdir(parents=True)
        self.root = self.runs/(submit.PREFIX + 'one')
        self.root.mkdir()
        self.pkg = self.temp/'package'
        self.pkg.mkdir()
        for name in ('pool.sbatch', 'SHA256SUMS.txt', 'AUTHORIZATION.json'):
            (self.pkg/name).write_text('frozen\n', encoding='ascii')
        self.addCleanup(patch.stopall)
        patch.object(submit, 'HERE', self.pkg).start()
        self.approval = dict(approved=True, account_role='second', lanes=6, ends_utc=submit.END,
            previous_set_sha256=submit.PILOT_SELECTION, source_account_fingerprint='b'*64,
            second_account_fingerprint=submit.hashlib.sha256(str(self.home.resolve()).encode()).hexdigest(),
            bundle_manifest_sha256=submit.digest(self.pkg/'SHA256SUMS.txt'), selected_ids=[101, 102, 150],
            authorization_sha256=submit.digest(self.pkg/'AUTHORIZATION.json'), selection_manifest_sha256='8'*64)
        submit.common.atomic(self.root/'approval.json', self.approval)
        self.state = 'waiting'
        self.core = SimpleNamespace(__file__=str(self.pkg/'pool_campaign.py'),
            verify_approval=lambda p: submit.common.read(p/'approval.json'),
            pilot_state=lambda p: {'state': self.state}, winner=lambda root, auth: None)
        self.scheduler = Scheduler()

    def subject(self, root=None, stamp=STAMP):
        return submit.Submitter(self.core, root or self.root, runner=self.scheduler, clock=lambda: stamp,
                                identity=lambda: ('second', self.home))

    def test_one_six_lane_array_authorized_second_account_and_no_duplicate_rpc(self):
        self.scheduler.rows = ('769627|pam4-sar7-near-reference|RUNNING|1|second\n'
                               '769628_0|pam4-sar7-near-full|PENDING|1|second\n'
                               '900000|unrelated|RUNNING|1|second\n')
        subject = self.subject()
        def before_rpc():
            receipt = submit.common.read(subject.registry_path)
            self.assertEqual(receipt['packet']['jobs']['segment_0']['state'], 'SUBMITTING')
        self.scheduler.before_submit = before_rpc
        with patch.dict('os.environ', {'SBATCH_ARRAY_INX':'0-500', 'SQUEUE_NAMES':'hidden', 'SACCT_FORMAT':'wrong'}):
            result = subject.submit()
        self.assertEqual(result['array_job_id'], '800001')
        self.assertEqual(len(self.scheduler.submissions), 1)
        argv, execution = self.scheduler.submissions[0]
        for option in ('--array=0-5%6', '--cpus-per-task=1', '--time=720', '--mem=6G',
                       '--no-requeue', '--partition=adademic', '--qos=olympus-academic',
                       '--dependency=afterok:769628', '--kill-on-invalid-dep=yes'):
            self.assertIn(option, argv)
        self.assertEqual(argv[-1], str(self.pkg/'pool.sbatch'))
        env = execution['env']
        self.assertEqual(env['TZ'], 'UTC')
        self.assertEqual(env['PAM4_POOL_ROOT'], str(self.root))
        self.assertEqual(env['PAM4_POOL_PACKAGE'], str(self.pkg))
        self.assertFalse(any(k.startswith(('SBATCH_', 'SQUEUE_', 'SACCT_')) for k in env))
        packet = submit.common.read(subject.receipt_path)['packet']
        self.assertEqual((packet['phase'], packet['jobs']['segment_0']['job_id']), ('COMPLETE', '800001'))
        other = self.runs/(submit.PREFIX+'two')
        other.mkdir()
        submit.common.atomic(other/'approval.json', self.approval)
        with self.assertRaisesRegex(ValueError, 'durable intent'):
            self.subject(other).submit()
        self.assertEqual(len(self.scheduler.submissions), 1)

    def test_all_failed_recent_pilot_keeps_exact_slurm_dependency(self):
        self.state = 'all_failed'
        result = self.subject().submit()
        self.assertEqual(result['dependency'], 'afterok:769628')
        self.assertEqual([a[0][0] for a in self.scheduler.calls], ['squeue', 'scontrol', 'sbatch'])

    def test_pilot_submission_cap_defers_without_intent_until_same_root_can_submit(self):
        self.scheduler.rows = ''.join(f'769628_{i}|pam4-sar7-near-full|PENDING|1|second\n' for i in range(5))
        initial = self.subject()
        self.assertEqual(initial.submit(), dict(status='deferred_pilot_capacity', existing_pilot_elements=5,
                                                new_elements=6))
        self.assertFalse(initial.receipt_path.exists())
        self.assertFalse(initial.registry_path.exists())
        self.assertEqual([argv[0] for argv, _ in self.scheduler.calls], ['squeue'])
        self.scheduler.rows = self.scheduler.rows.split('\n', 1)[1]
        result = self.subject().submit()
        self.assertEqual(result['dependency'], 'afterok:769628')
        self.assertEqual(len(self.scheduler.submissions), 1)
        self.assertEqual(submit.common.read(initial.receipt_path)['packet']['jobs']['segment_0']['state'], 'ACCEPTED')

    def test_expired_controller_job_uses_clean_five_element_accounting_and_pilot_proof(self):
        self.state, self.scheduler.expired = 'all_failed', True
        result = self.subject().submit()
        self.assertIsNone(result['dependency'])
        self.assertEqual([a[0][0] for a in self.scheduler.calls], ['squeue', 'scontrol', 'sacct', 'sbatch'])
        self.assertFalse(any(flag.startswith('--dependency') for flag in self.scheduler.submissions[0][0]))
        item = submit.common.read(result['receipt'])['packet']['jobs']['segment_0']
        self.assertEqual(item['predecessor_condition'], 'all_five_verified_completed_in_accounting')

    def test_pilot_infrastructure_failure_or_pass_blocks_dispatch(self):
        for state in ('passed', 'blocked'):
            self.state = state
            with self.subTest(state=state), self.assertRaisesRegex(ValueError, 'Pilot passed or needs review'):
                self.subject().submit()
        self.assertEqual(self.scheduler.calls, [])

    def test_pilot_success_between_snapshot_and_intent_blocks_dispatch(self):
        states = iter([{'state':'waiting'}, {'state':'passed'}])
        self.core.pilot_state = lambda _: next(states)
        with self.assertRaisesRegex(ValueError, 'no longer authorizes'):
            self.subject().submit()
        self.assertEqual(self.scheduler.submissions, [])
        self.assertFalse((self.root/'pool_submission.json').exists())

    def test_verified_first_account_success_blocks_admission(self):
        self.core.winner = lambda root, auth: {'source':'first_account', 'verified':True}
        with self.assertRaisesRegex(ValueError, 'verified TT pass'):
            self.subject().submit()
        self.assertEqual(self.scheduler.calls, [])

    def test_expired_fallback_fails_closed_on_incomplete_unclean_wrong_account_or_controller_outage(self):
        self.state, self.scheduler.expired = 'all_failed', True
        good = self.scheduler.records
        for data in (good.split('\n', 1)[1], good.replace('0:0', '1:0', 1),
                     good.replace('COMPLETED', 'CANCELLED', 1), good + good.splitlines()[0] + '\n',
                     good.replace('second', 'other', 1)):
            self.scheduler.records = data
            with self.subTest(data=data[:35]), self.assertRaises(ValueError):
                self.subject().submit()
        self.scheduler.control_error = 'slurm_load_jobs error: Socket timed out'
        with self.assertRaisesRegex(ValueError, 'Controller lookup failed'):
            self.subject().submit()
        self.assertEqual(self.scheduler.submissions, [])

    def test_partial_or_ambiguous_response_preserves_durable_intent(self):
        self.scheduler.submit_error = TimeoutError('scheduler response lost')
        subject = self.subject()
        with self.assertRaises(TimeoutError):
            subject.submit()
        packet = submit.common.read(subject.receipt_path)['packet']
        self.assertEqual((packet['phase'], packet['jobs']['segment_0']['state']),
                         ('REVIEW_REQUIRED', 'AMBIGUOUS'))
        self.scheduler.submit_error = None
        with self.assertRaisesRegex(ValueError, 'durable intent'):
            self.subject().submit()
        self.assertEqual(len(self.scheduler.submissions), 1)

    def test_scheduler_bounds_approvals_and_concurrent_overlap_are_enforced(self):
        for key, val in (('account_role','first'), ('lanes',7), ('ends_utc','2026-11-24T21:00:00Z'),
                         ('approved',False), ('previous_set_sha256','9'*64), ('selected_ids',[0, 101]),
                         ('selected_ids',[101, 101]), ('authorization_sha256','a'*64),
                         ('second_account_fingerprint','e'*64)):
            submit.common.atomic(self.root/'approval.json', dict(self.approval, **{key:val}))
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.subject()
        submit.common.atomic(self.root/'approval.json', self.approval)
        self.scheduler.rows = '999992_0|pam4-sar7-other|RUNNING|1|second\n'
        with self.assertRaisesRegex(ValueError, 'overlap'):
            self.subject().submit()
        self.assertEqual(self.scheduler.submissions, [])

    def test_expiry_and_time_remaining(self):
        with self.assertRaisesRegex(ValueError, 'Insufficient time'):
            self.subject(stamp='2026-11-23T20:50:00Z').submit()
        self.assertEqual(self.scheduler.submissions, [])
        self.subject(stamp='2026-11-23T20:32:00Z').submit()
        self.assertIn('--time=28', self.scheduler.submissions[0][0])

    def test_batch_runtime_is_clamped_to_allocation_and_absolute_window(self):
        text = (HERE/'pool.sbatch').read_text(encoding='ascii')
        self.assertIn("2026-11-23T21:00:00Z", text)
        self.assertIn('SLURM_JOB_END_TIME', text)
        self.assertIn('timeout --kill-after=5s', text)
        self.assertIn('--lane "$SLURM_ARRAY_TASK_ID" --segment 0', text)
        self.assertNotIn(b'\r', (HERE/'pool.sbatch').read_bytes())


if __name__ == '__main__':
    unittest.main()

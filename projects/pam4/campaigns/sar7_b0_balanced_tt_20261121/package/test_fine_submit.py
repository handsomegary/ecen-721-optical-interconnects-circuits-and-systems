"""Admission regressions using a local queue simulator and real durable receipts."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import fine_submit as submit


def pin(path):
    return sha256(path.read_bytes()).hexdigest()


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(tempfile.gettempdir()).resolve() / ('sar7_balanced_test_'+uuid4().hex)
        self.temp.mkdir()
        self.addCleanup(shutil.rmtree, self.temp)
        self.home = self.temp / 'second'
        self.root = self.home / 'ecen720_28nm' / 'runs' / (submit.PREFIX+'test')
        self.root.mkdir(parents=True)
        self.pkg = self.temp / 'pkg'
        self.pkg.mkdir()
        self.end = '2026-11-24T21:00:00Z'
        (self.pkg / 'AUTHORIZATION.json').write_text(json.dumps(dict(batch_ends_utc=self.end)))
        (self.pkg / 'SHA256SUMS.txt').write_text('sealed')
        override = patch.object(submit, 'HERE', self.pkg)
        override.start()
        self.addCleanup(override.stop)
        self.approval = dict(
            approved=True, root=str(self.root), source_account_fingerprint='1'*64,
            second_account_fingerprint=sha256(str(self.home).encode()).hexdigest(),
            portable_sha256={str(i):sha256(bytes([i])).hexdigest() for i in range(5)},
            manifest_sha256=pin(self.pkg/'SHA256SUMS.txt'),
            authorization_sha256=pin(self.pkg/'AUTHORIZATION.json'), batch_ends_utc=self.end)
        self.bind(self.root)
        self.core = SimpleNamespace(__file__=str(self.pkg/'fine_run.py'), digest=pin, winner=Mock(return_value=None),
                                    verify_approval=lambda root: self.approval)
        jobs = [submit.CONTROL, *(submit.VARIANTS+'_'+str(i) for i in range(1,7))]
        self.acct = ''.join(f'{job}|COMPLETED|0:0|tester\n' for job in jobs)
        self.rows = ''
        self.sbatch = []
        self.reply = '800001;olympus\n'
        self.clock = lambda: '2026-11-21T17:00:00+00:00'

    def bind(self, root):
        root.mkdir(parents=True, exist_ok=True)
        self.approval['root'] = str(root)
        (root / 'approval.json').write_text(json.dumps(self.approval))
        self.root = root

    def scheduler(self, cmd, **kwargs):
        self.assertEqual(kwargs['timeout'], 15)
        if cmd[0] == 'squeue':
            out = self.rows
        elif cmd[0] == 'sacct':
            self.assertIn('--jobs=769722,769723', cmd)
            out = self.acct
        else:
            self.assertEqual(cmd[0], 'sbatch')
            pkt = json.loads((self.root/'submission.json').read_bytes())
            self.assertEqual(pkt['state'], 'submitting')
            self.assertEqual(pkt['approval_sha256'], pin(self.root/'approval.json'))
            self.assertEqual(kwargs['env']['PAM4_FINE_ROOT'], str(self.root))
            self.assertEqual(kwargs['env']['PAM4_FINE_BATCH_END_UTC'], self.end)
            self.sbatch.append(cmd)
            if isinstance(self.reply, Exception):
                raise self.reply
            out = self.reply
        return SimpleNamespace(stdout=out.encode(),stderr=b'',returncode=0)

    def dispatch(self):
        return submit.Submitter(self.core, self.root, runner=self.scheduler, clock=self.clock,
                                identity=lambda: ('tester', self.home)).submit()

    def test_exact_array_and_idempotence(self):
        self.assertEqual(self.dispatch(), dict(status='accepted',job_id='800001'))
        self.assertTrue({'--array=0-4%5','--cpus-per-task=1','--ntasks=1','--no-requeue','--mem=6G',
                         '--time=00:30:00','--qos=olympus-academic'} <= set(self.sbatch[0]))
        self.assertEqual(self.dispatch(), dict(status='already_accepted',job_id='800001'))
        self.bind(self.root.parent/(submit.PREFIX+'other'))
        with self.assertRaisesRegex(ValueError, 'reconciliation'):
            self.dispatch()
        self.assertEqual(len(self.sbatch), 1)

    def test_each_predecessor_required_under_current_owner(self):
        clean=self.acct
        for bad in ('\n'.join(clean.splitlines()[1:]), '\n'.join(clean.splitlines()[:-1]),
                    clean.replace('|tester','|other',1), clean.replace('COMPLETED','RUNNING',1),
                    clean.replace('0:0','1:0',1), clean+clean.splitlines()[0]):
            self.acct=bad
            with self.subTest(acct=bad), self.assertRaises(ValueError):
                self.dispatch()
        self.assertFalse((self.root/'submission.json').exists())
        self.assertEqual(self.sbatch, [])

    def test_lost_ack_and_malformed_reply_never_relaunch(self):
        self.reply=TimeoutError('lost scheduler reply')
        with self.assertRaises(TimeoutError):
            self.dispatch()
        self.assertEqual(json.loads((self.root/'submission.json').read_bytes())['state'],'ambiguous')
        with self.assertRaisesRegex(ValueError,'reconciliation'):
            self.dispatch()
        self.assertEqual(len(self.sbatch), 1)

    def test_unparseable_scheduler_reply(self):
        self.reply='800001\ninterrupted\n'
        with self.assertRaisesRegex(ValueError,'Ambiguous'):
            self.dispatch()
        with self.assertRaisesRegex(ValueError,'reconciliation'):
            self.dispatch()
        self.assertEqual(len(self.sbatch),1)

    def test_capacity_winner_and_previous_job_overlap(self):
        self.rows=''.join(f'{n}|unrelated|RUNNING|1|tester|olympus-academic\n' for n in range(100,106))
        self.assertEqual(self.dispatch()['status'],'deferred_capacity')
        self.rows='769723_2|othername|PENDING|1|tester|olympus-academic\n'
        self.assertEqual(self.dispatch()['existing_sar7'],['769723_2'])
        self.rows=''
        self.core.winner.side_effect=[None, {'verified':True}]
        self.assertEqual(self.dispatch()['status'],'stopped_verified_winner')
        self.assertFalse((self.root/'submission.json').exists())
        self.assertEqual(self.sbatch, [])

    def test_account_and_window(self):
        self.clock=lambda: '2026-11-24T20:55:00+00:00'
        with self.assertRaisesRegex(ValueError,'authorized time'):
            self.dispatch()
        self.approval['source_account_fingerprint']=self.approval['second_account_fingerprint']
        with self.assertRaisesRegex(ValueError,'identity'):
            self.dispatch()
        self.assertEqual(self.sbatch, [])


if __name__ == '__main__':
    unittest.main()

"""Mock only: never contacts a scheduler or starts a solver."""
import importlib.util
import json
from pathlib import Path
import shutil
from types import SimpleNamespace
import unittest
import uuid
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('tested_campaign_submit', HERE / 'submit_campaign.py')
submit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(submit)
STAMP = '2026-11-18T22:00:00+00:00'
OWNER = 'tester'


def row(job, name='pam4-sar7-three-day', state='PENDING', cpus=1, comment='', owner=OWNER):
    return f'{job}|{name}|{state}|{cpus}|{owner}|{comment}\n'


class Scheduler:
    def __init__(self):
        self.queue = ''
        self.calls = []
        self.submits = []
        self.fail_at = None
        self.reply_at = None
        self.sacct = ''
        self.before = None

    def __call__(self, argv, **kwargs):
        self.calls.append((argv, kwargs))
        assert kwargs['timeout'] == 15 and kwargs['capture_output'] and kwargs['text'] is False
        assert kwargs['check'] is False
        if argv[0] == 'squeue':
            assert '--array' in argv and '--all' in argv and '--local' in argv and '--states=all' in argv
            return SimpleNamespace(returncode=0, stdout=self.queue.encode(), stderr=b'')
        if argv[0] == 'sacct':
            assert '--allocations' in argv and kwargs['env']['TZ'] == 'UTC'
            return SimpleNamespace(returncode=0, stdout=self.sacct.encode(), stderr=b'')
        assert argv[0] == 'sbatch', 'No other mutation is permitted'
        self.submits.append((argv, kwargs['env']))
        if self.before: self.before()
        index = len(self.submits)
        if self.fail_at == index: raise TimeoutError('mock lost response')
        if self.reply_at == index: return SimpleNamespace(returncode=1, stdout=b'9999\n', stderr=b'warning')
        job = str(5000 + index)
        comment = next(a.split('=',1)[1] for a in argv if a.startswith('--comment='))
        self.queue += ''.join(row(job + '_' + str(i), state='RUNNING' if index == 1 else 'PENDING', comment=comment)
                              for i in range(5))
        return SimpleNamespace(returncode=0, stdout=(job + '\n').encode(), stderr=b'')


class CampaignTests(unittest.TestCase):
    def setUp(self):
        self.temp = HERE / ('test_campaign_' + uuid.uuid4().hex)
        self.temp.mkdir()
        self.addCleanup(shutil.rmtree, self.temp)
        self.project = self.temp / 'ECEN721'; self.project.mkdir()
        self.runs = self.temp / 'runs'; self.runs.mkdir()
        self.root = self.runs / (submit.ROOT_PREFIX + 'fixture'); self.root.mkdir()
        self.package = self.temp / 'package'; self.package.mkdir()
        for name in ('SHA256SUMS.txt','AUTHORIZATION.json','sar7_campaign.sbatch'):
            (self.package / name).write_text('frozen\n',encoding='utf-8')
        (self.root / 'approval.json').write_text('{"approved":true}\n',encoding='utf-8')
        self.core = SimpleNamespace(__file__=str(self.package / 'campaign.py'))
        def verify(root):
            if submit.read(root/'approval.json') != {'approved':True}: raise ValueError('Wrong approval')
            return root
        self.core.verify_approval = verify
        self.addCleanup(patch.stopall)
        patch.object(submit,'HERE',self.package).start()
        self.scheduler = Scheduler()

    def subject(self):
        return submit.CampaignSubmitter(self.core,self.root,project=self.project,runspace=self.runs,
            guard=self.project/'.sar7_submission_guard',runner=self.scheduler,owner=OWNER,clock=lambda:STAMP)

    def test_six_arrays_afterok_previous_master_exact_resources_env_and_logs(self):
        with patch.dict('os.environ',{'SBATCH_ARRAY_INX':'0-999','SQUEUE_NAMES':'hidden'}):
            result = self.subject().submit()
        self.assertEqual(result['array_job_ids'],[str(5001+i)for i in range(6)])
        for i,(argv,env) in enumerate(self.scheduler.submits):
            self.assertTrue(all(flag in argv for flag in ('--array=0-4%5','--cpus-per-task=1','--mem=6G','--time=12:00:00','--no-requeue')))
            self.assertEqual([a for a in argv if a.startswith('--dependency=')],[] if i==0 else ['--dependency=afterok:'+str(5000+i)])
            self.assertEqual(env['PAM4_SAR7_CAMPAIGN_SEGMENT'],str(i))
            self.assertEqual(env['PAM4_SAR7_CAMPAIGN_ROOT'],str(self.root))
            self.assertIn('--output='+str(self.root/'slurm-%A_%a.out'),argv)
            self.assertFalse(any(k.startswith(('SQUEUE_','SBATCH_'))for k in env))
        receipt = submit.read(result['receipt'])
        self.assertEqual(receipt['packet']['phase'],'COMPLETE')
        self.assertFalse(any(a[0]=='scontrol' for a,_ in self.scheduler.calls))

    def test_known_external_serial_chain_is_untouched_but_two_active_is_blocked(self):
        self.scheduler.queue = ''.join(row(str(i),name=submit.EXTERNAL_NAME,
            state='RUNNING' if i==756899 else 'PENDING')for i in range(756899,756914))
        result = self.subject().submit()
        self.assertEqual(submit.read(result['receipt'])['packet']['initial_snapshot']['external_cpu_reservation'],1)
        self.assertFalse(any('761525'in' '.join(a)for a,_ in self.scheduler.calls))

    def test_other_sar_pending_array_or_unknown_or_wrong_external_fails_before_intent(self):
        for queue in (row('700_0',name='pam4-sar7-other'),row('700',name='unknown'),
                      row('756899',name='wrong-name'),row('756899',name=submit.EXTERNAL_NAME,cpus=2),
                      row('756899',name=submit.EXTERNAL_NAME,comment='sar7guard:hidden')):
            with self.subTest(queue=queue),self.assertRaises(ValueError):
                self.scheduler.queue=queue;self.subject().submit()
            self.assertFalse(self.scheduler.submits)
            self.assertFalse((self.root/'campaign_submission.json').exists())
        self.scheduler.queue=row('756899',name=submit.EXTERNAL_NAME,state='RUNNING')+row('756900',name=submit.EXTERNAL_NAME,state='COMPLETING')
        with self.assertRaisesRegex(ValueError,'serial chain'):self.subject().submit()

    def test_shared_registry_terminal_old_jobs_and_exclusive_lock(self):
        subject=self.subject();subject.guard.mkdir()
        old=dict(schema=submit.SCHEMA,owner=OWNER,case_index={'older':'old'},packets={
            'old':dict(binding=dict(owner=OWNER),phase='COMPLETE',variants={'v':dict(state='ACCEPTED',job_id='444',intent_utc='2026-11-18T21:00:00+00:00')})})
        submit.write(subject.registry_path,old)
        self.scheduler.sacct='444|COMPLETED|0:0|tester|2026-11-18T21:00:00|2026-11-18T21:05:00\n'
        subject.submit()
        self.assertEqual(submit.read(subject.registry_path)['packets']['old'],old['packets']['old'])
        with self.assertRaisesRegex(ValueError,'already exists'):self.subject().submit()
        self.assertEqual(len(self.scheduler.submits),6)

    def test_missing_old_terminal_proof_and_stale_lock_never_get_stolen(self):
        subject=self.subject();subject.guard.mkdir()
        submit.write(subject.registry_path,dict(schema=submit.SCHEMA,owner=OWNER,case_index={},packets={
            'old':dict(binding=dict(owner=OWNER),variants={'v':dict(state='ACCEPTED',job_id='444',intent_utc=STAMP)})}))
        with self.assertRaisesRegex(ValueError,'Missing terminal'):subject.submit()
        lock=subject.guard/'submit.lock';lock.write_text('unknown owner\n')
        with self.assertRaises(FileExistsError):subject.submit()
        self.assertEqual(lock.read_text(),'unknown owner\n')
        self.assertFalse(self.scheduler.submits)

    def test_partial_timeout_is_durable_and_no_automatic_resubmit(self):
        self.scheduler.fail_at=3
        subject=self.subject()
        def before():
            value=submit.read(subject.registry_path)['packets'][subject.packet_id]
            self.assertEqual(value['phase'],'SUBMITTING')
        self.scheduler.before=before
        with self.assertRaises(TimeoutError):subject.submit()
        value=submit.read(subject.receipt)
        self.assertEqual(value['packet']['phase'],'REVIEW_REQUIRED')
        self.assertEqual(value['packet']['variants']['segment_1']['job_id'],'5002')
        self.assertEqual(value['packet']['variants']['segment_2']['state'],'AMBIGUOUS')
        self.assertEqual(value['commands'][-1]['exception'],'TimeoutError')
        with self.assertRaises(ValueError):self.subject().submit()
        self.assertEqual(len(self.scheduler.submits),3)

    def test_approval_change_blocks_next_array_without_retry_or_cancellation(self):
        subject=self.subject()
        def before():
            if len(self.scheduler.submits)==1:(self.root/'approval.json').write_text('{"approved":false}')
        self.scheduler.before=before
        with self.assertRaisesRegex(ValueError,'Wrong approval'):subject.submit()
        self.assertEqual(len(self.scheduler.submits),1)
        self.assertEqual(submit.read(subject.receipt)['packet']['variants']['segment_1']['state'],'BLOCKED')

    def test_source_batch_never_credits_bare_success_and_payload_lf(self):
        batch=(HERE/'sar7_campaign.sbatch').read_text()
        self.assertIn('exec /usr/bin/python3.11 -B',batch)
        self.assertIn('--lane "$SLURM_ARRAY_TASK_ID"',batch)
        self.assertNotIn('if [ -f',batch)
        self.assertNotIn('c2_slot_lease',batch)
        for name in ('submit_campaign.py','sar7_campaign.sbatch','test_submit_campaign.py'):
            self.assertNotIn(b'\r',(HERE/name).read_bytes())


if __name__=='__main__':unittest.main()

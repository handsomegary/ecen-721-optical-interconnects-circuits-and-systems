"""Second-account submission tests; all scheduler calls are local mocks."""

import hashlib
import importlib.util
from pathlib import Path
import shutil
from types import SimpleNamespace
import unittest
import uuid
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('tested_near_submit', HERE / 'near_submit.py')
near = importlib.util.module_from_spec(spec)
spec.loader.exec_module(near)
STAMP = '2026-11-21T10:00:00+00:00'


class FakeScheduler:
    def __init__(self):
        self.calls, self.submits = [], []
        self.rows = ''
        self.fail_at = None
        self.bad_at = None
        self.before = None
        self.after = None

    def __call__(self, argv, **kwargs):
        self.calls.append((argv,kwargs))
        assert kwargs['capture_output'] and kwargs['text'] is False
        assert kwargs['timeout'] == 15 and kwargs['check'] is False
        if argv[0] == 'squeue':
            assert argv == ['squeue','--array','--all','--local','--noheader','--states=all',
                            '--user','second','--format=%i|%j|%T|%C|%u']
            return SimpleNamespace(returncode=0,stdout=self.rows.encode(),stderr=b'')
        assert argv[0] == 'sbatch', 'No other remote command is allowed'
        self.submits.append((argv,kwargs['env']))
        count=len(self.submits)
        if self.before:self.before()
        if self.fail_at == count:raise TimeoutError('response lost')
        if self.bad_at == count:return SimpleNamespace(returncode=1,stdout=b'',stderr=b'unsupported option')
        job=str(9000+count)
        if count == 1:self.rows+=f'{job}|pam4-sar7-near-reference|PENDING|1|second\n'
        if self.after:self.after(count)
        return SimpleNamespace(returncode=0,stdout=(job+';cluster\n').encode(),stderr=b'')


class NearSubmitTests(unittest.TestCase):
    def setUp(self):
        self.temp=HERE/('test_near_submit_'+uuid.uuid4().hex)
        self.temp.mkdir();self.addCleanup(shutil.rmtree,self.temp)
        self.home=self.temp/'second_home';self.home.mkdir()
        self.runs=self.home/'ecen720_28nm'/'runs';self.runs.mkdir(parents=True)
        self.root=self.runs/(near.ROOT_PREFIX+'mock');self.root.mkdir()
        self.package=self.temp/'package';self.package.mkdir()
        for name in ('SHA256SUMS.txt','AUTHORIZATION.json','near.sbatch'):
            (self.package/name).write_text('frozen\n',encoding='utf-8')
        self.addCleanup(patch.stopall);patch.object(near,'HERE',self.package).start()
        self.approval=dict(approved=True,selected_ids=[11,22,33],reference_id=0,
            source_account_fingerprint='a'*64,second_account_fingerprint=near.fingerprint(self.home),
            bundle_manifest_sha256=near.sha(self.package/'SHA256SUMS.txt'),root=str(self.root))
        near.atomic(self.root/'approval.json',self.approval)
        self.core=SimpleNamespace(__file__=str(self.package/'near_campaign.py'))
        def verify(root):
            value=near.read(root/'approval.json')
            if value.get('approved') is not True or value.get('root')!=str(root):raise ValueError('normal approval rejected')
            return value
        self.core.verify_approval=verify
        self.scheduler=FakeScheduler()

    def subject(self,root=None):
        return near.Submitter(self.core,root or self.root,runner=self.scheduler,
            identity=lambda:('second',self.home),clock=lambda:STAMP)

    def test_positive_reference_then_exact_candidate_array_dependency_and_exports(self):
        with patch.dict('os.environ',{'SBATCH_ARRAY_INX':'0-99','SQUEUE_NAMES':'hide','SLURM_CLUSTERS':'source'}):
            result=self.subject().submit()
        self.assertEqual(result['reference_job_id'],'9001')
        self.assertEqual(result['full_array_job_id'],'9002')
        reference,full=[a for a,_ in self.scheduler.submits]
        self.assertFalse(any(a.startswith('--array=')or a.startswith('--dependency=')for a in reference))
        self.assertIn('--array=0-2%5',full)
        self.assertIn('--dependency=afterok:9001',full)
        self.assertIn('--kill-on-invalid-dep=yes',full)
        for phase,(argv,env) in zip(('reference','full'),self.scheduler.submits):
            self.assertTrue(all(f in argv for f in ('--cpus-per-task=1','--mem=6G','--time=00:20:00','--no-requeue')))
            self.assertEqual(env['PAM4_NEAR_PHASE'],phase)
            self.assertEqual(env['PAM4_NEAR_ROOT'],str(self.root))
            self.assertEqual(env['PAM4_NEAR_PACKAGE'],str(self.package))
            self.assertFalse(any(k.startswith(('SQUEUE_','SBATCH_'))for k in env))
            self.assertNotIn('SLURM_CLUSTERS',env)
        receipt=near.read(result['receipt'])
        self.assertEqual(receipt['packet']['phase'],'COMPLETE')
        self.assertEqual(receipt['packet']['binding']['exported_environment'],list(near.EXPORTS))
        self.assertFalse(any(a[0]=='scontrol'for a,_ in self.scheduler.calls))

    def test_actual_second_home_must_differ_from_source_and_match_approved_inventory(self):
        for field,value in (('source_account_fingerprint',near.fingerprint(self.home)),
                            ('second_account_fingerprint','b'*64),('bundle_manifest_sha256','c'*64),
                            ('reference_id',1),('selected_ids',[1,1]),('selected_ids',list(range(1,7))),
                            ('selected_ids',[True]),('approved',False)):
            with self.subTest(field=field,value=value):
                changed=dict(self.approval);changed[field]=value
                near.atomic(self.root/'approval.json',changed)
                with self.assertRaises(ValueError):self.subject()
        near.atomic(self.root/'approval.json',self.approval)
        self.assertFalse(self.scheduler.calls)

    def test_existing_package_pending_array_and_invalid_records_are_not_ignored(self):
        for rows in ('100_2|pam4-sar7-near-full|PENDING|1|second\n',
                     '100_[0-4]|range|PENDING|1|second\n','100|wrong|PENDING|1|source\n'):
            with self.subTest(rows=rows),self.assertRaises(ValueError):
                self.scheduler.rows=rows;self.subject().submit()
            self.assertFalse(self.scheduler.submits)
            self.assertFalse((self.root/'near_submission.json').exists())

    def test_intent_is_saved_before_rpc_and_duplicate_runroot_is_refused(self):
        subject=self.subject()
        def before():
            value=near.read(subject.registry_path)['packets'][subject.packet_id]
            self.assertEqual(value['phase'],'SUBMITTING')
        self.scheduler.before=before
        subject.submit()
        self.scheduler.rows=''
        other=self.runs/(near.ROOT_PREFIX+'other');other.mkdir()
        approved=dict(self.approval,root=str(other));near.atomic(other/'approval.json',approved)
        with self.assertRaisesRegex(ValueError,'durable intent'):self.subject(other).submit()
        self.assertEqual(len(self.scheduler.submits),2)

    def test_partial_timeout_is_durable_and_second_invocation_does_not_retry(self):
        self.scheduler.fail_at=2
        subject=self.subject()
        with self.assertRaises(TimeoutError):subject.submit()
        value=near.read(subject.receipt_path)
        self.assertEqual(value['packet']['jobs']['reference']['job_id'],'9001')
        self.assertEqual(value['packet']['jobs']['full']['state'],'AMBIGUOUS')
        self.assertEqual(value['commands'][-1]['exception'],'TimeoutError')
        with self.assertRaisesRegex(ValueError,'partial or ambiguous'):self.subject().submit()
        self.assertEqual(len(self.scheduler.submits),2)

    def test_unsupported_dependency_option_never_falls_back_to_unconditional_full(self):
        self.scheduler.bad_at=2
        subject=self.subject()
        with self.assertRaisesRegex(ValueError,'unsupported sbatch'):subject.submit()
        self.assertEqual(len(self.scheduler.submits),2)
        self.assertEqual(near.read(subject.receipt_path)['packet']['phase'],'REVIEW_REQUIRED')

    def test_new_untracked_same_package_job_after_reference_blocks_full(self):
        self.scheduler.after=lambda count:setattr(self.scheduler,'rows',self.scheduler.rows+'800|pam4-sar7-near-full|RUNNING|1|second\n')if count==1 else None
        subject=self.subject()
        with self.assertRaisesRegex(ValueError,'existing near-pass package job'):subject.submit()
        self.assertEqual(len(self.scheduler.submits),1)
        self.assertEqual(near.read(subject.receipt_path)['packet']['jobs']['full']['state'],'BLOCKED')

    def test_unrelated_second_account_jobs_are_reported_but_left_to_site_qos(self):
        self.scheduler.rows='700|unrelated|RUNNING|2|second\n701_0|unrelated-array|PENDING|1|second\n'
        result=self.subject().submit()
        snapshot=near.read(result['receipt'])['packet']['latest_queue']
        self.assertEqual(len(snapshot['unrelated_jobs']),2)
        self.assertEqual(len(self.scheduler.submits),2)
        self.assertFalse(any(argv[0]not in ('squeue','sbatch') for argv,_ in self.scheduler.calls))

    def test_zero_candidate_is_legal_for_full_phase_and_distinct_from_reference(self):
        self.approval['selected_ids']=[0,1,2,3,4]
        near.atomic(self.root/'approval.json',self.approval)
        subject=self.subject();subject.submit()
        command=self.scheduler.submits[1][0]
        self.assertIn('--array=0-4%5',command)
        keys=near.read(subject.registry_path)['case_index']
        self.assertEqual(len(keys),6)
        self.assertTrue(any(k.endswith(':reference:0')for k in keys))
        self.assertTrue(any(k.endswith(':full:0')for k in keys))

    def test_exclusive_lock_is_never_stolen_and_lf_batch_runs_reference_or_full(self):
        subject=self.subject();subject.guard.mkdir(parents=True)
        lock=subject.guard/'submit.lock';lock.write_text('other process\n')
        with self.assertRaises(FileExistsError):subject.submit()
        self.assertEqual(lock.read_text(),'other process\n')
        self.assertFalse(self.scheduler.calls)
        batch=(HERE/'near.sbatch').read_text()
        self.assertIn('near_campaign.py" reference --root',batch)
        self.assertIn('--slot "$SLURM_ARRAY_TASK_ID"',batch)
        self.assertNotIn('if [ -f',batch)
        for name in ('near_submit.py','near.sbatch','test_near_submit.py'):
            self.assertNotIn(b'\r',(HERE/name).read_bytes())


if __name__=='__main__':unittest.main()

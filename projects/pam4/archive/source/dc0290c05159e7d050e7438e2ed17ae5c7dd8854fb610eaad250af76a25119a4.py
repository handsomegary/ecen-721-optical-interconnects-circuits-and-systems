"""No remote commands: exercise capacity, ownership, durability and ambiguity."""

from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
from types import SimpleNamespace
import unittest
import uuid
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('tested_submit_parallel', HERE / 'submit_parallel.py')
submit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(submit)
OWNER = 'tester'
STAMP = '2026-11-18T21:00:00+00:00'


def row(job, name='pam4-sar7-existing', state='PENDING', cpus=1, owner=OWNER, comment=''):
    return f'{job}|{name}|{state}|{cpus}|{owner}|{comment}\n'


class FakeSlurm:
    def __init__(self):
        self.queue = ''
        self.calls = []
        self.submitted = []
        self.visible = True
        self.submit_result = None
        self.queue_result = None
        self.accounting_result = SimpleNamespace(returncode=0, stdout=b'', stderr=b'')
        self.before_submit = None
        self.after_submit = None

    def __call__(self, argv, **kwargs):
        self.calls.append((list(argv), kwargs))
        assert kwargs['capture_output'] is True and kwargs['text'] is False
        assert kwargs['timeout'] == 15 and kwargs['check'] is False
        if argv[0] == 'squeue':
            assert argv == ['squeue', '--array', '--all', '--local', '--noheader', '--states=all', '--user', OWNER,
                            '--format=%i|%j|%T|%C|%u|%k']
            if self.queue_result is not None:
                return self.queue_result
            return SimpleNamespace(returncode=0, stdout=self.queue.encode(), stderr=b'')
        if argv[0] == 'sacct':
            assert '--allocations' in argv and '--starttime' in argv
            assert kwargs['env']['TZ'] == 'UTC'
            return self.accounting_result
        assert argv[0] == 'sbatch', 'Unapproved command: ' + repr(argv)
        assert all(a in argv for a in ('--parsable', '--nodes=1', '--ntasks=1', '--cpus-per-task=1',
                                      '--mem=6G', '--time=00:12:00', '--no-requeue'))
        assert not any(a.startswith('--array') for a in argv)
        if self.before_submit:
            self.before_submit()
        self.submitted.append((argv, kwargs['env']))
        if isinstance(self.submit_result, BaseException):
            raise self.submit_result
        if self.submit_result is not None:
            return self.submit_result
        job = str(1000 + len(self.submitted))
        name = next(a.split('=', 1)[1] for a in argv if a.startswith('--job-name='))
        comment = next(a.split('=', 1)[1] for a in argv if a.startswith('--comment='))
        if self.visible:
            self.queue += row(job, name=name, comment=comment)
        if self.after_submit:
            self.after_submit(job)
        return SimpleNamespace(returncode=0, stdout=(job + ';testcluster\n').encode(), stderr=b'')


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        self.temp = HERE / ('test_admission_' + uuid.uuid4().hex)
        self.temp.mkdir()
        self.addCleanup(shutil.rmtree, self.temp)
        self.project = self.temp / 'ECEN721'
        self.project.mkdir()
        self.runspace = self.temp / 'ecen720_28nm' / 'runs'
        self.runspace.mkdir(parents=True)
        self.model = self.temp / 'model'
        self.model.mkdir()
        self.package = self.temp / 'package'
        self.package.mkdir()
        (self.package / 'SHA256SUMS.txt').write_text('frozen manifest\n', encoding='utf-8')
        (self.package / 'AUTHORIZATION.json').write_text('{"authorized":true}\n', encoding='utf-8')
        self.batch = self.package / 'sar7_b1_parallel.sbatch'
        self.batch.write_text('#!/bin/bash\n', encoding='utf-8')
        self.addCleanup(patch.stopall)
        patch.object(submit, 'HERE', self.package).start()
        patch.object(submit, 'BATCH', self.batch).start()
        self.core = SimpleNamespace(__file__=str(self.package / 'sar7_b1_parallel.py'),
                                    VARIANTS={'raw_isolation': {}, 'tail_assist': {}})
        self.core.verify_case = lambda variant: (
            {'case_id': 'sar7_parallel_' + variant}, {'portable_sha256': hashlib.sha256(variant.encode()).hexdigest()})
        self.core.approval_record = lambda root, variant, meta, approved: dict(
            approved=approved, root=str(root), variant=variant, portable=meta['portable_sha256'],
            manifest=submit.sha(self.package / 'SHA256SUMS.txt'))
        self.core.existing_stage = lambda root, case, model: None
        self.plan = self.project / 'plan.json'
        self.rows = []
        for variant in self.core.VARIANTS:
            root = self.runspace / (submit.ROOT_PREFIX + variant)
            root.mkdir()
            case, meta = self.core.verify_case(variant)
            (root / case['case_id']).mkdir()
            for name in ('bench.scs', 'case.json'):
                (root / case['case_id'] / name).write_text('staged\n', encoding='utf-8')
            approval = root / 'approval.json'
            submit.atomic_json(approval, self.core.approval_record(root, variant, meta, True))
            self.rows.append(dict(variant=variant, root=str(root), approval=str(approval)))
        submit.atomic_json(self.plan, self.rows)
        self.slurm = FakeSlurm()

    def subject(self):
        return submit.Submitter(self.core, self.plan, project=self.project,
                                runspace=self.runspace, model_root=self.model,
                                guard=self.project / '.sar7_submission_guard',
                                runner=self.slurm, owner=OWNER, clock=lambda: STAMP)

    def registry(self):
        return submit.read_json(self.project / '.sar7_submission_guard/registry.json')

    def test_success_exact_two_discrete_one_cpu_jobs_and_no_c2_commands(self):
        self.slurm.queue = row('900', name='other-project')
        subject = self.subject()
        result = subject.submit()
        self.assertEqual(result['job_ids'], ['1001', '1002'])
        self.assertEqual(len(self.slurm.submitted), 2)
        self.assertEqual([e['PAM4_SAR7_B1_PARALLEL_VARIANT'] for _, e in self.slurm.submitted], list(self.core.VARIANTS))
        self.assertTrue(all(e['PAM4_SAR7_B1_PARALLEL_PACKAGE'] == str(self.package) for _, e in self.slurm.submitted))
        self.assertFalse(any(a[0] == 'scontrol' or '761525' in ' '.join(a) for a, _ in self.slurm.calls))
        receipt = submit.read_json(result['receipt'])
        self.assertEqual(receipt['packet']['phase'], 'COMPLETE')
        self.assertEqual(receipt['packet']['snapshot']['conservative_slots'], 1)
        self.assertFalse((subject.guard / 'submit.lock').exists())

    def test_all_pending_array_elements_count_and_no_intent_if_full(self):
        self.slurm.queue = ''.join(row(f'800_{i}') for i in range(4))
        with self.assertRaisesRegex(ValueError, 'Insufficient safe capacity'):
            self.subject().submit()
        self.assertFalse(self.slurm.submitted)
        self.assertFalse((self.project / '.sar7_submission_guard/registry.json').exists())

    def test_array_ranges_duplicate_owner_or_cpu_malformation_fail_closed(self):
        for bad in (row('800_[0-4%2]'), row('800') + row('800'), row('800', owner='someone'),
                    row('800', cpus=0), row('800').replace('PENDING', '??'), '\n'):
            with self.subTest(queue=bad), self.assertRaises(ValueError):
                submit.parse_queue(bad, OWNER)
        self.slurm.queue = row('763313', name='unexpected-renamed-job', cpus=2)
        with self.assertRaisesRegex(ValueError, 'not one CPU'):
            self.subject().submit()
        self.assertFalse(self.slurm.submitted)

    def test_unknown_own_jobs_reserve_cpu_slots_and_completing_is_counted(self):
        self.slurm.queue = row('1', name='unknown', cpus=2) + row('2', state='COMPLETING')
        result = self.subject().submit()
        self.assertEqual(len(result['job_ids']), 2)
        self.assertEqual(submit.read_json(result['receipt'])['packet']['snapshot']['conservative_slots'], 3)

    def test_confirmed_cdr4_chain_does_not_consume_sar7_cap(self):
        ids = [str(job) for job in range(756899, 756914)]
        self.slurm.queue = row(ids[0], name='cdr4-exact-A-crashsafe', state='RUNNING')
        self.slurm.queue += ''.join(row(job, name='cdr4-exact-A-crashsafe') for job in ids[1:])
        self.slurm.queue += ''.join(row(f'900_{index}') for index in range(3))
        result = self.subject().submit()
        snapshot = submit.read_json(result['receipt'])['packet']['snapshot']
        self.assertEqual(result['job_ids'], ['1001', '1002'])
        self.assertEqual(snapshot['excluded_confirmed_cdr4_ids'], ids)
        self.assertEqual(snapshot['conservative_slots'], 3)
        self.assertEqual(len(snapshot['queue']), 18)

    def test_unrelated_job_exclusion_requires_exact_identity_without_sar7_marker(self):
        self.slurm.queue = row('756899', name='cdr4-exact-A-crashsafe', state='RUNNING')
        self.slurm.queue += row('756900', name='wrong-name')
        self.slurm.queue += row('756914', name='cdr4-exact-A-crashsafe')
        self.slurm.queue += row('756901_2', name='cdr4-exact-A-crashsafe')
        self.slurm.queue += row('756902', name='cdr4-exact-A-crashsafe', comment='sar7guard:tracked')
        subject = self.subject()
        snapshot = subject.snapshot(subject.registry())
        self.assertEqual(snapshot['excluded_confirmed_cdr4_ids'], ['756899'])
        self.assertEqual(snapshot['conservative_slots'], 4)
        with self.assertRaisesRegex(ValueError, 'Insufficient safe capacity'):
            subject.submit()
        self.assertFalse(self.slurm.submitted)

    def test_queue_read_failure_or_warning_never_submits(self):
        for result in (SimpleNamespace(returncode=1, stdout=b'', stderr=b'refused'),
                       SimpleNamespace(returncode=0, stdout=b'', stderr=b'partial warning')):
            self.slurm.queue_result = result
            with self.assertRaisesRegex(ValueError, 'queue read failed'):
                self.subject().submit()
        self.assertFalse(self.slurm.submitted)

    def test_normal_approval_both_stage_and_frozen_variants_required(self):
        for change in ('unapproved', 'stage_missing', 'duplicate', 'bad_fields'):
            with self.subTest(change=change):
                original = self.plan.read_bytes()
                approval = Path(self.rows[0]['approval'])
                old_approval = approval.read_bytes()
                stage = Path(self.rows[0]['root']) / self.core.verify_case(self.rows[0]['variant'])[0]['case_id']
                if change == 'unapproved':
                    d = submit.read_json(approval); d['approved'] = False; submit.atomic_json(approval, d)
                elif change == 'stage_missing': (stage / 'case.json').unlink()
                elif change == 'duplicate': submit.atomic_json(self.plan, [self.rows[0], self.rows[0]])
                else: submit.atomic_json(self.plan, [dict(self.rows[0], extra=True), self.rows[1]])
                with self.assertRaises(ValueError): self.subject()
                self.plan.write_bytes(original); approval.write_bytes(old_approval)
                if not (stage / 'case.json').exists(): (stage / 'case.json').write_text('staged\n')
        self.assertFalse(self.slurm.calls)

    def test_global_exclusive_lock_is_never_stolen(self):
        subject = self.subject()
        subject.guard.mkdir()
        lock = subject.guard / 'submit.lock'
        lock.write_text('existing unmanaged lock\n')
        with self.assertRaises(FileExistsError): subject.submit()
        self.assertEqual(lock.read_text(), 'existing unmanaged lock\n')
        self.assertFalse(self.slurm.calls)

    def test_intent_is_durable_before_sbatch_and_reinvoke_never_resubmits(self):
        def before():
            state = self.registry()
            item = next(iter(state['packets'].values()))
            self.assertEqual(item['phase'], 'SUBMITTING')
            self.assertTrue(any(v['state'] == 'SUBMITTING' for v in item['variants'].values()))
        self.slurm.before_submit = before
        self.subject().submit()
        before_calls = len(self.slurm.submitted)
        with self.assertRaisesRegex(ValueError, 'Intent already exists'): self.subject().submit()
        self.assertEqual(len(self.slurm.submitted), before_calls)

    def test_sbatch_ambiguous_or_exception_is_persisted_and_never_retried(self):
        self.slurm.submit_result = SimpleNamespace(returncode=1, stdout=b'1001\n', stderr=b'unknown error')
        subject = self.subject()
        with self.assertRaisesRegex(ValueError, 'Ambiguous sbatch'): subject.submit()
        packet = self.registry()['packets'][subject.packet_id]
        self.assertEqual(packet['phase'], 'REVIEW_REQUIRED')
        self.assertEqual(packet['variants']['raw_isolation']['state'], 'AMBIGUOUS')
        receipt = submit.read_json(subject.receipt_path)
        self.assertEqual(receipt['commands'][-1]['returncode'], 1)
        with self.assertRaisesRegex(ValueError, 'Intent already exists'): self.subject().submit()
        self.assertEqual(len(self.slurm.submitted), 1)

    def test_partial_success_then_timeout_preserves_first_id_and_no_retry(self):
        def after(job):
            if job == '1001': self.slurm.submit_result = TimeoutError('mock response lost')
        self.slurm.after_submit = after
        subject = self.subject()
        with self.assertRaises(TimeoutError): subject.submit()
        packet = self.registry()['packets'][subject.packet_id]
        self.assertEqual(packet['variants']['raw_isolation']['job_id'], '1001')
        self.assertEqual(packet['variants']['tail_assist']['state'], 'AMBIGUOUS')
        self.assertEqual(submit.read_json(subject.receipt_path)['commands'][-1]['exception'], 'TimeoutError')
        with self.assertRaises(ValueError): self.subject().submit()
        self.assertEqual(len(self.slurm.submitted), 2)

    def test_package_or_approval_change_between_jobs_blocks_second(self):
        def after(job):
            if job == '1001':
                approval = Path(self.rows[1]['approval'])
                value = submit.read_json(approval); value['approved'] = False; submit.atomic_json(approval, value)
        self.slurm.after_submit = after
        subject = self.subject()
        with self.assertRaisesRegex(ValueError, 'Normal exact'): subject.submit()
        self.assertEqual(len(self.slurm.submitted), 1)
        packet = self.registry()['packets'][subject.packet_id]
        self.assertEqual(packet['variants']['tail_assist']['state'], 'BLOCKED')
        self.assertEqual(packet['variants']['raw_isolation']['job_id'], '1001')

    def test_capacity_is_rechecked_after_first_acceptance(self):
        def after(job):
            if job == '1001': self.slurm.queue += ''.join(row(str(i)) for i in range(200, 204))
        self.slurm.after_submit = after
        subject = self.subject()
        with self.assertRaisesRegex(ValueError, 'Capacity changed'): subject.submit()
        self.assertEqual(len(self.slurm.submitted), 1)
        self.assertEqual(self.registry()['packets'][subject.packet_id]['variants']['tail_assist']['state'], 'BLOCKED')

    def test_accepted_but_invisible_first_job_is_still_reserved(self):
        self.slurm.visible = False
        self.slurm.queue = ''.join(row(str(i)) for i in range(3))
        result = self.subject().submit()
        self.assertEqual(len(result['job_ids']), 2)
        self.assertTrue(any(a[0] == 'sacct' for a, _ in self.slurm.calls))

    def test_exact_terminal_accounting_frees_only_proven_identity(self):
        checked = datetime.fromisoformat('2026-11-18T22:00:00+00:00')
        not_before = {'1001':STAMP}
        valid = '1001|COMPLETED|0:0|tester|2026-11-18T21:00:00|2026-11-18T21:05:00\n'
        self.assertEqual(submit.terminal_accounting(valid, {'1001'}, OWNER, not_before, checked), {'1001'})
        for invalid in (valid.replace('21:00:00','20:59:59'), valid.replace('21:05:00','Unknown'),
                        valid.replace('COMPLETED','RUNNING'), valid.replace('21:05:00','23:05:00')):
            self.assertEqual(submit.terminal_accounting(invalid, {'1001'}, OWNER, not_before, checked), set())
        for invalid in (valid.replace('tester','someone'), valid+valid, valid.replace('1001','9999')):
            with self.assertRaises(ValueError): submit.terminal_accounting(invalid, {'1001'}, OWNER, not_before, checked)

    def test_prior_ambiguous_intent_blocks_other_packet_without_sbatch(self):
        subject = self.subject()
        state = dict(schema=submit.SCHEMA, owner=OWNER, case_index={}, packets={
            'older':dict(binding=dict(owner=OWNER), variants={'v':dict(state='AMBIGUOUS', intent_utc=STAMP)})})
        subject.guard.mkdir()
        submit.atomic_json(subject.state_path,state)
        with self.assertRaisesRegex(ValueError, 'earlier submission is ambiguous'): subject.submit()
        self.assertFalse(self.slurm.submitted)

    def test_matching_live_comment_blocks_duplicate_even_without_registry(self):
        subject = self.subject()
        self.slurm.queue = row('100', name='renamed', comment=subject.entries[0]['comment'])
        with self.assertRaisesRegex(ValueError, 'Matching case'): subject.submit()
        self.assertFalse(self.slurm.submitted)

    def test_source_payloads_are_lf_and_not_network_executed_by_import(self):
        for name in ('submit_parallel.py','test_submit_parallel.py'):
            self.assertNotIn(b'\r',(HERE/name).read_bytes())
        self.assertFalse(self.slurm.calls)

    def test_inherited_queue_filters_and_sbatch_array_options_are_removed(self):
        with patch.dict('os.environ', {'SQUEUE_NAMES':'hide', 'SQUEUE_PARTITION':'hide',
                                      'SBATCH_ARRAY_INX':'0-99', 'SLURM_CLUSTERS':'other',
                                      'PAM4_PDK_ROOT':'retained-private-reference'}):
            self.subject().submit()
        for _, kwargs in self.slurm.calls:
            env = kwargs['env']
            self.assertFalse(any(k.startswith(('SQUEUE_','SACCT_','SBATCH_')) for k in env))
            self.assertNotIn('SLURM_CLUSTERS',env)
            self.assertEqual(env['PAM4_PDK_ROOT'],'retained-private-reference')

    def test_started_first_job_does_not_block_second_valid_submission(self):
        first_root = Path(self.rows[0]['root'])
        def after(job):
            if job == '1001': submit.atomic_json(first_root/'submission_proof.json', {'job':'1001'})
        self.slurm.after_submit = after
        self.assertEqual(len(self.subject().submit()['job_ids']),2)
        with self.assertRaisesRegex(ValueError,'prior accepted'): self.subject()

    def test_terminal_queue_rows_do_not_consume_running_pending_capacity(self):
        self.slurm.queue = ''.join(row(f'900_{i}', state='COMPLETED', cpus=0) for i in range(95))
        result = self.subject().submit()
        snapshot = submit.read_json(result['receipt'])['packet']['snapshot']
        self.assertEqual(snapshot['conservative_slots'],0)
        self.assertEqual(len(snapshot['queue_terminal_ids_not_counted']),95)


if __name__ == '__main__':
    unittest.main()

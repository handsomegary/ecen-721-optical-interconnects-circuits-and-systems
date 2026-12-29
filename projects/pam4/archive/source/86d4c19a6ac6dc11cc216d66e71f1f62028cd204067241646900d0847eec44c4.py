"""Exercise the continuation coordinator with local receipts and simulated slots."""

from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
import shutil
import os
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

import pool_campaign as core


HERE = Path(__file__).resolve().parent
PILOT_IDS = (0, 77, 2901, 10, 66)
CHECK_NAMES = (
    'all_original_raw_bits_resolved', 'all_comparator_registered_codes_agree',
    'maximum_abs_code_error_at_most_1', 'wrong_code_limit',
    'all_original_physical_read_windows_valid', 'all_active_and_readout_common_modes_within_10mV',
)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(value, sort_keys=True) + '\n').encode('ascii'))


def measured(wrong):
    checks = dict.fromkeys(CHECK_NAMES, True)
    checks['wrong_code_limit'] = wrong <= 6
    return dict(mode='full', formal_full_tt_screen_applicable=True,
        counts=dict(conversions=12, expected_raw_trials=84, resolved_raw_trials=84,
                    available_comparator_codes=12, available_registered_codes=12,
                    comparator_registered_agreements=12, valid_physical_read_windows=12,
                    valid_common_mode_frames=12, maximum_abs_comparator_code_error=1,
                    wrong_comparator_codes=wrong),
        gate=dict(full_tt_pass=wrong <= 6, passed=wrong <= 6, checks=checks,
                  failed_checks=[name for name, ok in checks.items() if not ok]))


class PoolRunnerTests(TestCase):
    def setUp(self):
        self.temp = HERE / ('pool_runner_test_' + uuid4().hex)
        self.temp.mkdir()
        self.addCleanup(shutil.rmtree, self.temp)
        self.stack = self.enterContext(ExitStack())

    def replace(self, obj, name, **kwargs):
        return self.stack.enter_context(patch.object(obj, name, **kwargs))

    def pilot(self):
        root = self.temp / 'pilot'
        root.mkdir()
        old = core.prior()
        self.replace(core, 'pilot_context', return_value=(root, {}))
        self.replace(old.selection_io, 'load_selection', return_value={})
        reference = self.replace(old, 'reference_proof')
        self.replace(old, 'winner', return_value=None)
        self.replace(old, 'checked_phase', side_effect=lambda r, phase, i: core.read(
            old.phase_dir(r, phase, i) / old.RECEIPT))
        return root, old, reference

    def install_pilot_measurement(self, old, root, index, wrong):
        phase = old.phase_dir(root, 'full', index)
        write(phase / old.RECEIPT, {'candidate_id': index, 'scoring': measured(wrong)})
        write(phase / 'raw_cleanup_complete.json', {})

    def test_pilot_requires_reference_cleanup_and_all_five_complete_scientific_failures(self):
        root, old, reference = self.pilot()
        self.assertEqual(core.pilot_state()['state'], 'waiting')
        write(root / 'REFERENCE.json', {'matched': False})
        self.assertEqual(core.pilot_state()['state'], 'blocked')
        write(root / 'REFERENCE.json', {'matched': True})
        self.assertEqual(core.pilot_state()['state'], 'waiting')
        reference.assert_not_called()
        write(old.phase_dir(root, 'local', 0) / 'raw_cleanup_complete.json', {})
        for index in PILOT_IDS[:-1]:
            self.install_pilot_measurement(old, root, index, 7)
        self.assertEqual(core.pilot_state()['state'], 'waiting')
        self.install_pilot_measurement(old, root, PILOT_IDS[-1], 7)
        state = core.pilot_state()
        self.assertEqual(state['state'], 'all_failed')
        self.assertEqual(set(state['failed_receipts']), {str(i) for i in PILOT_IDS})
        reference.assert_called()

    def test_pilot_pass_is_recovered_from_completed_phase_even_if_marker_missing(self):
        root, old, _ = self.pilot()
        write(root / 'REFERENCE.json', {'matched': True})
        write(old.phase_dir(root, 'local', 0) / 'raw_cleanup_complete.json', {})
        self.install_pilot_measurement(old, root, 2901, 6)
        state = core.pilot_state()
        self.assertEqual((state['state'], state['candidate_id']), ('passed', 2901))
        self.assertEqual(state['full_receipt_sha256'], core.digest(old.phase_dir(root, 'full', 2901) / old.RECEIPT))

    def test_pilot_failure_claim_with_missing_scientific_checks_cannot_start_the_pool(self):
        root, old, _ = self.pilot()
        write(root / 'REFERENCE.json', {'matched': True})
        write(old.phase_dir(root, 'local', 0) / 'raw_cleanup_complete.json', {})
        self.install_pilot_measurement(old, root, 77, 7)
        path = old.phase_dir(root, 'full', 77) / old.RECEIPT
        data = core.read(path)
        data['scoring']['gate']['failed_checks'] = []
        write(path, data)
        with self.assertRaises(ValueError):
            core.pilot_state()

    def test_pilot_context_verifies_original_job_ids_approval_and_dependency(self):
        home = self.temp / 'home'
        directory = home / 'ecen720_28nm' / 'runs' / core.PILOT_RUN
        approval = dict(selected_ids=list(PILOT_IDS), selection_manifest_sha256=core.near_pool.PILOT_SELECTION_SHA)
        write(directory / 'approval.json', approval)
        packet = dict(phase='COMPLETE', binding=dict(approval_sha256=core.digest(directory / 'approval.json')),
                      jobs=dict(reference=dict(state='ACCEPTED', job_id='769627'),
                                full=dict(state='ACCEPTED', job_id='769628', dependency='afterok:769627')))
        write(directory / 'near_submission.json', {'packet': packet})
        old = core.prior()
        self.replace(core, 'second_home', return_value=home)
        self.replace(old, 'verify_approval', return_value=approval)
        self.assertEqual(core.pilot_context(), (directory, approval))
        packet['jobs']['full']['dependency'] = 'afterany:769627'
        write(directory / 'near_submission.json', {'packet': packet})
        with self.assertRaises(ValueError):
            core.pilot_context()

    def test_transferred_first_account_winner_requires_source_pins_rebuilt_inputs_and_full_pass(self):
        old = core.prior()
        index = 9
        source = 'e' * 64
        def build(data, ident, full=False):
            self.assertEqual(index, ident)
            return data, {}
        variants = SimpleNamespace(build=build)
        local_gate = Mock()
        campaign = SimpleNamespace(variants=variants, scoring=SimpleNamespace(validate_local_interlock=local_gate))
        self.replace(old, 'dependencies', return_value=(campaign, None, {'local': (b'L',), 'full': (b'F',)}))
        proof = dict(source_account_fingerprint=source)
        for phase, portable in (('local', b'L'), ('full', b'F')):
            proof[phase] = json.dumps(dict(candidate_id=index, phase=phase, scoring=measured(6),
                portable_deck_sha256=sha256(portable).hexdigest(),
                build_manifest_sha256=old.scoring.SOURCE_MANIFEST_SHA256))
        pins = [sha256(proof[p].encode('ascii')).hexdigest() for p in ('local','full')]
        proof['marker'] = dict(candidate_id=index, lane=index % 5,
            manifest_sha256=old.scoring.SOURCE_MANIFEST_SHA256, phase_receipt_sha256=pins)
        self.assertEqual(core.validate_first(proof, source)['full_receipt_sha256'], pins[1])
        local_gate.assert_called_once()
        with self.assertRaises(ValueError): core.validate_first(proof, 'a' * 64)
        proof['full'] = proof['full'] + ' '
        with self.assertRaises(ValueError): core.validate_first(proof, source)
        data = json.loads(proof['full'])
        data['scoring'] = measured(7)
        proof['full'] = json.dumps(data)
        pins[1] = sha256(proof['full'].encode('ascii')).hexdigest()
        with self.assertRaises(ValueError): core.validate_first(proof, source)

    def test_reference_mismatch_or_incomplete_pilot_prevents_any_full_solver_call(self):
        root = self.temp
        self.replace(core, 'actual_job', return_value='800')
        self.replace(core, 'verify_approval', return_value={})
        old = core.prior()
        collect = self.replace(old, 'collect')
        deps = self.replace(old, 'dependencies')
        for state in ('blocked', 'waiting'):
            with self.subTest(state=state), patch.object(core, 'pilot_state', return_value={'state': state}):
                with self.assertRaises(ValueError):
                    core.run_lane(root, 0, 0)
        with patch.object(core, 'pilot_state', return_value={'state': 'passed', 'candidate_id': 66}):
            self.assertEqual(core.run_lane(root, 0, 0)['stopped'], 'pilot_pass')
        collect.assert_not_called()
        deps.assert_not_called()

    def run_fixture(self):
        root = self.temp
        ids = [8,9,11,12,13,14,20]
        approval = dict(selected_ids=ids, source_account_fingerprint='e'*64,
                        selection_manifest_sha256='c'*64)
        write(root / 'approval.json', approval)
        self.replace(core, 'actual_job', return_value='800')
        self.replace(core, 'verify_approval', return_value=approval)
        self.replace(core, 'pilot_state', return_value={'state':'all_failed','failed_receipts':{}})
        old = core.prior()
        def atomic(path, value):
            if path.exists(): return False
            write(path, value)
            return True
        variants = SimpleNamespace(build=lambda data, idx, full=False: (data, {}), variant_spec=lambda idx: {'id':idx})
        campaign = SimpleNamespace(variants=variants, SOLVER_TIMEOUT=540, write_record=write, atomic_new=atomic)
        self.replace(old, 'dependencies', return_value=(campaign, None, {'local':(b'L',), 'full':(b'F',)}))
        rows = []
        receipts = {}
        for index in (8,20):
            path = root / 'selection' / f'candidate-{index:05d}.json'
            receipts[index] = {'candidate_id':index}
            write(path, receipts[index])
            rows.append(dict(candidate_id=index,phase_receipt_file=path.name,phase_receipt_sha256=core.digest(path)))
        load = self.replace(core.near_pool, 'load_pool', return_value=dict(receipts=receipts,candidates=rows))
        self.replace(old.selection_io, 'verify_candidate_input', return_value=True)
        self.replace(old.scoring, 'eligible', return_value=True)
        self.replace(core, 'signal', new=Mock())
        self.replace(old, 'END', new=1_000_000)
        self.replace(core.time, 'time', return_value=0.)
        self.stack.enter_context(patch.dict(os.environ, {'SLURM_JOB_END_TIME':'43200'}))
        return root, old, load

    def test_lane_checks_for_cross_account_winner_before_starting_each_next_candidate(self):
        root, old, load = self.run_fixture()
        checks = self.replace(core, 'winner', side_effect=[None, {'account':'first', 'candidate_id':101}])
        collect = self.replace(old, 'collect')
        retire = self.replace(old, 'retire')
        checked = self.replace(core, 'checked_full', side_effect=lambda *args: (measured(7), 'd'*64))
        ordered = Mock()
        ordered.attach_mock(collect, 'collect'); ordered.attach_mock(retire, 'retire'); ordered.attach_mock(checked, 'check')
        value = core.run_lane(root, 0, 0)
        self.assertEqual(value['completed'], [8])
        self.assertEqual(value['stop'], 'verified_tt_pass')
        self.assertEqual(checks.call_count, 2)
        self.assertEqual([name for name,_,_ in ordered.mock_calls], ['collect','retire','check'])
        self.assertEqual(load.call_args.kwargs['candidate_ids'], [8,20])
        self.assertEqual(core.read(root/'lane-0.json'), value)
        self.assertFalse((root/'SUCCESS.json').exists())

    def test_existing_incomplete_candidate_is_kept_for_reconciliation(self):
        root, old, _ = self.run_fixture()
        old.phase_dir(root, 'full', 8).mkdir(parents=True)
        collect = self.replace(old, 'collect')
        retire = self.replace(old, 'retire')
        with self.assertRaises((ValueError,FileNotFoundError)):
            core.run_lane(root, 0, 0)
        self.assertTrue(old.phase_dir(root, 'full', 8).is_dir())
        collect.assert_not_called()
        retire.assert_not_called()
        self.assertFalse((root/'SUCCESS.json').exists())

    def test_exact_array_master_and_approval_bind_slot_on_scheduler_replay(self):
        root = self.temp
        write(root / 'approval.json', {'approved': True})
        packet = dict(binding=dict(approval_sha256=core.digest(root/'approval.json')),
                      jobs={'segment_0':dict(state='ACCEPTED', job_id='8787')})
        write(root / 'pool_submission.json', {'packet':packet})
        job = dict(SLURM_JOB_ID='8888', SLURM_ARRAY_JOB_ID='8787', SLURM_ARRAY_TASK_ID='5', SLURM_CPUS_PER_TASK='1')
        with patch.dict(os.environ, job):
            self.assertEqual(core.actual_job(root, 5, 0), '8888')
            with self.assertRaises(ValueError): core.actual_job(root, 4, 0)
            with self.assertRaises(ValueError): core.actual_job(root, 5, 1)
            write(root / 'approval.json', {'approved': False})
            with self.assertRaises(ValueError): core.actual_job(root, 5, 0)

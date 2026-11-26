from copy import deepcopy
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import fine_run as runner


class SignedCapture(unittest.TestCase):
    def test_signed_values_in_millivolts_and_missing_clock(self):
        step = 1e-12
        trials = [dict(bit=0, compare_s=10*step, read_s=20*step, measured_clk50_minus_compare_ps=edge)
                  for edge in (None, 1., 8.)]
        frames = {'frames': [{'trials': [t]} for t in trials]}
        values = {'time': [0., 30*step], 'XCMP0.y': 1., 'XCMP0.x': 3.}
        scorer = SimpleNamespace(interpolate=lambda grid, slope, t: slope*t/step*1e-3)
        runner.signed_b0(frames, values, scorer)
        self.assertAlmostEqual(trials[0]['signed_y_minus_x_mV']['compare'], -20.)
        self.assertIsNone(trials[0]['signed_y_minus_x_mV']['clk50_plus2'])
        self.assertAlmostEqual(trials[1]['signed_y_minus_x_mV']['clk50_plus5'], -32.)
        self.assertIsNone(trials[2]['signed_y_minus_x_mV']['clk50_plus5'])


def comparison_fixture():
    targets = [64, 0, 127, 31, 96, 63, 65, 85, 42, 1, 126, 64]
    initial = [64, 0, 127, 31, 95, 64, 64, 86, 43, 0, 127, 64]
    physical = initial.copy()
    physical[8] = 42
    physical[10] = 126
    def frames(vector):
        return {'frames': [dict(conversion=i, target_code=t, comparator_code=c,
            trials=[dict(actual_prefix_code=c & ~1, decision=c%2, signed_y_minus_x_mV={})])
            for i,(c,t) in enumerate(zip(vector,targets))]}
    valids = [dict(conversion=i, valid=True) for i in range(12)]
    words = [dict(conversion=i, expected_code=t, comparator_code=c, registered_565_code=c,
                  comparator_registered_agreement=True, comparator_error=c-t)
             for i,(c,t) in enumerate(zip(physical,targets))]
    score = dict(codes=words, physical_read_windows=deepcopy(valids), common_mode_records=deepcopy(valids))
    return frames(initial), score, frames(physical)


class Reporting(unittest.TestCase):
    def test_physical_fix_and_regressions(self):
        base, score, obs = comparison_fixture()
        observed = runner.changes(base, score, obs)
        self.assertEqual(observed['corrected'], [8,10])
        self.assertEqual(observed['newly_wrong_or_unresolved'], [])
        self.assertEqual(observed['protected_b0_or_prefix_changed'], [])
        self.assertEqual(len(observed['rows']), 12)

    def test_unresolved_upper_bit_register_read_or_cm(self):
        base, score, obs = comparison_fixture()
        obs['frames'][2]['trials'][-1].update(actual_prefix_code=None, decision=None)
        obs['frames'][2]['comparator_code'] = None
        score['codes'][2].update(comparator_code=None, comparator_error=None,
                                 comparator_registered_agreement=False)
        score['physical_read_windows'][2]['valid'] = False
        score['common_mode_records'][2]['valid'] = False
        observed = runner.changes(base, score, obs)
        row = observed['rows'][2]
        self.assertEqual(observed['newly_wrong_or_unresolved'], [2])
        self.assertEqual(observed['upper_six_changed_or_unresolved'], [2])
        self.assertFalse(row['cmp_reg_agree'] or row['read_window_valid'] or row['common_mode_valid'])
        self.assertIsNone(row['measured_code'])

    @patch('fine_run.Path.is_file', return_value=False)
    @patch('fine_run.verify_approval', return_value={'source_root': 'old_root','control_full_sha256':'receipt'})
    @patch('fine_run.read', return_value={})
    @patch('fine_run.digest', return_value='approvalpin')
    @patch('fine_run.fine_design.prior')
    def test_incomplete_batch_is_reportable_without_winner(self, prior,*unused):
        prior.return_value.environment.return_value = (None, None, None, None, None, None)
        report = runner.report(Path('new_root'))
        self.assertEqual([r['state'] for r in report['cases']], ['not_run']*5)
        self.assertIsNone(report['winner'])


class Admission(unittest.TestCase):
    @patch.dict(os.environ, {'SLURM_JOB_ID':'222','SLURM_ARRAY_JOB_ID':'201','SLURM_ARRAY_TASK_ID':'4',
                             'SLURM_CPUS_PER_TASK':'1'})
    @patch('fine_run.Path.is_file', return_value=True)
    @patch('fine_run.digest',return_value='approval')
    @patch('fine_run.read')
    def test_physical_case_bound_to_array(self,read,*unused):
        read.return_value = dict(state='accepted',job_id='201',approval_sha256='approval')
        self.assertEqual(runner.actual_job(Path('run'),4), ('222','201'))
        with self.assertRaisesRegex(ValueError, 'allocation'):
            runner.actual_job(Path('run'),3)
        read.return_value['job_id'] = '202'
        with self.assertRaisesRegex(ValueError, 'Array differs'):
            runner.actual_job(Path('run'),4)

    @patch('fine_run.checked')
    @patch('fine_run.fine_design.prior')
    @patch('fine_run.Path.is_file', side_effect=[False, True, False, True])
    @patch('fine_run.read')
    @patch('fine_run.digest', return_value='good')
    def test_center_can_win_only_with_formal_receipt(self, digest, read, present, prior, checked):
        checked.return_value = {'scoring':{}}
        old = MagicMock()
        prior.return_value.environment.return_value = (None, old, None, None, None, None)
        marker = dict(case_index=0, full_sha256='good', control_full_sha256='base')
        read.return_value = marker
        old.full_pass.return_value = True
        self.assertEqual(runner.winner(Path('run'), {'control_full_sha256':'base'}), marker)
        old.full_pass.return_value = False
        with self.assertRaisesRegex(ValueError,'formal TT'):
            runner.winner(Path('run'), {'control_full_sha256':'base'})

    @patch('fine_run.fine_design.prior')
    @patch('fine_run.Path.is_file',return_value=True)
    @patch('fine_run.read',return_value={'proof':'first'})
    def test_first_account_proof_is_reverified(self, read, paths, prior):
        pool = MagicMock()
        prior.return_value.environment.return_value = (pool, None, None, None, None, None)
        pool.validate_first.return_value = {'physical':'ok'}
        self.assertEqual(runner.winner(Path('run'), {'source_account_fingerprint':'p'}), {'physical':'ok'})
        pool.validate_first.assert_called_once_with({'proof':'first'},'p')

    @patch('fine_run.verify_approval',return_value={'source_root':'old_root'})
    @patch('fine_run.actual_job',return_value=('33','22'))
    @patch('fine_run.winner',return_value={'physical':'ok'})
    @patch('fine_run.Path.is_file',return_value=False)
    @patch('fine_run.fine_design.prior')
    @patch('fine_run.collect')
    def test_linked_success_suppresses_new_physical_run(self, collect, prior,*unused):
        prior.return_value.environment.return_value = (None,None,None,None,None,None)
        self.assertEqual(runner.run(Path('run'), 3)['skipped'], 3)
        collect.assert_not_called()


if __name__ == '__main__':
    unittest.main()

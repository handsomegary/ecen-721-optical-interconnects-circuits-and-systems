"""Targeted gates/interlock tests using the actual historical project scorer."""

from array import array
import copy
import os
from pathlib import Path
import sys
import unittest

import campaign_scoring as scoring

HERE = Path(__file__).resolve().parent
PARENT = Path(os.environ.get('PAM4_SAR7_ACCEPT_GAP_PACKAGE',
              HERE.parent / 'PAM4_SAR7_ACCEPT_GAP_PILOT_20261117')).resolve()
sys.path.insert(0, str(PARENT))
import sar7_accept_gap as original


def fixture(mode):
    _, meta = original.build(original.case_record())
    wave = copy.deepcopy(meta['wave'])
    n = 10 if mode == 'local' else 12
    wave['conversions'] = wave['conversions'][:n]
    wave['stop_s'] = round(n * wave['period_s'] / wave['strobe_s']) * wave['strobe_s']
    time = array('d', (i * wave['strobe_s'] for i in range(round(wave['stop_s'] / wave['strobe_s']) + 1)))
    values = {node: array('d', [0.]) * len(time) for node in scoring.required_nodes() - {'time'}}
    values['time'] = time
    for i, instant in enumerate(time):
        index = min(n - 1, int(instant / wave['period_s']))
        local = (instant - index * wave['period_s']) / scoring.PS
        code = scoring.EXPECTED_CODES[index]
        for node in ('mp', 'mn', 'lp', 'ln'):
            values[node][i] = .76
        source = wave['conversions'][index]['source_diff_V']
        values['srcp'][i], values['srcn'][i] = .76 + source / 2, .76 - source / 2
        for bit in range(7):
            decision = (code >> bit) & 1
            start = (wave['conversions'][index]['trials'][6 - bit]['compare_s'] - index * wave['period_s']) / scoring.PS
            values[f'clk{bit}'][i] = .9 * min(1., max(0., local - start + .5))
            values[f'q{bit}p'][i], values[f'q{bit}n'][i] = .9 * decision, .9 * (1 - decision)
            values[f'bit{bit}'][i], values[f'bit{bit}b'][i] = .9 * decision, .9 * (1 - decision)
        if local < 480.:
            values['q1p'][i] = values['q1n'][i] = 0.
    return values, wave


def receipt(result):
    return dict(candidate_id=29, portable_deck_sha256='a' * 64, phase='local', scoring=result,
                build_manifest_sha256='b' * 64, tran_sha256='c' * 64)


class CampaignScoringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.local_values, cls.local_wave = fixture('local')
        cls.local_result = scoring.characterize(cls.local_values, cls.local_wave, original.score, mode='local')
        cls.local_receipt = receipt(cls.local_result)

    def test_full_84_bits_uses_original_error_gate_after_bound_local_pass(self):
        values, wave = fixture('full')
        wave['campaign_binding'] = dict(candidate_id=29, local_portable_deck_sha256='a' * 64)
        # The full original gate permits a one-LSB c8 error; exact42 is a LOCAL interlock.
        for i, instant in enumerate(values['time']):
            if int(instant / wave['period_s']) == 8:
                values['q0p'][i] = values['bit0'][i] = .9
                values['q0n'][i] = values['bit0b'][i] = 0.
        result = scoring.characterize(values, wave, original.score, mode='full', local_pass_receipt=self.local_receipt)
        self.assertTrue(result['gate']['full_tt_pass'])
        self.assertEqual(result['counts']['resolved_raw_trials'], 84)
        self.assertEqual(result['codes'][8]['comparator_code'], 43)
        self.assertIsNone(result['gate']['local_fixture_pass'])

    def test_actual_20_80_raw_and_10mV_cm_thresholds_fail_closed(self):
        self.assertTrue(self.local_result['gate']['local_fixture_pass'])
        for condition in ('raw', 'cm', 'window'):
            with self.subTest(condition=condition):
                values = {key: array('d', value) for key, value in self.local_values.items()}
                wave = self.local_wave
                instant = wave['conversions'][8]['trials'][5]['read_s'] if condition == 'raw' else \
                          wave['conversions'][8]['trials'][-1]['read_s'] if condition == 'cm' else wave['conversions'][8]['end_s']
                for i, at in enumerate(values['time']):
                    if abs(at - instant) <= wave['strobe_s'] * 2:
                        if condition == 'raw':
                            values['q1p'][i], values['q1n'][i] = .719, .12
                        elif condition == 'cm':
                            values['mp'][i] += .010001
                            values['mn'][i] += .010001
                        else:
                            values['clk6'][i] = .719
                result = scoring.characterize(values, wave, original.score, mode='local')
                self.assertFalse(result['gate']['local_fixture_pass'])
                if condition == 'raw':
                    self.assertEqual(result['counts']['resolved_raw_trials'], 69)
                elif condition == 'cm':
                    self.assertFalse(result['gate']['checks']['all_active_and_readout_common_modes_within_10mV'])
                else:
                    self.assertFalse(result['gate']['checks']['all_original_physical_read_windows_valid'])

    def test_interlock_rejects_other_candidate_build_and_false_or_inconsistent_pass(self):
        self.assertTrue(scoring.validate_local_interlock(self.local_receipt,
                        candidate_id=29, local_portable_sha256='a' * 64))
        for kind in ('candidate', 'build', 'false_check', 'missing_raw', 'false_code', 'missing_provenance'):
            with self.subTest(kind=kind):
                value = copy.deepcopy(self.local_receipt)
                if kind == 'candidate':
                    value['candidate_id'] = 28
                elif kind == 'build':
                    value['portable_deck_sha256'] = 'd' * 64
                elif kind == 'false_check':
                    value['scoring']['gate']['checks']['all_original_raw_bits_resolved'] = False
                elif kind == 'missing_raw':
                    value['scoring']['raw_decisions'][8]['bits_msb_to_lsb'][5] = None
                elif kind == 'false_code':
                    value['scoring']['codes'][8]['comparator_code'] = 43
                else:
                    value['tran_sha256'] = ''
                with self.assertRaises(ValueError):
                    scoring.validate_local_interlock(value, candidate_id=29, local_portable_sha256='a' * 64)
        values, wave = fixture('full')
        wave['campaign_binding'] = dict(candidate_id=30, local_portable_deck_sha256='a' * 64)
        with self.assertRaises(ValueError):
            scoring.characterize(values, wave, original.score, mode='full', local_pass_receipt=self.local_receipt)


if __name__ == '__main__':
    unittest.main()

"""Real frozen-project helper tests for independent full scoring and selection."""

from array import array
import copy
import sys
import unittest

import near_scoring as near


sys.path.insert(0, str(near.SOURCE_PACKAGE))
import test_campaign_scoring as fixtures


def observed_codes(values, wave, words):
    for i, instant in enumerate(values['time']):
        index = min(len(words) - 1, int(instant / wave['period_s']))
        local_ps = (instant - index * wave['period_s']) / 1e-12
        code = words[index]
        for bit in range(7):
            decision = (code >> bit) & 1
            values[f'bit{bit}'][i], values[f'bit{bit}b'][i] = .9 * decision, .9 * (1 - decision)
            values[f'q{bit}p'][i], values[f'q{bit}n'][i] = .9 * decision, .9 * (1 - decision)
        if local_ps < 480:
            values['q1p'][i] = values['q1n'][i] = 0.


def receipt(result, manifest='b' * 64, raw='c' * 64):
    return dict(candidate_id=0, portable_deck_sha256='a' * 64, phase='local', scoring=result,
                build_manifest_sha256=manifest, tran_sha256=raw)


class NearScoringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.official, _ = near._source()
        cls.local_values, cls.local_wave = fixtures.fixture('local')
        cls.ideal_local = cls.official.characterize(cls.local_values, cls.local_wave, fixtures.original.score, mode='local')
        cls.near_values = {key: array('d', values) for key, values in cls.local_values.items()}
        cls.near_words = [64, 0, 127, 31, 95, 64, 64, 86, 43, 0]
        observed_codes(cls.near_values, cls.local_wave, cls.near_words)
        cls.near_result = cls.official.characterize(cls.near_values, cls.local_wave, fixtures.original.score, mode='local')
        cls.near_receipt = receipt(cls.near_result)

    def test_near_failed_two_is_eligible_but_never_forged_to_local_pass(self):
        self.assertFalse(self.near_result['gate']['passed'])
        self.assertEqual(set(self.near_result['gate']['failed_checks']),
            {'wrong_code_limit', 'conversion8_exact42_with_unmodified_ideal_prefix'})
        self.assertTrue(near.eligible(self.near_receipt, 0, 'a' * 64, 'b' * 64))
        self.assertFalse(self.near_receipt['scoring']['gate']['passed'])
        for field, value in [('candidate_id', 1), ('portable_deck_sha256', 'd' * 64),
                             ('build_manifest_sha256', 'e' * 64), ('tran_sha256', '')]:
            with self.subTest(field=field):
                changed = copy.deepcopy(self.near_receipt)
                changed[field] = value
                with self.assertRaises(ValueError):
                    near.eligible(changed, 0, 'a' * 64, 'b' * 64)
        inconsistent = copy.deepcopy(self.near_receipt)
        inconsistent['scoring']['raw_decisions'][8]['bits_msb_to_lsb'][6] = 0
        with self.assertRaises(ValueError):
            near.eligible(inconsistent, 0, 'a' * 64, 'b' * 64)
        values = {key: array('d', row) for key, row in self.local_values.items()}
        for i, instant in enumerate(values['time']):
            if abs(instant - self.local_wave['conversions'][8]['trials'][5]['read_s']) < 1e-12:
                values['q1p'][i] = values['q1n'][i] = .4
        failed = self.official.characterize(values, self.local_wave, fixtures.original.score, mode='local')
        self.assertFalse(near.eligible(receipt(failed), 0, 'a' * 64, 'b' * 64))

    def test_extracted_full_body_exactly_matches_official_full_numerical_gate(self):
        values, wave = fixtures.fixture('full')
        observed_codes(values, wave, self.near_words + [126, 64])
        # The old official API is used only as the differential-test oracle,
        # with a GENUINE independently measured passing ideal local fixture.
        local = receipt(self.ideal_local)
        wave['campaign_binding'] = dict(candidate_id=0, local_portable_deck_sha256='a' * 64)
        official = self.official.characterize(values, wave, fixtures.original.score,
            mode='full', local_pass_receipt=local)
        wave.pop('campaign_binding')
        actual = near.score_full(values, wave, fixtures.original.score)
        self.assertTrue(actual['gate']['full_tt_pass'])
        self.assertEqual(actual['counts']['wrong_comparator_codes'], 6)
        self.assertEqual(actual['codes'][8]['comparator_code'], 43)
        self.assertFalse(actual['local_interlock_verified'])
        for key in (*near.NUMERICAL_FIELDS, 'gate', 'formal_full_tt_screen_applicable'):
            self.assertTrue(actual[key] == official[key], 'Frozen official full scoring field differs: ' + key)
        self.assertEqual(self.official.characterize.__name__, 'characterize')
        observed_codes(values, wave, self.near_words + [126, 65])
        failed = near.score_full(values, wave, fixtures.original.score)
        self.assertFalse(failed['gate']['full_tt_pass'])
        self.assertEqual(failed['counts']['wrong_comparator_codes'], 7)

    def test_reference_replay_is_exact_numerically_not_environment_or_hash_equal(self):
        second = copy.deepcopy(self.near_receipt)
        second['tran_sha256'] = 'd' * 64
        second['build_manifest_sha256'] = 'e' * 64
        self.assertTrue(near.reference_matches(self.near_receipt, second))
        for collection, field in [('common_mode_records', 'readout_565_change_mV'),
                                  ('physical_read_windows', 'conv_V')]:
            with self.subTest(collection=collection):
                changed = copy.deepcopy(second)
                changed['scoring'][collection][0][field] += 1e-12
                self.assertFalse(near.reference_matches(self.near_receipt, changed))
        changed = copy.deepcopy(second)
        changed['scoring']['local_reset_records'][0]['raw_pair_V'][0] += 1e-12
        self.assertFalse(near.reference_matches(self.near_receipt, changed))
        changed = copy.deepcopy(second)
        changed['portable_deck_sha256'] = 'f' * 64
        self.assertFalse(near.reference_matches(self.near_receipt, changed))


if __name__ == '__main__':
    unittest.main()

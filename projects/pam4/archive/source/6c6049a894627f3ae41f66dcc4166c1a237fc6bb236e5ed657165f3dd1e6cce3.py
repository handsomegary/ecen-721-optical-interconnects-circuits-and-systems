"""Offline fixtures for retained C0 payload window scoring."""

import copy
import unittest

from c0_payload_rescore import CUTOFF_S, late_pairs, score_plane
import c0_formal_score as formal_score


UI_S = 1 / 112e9
TARGETS = (-3, -1, 1, 3)


def capture(offset_at, first_read_s=1.371e-9):
    labels = [index % 4 for index in range(512)]
    times = [first_read_s + index * UI_S for index in range(len(labels))]
    voltage = [(TARGETS[label] + offset_at(index)) * .01 for index, label in enumerate(labels)]
    ffe = dict(normalization_training_mean_V=0., normalization_training_centered_RMS_V=.01,
               weights_on_normalized_input=[0.]*8 + [1.] + [0.]*8, bias_in_target_symbol_units=0.)
    threshold = dict(polarity=1., thresholds_V=[-.02, 0., .02], class_means_strictly_ordered=True)
    frozen = dict(raw_FFE=ffe, ADC_FFE=ffe, ADC_fullscale_differential_Vpp=.128,
                  raw_three_threshold=threshold, ADC_three_threshold=threshold)
    return voltage, labels, times, frozen


class PayloadRescoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.functions = formal_score.aligned.scoring_functions()

    def rescore(self, offset_at, first_read_s=1.371e-9, tamper=False):
        samples, labels, times, detectors = capture(offset_at, first_read_s)
        original = self.functions.opt.evaluate_frozen(samples, labels, detectors)
        if tamper:
            original['ideal7bit_ADC_then_FFE']['symbol_errors'] += 1
        unchanged = copy.deepcopy(detectors)
        result = score_plane(samples, labels, times, detectors, self.functions, original)
        self.assertEqual(detectors, unchanged)
        return result, times

    def test_early_directional_errors_preserve_full_count_and_leave_clean_late_window(self):
        score, times = self.rescore(lambda index: 1.2 if index < 248 else 0.)
        early_count = sum(time < CUTOFF_S for time in times[8:-8])
        self.assertEqual(score['full']['sample_count'], 496)
        self.assertEqual(score['early']['sample_count'], early_count)
        self.assertEqual(score['late']['sample_count'], 496 - early_count)
        self.assertEqual(score['full']['symbol_errors'], 180)
        self.assertEqual(score['early']['higher_decisions'], 180)
        self.assertEqual(score['early']['one_level_higher'], 180)
        self.assertEqual(score['early']['lower_decisions'], 0)
        self.assertGreater(score['early']['mean_signed_residual_symbol_units'], .8)
        self.assertEqual(score['late']['symbol_errors'], 0)
        self.assertEqual(score['late_rescore']['sample_count'], 176)
        self.assertEqual(score['late_rescore']['symbol_errors'], 0)
        self.assertEqual(score['crossing_support_centers'], 16)
        self.assertEqual(score['crossing_support_errors'], 0)
        self.assertGreaterEqual(score['late_rescore']['first_ffe_input_read_s'], CUTOFF_S)

    def test_late_shift_stays_visible_after_common_crop(self):
        score, _ = self.rescore(lambda index: -1.2 if index >= 388 else 0.)
        self.assertEqual(score['early']['symbol_errors'], 0)
        self.assertEqual(score['late']['lower_decisions'], 87)
        self.assertEqual(score['late_rescore']['symbol_errors'], 87)
        self.assertLess(score['late_rescore']['mean_signed_residual_symbol_units'], -.75)

    def test_replay_differs_from_committed_full_score(self):
        with self.assertRaises(ValueError):
            self.rescore(lambda _: 0., tamper=True)

    def test_late_capture_must_start_after_cutoff(self):
        with self.assertRaises(ValueError):
            self.rescore(lambda _: 0., first_read_s=1.31e-9)

    def test_reuse_p_late_code_zero_and_pair_n_late_on_identical_centers(self):
        clean, _ = self.rescore(lambda _: 0.)
        shifted, _ = self.rescore(lambda index: -1.2 if index >= 388 else 0.)
        clean_planes = {plane: clean for plane in ('primary', 'secondary')}
        shifted_planes = {plane: shifted for plane in ('primary', 'secondary')}
        cases = {
            'p0': dict(condition='a', code=0, planes=shifted_planes),
            'n0': dict(condition='b', code=0, planes=shifted_planes),
            'n60': dict(condition='b', code=60, planes=clean_planes),
        }
        paired = late_pairs(cases)
        self.assertTrue(paired['a']['shared_payload_run'])
        self.assertEqual(paired['a']['planes']['primary']['delta_symbol_errors'], 0)
        self.assertFalse(paired['b']['shared_payload_run'])
        self.assertEqual(paired['b']['planes']['secondary']['delta_symbol_errors'], -87)
        changed = copy.deepcopy(cases)
        changed['n60']['planes']['primary']['late_rescore']['ffe_center_tx_indices'] = [455, 631]
        with self.assertRaises(ValueError):
            late_pairs(changed)


if __name__ == '__main__':
    unittest.main()

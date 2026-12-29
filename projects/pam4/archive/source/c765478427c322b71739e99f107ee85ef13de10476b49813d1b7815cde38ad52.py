"""Regression tests for measuring signed vectors independently of the old counts."""

from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

import audit


def score_for(errors):
    codes, raw = [], []
    for i, (target, error) in enumerate(zip(audit.EXPECTED, errors, strict=True)):
        code = target + error
        codes.append(dict(conversion=i, expected_code=target, comparator_code=code,
                          registered_565_code=code, comparator_error=error, registered_error=error,
                          comparator_registered_agreement=True))
        raw.append(dict(conversion=i, bits_msb_to_lsb=[(code >> bit) & 1 for bit in range(6, -1, -1)]))
    counts = dict(conversions=12, available_comparator_codes=12, available_registered_codes=12,
                  comparator_registered_agreements=12, valid_physical_read_windows=12,
                  valid_common_mode_frames=12, expected_raw_trials=84, resolved_raw_trials=84,
                  wrong_comparator_codes=7, maximum_abs_comparator_code_error=1)
    gate = dict(passed=False, full_tt_pass=False, failed_checks=['wrong_code_limit'],
                checks={'wrong_code_limit': False})
    return dict(mode='full', formal_full_tt_screen_applicable=True, gate=gate, counts=counts,
                codes=codes, raw_decisions=raw)


def summary_row(index, errors):
    codes, errors, first_bits = audit.measure_codes(score_for(errors))
    conditions = dict(tier='baseline' if index == 0 else 'bounded_cross', drive_mask='none',
                      bridge_trim_percent=0, **{name: 0 for name in audit.TIMINGS})
    return dict(candidate_id=index, cohort='pilot' if index == 0 else 'pool', codes=codes, signed_errors=errors,
                first_differing_bits=first_bits, full_receipt_sha256=audit.digest(str(index).encode()),
                portable_deck_sha256=audit.BASELINE_PORTABLE_SHA, variant=conditions)


class HistoricalAuditTests(unittest.TestCase):
    def test_first_diverging_decision_handles_carry_and_endpoint(self):
        code, errors, bits = audit.measure_codes(score_for(audit.BASELINE_VECTOR))
        self.assertEqual(errors, audit.BASELINE_VECTOR)
        self.assertEqual((code[4], bits[4]), (95, 5))   # 96 -> 95 involves a carry boundary
        self.assertEqual((code[5], bits[5]), (64, 6))   # 63 -> 64
        self.assertEqual((code[10], bits[10]), (127, 0))
        self.assertIsNone(bits[11])

    def test_raw_word_target_and_wrong_count_are_recomputed(self):
        original = score_for(audit.BASELINE_VECTOR)
        for alter in (
                lambda s: s['raw_decisions'][10]['bits_msb_to_lsb'].__setitem__(-1, 0),
                lambda s: s['codes'][10].update(expected_code=127),
                lambda s: s['codes'][10].update(registered_565_code=126),
                lambda s: s['counts'].update(wrong_comparator_codes=6)):
            item = deepcopy(original)
            alter(item)
            with self.assertRaises(ValueError):
                audit.measure_codes(item)

    def test_identical_count_different_position_vectors_are_kept_separate(self):
        other = audit.BASELINE_VECTOR.copy()
        other[10], other[11] = 0, 1
        rows = [summary_row(7, other), summary_row(0, audit.BASELINE_VECTOR),
                summary_row(1, audit.BASELINE_VECTOR)]
        value = audit.summarize(rows)
        self.assertEqual([v['count'] for v in value['vector_histogram']], [2, 1])
        self.assertEqual(value['vector_histogram'][0]['candidate_ids'], [0, 1])
        self.assertEqual(value['by_conversion'][10]['first_differing_bits'], [{'bit': 0, 'count': 2}])
        self.assertEqual(value['by_conversion'][11]['wrong_count'], 1)
        counts = {r['condition']['tier']: r['vector_counts'] for r in value['condition_groups']}
        self.assertEqual(len(counts['bounded_cross']), 2)
        self.assertEqual(value, audit.summarize(list(reversed(rows))))

    def test_summary_pins_and_baseline_are_validated_on_readback(self):
        rows = [summary_row(i, audit.BASELINE_VECTOR) for i in range(369)]
        result = audit.summarize(rows)
        result.update(second_account_fingerprint='1'*64, pilot_reference_sha256='2'*64)
        data = audit.encode(result)
        with patch.object(audit, 'file_bytes', return_value=data):
            self.assertEqual(audit.load_audit(Path('unused'), audit.digest(data))['candidate_count'], 369)
            with self.assertRaises(ValueError):
                audit.load_audit(Path('unused'), '0'*64)
        bad = deepcopy(result)
        bad['receipt_pins'][0][1] = 'a'*64
        with self.assertRaises(ValueError):
            audit.validate_summary(bad)
        bad = deepcopy(result)
        bad['baseline']['signed_errors'][10] = 0
        with self.assertRaises(ValueError):
            audit.validate_summary(bad)

    def test_wrong_final_report_is_rejected_before_json_is_used(self):
        with patch.object(audit, 'file_bytes', return_value=b'{}'):
            with self.assertRaisesRegex(ValueError, 'report SHA'):
                audit.verified_report(Path('unused'))


if __name__ == '__main__':
    unittest.main()

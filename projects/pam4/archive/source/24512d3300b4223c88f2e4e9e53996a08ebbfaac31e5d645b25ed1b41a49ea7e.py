"""Synthetic transfer records, using the same receipt and hash relationships as the saved campaign."""

from hashlib import sha256
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import evidence


def encode(value):
    return json.dumps(value, sort_keys=True).encode('utf-8')


def sample_case(index):
    words, decisions, frames = [], [], []
    targets, codes = evidence.TARGETS, evidence.CASE_CODES[index]
    signed = [word - target for word, target in zip(codes, targets)]
    for i, (target, word) in enumerate(zip(targets, codes)):
        bits = [(word >> bit) & 1 for bit in range(6, -1, -1)]
        decisions.append(dict(conversion=i, bits_msb_to_lsb=bits))
        words.append(dict(conversion=i, expected_code=target, comparator_code=word, registered_565_code=word,
                          comparator_registered_agreement=True, comparator_error=signed[i], registered_error=signed[i]))
        trials = []
        for bit, decision in zip(range(6, -1, -1), bits):
            prefix = (word >> (bit+1)) << (bit+1)
            trials.append(dict(bit=bit, decision=decision, target_bit=(target >> bit) & 1, actual_prefix_code=prefix,
                               prefix_matches_target=(word >> (bit+1)) == (target >> (bit+1))))
        trials[-1].update(measured_clk50_minus_compare_ps=None, first_saved_abs_xy_ge_20mV_since_compare_ps=2.,
                          compare_to_read_ps=14., phases={phase: {k: .25 for k in evidence.FIELDS}
                                                         for phase in evidence.PHASES})
        frames.append(dict(conversion=i, target_code=target, comparator_code=word, registered_565_code=word,
                           trials=trials, sampled_held_mV=2., held_minus_target_lsb=.25))
    counts = dict(conversions=12, available_comparator_codes=12, available_registered_codes=12,
                  comparator_registered_agreements=12, valid_physical_read_windows=12, valid_common_mode_frames=12,
                  expected_raw_trials=84, resolved_raw_trials=84, wrong_comparator_codes=sum(e!=0 for e in signed),
                  maximum_abs_comparator_code_error=max(map(abs, signed)))
    failed = ['wrong_code_limit'] if index == 0 else ['maximum_abs_code_error_at_most_1', 'wrong_code_limit']
    score = dict(mode='full', evaluation_authority=evidence.TRANSFER_SCHEMA, formal_full_tt_screen_applicable=True,
                 gate=dict(passed=False, full_tt_pass=False, failed_checks=failed), counts=counts,
                 codes=words, raw_decisions=decisions)
    measurements = dict(schema='sar7_transfer_probe_v1', lsb_V=.1/128, frames=frames)
    entry = dict(case_index=index, state='measured', job_id=str(index + 110), counts=counts, codes=words,
                 failed_checks=failed, full_tt_pass=False, signed_errors=signed)
    return entry, measurements, score


class EvidenceTests(unittest.TestCase):
    def save(self, path, value):
        contents = encode(value)
        self.files[path] = contents
        return sha256(contents).hexdigest()

    def setUp(self):
        self.root = Path('synthetic-run')
        self.files = {}
        mock_fs = patch.object(evidence, 'read_local_bytes', side_effect=self.files.__getitem__)
        mock_fs.start()
        self.addCleanup(mock_fs.stop)
        self.report = self.root / 'transfer_report_20261121.json'
        entries = [dict(case_index=i, state='measured', full_tt_pass=False) for i in range(7)]
        for index in evidence.CASE_CODES:
            directory = self.root / f'case-{index}'
            entry, measurements, score = sample_case(index)
            entry['measurements_sha256'] = self.save(directory / 'measurements.json', measurements)
            receipt = dict(case_index=index, schema=evidence.TRANSFER_SCHEMA, slurm_job_id=entry['job_id'],
                           approval_sha256=evidence.APPROVAL_SHA, measurements_sha256=entry['measurements_sha256'],
                           scoring=score)
            entry['full_sha256'] = self.save(directory / 'phase_receipt.json', receipt)
            entries[index] = entry
        self.save(self.root / 'CONTROL.json', dict(matched=True, original_sha256=evidence.ORIGINAL_SHA,
             approval_sha256=evidence.APPROVAL_SHA, replay_sha256=entries[0]['full_sha256']))
        digest = self.save(self.report, dict(schema=evidence.TRANSFER_SCHEMA, winner=None, control_mismatch=None,
                      history_audit_sha256=evidence.HISTORY_SHA, prior_vector_groups=1, cases=entries))
        mock_pin = patch.object(evidence, 'REPORT_SHA', digest)
        mock_pin.start()
        self.addCleanup(mock_pin.stop)

    def test_verified_three_cases_export_only_b0_and_preserve_missing_timing(self):
        cases, pins = evidence.load_evidence(self.root, self.report)
        self.assertEqual(set(cases), {0, 5, 6})
        self.assertEqual(set(pins['measurements_sha256']), {'0', '5', '6'})
        for index, rows in cases.items():
            self.assertEqual([r['base_code'] for r in rows], list(evidence.CASE_CODES[index]))
            self.assertEqual([r['actual_prefix_code'] for r in rows], [x & ~1 for x in evidence.CASE_CODES[0]])
            self.assertEqual([r['decision'] for r in rows], [x & 1 for x in evidence.CASE_CODES[index]])
            self.assertIsNone(rows[0]['measured_clk50_minus_compare_ps'])
            self.assertNotIn('trials', rows[0])

    def test_stale_or_reformatted_report_rejected(self):
        self.files[self.report] += b' '
        with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch'):
            evidence.load_evidence(self.root, self.report)

    def test_swapped_measurements_and_control_rejected(self):
        path = self.root / 'case-5' / 'measurements.json'
        original = self.files[path]
        self.files[path] = self.files[self.root / 'case-6' / 'measurements.json']
        with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch'):
            evidence.load_evidence(self.root, self.report)
        self.files[path] = original
        marker = self.root / 'CONTROL.json'
        record = json.loads(self.files[marker])
        record['replay_sha256'] = '5' * 64
        self.save(marker, record)
        with self.assertRaisesRegex(ValueError, 'replay provenance'):
            evidence.load_evidence(self.root, self.report)

    def test_wrong_upper_bit_order_prefix_and_nonfinite_signal_rejected(self):
        for field, value in [('decision', 1), ('bit', 5), ('actual_prefix_code', 31)]:
            with self.subTest(field=field):
                entry, measurements, score = sample_case(0)
                measurements['frames'][1]['trials'][0][field] = value
                with self.assertRaisesRegex(ValueError, 'Trial'):
                    evidence.read_case(0, measurements, score, entry)
        entry, measurements, score = sample_case(5)
        measurements['frames'][0]['trials'][-1]['phases']['read']['sense_output_in_adc_lsb'] = float('nan')
        with self.assertRaisesRegex(ValueError, 'nonfinite'):
            evidence.read_case(5, measurements, score, entry)


if __name__ == '__main__':
    unittest.main()

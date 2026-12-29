"""Synthetic retained-proof readback tests. Never simulates or deletes raw."""
import copy
import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest

NATIVE = Path(__file__).resolve().parents[1] / 'native'
sys.path.insert(0, str(NATIVE))
import admit
import readback_guard as G
import summarize_study as Q


def write_json(path, value):
    path.write_text(json.dumps(value, allow_nan=False), encoding='utf-8')


class ReadbackTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'tone_case'
        self.root.mkdir()
        self.case = {'case_id': 'tone_case', 'kind': 'tone_dm', 'delta_ui': 0., 'noise_seed': None,
            'frequency_Hz': 1e9, 'tone_peak_V': .001, 'measurement_window_s': [.8e-9, 20.8e-9]}
        (self.root / 'bench.scs').write_text('// synthetic fixture only; no simulator\n', encoding='utf-8')
        (self.root / 'spectre.log').write_text('SYNTHETIC TEST ONLY\nspectre completes with 0 errors.\n', encoding='utf-8')
        write_json(self.root / 'case.json', self.case)
        input_sha = admit.sha256_file(self.root / 'bench.scs')
        self.profile = {'case': self.case, 'staged_deck_sha256': input_sha,
            'admission_sha256': 'a' * 64, 'plan_sha256': 'b' * 64,
            'source_kind': 'noiseless', 'source_deck_sha256': 'c' * 64,
            'normalized_original_vm_sha256': admit.DECK_SHA256['noiseless']}
        write_json(self.root / 'profile.json', self.profile)
        # No actual raw is created or deleted: this fixture starts with a retired
        # runner-attested byte string and an exact retained retirement receipt.
        self.raw_row = {'path': 'raw/tranResponse.tran', 'sha256': 'd' * 64, 'bytes': 123,
                        'mtime_ns': 1000, 'device': 1, 'inode': 2}
        self.status = {'format': 'pn_skew_native_run_v1', 'status': 'spectre_completed', 'exit_code': 0,
            'case_id': self.case['case_id'], 'input_deck_sha256_before': input_sha,
            'input_deck_sha256_after': input_sha, 'admission_sha256': 'a' * 64,
            'plan_sha256': 'b' * 64, 'raw_inventory': [self.raw_row]}
        write_json(self.root / 'run_status.json', self.status)
        clip = self.root / 'measurements.short_waveform.csv'
        with clip.open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(G.TONE_FIELDS)
            writer.writerows([[.8e-9, .001, 0., .002, .45], [1.8e-9, .001, 0., .002, .45]])
        fit = {'phasor_real_V': 0., 'phasor_imag_V': -.001, 'amplitude_peak_V': .001,
               'phase_rad': -1.57079632679, 'dc_V': 0., 'residual_rms_V': 0.,
               'sample_count': 20000, 'coverage_s': [.8e-9, 20.8e-9]}
        self.result = {'format': 'pn_skew_native_modal_probe_v1', 'measurement_complete': True,
            'complete_ADC_verified': False, 'case': self.case,
            'units': {'time': 's', 'voltage': 'V', 'frequency': 'Hz'},
            'fits': {name: copy.deepcopy(fit) for name in G.TONE_KEYS},
            'normalized_to_TX_modal_peak': {name: {'real': 1., 'imag': 0.,
                'magnitude_V_per_V': 1., 'phase_rad': 0.} for name in G.TONE_KEYS},
            'raw': {'relative_path': self.raw_row['path'], 'sha256': self.raw_row['sha256'], 'bytes': 123},
            'short_waveform_csv': {'path': str(clip), 'rows': 2, 'bytes': clip.stat().st_size,
                                  'sha256': admit.sha256_file(clip)},
            'provenance': {'input_deck_sha256': input_sha, 'admission_sha256': 'a' * 64,
                'source_deck_sha256': 'c' * 64, 'frozen_r5_sha256': admit.FROZEN_SHA256,
                'source_scripts': {name: 'e' * 64 for name in admit.SCRIPT_NAMES}, 'model_files': admit.MODEL_FILES,
                'profile_sha256': admit.sha256_file(self.root / 'profile.json'),
                'case_json_sha256': admit.sha256_file(self.root / 'case.json'),
                'run_status_sha256': admit.sha256_file(self.root / 'run_status.json'),
                'spectre_log_sha256': admit.sha256_file(self.root / 'spectre.log')}}
        self.seal_fixture()

    def seal_fixture(self):
        write_json(self.root / 'measurements.json', self.result)
        measurement_sha = admit.sha256_file(self.root / 'measurements.json')
        write_json(self.root / 'completion.json', {'measurement_complete': True, 'measurement_sha256': measurement_sha})
        paths = [self.root / name for name in ('bench.scs', 'profile.json', 'case.json', 'run_status.json',
                  'spectre.log', 'completion.json', 'measurements.json', 'measurements.short_waveform.csv')]
        if self.result.get('held_sample_csv'):
            paths.append(Path(self.result['held_sample_csv']['path']))
        keep = {str(path): admit.sha256_file(path) for path in paths}
        event = dict(self.raw_row, retained_measurement_sha256=measurement_sha)
        write_json(self.root / 'raw_retirement.json', {'status': 'completed', 'removed': [event],
            'retained': keep, 'VM_or_original_study_deletion': False})

    def test_exact_retired_proof_needs_no_raw_or_private_models(self):
        result = G.verify_run(self.root, self.case, 'b' * 64)
        self.assertTrue(result['measurement_complete'])
        self.assertFalse((self.root / 'raw').exists())

    def test_pre_retirement_guard_refuses_already_absent_raw(self):
        with self.assertRaisesRegex(ValueError, 'Current raw required'):
            G.verify_run(self.root, require_raw=True)

    def test_missing_measurement_shell_never_counts_as_measured(self):
        write_json(self.root / 'measurements.json', {'measurement_complete': True, 'case': self.case})
        result = Q.summarize({'cases': [self.case]}, self.root.parent)
        self.assertEqual(result['measured_cases'], 0)
        self.assertEqual(result['measurement_status'], 'INCOMPLETE_NOT_A_PASS')
        self.assertIn('tone_case', result['invalid_case_reasons'])

    def test_cross_case_or_changed_input_attestation_refused(self):
        for change in ('case', 'input', 'frozen', 'status', 'plan'):
            original = copy.deepcopy(self.result)
            if change == 'case':
                self.result['case'] = dict(self.case, case_id='other_case')
            elif change == 'input':
                self.result['provenance']['input_deck_sha256'] = '0' * 64
            elif change == 'frozen':
                self.result['provenance']['frozen_r5_sha256'] = '0' * 64
            elif change == 'status':
                self.result['provenance']['run_status_sha256'] = '0' * 64
            else:
                with self.assertRaisesRegex(ValueError, 'Plan binding'):
                    G.verify_run(self.root, expected_plan_sha256='0' * 64)
                continue
            self.seal_fixture()
            with self.assertRaises(ValueError):
                G.verify_run(self.root)
            self.result = original
            self.seal_fixture()

    def test_actual_csv_rows_sha_and_counts_are_required(self):
        for key, bad in [('rows', 999), ('sha256', '0' * 64), ('bytes', 0)]:
            original = self.result['short_waveform_csv'][key]
            self.result['short_waveform_csv'][key] = bad
            self.seal_fixture()
            with self.assertRaisesRegex(ValueError, 'CSV'):
                G.verify_run(self.root)
            self.result['short_waveform_csv'][key] = original
        self.seal_fixture()
        # Old descriptor without bytes is compatible: actual SHA+size bound is
        # still read, while newly emitted descriptors always include bytes.
        self.result['short_waveform_csv'].pop('bytes')
        self.seal_fixture()
        self.assertTrue(G.verify_run(self.root)['measurement_complete'])

    def test_fake_missing_fits_or_wrong_sample_count_refused(self):
        original = copy.deepcopy(self.result['fits'])
        self.result['fits'] = {}
        self.seal_fixture()
        with self.assertRaises(KeyError):
            G.verify_run(self.root)
        self.result['fits'] = original
        self.result['fits'][G.TONE_KEYS[0]]['sample_count'] = 0
        self.seal_fixture()
        with self.assertRaisesRegex(ValueError, 'sample count'):
            G.verify_run(self.root)

    def test_raw_receipt_inventory_must_match_exactly(self):
        path = self.root / 'raw_retirement.json'
        receipt = admit.read_json(path)
        receipt['removed'][0]['sha256'] = '0' * 64
        write_json(path, receipt)
        with self.assertRaisesRegex(ValueError, 'Retired raw proof'):
            G.verify_run(self.root)

    def test_zero_error_log_proof_is_required(self):
        (self.root / 'spectre.log').write_text('spectre completes with 1 errors.\n', encoding='utf-8')
        self.result['provenance']['spectre_log_sha256'] = admit.sha256_file(self.root / 'spectre.log')
        self.seal_fixture()
        with self.assertRaisesRegex(ValueError, 'Zero-error'):
            G.verify_run(self.root)

    def make_pam4(self):
        self.case = {'case_id': 'tone_case', 'kind': 'pam4_noiseless', 'delta_ui': 0., 'noise_seed': None}
        write_json(self.root / 'case.json', self.case)
        self.profile['case'] = self.case
        write_json(self.root / 'profile.json', self.profile)
        self.result.update(format='pn_skew_native_r5_collection_v1', case=self.case,
            validation_fitting_performed=False, validation_input_symbols=2048, FFE_complete_windows=2032,
            historical_validation_data_seed=2026101302, new_independent_holdout=False,
            units={'time': 's', 'held_voltage': 'V differential'})
        score = {'sample_count': 2032, 'bit_count': 4064, 'symbol_errors': 0, 'gray_bit_errors': 0,
                 'SER': 0., 'gray_BER': 0.}
        self.result['results'] = {}
        for point, lag, scale in [('primary', 1, .1), ('secondary', 3, .075)]:
            self.result['results'][point] = {'sample_count': 2048, 'integer_symbol_lag': lag,
                'metrics': {'ADC_fullscale_differential_Vpp': scale, 'ADC_validation_input_count': 2048,
                    'FFE_validation_output_count': 2032, 'validation_fitting_performed': False,
                    'raw_held_FFE_before_ADC': dict(score), 'ideal7bit_ADC_then_FFE': dict(score)}}
        held = self.root / 'measurements.held_samples.csv'
        with held.open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(G.C.CSV_FIELDS)
            for point, lag in [('primary', 1), ('secondary', 3)]:
                for i in range(2048):
                    writer.writerow([point, i, 1152+i, 1152+i+lag, i*G.C.UI, i*G.C.UI, i%8, .01, i%4, .01])
        self.result['held_sample_csv'] = {'path': str(held), 'sha256': admit.sha256_file(held),
                                         'bytes': held.stat().st_size, 'rows': 4096}
        clip = self.root / 'measurements.short_waveform.csv'
        window = [10e-9, 10e-9 + 64*G.C.UI]
        with clip.open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(G.C.SHORT_FIELDS)
            writer.writerows([[window[0], .01, .45, .01, .9], [window[1], .01, .45, .01, .9]])
        self.result['short_waveform_csv'] = {'path': str(clip), 'sha256': admit.sha256_file(clip),
            'bytes': clip.stat().st_size, 'rows': 2, 'available': True, 'duration_UI': 64, 'window_s': window}
        self.result['provenance']['case_json_sha256'] = admit.sha256_file(self.root / 'case.json')
        self.result['provenance']['profile_sha256'] = admit.sha256_file(self.root / 'profile.json')
        self.seal_fixture()

    def test_pam4_actual4096_rows_and_2032_scores_read_back(self):
        self.make_pam4()
        self.assertTrue(G.verify_run(self.root)['measurement_complete'])
        self.result['results']['secondary']['metrics']['ideal7bit_ADC_then_FFE']['sample_count'] = 1024
        self.seal_fixture()
        with self.assertRaisesRegex(ValueError, 'count mismatch'):
            G.verify_run(self.root)

    def test_pam4_missing_held_or_forged_actual_rows_refused(self):
        self.make_pam4()
        held = self.result.pop('held_sample_csv')
        self.seal_fixture()
        with self.assertRaisesRegex(ValueError, 'CSV'):
            G.verify_run(self.root)
        self.result['held_sample_csv'] = held
        path = Path(held['path'])
        # Rewrite a SYNTHETIC compact CSV, never any raw/native output.
        with path.open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(G.C.CSV_FIELDS)
            writer.writerow(['primary', 0, 1152, 1153, 0., 0., 0, .01, 0, .01])
        held.update(sha256=admit.sha256_file(path), bytes=path.stat().st_size)
        self.seal_fixture()
        with self.assertRaisesRegex(ValueError, 'actual rows'):
            G.verify_run(self.root)


if __name__ == '__main__':
    unittest.main()

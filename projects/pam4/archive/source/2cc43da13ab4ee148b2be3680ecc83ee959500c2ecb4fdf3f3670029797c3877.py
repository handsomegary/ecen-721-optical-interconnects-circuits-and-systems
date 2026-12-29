"""Synthetic hash/parse/guard tests; no PDK, model, simulator or remote access."""
import copy
import hashlib
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE / 'native'))
import admit
import collect_r5


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fake_fit():
    return {'tap_count': 17, 'tap_offsets_UI': list(range(-8, 9)),
            'decision_latency_UI': 8, 'ridge_lambda': .001,
            'weights_on_normalized_input': [0.] * 8 + [100.] + [0.] * 8,
            'normalization_training_mean_V': 0.,
            'normalization_training_centered_RMS_V': 1., 'bias_in_target_symbol_units': 0.}


def fake_frozen(scripts):
    selections = {}
    for point, lag, scale in [('primary', 1, .1), ('secondary', 3, .075)]:
        three = {'polarity': 1, 'thresholds_V': [-.02, 0., .02],
                 'class_means_strictly_ordered': True}
        selections[point] = {'integer_symbol_lag': lag, 'ADC_fullscale_differential_Vpp': scale,
            'frozen_detectors': {'ADC_fullscale_differential_Vpp': scale,
                'raw_FFE': fake_fit(), 'ADC_FFE': fake_fit(),
                'raw_three_threshold': three, 'ADC_three_threshold': three}}
    return {'protocol': {'variant': 'cml2_late1', 'training_data_seed': 2026101301,
        'validation_data_seed': 2026101302, 'training_noise_seed': 157,
        'training_input_symbols': 1024, 'validation_input_symbols': 2048,
        'phase_UI': .25, 'loss_dB_at_56GHz': 20., 'complete_ADC_verified': False,
        'validation_conditions': [{'kind': 'noiseless', 'noise_seed': None}, {'kind': 'noise', 'noise_seed': 173}]},
        'identity': {'scripts': scripts}, 'selections': selections,
        'training_run': {'noise_seed': 157, 'clock_specification': {
            'primary_clocks': [{} for _ in range(8)], 'secondary_clocks': [{} for _ in range(64)],
            'stop_s': 1e-9}}, 'complete_ADC_verified': False}


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.sources = self.root / 'sources'
        self.models = self.root / 'private'
        self.sources.mkdir()
        self.models.mkdir()
        scripts, auxiliary = {}, {}
        for name in admit.SCRIPT_NAMES + admit.AUXILIARY_NAMES:
            data = ('# synthetic fixture, not original code: ' + name).encode()
            (self.sources / name).write_bytes(data)
            (scripts if name in admit.SCRIPT_NAMES else auxiliary)[name] = digest(data)
        self.frozen = fake_frozen(scripts)
        self.frozen_path = self.root / 'frozen.json'
        self.frozen_path.write_text(json.dumps(self.frozen), encoding='utf-8')
        self.deck_bytes = {}
        self.deck_paths = {}
        for kind in ('noiseless', 'noise'):
            data = ('// synthetic ' + kind + '\ninclude "' + admit.ORIGINAL_MODEL_ROOT + '/dummy.scs"\n').encode()
            path = self.root / (kind + '.scs')
            path.write_bytes(data)
            self.deck_bytes[kind], self.deck_paths[kind] = data, path
        relative = 'models/spectre/synthetic.scs'
        model = self.models / relative
        model.parent.mkdir(parents=True)
        model.write_bytes(b'SYNTHETIC_PRIVATE_SENTINEL_NOT_A_MODEL')
        patches = [mock.patch.object(admit, 'FROZEN_SHA256', admit.sha256_file(self.frozen_path)),
            mock.patch.object(admit, 'DECK_SHA256', {k: digest(v) for k, v in self.deck_bytes.items()}),
            mock.patch.object(admit, 'MODEL_FILES', {relative: {'bytes': model.stat().st_size,
                                                              'sha256': admit.sha256_file(model)}}),
            mock.patch.object(admit, 'AUXILIARY_SHA256', auxiliary)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def build(self):
        return admit.build_admission(self.deck_paths['noiseless'], self.deck_paths['noise'],
                                     self.frozen_path, self.sources, self.models)

    def test_hash_only_admission_and_fresh_recheck(self):
        result = self.build()
        self.assertTrue(result['admission_complete'])
        self.assertEqual(len(result['source_scripts']), 9)
        self.assertNotIn('SYNTHETIC_PRIVATE_SENTINEL', json.dumps(result))
        self.assertEqual(admit.recheck_admission(result), self.frozen)

    def test_rebased_deck_requires_exact_reversible_original(self):
        current_root = str(self.models.resolve()).replace('\\', '/').encode()
        path = self.deck_paths['noise']
        path.write_bytes(self.deck_bytes['noise'].replace(admit.ORIGINAL_MODEL_ROOT.encode(), current_root))
        result = self.build()['source_decks']['noise']
        self.assertEqual(result['model_root_inverse_substitutions'], 1)
        self.assertNotEqual(result['sha256'], result['original_vm_sha256'])
        path.write_bytes(path.read_bytes() + b'// changed hardware\n')
        with self.assertRaisesRegex(ValueError, 'SHA mismatch'):
            self.build()

    def test_original_frozen_hash_rejects_r7_or_any_replacement(self):
        self.frozen_path.write_text('{"r7":true}', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Original r5 frozen'):
            self.build()

    def test_wrong_fullscale_lag_training_and_missing_script_rejected(self):
        for section, key, value in [('protocol', 'training_data_seed', 2026102202),
                                    ('protocol', 'training_input_symbols', 256)]:
            changed = copy.deepcopy(self.frozen)
            changed[section][key] = value
            with self.assertRaises(ValueError):
                admit.validate_frozen(changed)
        for key, value in [('integer_symbol_lag', 2), ('ADC_fullscale_differential_Vpp', .4)]:
            changed = copy.deepcopy(self.frozen)
            changed['selections']['secondary'][key] = value
            with self.assertRaises(ValueError):
                admit.validate_frozen(changed)
        changed = copy.deepcopy(self.frozen)
        changed['identity']['scripts'].pop(admit.SCRIPT_NAMES[0])
        with self.assertRaises(ValueError):
            admit.validate_frozen(changed)

    def test_changed_source_model_or_stale_admission_rejected(self):
        result = self.build()
        (self.sources / admit.SCRIPT_NAMES[0]).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'script mismatch'):
            admit.recheck_admission(result)

    def test_write_new_refuses_overwrite(self):
        path = self.root / 'admission.json'
        admit.write_new_json(path, self.build())
        with self.assertRaises(FileExistsError):
            admit.write_new_json(path, {})


class CollectorGuardTests(unittest.TestCase):
    def test_pure_ast_loader_never_executes_top_level_or_main(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'synthetic.py'
            path.write_text('raise RuntimeError("top-level executed")\n'
                            'def pure(x):\n    return x + 1\n'
                            'def main():\n    raise RuntimeError("main executed")\n', encoding='utf-8')
            result = collect_r5.load_definitions(path, {'pure'}, {})
            self.assertEqual(result.pure(2), 3)
            self.assertFalse(hasattr(result, 'main'))

    def test_tones_wrong_seed_and_nonfinite_delta_rejected(self):
        valid = {'case_id': 'n0', 'kind': 'pam4_noiseless', 'delta_ui': 0., 'noise_seed': None}
        self.assertEqual(collect_r5.validate_case(valid), valid)
        for update in ({'kind': 'tone_dm'}, {'noise_seed': 173}, {'delta_ui': float('nan')},
                       {'validation_data_seed': 2026102202}, {'case_id': '../escape'}):
            with self.assertRaises(ValueError):
                collect_r5.validate_case(dict(valid, **update))

    def test_incomplete_psf_and_size_limit_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'tranResponse.tran'
            path.write_bytes(b'HEADER\nVALUE\n"time" 0\n')
            with self.assertRaisesRegex(ValueError, 'final END'):
                collect_r5.ensure_end(path)
            path.write_bytes(b'HEADER\nVALUE\n"time" 0\nEND\n')
            self.assertEqual(collect_r5.ensure_end(path), path.resolve())
            with mock.patch.object(collect_r5, 'MAX_RAW_BYTES', 3):
                with self.assertRaisesRegex(ValueError, '512 MiB'):
                    collect_r5.ensure_end(path)

    def complete_raw(self):
        values = {'time': [0., 1e-9], 'X_ck0': [0., .9]}
        for bank in range(8):
            values['X_h%dp' % bank] = [0., .01]
            values['X_h%dm' % bank] = [0., -.01]
            for branch in range(8):
                for leg in ('p', 'm'):
                    values['B%d_h%d%s' % (bank, branch, leg)] = [0., .01]
        for node in ('B0_ck0', 'B0_ck7', 'B7_ck7', 'XVs:p', 'VBANK:p', 'VCOMP:p', 'VLOGIC:p'):
            values[node] = [0., 0.]
        return SimpleNamespace(sweep_names=['time'], values=values)

    def test_raw_requires_stop_monotonic_finite_all64_pairs(self):
        raw = self.complete_raw()
        self.assertEqual(len(collect_r5.validate_raw(raw, 1e-9)), 2)
        for broken in ('stop', 'time', 'finite', 'missing'):
            raw = self.complete_raw()
            if broken == 'stop':
                raw.values['time'][-1] = .5e-9
            elif broken == 'time':
                raw.values['time'][-1] = 0.
            elif broken == 'finite':
                raw.values['B7_h7m'][-1] = float('inf')
            else:
                del raw.values['B7_h7m']
            with self.assertRaises(ValueError):
                collect_r5.validate_raw(raw, 1e-9)

    def test_validation_stop_is_from_deck_not_training_clock_spec(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'bench.scs'
            path.write_text('tranResponse tran stop=30n maxstep=200f\n', encoding='utf-8')
            functions = SimpleNamespace(pi=SimpleNamespace(_spectre_number=lambda text: 30e-9))
            self.assertEqual(collect_r5.validation_stop(path, functions), 30e-9)
            path.write_text('tranResponse tran stop=30n\ntranResponse tran stop=11n\n', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'Exactly one'):
                collect_r5.validation_stop(path, functions)

    def short_clip_fixture(self):
        frozen = fake_frozen({name: '0' * 64 for name in admit.SCRIPT_NAMES})
        clocks = [{'first_fall_midpoint_s': 200e-12 + (bank + .25) * collect_r5.UI,
                   'period': 8 * collect_r5.UI} for bank in range(8)]
        frozen['training_run']['clock_specification']['primary_clocks'] = clocks
        metadata = collect_r5.fixed_validation_clip_window(frozen)
        lo, hi = metadata['window_s']
        times = [lo - collect_r5.UI / 2 + index * collect_r5.UI / 8 for index in range(521)]
        raw = SimpleNamespace(sweep_names=['time'], values={
            'time': times, 'X_o_p': [.55] * len(times), 'X_o_m': [.35] * len(times),
            'X_ip': [.12] * len(times), 'X_im': [-.08] * len(times), 'X_ck0': [.9] * len(times)})
        functions = SimpleNamespace(a=SimpleNamespace(interpolate=lambda t, y, x: y[0]))
        return frozen, raw, functions

    def test_fixed_short_waveform_window_and_differential_commonmode(self):
        frozen, raw, functions = self.short_clip_fixture()
        metadata, rows = collect_r5.short_waveform(raw, frozen, functions)
        self.assertTrue(metadata['available'])
        self.assertEqual(metadata['duration_UI'], 64)
        self.assertEqual(metadata['reference_transmitted_symbol_index'], 1152)
        self.assertEqual(metadata['reference_capture_index'], 1153)
        self.assertAlmostEqual(rows[-1][0] - rows[0][0], 64 * collect_r5.UI)
        self.assertAlmostEqual(rows[0][1], .2)
        self.assertAlmostEqual(rows[0][2], .45)
        self.assertAlmostEqual(rows[0][3], .2)
        self.assertEqual(rows[0][4], .9)
        changed = copy.deepcopy(frozen)
        changed['protocol']['validation_noise_seed'] = 999
        self.assertEqual(collect_r5.fixed_validation_clip_window(changed)['window_s'], metadata['window_s'])

    def test_short_waveform_missing_signal_or_insufficient_coverage_never_fabricates(self):
        frozen, raw, functions = self.short_clip_fixture()
        del raw.values['X_o_p']
        metadata, rows = collect_r5.short_waveform(raw, frozen, functions)
        self.assertFalse(metadata['available'])
        self.assertEqual(rows, [])
        self.assertIn('X_o_p', metadata['missing_signals'])
        frozen, raw, functions = self.short_clip_fixture()
        raw.values['time'] = raw.values['time'][:2]
        with self.assertRaisesRegex(ValueError, 'not actually covered'):
            collect_r5.short_waveform(raw, frozen, functions)
        frozen, raw, functions = self.short_clip_fixture()
        raw.values['X_im'][3] = float('nan')
        with self.assertRaisesRegex(ValueError, 'finite complete'):
            collect_r5.short_waveform(raw, frozen, functions)

    def test_new_runner_attestation_binds_input_case_plan_and_exact_raw(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            (run / 'raw').mkdir()
            raw = run / 'raw/tranResponse.tran'
            raw.write_bytes(b'VALUE\nEND\n')
            stat = raw.stat()
            profile = {'staged_deck_sha256': '1' * 64, 'admission_sha256': '2' * 64,
                       'plan_sha256': '3' * 64}
            case = {'case_id': 'synthetic_n0'}
            status = {'format': 'pn_skew_native_run_v1', 'status': 'spectre_completed', 'exit_code': 0,
                'case_id': case['case_id'], 'input_deck_sha256_before': '1' * 64,
                'input_deck_sha256_after': '1' * 64, 'admission_sha256': '2' * 64, 'plan_sha256': '3' * 64,
                'simulator_build': 'synthetic-no-simulator', 'started_utc': '2026-01-01T00:00:00Z',
                'finished_utc': '2026-01-01T00:00:01Z', 'actual_argv': ['spectre', 'bench.scs'],
                'cpus_allocated': 1, 'raw_inventory': [{'path': 'raw/tranResponse.tran',
                    'sha256': admit.sha256_file(raw), 'bytes': stat.st_size, 'mtime_ns': stat.st_mtime_ns,
                    'inode': stat.st_ino, 'device': stat.st_dev}]}
            path = run / 'run_status.json'
            path.write_text(json.dumps(status), encoding='utf-8')
            result, sha = collect_r5.verify_run_status(run, raw, profile, case, admit.sha256_file(raw))
            self.assertEqual(result, status)
            self.assertEqual(sha, admit.sha256_file(path))
            for key, changed in [('input_deck_sha256_after', '4' * 64), ('exit_code', 1),
                                 ('format', 'unbound_old_raw'), ('case_id', 'other_case')]:
                altered = dict(status, **{key: changed})
                path.write_text(json.dumps(altered), encoding='utf-8')
                with self.assertRaises(ValueError):
                    collect_r5.verify_run_status(run, raw, profile, case, admit.sha256_file(raw))
            path.write_text(json.dumps(status), encoding='utf-8')
            raw.write_bytes(b'VALUE\n"time" 1\nEND\n')
            with self.assertRaisesRegex(ValueError, 'inventory mismatch'):
                collect_r5.verify_run_status(run, raw, profile, case, admit.sha256_file(raw))

    def test_original_pure_parser_and_no_refit_evaluation_on_synthetic_data(self):
        source = PACKAGE.parents[1] / 'work/la5_r6_repo_publish_20261106/projects/pam4/reference/source_snapshot'
        if not source.is_dir():
            self.skipTest('Optional public source snapshot unavailable; no private inputs required')
        f = collect_r5.original_functions(source)
        self.assertFalse(hasattr(f.opt, 'select_training_alignment'))
        self.assertFalse(hasattr(f.metrics, 'fit_training'))
        self.assertFalse(hasattr(f.r5, 'run_deck'))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'synthetic.tran'
            path.write_text('HEADER\nTYPE\n"t" FLOAT DOUBLE PROP("units" "s")\n'
                            '"v" FLOAT DOUBLE PROP("units" "V")\nSWEEP\n"time" "t"\n'
                            'TRACE\n"x" "v"\nVALUE\n"time" 0\n"x" .01\n'
                            '"time" 1e-9\n"x" .02\nEND\n', encoding='utf-8')
            parsed = f.a.parse_file(path)
            self.assertEqual(parsed.values['x'], [.01, .02])
            self.assertEqual(parsed.sha256, admit.sha256_file(path))
        frozen = fake_frozen({name: '0' * 64 for name in admit.SCRIPT_NAMES})
        symbols = f.r5.validation_symbols()
        records = {}
        for point, lag in [('primary', 1), ('secondary', 3)]:
            records[point] = [(i + lag, (-3 + 2 * symbol) * .01, (i + 1) * collect_r5.UI,
                               i * collect_r5.UI, i % 8) for i, symbol in enumerate(symbols)]
        f.r5.extract_records = lambda raw, clocks: (records, {'synthetic': True})
        f.r5.power = lambda raw, lo, hi: {'total_measured_VDD_W': 0., 'interval_s': [lo, hi]}
        result, rows = collect_r5.evaluate_records(f, object(), frozen)
        self.assertEqual(len(rows), 4096)
        self.assertEqual(rows[0][2:4], (1152, 1153))
        for point in ('primary', 'secondary'):
            metrics = result['results'][point]['metrics']
            self.assertFalse(metrics['validation_fitting_performed'])
            self.assertEqual(metrics['FFE_validation_output_count'], 2032)
            self.assertEqual(metrics['ideal7bit_ADC_then_FFE']['symbol_errors'], 0)


if __name__ == '__main__':
    unittest.main()

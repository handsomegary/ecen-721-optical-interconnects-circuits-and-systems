"""Local integration checks, using synthetic points and no Spectre or Slurm calls."""

from bisect import bisect_right
import copy
import difflib
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import uuid

import case23_trace as extractor
import replay_fixture as fixture
import sar7_input_history as pilot


def synthetic_trace():
    references = fixture.PHASE_REFERENCES
    knots = [row[0] for row in references]
    points = []
    for offset in extractor.OFFSETS:
        left = references[max(0, bisect_right(knots, offset) - 1)]
        right = references[min(len(references) - 1, bisect_right(knots, offset))]
        progress = (offset - left[0]) / (right[0] - left[0]) if left != right and offset > left[0] else 0
        diff = fixture.LSB * (left[1] + progress * (right[1] - left[1]))
        cm = left[2] if offset == left[0] and left[2] is not None else .835
        points.append(dict(offset_ps=offset, p_V=cm + diff / 2, n_V=cm - diff / 2))
    checks = []
    for offset, expected_diff, expected_cm in references:
        point = points[int((offset + 10) * 4)]
        checks.append(dict(offset_ps=offset, expected_diff_lsb=expected_diff, expected_cm_V=expected_cm,
            measured_diff_lsb=(point['p_V'] - point['n_V']) / fixture.LSB,
            measured_cm_V=(point['p_V'] + point['n_V']) / 2, **{'pass': True}))
    return dict(schema=extractor.SCHEMA, source=extractor.source_receipt(), timing=extractor.timing_record(),
                points=points, phase_checks=checks, units=dict(offset='ps', voltage='V'),
                proof=dict(psf_parse_count=1, source_unchanged=True, selected_nodes=extractor.SELECTED))


class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source, _ = pilot.parent.build(pilot.parent.case_record())
        cls.trace = synthetic_trace()
        cls.bench, cls.trials, cls.counts = fixture.input_patch(cls.source, cls.trace, pilot.native.PERIOD)

    def test_only_expected_port_save_and_stimulus_diff(self):
        original = self.source.decode('ascii').splitlines()
        changed = self.bench.decode('ascii').splitlines()
        difference = list(difflib.ndiff(original, changed))
        removed = [line[2:] for line in difference if line.startswith('- ')]
        added = [line[2:] for line in difference if line.startswith('+ ')]
        self.assertEqual(len(removed), 2)
        self.assertIn('XCMP1 (sensep sensen vdd vdd clk1 q1p q1n) SAR_CMP', removed)
        self.assertIn('XCMP1 (diag_p diag_n vdd vdd clk1 q1p q1n) SAR_CMP', added)
        self.assertEqual(sum(line.startswith('V_DIAG_') for line in added), 2)
        self.assertTrue(any(line.startswith('save ') and line.endswith(' diag_p diag_n') for line in added))
        self.assertTrue(all(line.startswith(('V_DIAG_', 'XCMP1 ', 'save ', '  ')) for line in added))
        self.assertLess(max(len(line) for line in added), 1024)

    def test_held_and_mirror_share_common_mode_and_original_onset(self):
        _, _, dynamic, held, mirror, mirrored_hold = self.trials[1::2]
        for offset in (-10, -2, 0, 5, 15, 30, 44, 46):
            index = int((offset + 10) * 4) + 1
            pairs = [row['points'][index][1:] for row in (dynamic, held, mirror, mirrored_hold)]
            self.assertTrue(all(abs(sum(pair) - sum(pairs[0])) < 1e-12 for pair in pairs))
            self.assertEqual(pairs[0], list(reversed(pairs[2])))
            self.assertEqual(pairs[1], list(reversed(pairs[3])))
            if offset <= 0:
                self.assertEqual(pairs[0], pairs[1])
            else:
                self.assertAlmostEqual(pairs[1][0] - pairs[1][1], held['onset_differential_V'], places=12)
        self.assertTrue(all(abs((row['read_s'] - row['compare_s']) - 44e-12) < 1e-22 for row in self.trials))

    def test_tampered_phase_point_and_source_cannot_pass(self):
        altered = copy.deepcopy(self.trace)
        altered['points'][40]['p_V'] += 1e-4
        with self.assertRaises(ValueError):
            fixture.validate_trace(altered, pilot.native.PERIOD)
        altered = copy.deepcopy(self.trace)
        altered['source']['raw_sha256'] = '0' * 64
        with self.assertRaises(ValueError):
            fixture.validate_trace(altered, pilot.native.PERIOD)

    def test_manifest_and_exact_approval_bind_runtime_trace(self):
        pilot.verify_package()
        root = pilot.ROOT / ('pam4_sar7_input_history_test_' + uuid.uuid4().hex)
        root.mkdir()
        path = root / pilot.TRACE_NAME
        trace_bytes = (json.dumps(self.trace, allow_nan=False) + '\n').encode('utf-8')
        try:
            path.write_bytes(trace_bytes)
            with patch.dict('os.environ', {pilot.TRACE_ENV: str(path)}):
                case = pilot.case_record()
                bench, meta = pilot.build(case)
                self.assertEqual(hashlib.sha256(bench).hexdigest(), meta['portable_sha256'])
                self.assertEqual(bench, self.bench)
                approval = pilot.approval_record(root, meta, True)
                self.assertEqual(approval['input_trace_sha256'], hashlib.sha256(trace_bytes).hexdigest())
                different = copy.deepcopy(self.trace)
                different['points'][12]['p_V'] += 1e-7  # A non-pinned knot changes both bindings.
                path.write_text(json.dumps(different), encoding='utf-8')
                _, changed = pilot.build(case)
                self.assertNotEqual(pilot.approval_record(root, changed, True), approval)
        finally:
            path.unlink(missing_ok=True)
            root.rmdir()

    def test_success_requires_dynamic_reproduction_and_valid_controls(self):
        values = {node: [] for node in pilot.SELECTED}
        for trial in self.trials:
            mode, expect = trial['mode'], trial['expected_onset_polarity']
            compare = trial['compare_s']
            for instant, p, n in trial['points']:
                offset = (instant - compare) / fixture.PS
                q = [0., 0.]
                if offset >= 39:
                    if mode == 'dynamic':
                        q = list(fixture.ORIGINAL_READ_PAIR)
                    elif mode == 'dynamic_mirror':
                        q = list(reversed(fixture.ORIGINAL_READ_PAIR))
                    else:
                        q = [.89, .01] if expect else [.01, .89]
                for name, value in zip(('time','diag_p','diag_n','clk1','q1p','q1n','XCMP1.x','XCMP1.y'),
                                       (instant,p,n,0 if offset < 0 else .9,*q,.89,.89)):
                    values[name].append(value)
        result = fixture.characterize(values, self.trials, pilot.score)
        self.assertTrue(result['controls']['valid'])
        self.assertTrue(result['onset_held_separation'])
        self.assertTrue(result['mirror_corroborated'])
        altered = copy.deepcopy(values)
        trial = self.trials[5]
        for i, t in enumerate(altered['time']):
            if trial['compare_s'] + 42e-12 <= t <= trial['release_s']:
                altered['q1p'][i], altered['q1n'][i] = .01, .89
        result = fixture.characterize(altered, self.trials, pilot.score)
        self.assertFalse(result['onset_held_separation'])
        self.assertFalse(result['replay']['original_missing_reproduced'])


if __name__ == '__main__':
    unittest.main()

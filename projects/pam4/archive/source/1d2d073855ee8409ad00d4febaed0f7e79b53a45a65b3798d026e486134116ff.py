"""Check each sampler-balance input against its independent balanced circuit."""
from hashlib import sha256
from itertools import product
import re
import unittest

import skew_design as design


class SamplerBalanceTests(unittest.TestCase):
    def test_matched_grid_and_mirror_coordinates(self):
        self.assertEqual(design.case_ids(), tuple(range(216)))
        seen = {'A': set(), 'B': set()}
        for i in range(108):
            ctrl = design.grid1_design().case_spec(i)
            a, b = (design.case_spec(j) for j in (i, i + 108))
            self.assertEqual(a['mirror_case_index'], i + 108)
            self.assertEqual(b['mirror_case_index'], i)
            self.assertEqual((a['primary_nmos_parallel'], a['primary_pmos_parallel']),
                             (b['primary_pmos_parallel'], b['primary_nmos_parallel']))
            self.assertEqual(a['primary_nmos_parallel'] - a['primary_pmos_parallel'], 1)
            for c in (a, b):
                self.assertEqual(c['balanced_control_index'], i)
                self.assertEqual(c['balanced_hardware_group'], ctrl['hardware_group'])
                self.assertEqual(c['balanced_tg_parallel'], ctrl['primary_tg_parallel'])
                self.assertEqual(c['stage'], 'A' if c['index'] < 108 else 'B')
                for k in ('stimulus','source_ohm','degeneration_ohm','load_per_cell_ohm',
                          'parallel_cells','hold_fF','diagnostic_only'):
                    self.assertEqual(c[k], ctrl[k])
                self.assertEqual(c['stimulus'], ('plateau','alternate','multilevel')[i % 3])
                self.assertEqual(c['group_index'], c['index'] // 3)
                self.assertTrue(c['hardware_group'].endswith(f"_C{c['hold_fF']:g}".replace('.', 'p')))
                seen[c['stage']].add((c['degeneration_ohm'],c['parallel_cells'],c['hold_fF'],
                                      c['primary_nmos_parallel'],c['primary_pmos_parallel']))
        for stage, ratios in (('A',((2,1),(3,2))), ('B',((1,2),(2,3)))):
            self.assertEqual(seen[stage], {(*combo, *ratio) for combo in product(
                (125,250), (3,4,6), (2.5,5,7.5)) for ratio in ratios})
        for invalid in (True, 4., -1, 216):
            with self.assertRaises(ValueError):
                design.case_spec(invalid)

    def test_all_inputs_change_only_16_expected_replicas_from_shared_control(self):
        previous = design.prior_input_hashes()
        self.assertEqual(len(previous),303)
        pins = set()
        for i in range(108):
            base, original = design.grid1_design().build(i)
            control_sha = sha256(base).hexdigest()
            self.assertIn(control_sha,previous)
            source_lines = base.splitlines(keepends=True)
            replicas = original['diagnostic']['case']['primary_tg_parallel']
            for j, kind in ((i,'P'),(i+108,'N')):
                with self.subTest(case=j):
                    names = {f'MTI1{kind}{bank}{side}_hold{replicas}'.encode('ascii')
                             for bank in range(8) for side in 'pn'}
                    remaining = []
                    removed = []
                    for line in source_lines:
                        name = line.split(b' ',1)[0]
                        if name in names:
                            removed.append(name)
                        else:
                            remaining.append(line)
                    self.assertEqual(len(removed),16)
                    self.assertEqual(set(removed),names)
                    deck, meta = design.build(j)
                    self.assertTrue(deck == b''.join(remaining), 'Physical change outside 16 intended devices')
                    self.assertEqual(len(re.findall(rb'^XTIproxy\d+[pn] ',deck,re.M)),126)
                    self.assertEqual(meta['wave'],original['wave'])
                    params = meta['diagnostic']
                    self.assertEqual(params['case'],design.case_spec(j))
                    self.assertEqual(params['balanced_control_sha256'],control_sha)
                    self.assertEqual({k:v for k,v in params.items() if k not in ('case','balanced_control_sha256')},
                                     {k:v for k,v in original['diagnostic'].items() if k != 'case'})
                    checksum = sha256(deck).hexdigest()
                    self.assertEqual(meta['portable_sha256'], checksum)
                    pins.add(checksum)
        self.assertEqual(len(pins),216)
        self.assertFalse(pins & previous)

    def test_independent_metadata_and_incomplete_sampler(self):
        base, meta = design.build(0)
        meta['diagnostic']['cml'].clear()
        meta['wave']['saved_signals'].clear()
        again, fresh = design.build(0)
        self.assertTrue(base == again)
        self.assertEqual(fresh['diagnostic']['cml']['pairs_per_bank'], 3)
        self.assertTrue(fresh['wave']['saved_signals'])
        with self.assertRaisesRegex(ValueError,'Incomplete primary sampler'):
            design._remove_one_replica(b'', 'N', 2)
        with self.assertRaisesRegex(ValueError,'differs'):
            design._remove_one_replica(b'MTI1P0p pins\nMTI1P0p_hold2 changed\n', 'P', 2)


if __name__ == '__main__':
    unittest.main()


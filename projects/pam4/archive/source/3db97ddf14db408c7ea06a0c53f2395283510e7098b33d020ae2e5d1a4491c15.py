"""Physical design and fixed-protocol checks on all seven real case builds."""

from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
import os
from pathlib import Path
import sys
import unittest

import builder


HERE = Path(__file__).resolve().parent
PILOT = Path(os.environ.get('PAM4_SAR7_NEAR_PACKAGE',
             HERE.parent / 'PAM4_SAR7_NEAR_PASS_FULL_TT_20261121')).resolve()


class PhysicalTransferTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(PILOT))
        try:
            import near_campaign
        finally:
            sys.path.pop(0)
        if Path(near_campaign.__file__).resolve().parent != PILOT:
            raise ValueError('Invalid source for test fixture')
        campaign, _, parents = near_campaign.dependencies()
        cls.original, cls.meta = campaign.variants.build(*parents['full'], 0, full=True)
        cls.cases = {i: builder.build(cls.original, cls.meta, i) for i in builder.case_ids()}

    def rows(self, idx):
        return self.cases[idx][0].decode('ascii').splitlines()

    def test_control_and_protocol_are_identical_for_all_cases(self):
        self.assertEqual(self.cases[0][0], self.original)
        self.assertEqual(len({b for b, _ in self.cases.values()}), 7)
        for i, (bench, meta) in self.cases.items():
            self.assertEqual(meta['wave'], self.meta['wave'])
            self.assertIsNot(meta['wave'], self.meta['wave'])
            self.assertEqual(meta['portable_sha256'], sha256(bench).hexdigest())
            self.assertEqual(meta['diagnostic']['case'], builder.CASES[i])
            self.assertEqual(meta['diagnostic']['base_full_sha256'], builder.CONTROL_SHA)
        self.assertNotIn('diagnostic', self.meta)

    def test_sense_resistors_mirror_and_only_these_two_rows_change(self):
        original = self.rows(0)
        for idx, p, n in ((1, '498.5', '501.5'), (2, '501.5', '498.5')):
            changed = [b for a, b in zip(original, self.rows(idx), strict=True) if a != b]
            self.assertEqual([(r.split()[0], r.split('r=')[-1]) for r in changed],
                             [('RSENSE_P', p), ('RSENSE_N', n)])
            self.assertEqual(Decimal(p) + Decimal(n), Decimal('1000'))

    def test_reference_span_and_center_are_exact_external_stimulus_is_identical(self):
        original = self.rows(0)
        for idx, scale in ((3, Decimal('.99')), (4, Decimal('1.01'))):
            changed = [b for a, b in zip(original, self.rows(idx), strict=True) if a != b]
            self.assertEqual([r.split()[0] for r in changed], ['V_RHI', 'V_RLO'])
            hi, lo = [Decimal(r.split('dc=')[-1]) for r in changed]
            self.assertEqual((hi + lo)/2, Decimal('.45'))
            self.assertEqual(hi - lo, (builder.REFERENCE_HIGH - builder.REFERENCE_LOW) * scale)
            self.assertEqual(float(hi-lo), self.cases[idx][1]['diagnostic']['actual_reference_span_V'])

    def test_clone_contains_one_mirrored_cap_and_original_other_cells_survive_byte_for_byte(self):
        original = self.rows(0)
        for idx, node in ((5,'p'), (6,'q')):
            rows = self.rows(idx)
            a = rows.index('subckt SAR_CMP_B0_DRAIN_TRIM (inp inn avdd bvdd clk bx by)')
            b = rows.index('ends SAR_CMP_B0_DRAIN_TRIM')
            i = original.index('subckt SAR_CMP (inp inn avdd bvdd clk bx by)')
            j = original.index('ends SAR_CMP')
            self.assertEqual(rows[a+1:b-1], original[i+1:j])
            self.assertEqual(rows[b-1], f'CDIAG_DRAIN ({node} 0) capacitor c=5e-17')
            recovered = [row.replace('SAR_CMP_B0_DRAIN_TRIM','SAR_CMP')
                         for row in rows[:a] + rows[b+1:]]
            self.assertEqual(recovered, original)
            attached = [r for r in rows if r.startswith('XCMP') and r.endswith('SAR_CMP_B0_DRAIN_TRIM')]
            self.assertEqual(len(attached), 1)
            self.assertTrue(attached[0].startswith('XCMP0 '))
        normal = [r for r in self.rows(5) if not r.startswith('CDIAG_DRAIN')]
        self.assertEqual(normal, [r for r in self.rows(6) if not r.startswith('CDIAG_DRAIN')])

    def test_invalid_indices_base_and_expected_history_are_rejected(self):
        for idx in (-1, True, 7):
            with self.assertRaises(ValueError):
                builder.build(self.original, self.meta, idx)
        with self.assertRaises(ValueError):
            builder.build(self.original + b'\n', self.meta, 1)
        modified = deepcopy(self.meta)
        modified['wave']['conversions'][10]['expected_code'] = 127
        with self.assertRaises(ValueError):
            builder.build(self.original, modified, 6)


if __name__ == '__main__':
    unittest.main()

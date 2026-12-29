"""Regress the frozen-parent build and submission boundary without remote calls."""

from datetime import datetime, timezone
import hashlib
import re
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import sar7_ref_ready as pilot


class PackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source, cls.old = pilot.parent.build(pilot.parent.case_record())
        cls.bench, cls.meta = pilot.build(pilot.case_record())

    def test_local_decoder_build_can_be_reversed_to_the_frozen_parent(self):
        source = self.source.decode('ascii').splitlines()
        new = self.bench.decode('ascii').splitlines()
        invert = {new: old for old, new in pilot.patch.decoder_replacements().items()}
        self.assertEqual(len(invert), 16)
        self.assertTrue(all(new.count(row) == 1 for row in invert))
        arms = [line for line in new if line.startswith('XREFARMB')]
        self.assertEqual(arms, [f'XREFARMB{bit} (trial{bit} clk{bit} armb{bit} vdd) SAR_NOR' for bit in (2, 1)])
        old_save = next(row for row in source if row.startswith('save '))
        old_tran = next(row for row in source if row.startswith('tranResponse '))
        self.assertEqual([invert.get(row, row) if not row.startswith(('save ', 'tranResponse '))
                          else (old_save if row.startswith('save ') else old_tran)
                          for row in new if row not in arms], source)
        new_tran = next(row for row in new if row.startswith('tranResponse '))
        self.assertEqual(re.sub(r'\bstop=\S+', '', new_tran), re.sub(r'\bstop=\S+', '', old_tran))
        stop = float(re.search(r'\bstop=(\S+)', new_tran)[1])
        self.assertAlmostEqual(stop, self.meta['wave']['stop_s'], places=21)
        self.assertEqual(float(re.search(r'\bstrobeperiod=(\S+)', new_tran)[1]), self.meta['wave']['strobe_s'])
        self.assertEqual(hashlib.sha256(self.bench).hexdigest(), self.meta['portable_sha256'])

    def test_clock_and_sample_history_preserved_through_tenth_frame(self):
        wave = self.meta['wave']
        self.assertEqual(wave['conversions'], self.old['wave']['conversions'][:10])
        self.assertEqual([row['expected_code'] for row in wave['conversions']],
                         [64, 0, 127, 31, 96, 63, 65, 85, 42, 1])
        self.assertLess(wave['conversions'][-1]['end_s'], wave['stop_s'])
        self.assertLess(wave['stop_s'], self.old['wave']['conversions'][10]['sample_s'])
        self.assertEqual(wave['strobe_s'], self.old['wave']['strobe_s'])
        self.assertTrue(pilot.metrics.required_nodes() <= {'time', *wave['saved_signals']})
        self.assertFalse(self.meta['full_adc_screen_applicable'])
        with self.assertRaises(ValueError):
            pilot.patch.apply_patch(self.bench, self.old['wave']['stop_s'], wave['stop_s'], [])

    def test_approval_binds_build_and_manifest_without_remote_execution(self):
        case, meta = pilot.verify()
        self.assertEqual(case, pilot.case_record())
        self.assertEqual(meta, self.meta)
        root = Path('/isolated/pam4_sar7_ref_ready_fixture')
        template = pilot.approval_record(root, meta, False)
        self.assertEqual(pilot.approval_record(root, meta, True), dict(template, approved=True))
        self.assertEqual(template['authorized_run_root'], str(root))
        self.assertEqual(template['deck_sha256_by_case'], {pilot.CASE_ID: meta['portable_sha256']})
        self.assertEqual(template['design_source_sha256'], pilot.common.sha(pilot.MANIFEST))

    def test_only_fresh_actual_slurm_job_matches_authorization(self):
        epoch = int(pilot.START.timestamp())
        now = datetime.fromtimestamp(epoch + 90, timezone.utc)

        def result(job_id, submit):
            def runner(argv, **kwargs):
                self.assertEqual(argv, ['scontrol', '--oneliner', 'show', 'job', '123'])
                self.assertEqual(kwargs['env']['SLURM_TIME_FORMAT'], '%s')
                return SimpleNamespace(stdout=f'JobId={job_id} SubmitTime={submit}\n')
            return runner

        with patch.dict('os.environ', {'SLURM_JOB_ID': '123'}):
            proof = pilot.submission_receipt(now, result(123, epoch))
            self.assertEqual(proof['authorization_source_sha256'], pilot.AUTH_SOURCE_SHA)
            for job_id, stamp in [(124, epoch), (123, epoch - 1), (123, epoch + 91)]:
                with self.subTest(job_id=job_id, stamp=stamp), self.assertRaises(ValueError):
                    pilot.submission_receipt(now, result(job_id, stamp))


if __name__ == '__main__':
    unittest.main()

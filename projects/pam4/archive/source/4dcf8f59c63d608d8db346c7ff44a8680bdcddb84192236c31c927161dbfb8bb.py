"""Check physical patch scope, output interface and Slurm authorization locally."""

from datetime import datetime, timezone
import hashlib
from pathlib import Path
import re
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import sar7_b1_rawdrive as pilot


class PackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source, cls.old = pilot.parent.build(pilot.parent.case_record())
        cls.bench, cls.meta = pilot.build(pilot.case_record())

    def test_removing_only_local_changes_recovers_exact_case21(self):
        old = self.source.decode('ascii').splitlines()
        new = self.bench.decode('ascii').splitlines()
        cell = pilot.patch.CELL
        a = next(i for i, row in enumerate(new) if row.startswith('subckt ' + cell + ' '))
        b = new.index('ends ' + cell, a)
        self.assertTrue(new[a-1] == new[b+1] == '')
        del new[a-1:b+2]
        old_cmp, old_save, old_tran = [next(row for row in old if row.startswith(prefix))
                                      for prefix in ('XCMP1 ', 'save ', 'tranResponse ')]
        inverse = [('XCMP1 ', old_cmp), ('save ', old_save), ('tranResponse ', old_tran)]
        reverted = [next((v for prefix, v in inverse if row.startswith(prefix)), row)
                    for row in new]
        self.assertEqual(hashlib.sha256(('\n'.join(reverted)+'\n').encode()).hexdigest(), pilot.PARENT_DECK_SHA)
        self.assertEqual(hashlib.sha256(self.bench).hexdigest(), self.meta['portable_sha256'])
        self.assertEqual(self.meta['patch_counts']['comparator_instances_replaced'], 1)

    def test_scaled_output_is_exactly_four_same_port_cdf_replicas(self):
        source = self.source.decode('ascii').splitlines()
        rows = self.bench.decode('ascii').splitlines()
        cell = pilot.patch.CELL
        first = source.index('subckt SAR_CMP (inp inn avdd bvdd clk bx by)')
        original = source[first + 1:source.index('ends SAR_CMP', first)]
        added = rows.index('subckt ' + cell + ' (inp inn avdd bvdd clk bx by)')
        body = rows[added + 1:rows.index('ends ' + cell, added)]
        self.assertTrue(body[:len(original)] == original)
        originals = {r.split()[0]: r.split(' ', 1)[1] for r in original if r}
        suffix = body[len(original):]
        outputs = {'BNbx', 'BPbx', 'BNby', 'BPby'}
        self.assertEqual({r.split()[0] for r in suffix}, {n + '_RAW2' for n in outputs})
        self.assertEqual(len(suffix), 4)
        self.assertTrue(all(row.split(' ', 1)[1] == originals[row.split()[0][:-5]] for row in suffix))

    def test_original_pulses_and_all_first_ten_read_times(self):
        source = self.source.decode('ascii').splitlines()
        rows = self.bench.decode('ascii').splitlines()
        self.assertTrue([x for x in source if ' type=pulse ' in x] == [x for x in rows if ' type=pulse ' in x])
        wave = self.meta['wave']
        self.assertEqual(wave['conversions'], self.old['wave']['conversions'][:10])
        self.assertLess(wave['conversions'][-1]['end_s'], wave['stop_s'])
        self.assertLess(wave['stop_s'], self.old['wave']['conversions'][10]['sample_s'])
        self.assertTrue(pilot.metrics.required_nodes() <= {'time', *wave['saved_signals']})
        self.assertFalse(self.meta['full_adc_screen_applicable'])

    def test_approval_verifies_manifest_parent_and_model_free_portable_hash(self):
        case, meta = pilot.verify()
        self.assertEqual(case, pilot.case_record())
        self.assertEqual(meta, self.meta)
        root = Path('/isolated/pam4_sar7_b1_rawdrive_fixture')
        template = pilot.approval_record(root, meta, False)
        self.assertEqual(pilot.approval_record(root, meta, True), dict(template, approved=True))
        self.assertEqual(template['deck_sha256_by_case'], {pilot.CASE_ID:meta['portable_sha256']})
        self.assertEqual(template['design_source_sha256'], pilot.common.sha(pilot.MANIFEST))

    def test_submission_rejects_prior_wrong_or_future_job(self):
        epoch = int(pilot.START.timestamp())
        now = datetime.fromtimestamp(epoch + 90, timezone.utc)

        def result(job_id, submit):
            def runner(argv, **kwargs):
                self.assertEqual(argv, ['scontrol','--oneliner','show','job','123'])
                self.assertEqual(kwargs['env']['SLURM_TIME_FORMAT'], '%s')
                return SimpleNamespace(stdout=f'JobId={job_id} SubmitTime={submit}\n')
            return runner

        with patch.dict('os.environ', {'SLURM_JOB_ID':'123'}):
            proof = pilot.submission_receipt(now, result(123, epoch))
            self.assertEqual(proof['authorization_source_sha256'], pilot.AUTH_SOURCE_SHA)
            for job_id, stamp in [(124, epoch), (123, epoch-1), (123, epoch+91)]:
                with self.subTest(job_id=job_id, stamp=stamp), self.assertRaises(ValueError):
                    pilot.submission_receipt(now, result(job_id, stamp))


if __name__ == '__main__':
    unittest.main()

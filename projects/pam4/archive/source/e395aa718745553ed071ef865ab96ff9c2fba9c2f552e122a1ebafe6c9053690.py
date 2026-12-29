"""Check physical patch scope, output interface and Slurm authorization locally."""

from datetime import datetime, timezone
import hashlib
from pathlib import Path
import re
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import sar7_b1_dbltail as pilot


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
        pulses = ('V_clk1_pre ', 'V_clk1_regenb ')
        self.assertEqual(sum(row.startswith(pulses) for row in new), 2)
        inverse = [('XCMP1 ', old_cmp), ('save ', old_save), ('tranResponse ', old_tran)]
        reverted = [next((v for prefix, v in inverse if row.startswith(prefix)), row)
                    for row in new if not row.startswith(pulses)]
        self.assertEqual(hashlib.sha256(('\n'.join(reverted)+'\n').encode()).hexdigest(), pilot.PARENT_DECK_SHA)
        self.assertEqual(hashlib.sha256(self.bench).hexdigest(), self.meta['portable_sha256'])
        self.assertEqual(self.meta['patch_counts']['comparator_instances_replaced'], 1)

    def test_body_keeps_old_output_and_signed_latch_coupling(self):
        lines = self.bench.decode('ascii').splitlines()
        cell = pilot.patch.CELL
        a = next(i for i, row in enumerate(lines) if row.startswith('subckt ' + cell + ' '))
        b = lines.index('ends ' + cell)
        rows = lines[a+1:b]
        original, _ = pilot.patch._original_cell(self.source.decode('ascii').splitlines())
        self.assertTrue(all(original[n] in rows for n in ('BNbx', 'BPbx', 'BNby', 'BPby', 'CBX', 'CBY')))
        self.assertTrue(any(row.startswith('MIP (di_p inp pre_tail 0)') for row in rows))
        self.assertTrue(any(row.startswith('MIN (di_n inn pre_tail 0)') for row in rows))
        self.assertTrue(any(row.startswith('MCLAMP_P (lat_p di_p 0 0)') for row in rows))
        self.assertTrue(any(row.startswith('MCLAMP_N (lat_n di_n 0 0)') for row in rows))
        self.assertTrue(all(row in rows for row in ('XFIRST_P (lat_p x bvdd) SAR_INV', 'XFIRST_N (lat_n y bvdd) SAR_INV')))
        self.assertEqual(sum(' (lat_supply clk_regenb avdd avdd) ' in row for row in rows), 4)

    def test_exact_new_clock_enable_and_original_read_budget(self):
        lines = self.bench.decode('ascii').splitlines()
        for name, start, polarity in [('clk1_pre', 459.5, (0, .9)), ('clk1_regenb', 465.5, (.9, 0))]:
            row = next(r for r in lines if r.startswith(f'V_{name} '))
            fields = {k:float(v) for k,v in re.findall(r'(val0|val1|delay|rise|fall|width|period)=([.0-9e-]+)', row)}
            self.assertEqual((fields['val0'], fields['val1']), polarity)
            self.assertAlmostEqual((fields['delay']+fields['rise']/2)*1e12, start, places=9)
            self.assertAlmostEqual((fields['delay']+fields['rise']+fields['width']+fields['fall']/2)*1e12, 568, places=9)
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
        root = Path('/isolated/pam4_sar7_b1_dbltail_fixture')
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

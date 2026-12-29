"""Check the two physical changes, their common baseline, and scheduling binding."""

from datetime import datetime, timezone
import hashlib
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import sar7_b1_parallel as pilot


class PacketTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source, cls.parent = pilot.parent.build(pilot.parent.case_record())
        cls.builds = {v: pilot.build(pilot.case_record(v)) for v in pilot.VARIANTS}

    def test_exact_scope_of_each_variant_with_original_read_clocks(self):
        original = self.source.decode('ascii').splitlines()
        cmp, saves, tran = [next(row for row in original if row.startswith(prefix))
                            for prefix in ('XCMP1 ', 'save ', 'tranResponse ')]
        for key, (bench, meta) in self.builds.items():
            with self.subTest(variant=key):
                rows = bench.decode('ascii').splitlines()
                cell = pilot.PATCHES[key].CELL
                first = next(i for i, row in enumerate(rows) if row.startswith('subckt ' + cell + ' '))
                last = rows.index('ends ' + cell, first)
                if key == 'raw_isolation':
                    self.assertEqual(rows[first-1], '')
                    self.assertEqual(rows[last+1], '')
                    del rows[first-1:last+2]
                else:
                    self.assertEqual(rows[first-1], 'ends SAR_CMP')
                    del rows[first:last+1]
                assists = [x for x in rows if x.startswith('V_clk1_boost ')]
                self.assertEqual(len(assists), int(key == 'tail_assist'))
                inverse = [('XCMP1 ', cmp), ('save ', saves), ('tranResponse ', tran)]
                reverted = [next((value for prefix,value in inverse if row.startswith(prefix)), row)
                            for row in rows if not row.startswith('V_clk1_boost ')]
                self.assertEqual(hashlib.sha256(('\n'.join(reverted) + '\n').encode()).hexdigest(), pilot.PARENT_DECK_SHA)
                wave = meta['wave']
                self.assertEqual(wave['conversions'], self.parent['wave']['conversions'][:10])
                self.assertEqual(wave['strobe_s'], self.parent['wave']['strobe_s'])
                self.assertTrue(pilot.PATCHES[key].EXTRA_SIGNALS <= set(wave['saved_signals']))
                self.assertTrue(set(pilot.score.required_traces(wave)) <= pilot.metrics.required_nodes())

    def test_variant_approval_cannot_be_reused_for_other_variant(self):
        root = Path('/frozen/pam4_sar7_b1_parallel_fixture')
        records = []
        for key in pilot.VARIANTS:
            case, meta = pilot.verify_case(key)
            self.assertEqual(meta, self.builds[key][1])
            template = pilot.approval_record(root, key, meta, False)
            self.assertEqual(pilot.approval_record(root, key, meta, True), dict(template, approved=True))
            self.assertEqual(template['case_ids'], [case['case_id']])
            self.assertEqual(template['deck_sha256_by_case'], {case['case_id']:meta['portable_sha256']})
            records.append(template)
        self.assertNotEqual(records[0], records[1])
        self.assertNotEqual(*[m['portable_sha256'] for _,m in self.builds.values()])

    def test_added_variant_signals_cannot_be_missing_in_passing_report(self):
        for key in pilot.VARIANTS:
            with self.subTest(variant=key):
                wave = self.builds[key][1]['wave']
                time = [i * wave['strobe_s'] for i in range(22858)]
                signals = pilot.PATCHES[key].EXTRA_SIGNALS
                values = dict(time=time, **{name:[0.] * len(time) for name in signals})
                report = {'gate': {'checks': {}, 'local_fixture_pass': True, 'failed_checks': []}}
                pilot.add_variant_diagnostics(report, values, wave, key)
                self.assertFalse(report['gate']['local_fixture_pass'])
                self.assertEqual(len(report['variant_node_diagnostics']), 10)

    def test_submit_epoch_tracks_parallel_grant(self):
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
                with self.assertRaises(ValueError):
                    pilot.submission_receipt(now, result(job_id, stamp))


if __name__ == '__main__':
    unittest.main()

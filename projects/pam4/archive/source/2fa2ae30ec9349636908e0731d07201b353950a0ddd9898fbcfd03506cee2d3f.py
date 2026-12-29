"""Offline regression for the shared runner's result/evidence boundaries."""
import json
from pathlib import Path
import tempfile
import unittest

import olympus_common as common
import run_case


class TestClassicEvidence(unittest.TestCase):
    def test_accepts_only_documented_thread_evidence(self):
        end = 'spectre completes with 0 errors, 0 warnings.\n'
        self.assertIsNone(common.classic_log(end)['explicit_effective_threads'])
        one = 'Multithreading Enabled: 1 thread in the system with 1 available processors.\n'
        self.assertEqual(common.classic_log(one+end)['explicit_effective_threads'],1)
        with self.assertRaisesRegex(ValueError,'thread count'):
            common.classic_log(one.replace('1 thread','4 threads')+end)

    def test_mode_or_failed_solver_blocks_collect(self):
        for text in ('Fast APS Enabled.\nspectre completes with 0 errors.',
                     'APS Enabled.\nspectre completes with 0 errors.',
                     'spectre completes with 1 errors.'):
            with self.assertRaises(ValueError):
                common.classic_log(text)

    def test_case_paths_are_leaf_names(self):
        self.assertEqual(run_case.case_name('quiet_delta_p125'),'quiet_delta_p125')
        for value in ('..','../foreign','foo/bar','C:\\bad'):
            with self.assertRaises(ValueError):
                run_case.case_name(value)

    def test_cross_case_measurement_and_raw_output_keeper_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'bench.scs').write_bytes(b'bench\n')
            digest = common.sha(root/'bench.scs')
            common.write_new(root/'run_status.json',{'input_deck_sha256_after':digest})
            self.assertEqual(run_case.verify_compact(root,{'measurement_complete':True,'input_deck_sha256':digest}),[])
            with self.assertRaisesRegex(ValueError,'binding'):
                run_case.verify_compact(root,{'measurement_complete':True,'input_deck_sha256':'0'*64})
            with self.assertRaisesRegex(ValueError,'Unsafe'):
                run_case.verify_compact(root,{'measurement_complete':True,'input_deck_sha256':digest,
                                             'compact_outputs':{'raw/transfer':digest}})


if __name__=='__main__':
    unittest.main()

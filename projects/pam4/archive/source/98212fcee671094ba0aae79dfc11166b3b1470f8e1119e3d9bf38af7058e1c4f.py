"""Regression tests for exact capture reuse, disjointness and receipt evidence."""

from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch
import uuid

import near_pool as pool


old = pool.dependencies()
import test_near_selection as fixture


@contextmanager
def sample_capture():
    parent = Path(__file__).resolve().parent
    work = parent/('.pool-test-' + uuid.uuid4().hex)
    work.mkdir()
    try:
        home = work/'home'
        root = home/'ecen720_28nm'/'runs'/old.SOURCE_ROOT_BASENAME
        root.mkdir(parents=True)
        campaign = fixture.fake_campaign()
        fixture.write_json(root/'approval.json', dict(approved=True))
        for index in range(9):
            fixture.make_candidate(root, index, campaign)
        with patch.object(Path, 'home', return_value=home), patch.object(old, '_campaign',
                  return_value=(campaign, {'local': (None, None)})):
            pilot = work/'pilot'
            prior = old.export_source(root, pilot, work/'campaign', limit=5)
            with patch.object(pool, 'ELIGIBLE_COUNT', 9), patch.object(pool, 'PILOT_IDS', tuple(prior['selected_ids'])), \
                    patch.object(pool, 'PILOT_SELECTION_SHA', old.sha_file(pilot/'SHA256SUMS.txt')):
                yield work, root, pilot
    finally:
        if work.resolve().parent != parent or not work.name.startswith('.pool-test-'):
            raise RuntimeError('Unexpected synthetic test workspace')
        shutil.rmtree(work)


class PoolTests(unittest.TestCase):
    def test_exact_capture_export_rebuilds_local_receipts_and_excludes_all_pilot_ids(self):
        with sample_capture() as (work, root, pilot):
            remainder = work/'pool'
            p = pool.export_pool(root, pilot, work/'campaign', remainder)
            self.assertEqual(set(p['selected_ids']), set(range(9)) - set(pool.PILOT_IDS))
            self.assertEqual(set(p['receipts']), set(p['selected_ids']))
            self.assertEqual((remainder/'pilot'/'source-capture.json').read_bytes(), (pilot/'source-capture.json').read_bytes())
            self.assertEqual((remainder/'pilot'/'SHA256SUMS.txt').read_bytes(), (pilot/'SHA256SUMS.txt').read_bytes())
            index = p['selected_ids'][0]
            original = root/f'lane-{index % 5}'/f'candidate-{index:05d}'/'local'/'phase_receipt.json'
            self.assertEqual(original.read_bytes(), (remainder/f'candidate-{index:05d}.json').read_bytes())
            picked = pool.load_pool(remainder, candidate_ids=[index], expected_sha=p['bundle_manifest_sha256'])
            self.assertEqual(set(picked['receipts']), {index})
            self.assertTrue(old.verify_candidate_input(picked, index, f'portable-{index}'.encode(), fixture.variant(index)))
            with self.assertRaisesRegex(ValueError, 'approved|Approved'):
                pool.load_pool(remainder, expected_sha='0' * 64)
            with self.assertRaisesRegex(ValueError, 'outside'):
                pool.load_pool(remainder, candidate_ids=[0])

    def test_changed_source_after_capture_is_rejected_and_not_reexported(self):
        with sample_capture() as (work, root, pilot):
            # Even with unchanged bytes and valid evidence, the current receipt must still be old enough.
            index = min(set(range(9)) - set(pool.PILOT_IDS))
            changed = root/f'lane-{index % 5}'/f'candidate-{index:05d}'/'result.json'
            future = old._timestamp(old.CUTOFF_UTC).timestamp() + 1
            os.utime(changed, (future, future))
            with self.assertRaisesRegex(ValueError, 'cutoff'):
                pool.export_pool(root, pilot, work/'campaign', work/'pool')
            self.assertFalse((work/'pool').exists())

    def test_source_and_transfer_pin_fail_closed(self):
        with sample_capture() as (work, root, pilot):
            p = pool.export_pool(root, pilot, work/'campaign', work/'pool')
            index = p['selected_ids'][-1]
            dest = work/'pool'/f'candidate-{index:05d}.json'
            previous = dest.read_bytes()
            dest.write_bytes(previous + b'\n')
            with self.assertRaisesRegex(ValueError, 'receipt bytes changed'):
                pool.load_pool(work/'pool')
            dest.write_bytes(previous)
            (work/'pool'/'private.bin').write_bytes(b'unlisted test fixture')
            with self.assertRaisesRegex(ValueError, 'Unlisted'):
                pool.load_pool(work/'pool')
            (pilot/'SHA256SUMS.txt').write_bytes(b'0' * 64)
            with self.assertRaisesRegex(ValueError, 'exact 769628'):
                pool.pilot_evidence(pilot)

    def test_priority_covers_groups_and_explores_distinct_timings(self):
        def row(index, mask, offset):
            v = fixture.variant(index)
            v.update(tier='same', bridge_trim_percent=0, drive_mask=mask)
            for field in pool.TIMINGS:
                v[field] = 0
            v['b0_compare_delay_ps'] = offset
            return dict(candidate_id=index, variant=v)
        prior = [row(0, 'none', 0)]
        remaining = [row(1, 'b0', 2), row(2, 'b0', 8), row(3, 'b1', 1), row(4, 'none', 1)]
        first = pool.ordered(remaining, prior)
        self.assertEqual(first[:2], [2, 3])
        self.assertEqual(first, pool.ordered(list(reversed(remaining)), prior))
        self.assertEqual(set(first), {1, 2, 3, 4})


if __name__ == '__main__':
    unittest.main()

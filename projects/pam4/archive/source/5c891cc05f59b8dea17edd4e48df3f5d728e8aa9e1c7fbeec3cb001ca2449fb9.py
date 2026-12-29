from hashlib import sha256
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import retained_skip as audit


class TestRetainedAudit(unittest.TestCase):
    def test_native_skip_binding(self):
        pins = dict(array_id="810139", approval_sha256="a"*64, submission_sha256="b"*64,
                    gate_receipt_sha256="c"*64)
        row = dict(pins, case_index=5, state="skipped", job_id="810289")
        raw = json.dumps(row).encode()
        output = json.dumps(dict(row, skip_receipt_sha256=sha256(raw).hexdigest())).encode()
        self.assertEqual(audit.check_skipped(raw, output, "", 5, pins), "810289")
        with self.assertRaisesRegex(ValueError, "receipt disagrees"):
            audit.check_skipped(raw, output, "", 4, pins)
        with self.assertRaisesRegex(ValueError, "task output"):
            audit.check_skipped(raw + b"\n", output, "", 5, pins)

    def test_traceback_requires_pre_solver_gate_context(self):
        parts = ('decision = pair_gate.decision(root, ticket)', 'with exclusive(root/".pair-gate.lock")',
                 'fcntl.flock(stream.fileno(),fcntl.LOCK_EX)', 'OSError: [Errno 37] No locks available')
        trace = "\n".join(parts)
        audit.failed_before_solver(trace, b"")
        with self.assertRaisesRegex(ValueError, "traceback"):
            audit.failed_before_solver(parts[-1], b"")
        with self.assertRaisesRegex(ValueError, "Unexpected output"):
            audit.failed_before_solver(trace, b'{"state":"measured"}')

    def test_snapshot_rejects_missing_and_wrong_files(self):
        with patch.object(Path, "read_bytes", return_value=b"pretend"):
            with self.assertRaisesRegex(ValueError, "Wrong 810139 export manifest"):
                audit.verify_export(Path("snapshot"))

    @unittest.skipUnless((audit.BASE/(audit.PACKAGE+"_RESULTS")/"pair_gate.json").is_file()
                         and (audit.BASE/audit.PACKAGE/"pair_gate.py").is_file()
                         and audit.DEFAULT_CONTROL.is_file(), "local 09:05 retained export required")
    def test_native_snapshot_replays_with_incomplete_scheduler_coverage(self):
        record = audit.audit(audit.BASE/(audit.PACKAGE+"_RESULTS"), audit.BASE/audit.PACKAGE, audit.DEFAULT_CONTROL)
        self.assertEqual(record["scientific_disposition"], "SKIP")
        self.assertEqual(record["pre_solver_enolck_indices"], [0,1,2,3,4])
        self.assertEqual(record["authentic_skip_receipts"],67)
        self.assertEqual(record["native_array_status"],"incomplete_skip_receipts")
        self.assertEqual(record["observed_solver_cases"],0)


if __name__ == "__main__":
    unittest.main()

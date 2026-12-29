import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import audit


class PublishedOutput(unittest.TestCase):
    def test_existing_results_are_preserved(self):
        file = Path(tempfile.gettempdir()) / ("sar7-audit-" + uuid4().hex + ".json")
        try:
            self.assertEqual(audit.write_once(file, {"cases": 3}), audit.write_once(file, {"cases": 3}))
            with self.assertRaises(ValueError):
                audit.write_once(file, {"cases": 2})
        finally:
            file.unlink(missing_ok=True)

    def test_refuses_output_in_existing_run(self):
        p = Path(__file__).resolve().parent
        with self.assertRaisesRegex(ValueError, "separate"):
            audit.run(p, p / "report.json", p / "approval.json", p / "result.json")

    def test_swap_checks_all_prefixes(self):
        from evidence import PHASES
        samples = {p: {"held_lsb": -1.2, "sense_output_in_adc_lsb": 0.5} for p in PHASES}
        cases = {c: [dict(conversion=i, target=64, actual_prefix_code=64, decision=int(c == 6),
                          phases=samples) for i in range(12)] for c in (0, 5, 6)}
        self.assertEqual(audit.coarse_pair(cases)["bit0_flips"], 12)
        cases[5][2]["actual_prefix_code"] = 66
        with self.assertRaisesRegex(ValueError, "upper bits"):
            audit.coarse_pair(cases)

    def test_completed_summary_keeps_physical_results_separate_from_projections(self):
        import evidence
        from test_evidence import sample_case
        with tempfile.NamedTemporaryFile(delete=False) as handle:
            approval_path = Path(handle.name)
            handle.write(b'{"approved": true, "analysis": "fixture", "package_manifest_sha256": "fixture"}')
        output = approval_path.with_name(approval_path.name + "-summary.json")
        try:
            cases = {}
            for index in (0, 5, 6):
                entry, measurements, score = sample_case(index)
                cases[index] = evidence.read_case(index, measurements, score, entry)
            root = Path(__file__).resolve().parent
            with patch.object(audit, "make_approval", return_value=json.loads(approval_path.read_bytes())), \
                    patch.object(evidence, "load_evidence", return_value=(cases, {})):
                pin = audit.run(root, root / "report.json", approval_path, output)
            self.assertEqual(pin, hashlib.sha256(output.read_bytes()).hexdigest())
            summary = json.loads(output.read_bytes())
            self.assertEqual([summary["measured_codes"][str(i)]["wrong"] for i in (0, 5, 6)], [7, 7, 8])
            self.assertEqual(summary["coarse_load_swap"]["bit0_flips"], 12)
            self.assertEqual(summary["baseline_margin_analysis"]["fixed_prefix"]["min_wrong_subject_to_max1"], 3)
            self.assertIsNone(summary["physical_full_tt_pass_from_this_analysis"])
        finally:
            output.unlink(missing_ok=True)
            approval_path.unlink()


if __name__ == "__main__":
    unittest.main()

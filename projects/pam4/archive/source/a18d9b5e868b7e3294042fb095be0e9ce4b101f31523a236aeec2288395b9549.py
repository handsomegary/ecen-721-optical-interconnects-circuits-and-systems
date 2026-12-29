import unittest
from unittest.mock import Mock

import retry_evidence as evidence


def a_row(i):
    return f"789957_{i}|FAILED|0:53|1|2026-11-27T06:08:14|2026-11-27T06:08:15|None|n01"


def b_row(tasks):
    return f"789958_{tasks}|CANCELLED by 0|0:0|0|Unknown|2026-11-27T06:09:00|Dependency|None assigned"


A = [a_row(i) for i in range(108)]
B = b_row("[0-107%6]")


class IncidentEvidenceTests(unittest.TestCase):
    def test_all_a_rows_and_compressed_b(self):
        rows = [*A, B, "789957_2.batch|CANCELLED|0:53|0||||n01",
                "789957_2.extern|COMPLETED|0:0|0||||n01"]
        result = evidence.check_accounting("\n".join(rows))
        self.assertEqual((result["failed_A"], result["cancelled_B"]), (108, 108))
        self.assertEqual(result["A_steps"], {"batch": 1, "extern": 1})

    def test_split_or_expanded_b_and_nodelist_placeholder(self):
        for tasks in (["[0-106:2,1-107:2]"], ["[0-49]%6", "[50-107]%6"], list(range(108))):
            with self.subTest(tasks=tasks[:2]):
                rows = [b_row(group).replace("None assigned", "(unknown)")
                        .replace("Unknown", "2026-11-27T06:09:00") for group in tasks]
                self.assertEqual(evidence.check_accounting("\n".join(A + rows))["cancelled_B"], 108)

    def test_reject_missing_repeated_or_wrong_failure(self):
        for bad in (A[1:], A + [A[1]], [A[0].replace("FAILED", "RUNNING")] + A[1:],
                    [A[0].replace("0:53", "0:0")] + A[1:],
                    [A[0].replace("|1|", "|2|")] + A[1:],
                    [A[0].replace("06:08:1", "06:18:1")] + A[1:],
                    [A[0].replace("06:08:15", "06:08:16")] + A[1:],
                    [A[0].replace("_0|", "_[0]|")] + A[1:]):
            with self.subTest(row=bad[0], length=len(bad)), self.assertRaises(ValueError):
                evidence.check_accounting("\n".join(bad + [B]))

    def test_reject_unexpected_steps_cancel_or_incomplete_array(self):
        for bad in ([B.replace("CANCELLED by 0", "FAILED")], [b_row("[0-106]")],
                    [b_row("[0-108]")], [b_row("[0-54,54-107]")], [b_row("[0-107%7]")],
                    [B.replace("Dependency", "TimeLimit")], [B.replace("None assigned", "n01")],
                    [B, "789958_0.batch|CANCELLED|0:53|0||||n01"],
                    [B, "789957_0.batch|COMPLETED|0:0|0||||n01"],
                    [B, "789957_0.0|COMPLETED|0:0|0||||n01"]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                evidence.check_accounting("\n".join(A + bad))

    def test_queries_bound_to_original_jobs_and_account(self):
        submitter = Mock(owner="first")
        acct = {"returncode": 0, "stdout": "\n".join(A + [B]), "stderr": ""}
        queue = {"returncode": 0, "stdout": "790000|790000_1|pam4-ti112-grid-a|first\n", "stderr": ""}
        submitter.command.side_effect = [acct, queue]
        result = evidence.collect(submitter)
        self.assertEqual(result["sacct"], acct)
        acct_args, queue_args = [entry.args[0] for entry in submitter.command.call_args_list]
        self.assertIn("--jobs=789957,789958", acct_args)
        self.assertFalse(any(arg.startswith("--jobs=") for arg in queue_args))
        self.assertIn("--name=pam4-ti112-grid-a,pam4-ti112-grid-b", queue_args)
        for (argv, env), _ in submitter.command.call_args_list:
            self.assertIn("--user=first", argv)
            self.assertEqual(env["TZ"], "America/Chicago")

    def test_queue_must_be_successful_scoped_and_without_originals(self):
        for rc, out, err in [(0, "789957|789957_2|pam4-ti112-grid-a|first\n", ""),
                             (0, "790000|789958_1|pam4-ti112-grid-b|first", ""),
                             (0, "790000|790000_1|pam4-ti112-grid-b|wrong", ""),
                             (0, "unexpected row", ""), (1, "", ""), (0, "", "warning")]:
            submitter = Mock(owner="first")
            submitter.command.side_effect = [
                {"returncode": 0, "stdout": "\n".join(A + [B]), "stderr": ""},
                {"returncode": rc, "stdout": out, "stderr": err}]
            with self.subTest(rc=rc, out=out, err=err), self.assertRaises(ValueError):
                evidence.collect(submitter)


if __name__ == "__main__":
    unittest.main()

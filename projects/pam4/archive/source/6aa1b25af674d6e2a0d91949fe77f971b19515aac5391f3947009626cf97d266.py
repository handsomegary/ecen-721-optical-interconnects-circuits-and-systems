import unittest
from unittest.mock import MagicMock

import retire_pending as retire


class PendingRetirement(unittest.TestCase):
    def setUp(self):
        self.root = MagicMock()
        self.root.glob.return_value = ()
        self.root.__truediv__.return_value.exists.return_value = False

    def inspect(self, job, index, state="PENDING", elapsed="0:00", reason="JobHeldUser", owner="owner"):
        line = f"{job}|{index}|{state}|{elapsed}|{owner}|name|{reason}"
        return retire.inspect_queue(job, line, "owner", "name", self.root)

    def test_only_exact_unstarted_elements(self):
        self.assertEqual(self.inspect(retire.PARENT, 12), [12])
        self.assertEqual(self.inspect(retire.CHILD, 0, reason="DependencyNeverSatisfied"), [0])
        self.assertEqual(retire.cancel_args(retire.PARENT, "owner", [12, 71]),
                         ["scancel", "--user=owner", "--state=PENDING", "828138_12", "828138_71"])

    def test_active_changed_unheld_and_nonzero_runtime_block(self):
        examples = (
            (retire.PARENT, 8), (retire.PARENT, 14, "RUNNING"),
            (retire.PARENT, 14, "PENDING", "1:00:05"),
            (retire.PARENT, 14, "PENDING", "0:00", "Resources"),
            (retire.PARENT, 14, "PENDING", "0:00", "JobHeldUser", "another"),
            (retire.CHILD, "[0-71%6]", "PENDING", "0:00", "Dependency"),
            (retire.CHILD, 0, "PENDING", "0:00", "Resources"),
        )
        for args in examples:
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.inspect(*args)
        with self.assertRaises(ValueError):
            retire.cancel_args(retire.PARENT, "owner", [0])

    def test_existing_evidence_blocks_retirement(self):
        self.root.__truediv__.return_value.exists.return_value = True
        with self.assertRaises(ValueError):
            self.inspect(retire.PARENT, 12)
        with self.assertRaises(ValueError):
            self.inspect(retire.CHILD, 10, reason="Dependency")

    def test_departed_queue_is_no_mutation(self):
        self.assertEqual(retire.inspect_queue(retire.PARENT, "", "owner", "name", self.root), [])
        with self.assertRaises(ValueError):
            retire.cancel_args(retire.CHILD, "owner", [])


if __name__ == "__main__":
    unittest.main()

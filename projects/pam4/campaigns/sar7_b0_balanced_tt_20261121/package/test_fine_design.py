import re
import unittest
from hashlib import sha256
from types import ModuleType
from unittest.mock import patch
import sys

import fine_design as design


class FinePhysicalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.transfer = design.prior()
        cls.baseline, cls.base_meta = cls.transfer.build(0)
        cls.p_template, _ = cls.transfer.build(5)
        cls.q_template, _ = cls.transfer.build(6)
        cls.cases = [design.build(i) for i in design.case_ids()]

    def test_unique_fixed_matrix_and_all_original_deadlines(self):
        self.assertEqual(design.case_ids(), (0, 1, 2, 3, 4))
        self.assertEqual(sha256(self.baseline).hexdigest(), design.BASELINE_SHA)
        self.assertEqual(len({data for data, _ in self.cases}), 5)
        wave = self.base_meta["wave"]
        self.assertEqual(len(wave["conversions"]), 12)
        self.assertEqual(wave["period_s"], 1 / 1.75e9)
        for data, meta in self.cases:
            self.assertEqual(meta["wave"], wave)
            self.assertIsNot(meta["wave"], wave)
            self.assertEqual(meta["portable_sha256"], sha256(data).hexdigest())
            self.assertEqual(meta["diagnostic"]["base_full_sha256"], design.BASELINE_SHA)

    def test_exact_loads_and_only_two_new_elements(self):
        splits = [(5, 5), (6, 4), (4, 6), (8, 2), (2, 8)]
        for i, ((p, q), (data, meta)) in enumerate(zip(splits, self.cases, strict=True)):
            with self.subTest(index=i):
                loads = list(re.finditer(rb"^CDIAG_FINE_([PQ]) \(([pq]) 0\) capacitor c=(\d+)e-18\n",
                                         data, re.MULTILINE))
                self.assertEqual([(a[1], a[2], int(a[3])) for a in loads], [(b"P", b"p", p), (b"Q", b"q", q)])
                self.assertEqual(loads[0].end(), loads[1].start())
                before, after = data[:loads[0].start()], data[loads[1].end():]
                self.assertEqual(before + design.COARSE_P + after, self.p_template)
                self.assertEqual(before + design.COARSE_Q + after, self.q_template)
                spec = meta["diagnostic"]["case"]
                self.assertEqual((spec["index"], spec["p_aF"], spec["q_aF"], spec["total_aF"]), (i, p, q, 10))
                self.assertEqual(p + q, 10)
        self.assertEqual(self.base_meta["diagnostic"]["case"]["name"], "unchanged_control")

    def test_only_the_zero_instance_uses_the_cloned_cell(self):
        for data, _ in self.cases:
            rows = data.decode("ascii").splitlines()
            clone = "SAR_CMP_B0_DRAIN_TRIM"
            start = next(i for i, row in enumerate(rows) if row.startswith("subckt " + clone + " "))
            end = rows.index("ends " + clone)
            self.assertEqual([row.split()[0] for row in rows if row.endswith(" " + clone)
                              and row.startswith("XCMP")], ["XCMP0"])
            self.assertEqual(len([row for row in rows[start:end] if row.startswith("CDIAG_FINE_")]), 2)
            reconstructed = [row.replace(clone, "SAR_CMP") for row in rows[:start] + rows[end+1:]]
            self.assertEqual(("\n".join(reconstructed) + "\n").encode("ascii"), self.baseline)

    def test_conflicting_caller_module_is_preserved(self):
        sentinel = ModuleType("audit")
        design.prior.cache_clear()
        try:
            with patch.dict(sys.modules, {"audit": sentinel}):
                loaded = design.prior()
                self.assertIs(sys.modules["audit"], sentinel)
                self.assertIsNot(loaded.audit, sentinel)
                self.assertEqual(loaded.audit.BASELINE_PORTABLE_SHA, design.BASELINE_SHA)
        finally:
            design.prior.cache_clear()

    def test_invalid_and_boolean_indices(self):
        for index in (-1, 5, True):
            with self.assertRaises(ValueError):
                design.build(index)


if __name__ == "__main__":
    unittest.main()

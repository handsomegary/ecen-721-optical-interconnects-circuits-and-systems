"""Contract tests for both local trim arms against the same physical FIR4 input."""
from hashlib import sha256
import unittest

import bit_patch as bp
import study_design as design


class BitPatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mode = "BIT20"
        cls.actual, _ = design.build(0)
        cls.actual = design.center_patch.restore(design.cell_patch.restore(design.bridge_patch.restore(design.step.restore(design.fan.restore(cls.actual,design.MODES[0]),'TAPSHIFT'),"CROSS44"),"RETX2"),"COARSE")
        cls.base = bp.restore(cls.actual, cls.mode)
        cls.bit2 = bp.apply(cls.base, "BIT2")
        cls.bit20 = bp.apply(cls.base, "BIT20")

    def test_native_fir4_fingerprints(self):
        self.assertEqual(design.DECISION_BASE_PINS, {str(i): h for i, h in enumerate(bp.FIR4_PINS)})
        self.assertEqual(sha256(self.base).hexdigest(), design.DECISION_BASE_PINS["0"])
        self.assertTrue(bp.apply(self.base, self.mode) == self.actual)

    def test_reversible_both_arms(self):
        for mode, data in (("BIT2", self.bit2), ("BIT20", self.bit20)):
            self.assertTrue(bp.restore(data, mode) == self.base)
            self.assertTrue(data != self.base)

    def test_private_b2_preserves_shared_cell(self):
        lines = self.bit2.splitlines()

        def body(name):
            i, = [k for k, row in enumerate(lines) if row.startswith(b"subckt " + name + b" ")]
            return lines[i+1:lines.index(b"ends " + name)]

        private = b"SAR_CMP_B2_DRAIN_TRIM"
        uses = {row.split()[0]: row.split()[-1] for row in lines if row.startswith(b"XCMP")}
        self.assertEqual([k for k, v in uses.items() if v == private], [b"XCMP2"])
        self.assertEqual({k for k, v in uses.items() if v == b"SAR_CMP"}, {b"XCMP6", b"XCMP4", b"XCMP3"})
        self.assertTrue(body(private)[:-2] == body(b"SAR_CMP"))
        self.assertTrue(body(private)[-2:] == body(b"SAR_CMP_B5_PRECHARGE")[-2:])
        self.assertTrue([l.split()[-1] for l in body(private)[-2:]] == [b"c=6e-18", b"c=4e-18"])

    def test_only_b0_split_between_arms(self):
        left, right = self.bit2.splitlines(), self.bit20.splitlines()
        changed = [i for i, (a, b) in enumerate(zip(left, right, strict=True)) if a != b]
        end = left.index(b"ends SAR_CMP_B0_DRAIN_TRIM")
        self.assertEqual(changed, [end-2, end-1])
        for i, old, new in zip(changed, (b"7.5", b"2.5"), (b"8", b"2"), strict=True):
            self.assertTrue(left[i].endswith(b" c=" + old + b"e-18"))
            self.assertTrue(left[i].replace(b" c=" + old, b" c=" + new) == right[i])

    def test_bad_source_or_reapplication(self):
        for data in (self.base[:-1], self.base+b"\n", self.base.replace(b"\n", b"\r\n", 1),
                     self.base.replace(b"XCMP2 ", b"XCMP3 ", 1), self.bit2, self.bit20):
            with self.assertRaises(ValueError):
                bp.apply(data, self.mode)

    def test_wrong_mode_or_missing_clone(self):
        with self.assertRaises(ValueError):
            bp.apply(self.base, "FIR4")
        for data, mode in ((self.bit2, "BIT20"), (self.bit20, "BIT2"), (self.base, "BIT2")):
            with self.assertRaises(ValueError):
                bp.restore(data, mode)

    def test_modified_clone_and_unrelated_change(self):
        lines = self.actual.splitlines()
        end = lines.index(b"ends SAR_CMP_B2_DRAIN_TRIM")
        lines[end-2] = lines[end-2].replace(b"6e-18", b"7e-18")
        for data in (b"\n".join(lines)+b"\n", self.actual+b"\n",
                     self.actual.replace(b"XCMP2 ", b"XCMP4 ", 1)):
            with self.assertRaises(ValueError):
                bp.restore(data, self.mode)


if __name__ == "__main__":
    unittest.main()

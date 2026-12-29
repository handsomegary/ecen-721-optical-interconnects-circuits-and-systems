"""Check both arms on the same recovered BIT20 input."""
from hashlib import sha256
import unittest

import bit_patch as bp
import center_patch as cp
import study_design as design


class CenterPatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mode = "COARSE"
        cls.actual, _ = design.build(0)
        cls.actual = design.cell_patch.restore(design.bridge_patch.restore(design.step.restore(design.fan.restore(cls.actual,design.MODES[0]),'TAPSHIFT'),"CROSS44"),"RETX2")
        cls.base = cp.restore(cls.actual, cls.mode)
        cls.center = cp.apply(cls.base, "CENTER")
        cls.coarse = cp.apply(cls.base, "COARSE")

    def test_source_and_build(self):
        self.assertEqual(design.CENTER_BASE_PINS, {str(i): h for i, h in enumerate(cp.BIT20_PINS)})
        self.assertEqual(sha256(self.base).hexdigest(), design.CENTER_BASE_PINS["0"])
        self.assertTrue(cp.apply(self.base, self.mode) == self.actual)
        self.assertEqual(sha256(bp.restore(self.base, "BIT20")).hexdigest(), bp.FIR4_PINS[0])

    def test_restore_both_arms(self):
        for mode, raw in (("CENTER", self.center), ("COARSE", self.coarse)):
            self.assertEqual(sha256(raw).hexdigest(), cp.OUTPUT_PINS[mode][0])
            self.assertTrue(cp.restore(raw, mode) == self.base)

    def _check_pair_only(self, before, after, name, old, new):
        left, right = before.splitlines(keepends=True), after.splitlines(keepends=True)
        end = left.index(b"ends " + name + b"\n")
        changed = [i for i, (a, b) in enumerate(zip(left, right, strict=True)) if a != b]
        self.assertEqual(changed, [end-2, end-1])
        for i, side, a, b in zip(changed, (b"P", b"Q"), old, new, strict=True):
            body, sep, value = left[i].rpartition(b" c=")
            self.assertTrue(body.startswith(b"CDIAG_FINE_" + side + b" "))
            self.assertEqual(value, a + b"e-18\n")
            self.assertTrue(right[i] == body + sep + b + b"e-18\n")

    def test_center_changes_only_b0(self):
        self._check_pair_only(self.base, self.center, bp._B0, (b"8", b"2"), (b"8.3", b"1.7"))

    def test_coarse_changes_only_b5_from_center(self):
        self._check_pair_only(self.center, self.coarse, bp._B5, (b"6", b"4"), (b"1", b"9"))

    def test_b2_clone_unchanged(self):
        for raw in (self.base, self.center, self.coarse):
            lines = raw.splitlines()
            end = lines.index(b"ends " + bp._B2)
            self.assertEqual([r.split()[-1] for r in lines[end-2:end]], [b"c=6e-18", b"c=4e-18"])
            self.assertEqual([r.split()[0] for r in lines if r.endswith(b" " + bp._B2)
                              and r.startswith(b"XCMP")], [b"XCMP2"])

    def test_bad_source_or_reapplication(self):
        fir4 = bp.restore(self.base, "BIT20")
        for data in (fir4, bp.apply(fir4, "BIT2"), self.center, self.coarse,
                     self.base[:-1], self.base+b"\n", self.base.replace(b"\n", b"\r\n", 1),
                     bytearray(self.base)):
            with self.assertRaises(ValueError):
                cp.apply(data, self.mode)

    def test_unknown_and_mismatched_modes(self):
        for mode in ("BIT20", "center", b"COARSE", None, []):
            with self.assertRaises(ValueError):
                cp.apply(self.base, mode)
            with self.assertRaises(ValueError):
                cp.restore(self.actual, mode)
        for data, mode in ((self.base, self.mode), (self.center, "COARSE"), (self.coarse, "CENTER")):
            with self.assertRaises(ValueError):
                cp.restore(data, mode)

    def test_tampering_and_reversed_polarity(self):
        for name in (bp._B0, bp._B2, bp._B5):
            lines = self.coarse.splitlines(keepends=True)
            end = lines.index(b"ends " + name + b"\n")
            p, q = [r.rpartition(b" c=") for r in lines[end-2:end]]
            lines[end-2:end] = [p[0]+p[1]+q[2], q[0]+q[1]+p[2]]
            with self.assertRaises(ValueError):
                cp.restore(b"".join(lines), "COARSE")
        with self.assertRaises(ValueError):
            cp.restore(self.actual.replace(b"XCMP2 ", b"XCMP3 ", 1), self.mode)

"""Topology, reversibility and provenance checks for the X2 pair."""
from collections import Counter
from hashlib import sha256
import re
import unittest
import bridge_patch as bp
import study_design as design


def counts(raw):
    rows = [l for l in raw.splitlines() if l.startswith(b"CTIbridge")]
    pairs = []
    for l in rows:
        m = re.fullmatch(rb'CTIbridge0\w+ \((\w+) (\w+)\) capacitor c=4\.4e-15',l)
        if not m:
            raise ValueError("Unexpected intervention")
        pairs.append(m.groups())
    return pairs


class BridgePatchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mode = "CROSS44"
        result = design.step.restore(design.fan.restore(design.build(0)[0],design.MODES[0]),'TAPSHIFT')
        cls.old = bp.restore(result,cls.mode)
        cls.trial = {m:bp.apply(cls.old,m) for m in bp.MODES}
        if cls.trial[cls.mode] != result:
            raise ValueError("Wrong active mode")

    def test_unique_pins(self):
        self.assertEqual(tuple(design.RETX2_BASE_PINS[str(i)] for i in range(6)),bp.RETX2_PINS)
        self.assertEqual(tuple(design.cell_patch.OUTPUT_PINS["RETX2"]),bp.RETX2_PINS)
        self.assertEqual(set(bp.OUTPUT_PINS),{"GROUND44","CROSS44"})
        self.assertEqual(len(set(bp.RETX2_PINS+bp.OUTPUT_PINS["GROUND44"]+bp.OUTPUT_PINS["CROSS44"])),18)

    def test_only_branches_added(self):
        for m,b in self.trial.items():
            clean=b"".join(l for l in b.splitlines(True) if not l.startswith(b"CTIbridge"))
            self.assertTrue(clean==self.old==bp.restore(b,m))
            self.assertEqual(sha256(b).hexdigest(),bp.OUTPUT_PINS[m][0])

    def test_same_diagonal(self):
        expected=Counter((b"ti_h1p0",b"ti_h1n0",b"ti_xfer_p0",b"ti_xfer_n0"))
        self.assertEqual(bp.CAP_AF,4400)
        for b in self.trial.values():
            self.assertTrue(Counter(x for pair in counts(b) for x in pair if x!=b"0")==expected)

    def test_diagonal_to_ground(self):
        pairs=counts(self.trial["GROUND44"])
        self.assertEqual(len(pairs),4)
        self.assertTrue(all(b==b"0" for a,b in pairs))

    def test_cross_from_physical_drains(self):
        links = {}
        for side in (b"p",b"n"):
            series,=re.findall(rb'^BTIfreeze'+side+rb' \(([^)]+)\)',self.old,re.M)
            gate,hold=series.split()
            ports=re.findall(rb'^MTIin0'+side+rb'_\d+ \(([^)]+)\)',self.old,re.M)
            self.assertEqual(len(ports),4)
            self.assertEqual(len({tuple(p.split()[:2]) for p in ports}),1)
            drain,g=ports[0].split()[:2]
            self.assertTrue(g==gate)
            links[side]=hold,drain
        p,n=links[b"p"],links[b"n"]
        self.assertTrue(Counter(counts(self.trial["CROSS44"]))==Counter([(p[0],n[1]),(n[0],p[1])]))

    def test_reject_bad_inventory(self):
        for a,b in ((b"MTIin0p_1 ",b"MTIin0p_0 "),(b"RTIload0p ",b"XRTIload0p "),
                    (b"BTIfreezen ",b"BTIfreezeq "),(b"ti_xfer_n0",b"ti_xfer_p0"),
                    (b"ti_freeze_gp",b"ti_freeze_gn"),(b"ti_h1p0",b"ti_h1n0")):
            with self.assertRaises(ValueError):
                bp._edit(self.old.replace(a,b),"CROSS44",False)

    def test_reject_wrong_or_repeated_mode(self):
        for m,b in self.trial.items():
            with self.assertRaises(ValueError):
                bp.restore(b,"CROSS44" if m=="GROUND44" else "GROUND44")
            with self.assertRaises(ValueError):
                bp.apply(b,m)
            with self.assertRaises(ValueError):
                bp._edit(b,m,False)
        for m in ("RETX2","DIAG","NEUT",None,True,[]):
            with self.assertRaises(ValueError):
                bp.apply(self.old,m)

    def test_reject_modified_branch(self):
        for m,b in self.trial.items():
            bad=b.replace(b"4.4e-15",b"1.1e-15")
            with self.assertRaises(ValueError):
                bp.restore(bad,m)
            with self.assertRaises(ValueError):
                bp._edit(bad,m,True)

    def test_reject_other_changes(self):
        for m,b in self.trial.items():
            with self.assertRaises(ValueError):
                bp.restore(b+b"\n",m)
            with self.assertRaises(ValueError):
                bp.apply(self.old+b"\n",m)

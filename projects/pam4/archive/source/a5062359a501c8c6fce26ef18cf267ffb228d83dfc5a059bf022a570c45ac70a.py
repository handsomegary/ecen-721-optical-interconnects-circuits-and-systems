"""Prove only the commanded hardware or secondary clock edges change."""
import re
import unittest
from hashlib import sha256
from itertools import product
import study_design as design


class DesignTests(unittest.TestCase):
    def test_coverage_and_measured_controls(self):
        self.assertEqual(len(design.prior_input_hashes()), 1455)
        self.assertEqual(design.case_ids(), tuple(range(72)))
        specs = [design.case_spec(i) for i in design.case_ids()]
        self.assertEqual(len({c["control_case_index"] for c in specs}), 24)
        self.assertEqual(len({c["hardware_group"] for c in specs}), 24)
        for i, s in enumerate(specs):
            ctrl = design._parent()[0].case_spec(s["control_case_index"])
            self.assertTrue(all(s[k] == ctrl[k] for k in
                                ("bypass_tau_ps","parallel_cells","hold_fF","degeneration_ohm","stimulus")))
            self.assertEqual(s["control_hardware_group"], ctrl["hardware_group"])
            self.assertEqual((s["bypass_tau_ps"],s["stimulus"],s["diagnostic_only"]),
                             (8,design.STIMULI[i%3],design.STAGE=="A"))
        for i in (-1,72,True,2.5):
            with self.assertRaises(ValueError):
                design.case_spec(i)

    def check_supply_network(self, new, old, case):
        load = format(1100 / case["parallel_cells"], "g")
        expected = float(load)*{"L1ps":1, "L3ps":3, "L6ps":6}[case["study_mode"]]
        self.assertEqual(expected,case["load_inductance_pH"])
        cards = re.compile(rb"^LTIpeak([0-7])([pn]) \(vdd (ti_pk_[pn][0-7])\) inductor l=(\S+)\n"
                           rb"(RTIload([0-7])([pn])) \((\S+) (\S+)\) resistor r=(\S+)$", re.M)
        seen = set()
        def undo(m):
            bank, side, node = int(m[1]), m[2], m[3]
            self.assertEqual(m[1], m[6])
            self.assertEqual(side, m[7])
            self.assertEqual(node,m[8])
            self.assertEqual(node,b"ti_pk_"+side+m[1])
            other = b"p" if side==b"n" else b"n"
            self.assertEqual(m[9], (b"in"+other) if bank==0 else b"ti_buf"+other+m[1])
            self.assertEqual(m[10].decode(),load)
            self.assertAlmostEqual(float(m[4])*1e12,expected,delta=1e-10)
            self.assertNotIn((bank,side),seen)
            seen.add((bank,side))
            return m[5]+b" (vdd "+m[9]+b") resistor r="+m[10]
        restored = cards.sub(undo,new)
        self.assertEqual(len(seen),16)
        self.assertEqual(sha256(restored).digest(),sha256(old).digest())

    def check_secondary_network(self, new, old):
        # Every named source must be present once before and once after. Restore the
        # complete baseline cards and compare every remaining byte, including all 8x8 loads.
        clocks = re.compile(rb"^(V_(?:low)?trackb?|Vti_t[ml]b?_[0-9]+) \([^)]+\) vsource "
                            rb"type=(?:pulse [^\n]+|pwl wave=\[[^]]+\])$",re.M)
        originals = {m[1]:m[0] for m in clocks.finditer(old)}
        self.assertEqual(len(originals),256)
        def undo(m):
            baseline = originals.pop(m[1])
            self.assertNotEqual(baseline,m[0])
            return baseline
        restored = clocks.sub(undo,new)
        self.assertFalse(originals)
        self.assertEqual(sha256(restored).digest(),sha256(old).digest())

    def test_only_prescribed_changes_in_72_inputs(self):
        pins = set()
        for index in design.case_ids():
            data, meta = design.build(index)
            case = design.case_spec(index)
            base, native, control_pin = design._control(case["control_case_index"])
            self.assertEqual(meta["wave"],native["wave"])
            self.assertEqual(meta["diagnostic"]["control_sha256"],control_pin)
            self.assertEqual(meta["diagnostic"]["cml_output_pair"],["inp","inn"])
            self.assertEqual(meta["diagnostic"]["secondary_main_pair"],["mp","mn"])
            self.assertEqual(meta["diagnostic"]["secondary_low_pair"],["lp","ln"])
            if design.STAGE=="A":
                self.check_supply_network(data,base,case)
            else:
                self.check_secondary_network(data,base)
            self.assertEqual(sha256(data).hexdigest(),meta["portable_sha256"])
            pins.add(meta["portable_sha256"])
        self.assertEqual(len(pins),72)
        self.assertTrue(pins.isdisjoint(design.prior_input_hashes()))

    def test_native_load_and_clock_source_guards(self):
        case = design.case_spec(0)
        base, meta, _ = design._control(case["control_case_index"])
        if design.STAGE=="A":
            with self.assertRaises(ValueError):
                design._peak(base.replace(b"RTIload7n (vdd ", b"RTIload7n (vss ",1),case)
            with self.assertRaises(ValueError):
                design._peak(base+b"\nLTIpeak0p broken",case)
        else:
            for src in (b"V_lowtrackb ",b"Vti_tm_63 "):
                with self.assertRaises(ValueError):
                    design._delay_open(base.replace(src,b"V_renamed ",1),meta["wave"],case)


def read_clock_points(card):
    raw=card.partition(b"wave=[")[2].rstrip(b"]").replace(b"\\",b" ").split()
    return [(float(raw[i]),float(raw[i+1])) for i in range(0,len(raw),2)]


def crossings(points, stop):
    high, low = [], []
    for (left,v1),(right,v2) in zip(points,points[1:]):
        if v1 == v2:
            continue
        if min(v1,v2) <= .45 <= max(v1,v2):
            t=left+(right-left)*(.45-v1)/(v2-v1)
            if 0 <= t <= stop:
                (high if v2>v1 else low).append(t)
    return high,low


if design.STAGE == "B":
    class SecondaryClockTests(unittest.TestCase):
        def test_four_rails_all_lanes_first_last_capture_and_initial_voltage(self):
            period = 64 / 112e9
            for mode,shift in enumerate((8.,24.,40.)):
                data, meta = design.build(3*mode)
                wave=meta["wave"]
                cards={m[1].decode():m[0] for m in design.NATIVE_CLOCK.finditer(data)}
                selected_open=(-2.4285714285714284 + shift)*1e-12
                for field in ("secondary_main_open_s","secondary_low_open_s"):
                    self.assertAlmostEqual(meta["diagnostic"][field],selected_open,delta=2e-24)
                for lane,kind in product(range(64),("m","l")):
                    node=("track" if kind=="m" else "lowtrack") if not lane else f"ti_t{kind}_{lane}"
                    name=("V_" if not lane else "V")+node
                    complement=(name+"b") if not lane else name.replace("_"+str(lane),"b_"+str(lane))
                    pts=read_clock_points(cards[name])
                    neg=read_clock_points(cards[complement])
                    self.assertEqual(len(pts),len(neg))
                    for (tt,v),(tc,vc) in zip(pts,neg):
                        self.assertEqual(tt,tc)
                        self.assertAlmostEqual(v+vc,.9,places=13)
                    end = (65e-12 if kind=="m" else 55e-12)+lane/112e9
                    opened = selected_open+lane/112e9
                    # Determine the exact initial point by evaluating a periodic
                    # piecewise-linear signal independently from the generation code.
                    phase = (-opened+.5e-12)%period
                    dur=end-opened
                    v0=.9*min(1.,phase/1e-12,max(0.,(dur+1e-12-phase)/1e-12))
                    self.assertEqual(pts[0][0],0)
                    self.assertAlmostEqual(pts[0][1],v0,places=10)
                    for actual,mid in zip(crossings(pts,wave["stop_s"]), (opened,end)):
                        wanted=[mid+k*period for k in range(-2,15) if 0<=mid+k*period<=wave["stop_s"]]
                        self.assertEqual(len(actual),len(wanted))
                        self.assertTrue(all(abs(a-e)<2e-23 for a,e in zip(actual,wanted)))
                self.assertEqual(len(cards),256)


if __name__ == "__main__":
    unittest.main()

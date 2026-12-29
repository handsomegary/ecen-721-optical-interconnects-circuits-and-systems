"""Verify connected capacitance matrices against the transistor terminals in the native inputs."""
from collections import Counter
from hashlib import sha256
from itertools import product
import re
import unittest

import study_design as design


BRANCH = re.compile(rb"^CTINeu\w+ \((\w+) (\w+)\) capacitor c=([0-9.]+)f$", re.M)


class TestCapacitanceDesign(unittest.TestCase):
    def test_design_matrix_has_24_native_controls(self):
        cases = [design.case_spec(i) for i in design.case_ids()]
        self.assertEqual(design.case_ids(), tuple(range(72)))
        coordinates = {(c["degeneration_ohm"], c["parallel_cells"], c["hold_fF"], c["study_mode"], c["stimulus"])
                       for c in cases}
        self.assertEqual(coordinates, set(product((125, 250), (4, 6), (2.5, 5), ("IN", "DIAG", "NEUT"),
                                                  ("plateau", "alternate", "multilevel"))))
        self.assertEqual(set(Counter(c["control_case_index"] for c in cases).values()), {3})
        for case in cases:
            native = design._parent()[0].case_spec(case["control_case_index"])
            self.assertEqual(native["hardware_group"], case["control_hardware_group"])
            self.assertEqual(case["bypass_tau_ps"], 4)
            self.assertEqual((case["study_stage"], case["study_account"], case["diagnostic_only"]),
                             ("B", "first", False))
        for index in (True, -1, 72):
            with self.assertRaises(ValueError):
                design.case_spec(index)

    def test_all_trials_capacitance_topology_and_byte_exact_restoration(self):
        seen = set()
        prior = design.prior_input_hashes()
        self.assertEqual(len(prior), 1671)
        for i in design.case_ids():
            with self.subTest(i=i):
                data, meta = design.build(i)
                spec = meta["diagnostic"]["case"]
                base, native, native_pin = design._control(spec["control_case_index"])
                self.assertEqual(sha256(base).hexdigest(), native_pin)
                self.assertEqual(sha256(data).hexdigest(), meta["portable_sha256"])
                self.assertNotIn(meta["portable_sha256"], prior | seen)
                seen.add(meta["portable_sha256"])
                mode, cells = spec["study_mode"], spec["parallel_cells"]
                arms = BRANCH.findall(data)
                self.assertEqual(len(arms), 32 if mode == "DIAG" else 16)

                branchnames = re.findall(rb"^(CTINeu\w+) ", data, re.M)
                self.assertEqual(len(set(branchnames)), len(arms))
                # Get gates and drain nodes directly from the native input transistors. In bank zero
                # the p-gate transistor has the n-labelled external handoff as its physical drain.
                expected = Counter()
                for bank in range(8):
                    drains, gates = {}, {}
                    for side in ("p", "n"):
                        pat = fr"^MTIin{bank}{side}_\d+ \((\w+) (\w+) \w+ 0\) ".encode("ascii")
                        ports = re.findall(pat, base, re.M)
                        self.assertEqual((len(ports), len(set(ports))), (cells, 1))
                        drains[side], gates[side] = ports[0]
                    for side, other in (("p","n"), ("n","p")):
                        target = drains[other] if mode == "NEUT" else b"0"
                        expected[tuple(sorted((gates[side], target)))] += 1
                        if mode == "DIAG":
                            expected[tuple(sorted((drains[side], b"0")))] += 1
                self.assertEqual(Counter(tuple(sorted((a,b))) for a,b,f in arms), expected)
                self.assertEqual({float(f) for a,b,f in arms}, {cells/20})
                self.assertEqual(spec["branch_capacitance_fF"], cells/20)
                self.assertEqual(spec["capacitance_per_input_cell_aF"], 50)
                # Recover the original netlist including every true SAR, proxy, clock and readback card.
                self.assertEqual(re.sub(rb"^CTINeu[^\n]+\n", b"", data, flags=re.M), base)
                self.assertEqual(len(re.findall(rb"^XTIproxy\d+[pn] ", data, re.M)), 126)
                self.assertEqual(meta["wave"],native["wave"])
                self.assertEqual(meta["diagnostic"]["cml"],native["diagnostic"]["cml"])
                self.assertEqual(meta["diagnostic"]["control_sha256"],native_pin)
                self.assertEqual(meta["diagnostic"]["cml_output_pair"], ["inp","inn"])
                self.assertEqual(meta["diagnostic"]["secondary_low_pair"], ["lp","ln"])
                self.assertEqual(meta["diagnostic"]["secondary_main_pair"], ["mp","mn"])
        self.assertEqual(len(seen),72)

    def test_reject_rewired_parallel_devices_loads_and_existing_capacitors(self):
        spec=design.case_spec(6)
        base=design._control(spec["control_case_index"])[0]
        for old, replacement in ((b"MTIin0p_0 (inn",b"MTIin0p_0 (inp"),
                                 (b"MTIin7n_3 (ti_bufp7 ti_h1n7", b"MTIin7n_3 (ti_bufp7 ti_h1p7"),
                                 (b"MTIin2n_1 ", b"MTIin2n_2 "),
                                 (b"RTIload4n ", b"RTIload4p "),
                                 (b"RTIload0n (vdd inp)", b"RTIload0n (vdd inn)"),
                                 (b"RTIload0p ", b"CTINeuOther (a 0) capacitor c=1f\nRTIload0p ")):
            broken=base.replace(old,replacement,1)
            self.assertNotEqual(broken,base)
            with self.assertRaises(ValueError):
                design._add_capacitance(broken,spec)
        with self.assertRaises(ValueError):
            design._add_capacitance(base,dict(spec,branch_capacitance_fF=0.19))


if __name__ == "__main__":
    unittest.main()

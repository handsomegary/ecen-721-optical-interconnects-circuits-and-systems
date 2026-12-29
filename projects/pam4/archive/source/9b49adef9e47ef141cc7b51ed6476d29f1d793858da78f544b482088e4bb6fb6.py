"""Check the generated passive network against every measured 790971 control."""
from collections import Counter, defaultdict
from decimal import Decimal
from hashlib import sha256
from itertools import product
import re
import unittest

import rc_design as design


BYPASS = re.compile(rb"^CTIdegB(\d+)_(\d+) \(([^()\n]+)\) capacitor c=(\S+)\n", re.M)


class BypassTests(unittest.TestCase):
    def test_full_factorial_and_exact_control_mapping(self):
        groups, controls = defaultdict(set), Counter()
        grid, _ = design._grid()
        for idx in design.case_ids():
            case = design.case_spec(idx)
            key = tuple(case[k] for k in ("degeneration_ohm", "parallel_cells", "hold_fF", "bypass_tau_ps"))
            groups[key].add(case["stimulus"])
            control = case["control_case_index"]
            controls[control] += 1
            reference = grid.case_spec(control)
            self.assertEqual(case["control_stage"], "A")
            self.assertEqual(case["control_local_index"], control)
            self.assertEqual(case["control_global_index"], control)
            self.assertEqual(case["control_hardware_group"], reference["hardware_group"])
            for k in ("stage", "source_ohm", "primary_tg_parallel", "load_per_cell_ohm", "parallel_cells",
                      "degeneration_ohm", "hold_fF", "stimulus"):
                self.assertEqual(case[k], reference[k])
            self.assertEqual(case["degeneration_ohm"]*case["bypass_fF"], 1000*case["bypass_tau_ps"])
        self.assertEqual(set(groups), set(product((125,250), (4,6), (2.5,5), (4,8,16))))
        self.assertTrue(all(h == {"plateau", "alternate", "multilevel"} for h in groups.values()))
        self.assertEqual(len(controls), 24)
        self.assertEqual(set(controls.values()), {3})
        for bad in (-1, 72, "0", True, 0.5):
            with self.assertRaises(ValueError):
                design.case_spec(bad)

    def test_reconstruct_all_measured_inputs(self):
        old_hashes = design.prior_input_hashes()
        grid, pins = design._grid()
        seen = set()
        self.assertEqual(len(old_hashes), 735)
        for idx in design.case_ids():
            with self.subTest(idx=idx):
                modified, meta = design.build(idx)
                case = design.case_spec(idx)
                control = case["control_case_index"]
                base, baseline_meta, original_pin = design._control(control)
                self.assertEqual(original_pin, pins[str(control)])
                self.assertIn(original_pin, old_hashes)
                expected = set(product(range(8), range(case["parallel_cells"])))
                for match in BYPASS.finditer(modified):
                    bank, cell = int(match[1]), int(match[2])
                    self.assertIn((bank,cell), expected)
                    expected.remove((bank,cell))
                    self.assertEqual(match[3], f"ti_emitp{bank}_{cell} ti_emitn{bank}_{cell}".encode("ascii"))
                    self.assertEqual(Decimal(match[4].decode()) * Decimal("1e15"), Decimal(case["bypass_fF"]))
                    # Each capacitor must share both terminals with its original resistor.
                    start = modified.rfind(b"\n",0,match.start()-1) + 1
                    prior_line = modified[start:match.start()-1]
                    self.assertEqual(prior_line, f"RTIdeg{bank}_{cell} (".encode() + match[3] +
                                     f") resistor r={case['degeneration_ohm']}".encode())
                self.assertFalse(expected)
                self.assertEqual(BYPASS.sub(b"",modified), base)
                self.assertEqual(sha256(base).hexdigest(), original_pin)
                self.assertEqual(meta["wave"], baseline_meta["wave"])
                self.assertEqual(meta["diagnostic"]["control_sha256"], original_pin)
                self.assertEqual(meta["diagnostic"]["case"], case)
                checksum = sha256(modified).hexdigest()
                self.assertEqual(checksum, meta["portable_sha256"])
                self.assertNotIn(checksum, seen)
                self.assertNotIn(checksum, old_hashes)
                seen.add(checksum)
        self.assertEqual(len(seen), 72)

    def test_guard_rejects_changed_resistor_or_duplicate_cap(self):
        case = design.case_spec(0)
        base, _, _ = design._control(case["control_case_index"])
        tag = b"RTIdeg0_0 "
        start = base.index(tag)
        end = base.index(b"\n", start)
        resistor = base[start:end]
        for bad in (base[:start] + base[end:], base.replace(resistor, resistor+b"\n"+resistor),
                    base.replace(resistor, resistor.replace(b"ti_emitp0_0",b"ti_emitp0_1")),
                    base.replace(resistor, resistor.replace(b"r=125", b"r=250")),
                    base+b"\nCTIdegB0_0 "):
            with self.assertRaises(ValueError):
                design._bypass(bad,case)


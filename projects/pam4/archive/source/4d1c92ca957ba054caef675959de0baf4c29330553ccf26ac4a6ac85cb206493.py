"""Cross-check trial connectivity, pinning, native measurement metadata and the full design matrix."""
from collections import Counter
from hashlib import sha256
from itertools import product
import re
import unittest

import study_design as design


PRESCRIPTIONS = {"RD80": (880, 0.5), "BIAS520": (1100, 0.52), "RD80_BIAS520": (880, 0.52)}


class TestGainDesign(unittest.TestCase):
    def test_pairs_and_histories(self):
        self.assertEqual(design.case_ids(), tuple(range(72)))
        cases = [design.case_spec(i) for i in design.case_ids()]
        self.assertEqual(len({(c["control_case_index"], c["study_mode"]) for c in cases}), 72)
        self.assertEqual(Counter(c["control_case_index"] for c in cases).most_common()[-1][1], 3)
        families = {(c["degeneration_ohm"], c["parallel_cells"], c["hold_fF"], c["study_mode"],
                     c["stimulus"]) for c in cases}
        self.assertEqual(families, set(product((125, 250), (4, 6), (2.5, 5), PRESCRIPTIONS,
                                               ("plateau", "alternate", "multilevel"))))
        for c in cases:
            parent = design._parent()[0].case_spec(c["control_case_index"])
            self.assertEqual(parent["hardware_group"], c["control_hardware_group"])
            self.assertEqual((parent["stimulus"], parent["bypass_tau_ps"]), (c["stimulus"], 4))
            self.assertFalse(c["diagnostic_only"])
            self.assertEqual((c["study_stage"], c["study_account"]), ("B", "first"))
        for bad in (-1, 72, True, "0"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                design.case_spec(bad)

    def test_only_prescribed_components_change_across_all_72_inputs(self):
        seen = set()
        historical = design.prior_input_hashes()
        self.assertEqual(len(historical), 1599)
        for idx in range(72):
            with self.subTest(idx=idx):
                data, meta = design.build(idx)
                case = meta["diagnostic"]["case"]
                base, native_meta, parent_pin = design._control(case["control_case_index"])
                self.assertEqual(sha256(base).hexdigest(), parent_pin)
                self.assertEqual(sha256(data).hexdigest(), meta["portable_sha256"])
                self.assertNotIn(meta["portable_sha256"], seen | historical)
                seen.add(meta["portable_sha256"])
                per_cell_r, bias = PRESCRIPTIONS[case["study_mode"]]
                trial_r = format(per_cell_r/case["parallel_cells"], "g")
                native_r = format(1100/case["parallel_cells"], "g")
                # Independently enumerate all 16 loads. Exact reversible matching proves
                # the clock sources, 63 proxy loads, true SAR and its readback are intact.
                edits = {}
                if per_cell_r != 1100:
                    for bank, side in product(range(8), "pn"):
                        opposite = "n" if side == "p" else "p"
                        output = "in" + opposite if bank == 0 else "ti_buf" + opposite + str(bank)
                        prefix = f"RTIload{bank}{side} (vdd {output}) resistor r="
                        edits[(prefix + trial_r).encode("ascii")] = (prefix + native_r).encode("ascii")
                if bias != 0.5:
                    edits[b"VTIbias (ti_nb 0) vsource dc=0.52"] = b"VTIbias (ti_nb 0) vsource dc=0.5"
                trial_lines = data.splitlines(keepends=True)
                differences = {line.rstrip(b"\n"): original.rstrip(b"\n")
                               for line, original in zip(trial_lines, base.splitlines(keepends=True))
                               if line != original}
                self.assertEqual(differences, edits)
                restored = b"".join(edits.get(line.rstrip(b"\n"), line.rstrip(b"\n"))
                                    + (b"\n" if line.endswith(b"\n") else b"") for line in trial_lines)
                self.assertEqual(restored, base)
                self.assertEqual(len(re.findall(rb"^XTIproxy\d+[pn] ", data, re.M)), 126)
                original_cml = native_meta["diagnostic"]["cml"]
                self.assertEqual(meta["diagnostic"]["cml"],
                                 dict(original_cml, load_per_output_ohm=float(trial_r), tail_gate_bias_V=bias))
                self.assertEqual(meta["wave"], native_meta["wave"])
                self.assertEqual(meta["diagnostic"]["control_sha256"], parent_pin)
                self.assertEqual(meta["diagnostic"]["cml_output_pair"], ["inp", "inn"])
                self.assertEqual(meta["diagnostic"]["secondary_main_pair"], ["mp", "mn"])
                self.assertEqual(meta["diagnostic"]["secondary_low_pair"], ["lp", "ln"])
        self.assertEqual(len(seen), 72)

    def test_reject_unknown_load_bias_or_unrelated_consumers(self):
        case = design.case_spec(6)
        base, _, _ = design._control(case["control_case_index"])
        for broken in (base.replace(b"RTIload6n ", b"RTIload6p ", 1),
                       base.replace(b"RTIload0p (vdd inn)", b"RTIload0p (vdd inp)", 1),
                       base.replace(b"VTIbias (ti_nb 0)", b"VTIbias (other_net 0)", 1),
                       base.replace(b"MTItail4p_2 ", b"MTItail4p_1 ", 1),
                       base.replace(b"ti_emitp4_2 ti_nb 0 0", b"ti_emitp4_2 0 ti_nb 0", 1),
                       base + b"\nRother (ti_nb 0) resistor r=1e9\n"):
            self.assertNotEqual(broken, base)
            with self.assertRaises(ValueError):
                design._change_load_and_bias(broken, case)


if __name__ == "__main__":
    unittest.main()

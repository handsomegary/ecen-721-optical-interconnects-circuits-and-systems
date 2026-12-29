"""Check the 72 full-load inputs against measured physical controls."""
from hashlib import sha256
from itertools import product
import re
import unittest

import drive_degen_design as design


class DriveDegenerationTests(unittest.TestCase):
    def test_grid_and_control_coordinates(self):
        self.assertEqual(design.case_ids(), tuple(range(72)))
        expected = set(product((6, 8, 10), (300, 350, 400, 450), (2.5, 5),
                               ("plateau", "alternate", "multilevel")))
        group_names = set()
        skew, _ = design._sealed_parent()
        for index in design.case_ids():
            case = design.case_spec(index)
            control = skew.case_spec(case["control_case_index"])
            self.assertEqual(control["stage"], "B")
            self.assertEqual(case["control_local_index"], control["index"] - 108)
            self.assertEqual(case["group_index"], index // 3)
            self.assertEqual(case["stimulus"], design.STIMULI[index % 3])
            for key in ("hold_fF", "stimulus", "source_ohm", "load_per_cell_ohm",
                        "primary_nmos_parallel", "primary_pmos_parallel"):
                self.assertEqual(case[key], control[key])
            self.assertEqual((control["degeneration_ohm"], control["parallel_cells"]), (250, 6))
            expected.remove(tuple(case[k] for k in ("parallel_cells", "degeneration_ohm", "hold_fF", "stimulus")))
            group_names.add(case["hardware_group"])
        self.assertFalse(expected)
        self.assertEqual(len(group_names), 24)
        for invalid in (-1, 72, False, 1.0):
            with self.assertRaises(ValueError):
                design.case_spec(invalid)

    def test_exact_cml_only_changes_against_sealed_inputs(self):
        skew, control_pins = design._sealed_parent()
        historical = design.prior_input_hashes()
        self.assertEqual(len(historical), 519)
        old = {i: skew.build(i) for i in range(207, 213)}
        new_pins = set()
        for index in design.case_ids():
            with self.subTest(index=index):
                portable, meta = design.build(index)
                case = design.case_spec(index)
                control_index = case["control_case_index"]
                baseline, original_meta = old[control_index]
                pins = sha256(portable).hexdigest(), sha256(baseline).hexdigest()
                self.assertEqual(meta["portable_sha256"], pins[0])
                self.assertEqual(meta["diagnostic"]["control_sha256"], pins[1])
                self.assertEqual(pins[1], control_pins[str(control_index)])
                self.assertEqual(meta["diagnostic"]["case"], case)
                self.assertEqual(meta["wave"], original_meta["wave"])
                self.assertEqual(meta["diagnostic"]["winner_portable_sha256"],
                                 original_meta["diagnostic"]["winner_portable_sha256"])
                self.assertEqual(meta["diagnostic"]["cml"]["pairs_per_bank"], case["parallel_cells"])
                self.assertEqual(meta["diagnostic"]["cml"]["source_degeneration_per_pair_ohm"], case["degeneration_ohm"])
                cells = case["parallel_cells"]
                load = f'{1100/cells:g}'.encode()
                deg = str(case["degeneration_ohm"]).encode()
                self.assertEqual(meta["diagnostic"]["cml"]["load_per_output_ohm"], float(load))
                # Reconstruct the exact measured input by removing added CML
                # cells and undoing just the changed resistor values. Compare
                # all other bytes, including the switch array, copies of the
                # ADC input load, clock and source cards.
                rebuilt = []
                replicas = {}
                loads = set()
                for line in portable.splitlines(keepends=True):
                    name = line.partition(b" ")[0]
                    if re.fullmatch(rb"RTIload[0-7][pn]", name):
                        self.assertNotIn(name, loads)
                        loads.add(name)
                        self.assertTrue(line.endswith(b"resistor r=" + load + b"\n"))
                        rebuilt.append(line.replace(b"r=" + load + b"\n", b"r=183.333\n"))
                        continue
                    cell = re.fullmatch(rb"(MTIin[0-7][pn]|MTItail[0-7][pn]|RTIdeg[0-7])_(\d+)", name)
                    if cell:
                        stem, number = cell.groups()
                        group = replicas.setdefault(stem, {})
                        self.assertNotIn(int(number), group)
                        group[int(number)] = line
                        if stem.startswith(b"RTIdeg"):
                            self.assertTrue(line.endswith(b"resistor r=" + deg + b"\n"))
                            line = line.replace(b"r=" + deg + b"\n", b"r=250\n")
                        if int(number) >= 6:
                            continue
                    rebuilt.append(line)
                self.assertEqual(len(loads), 16)
                self.assertEqual(len(replicas), 40)
                for group in replicas.values():
                    self.assertEqual(set(group), set(range(cells)))
                    for number, line in group.items():
                        # Only the cell number in its instance and source
                        # terminal identifiers may differ between replicas.
                        self.assertEqual(line, re.sub(rb"_0(?=[ )])", b"_" + str(number).encode(), group[0]))
                self.assertTrue(b"".join(rebuilt) == baseline, "Unintended change outside CML cells or resistor values")
                self.assertNotIn(pins[0], historical)
                new_pins.add(pins[0])
        self.assertEqual(len(new_pins), 72)

    def test_cached_control_metadata_is_independent(self):
        _, changed = design.build(0)
        changed["wave"]["saved_signals"].clear()
        changed["diagnostic"]["cml"].clear()
        _, fresh = design.build(0)
        self.assertTrue(fresh["wave"]["saved_signals"])
        self.assertEqual(fresh["diagnostic"]["cml"]["pairs_per_bank"], 6)


if __name__ == "__main__":
    unittest.main()

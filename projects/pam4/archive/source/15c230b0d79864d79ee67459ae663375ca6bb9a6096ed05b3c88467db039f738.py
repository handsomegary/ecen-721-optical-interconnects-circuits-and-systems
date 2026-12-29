"""Verify the exact physical difference from each retained full-load control."""

from copy import deepcopy
from hashlib import sha256
import re
import unittest
from unittest.mock import patch

import drive_design as design


class FullLoadDesignTests(unittest.TestCase):
    def test_histories_and_index_bounds(self):
        specs = [design.case_spec(i) for i in design.case_ids()]
        self.assertEqual([s['parent_case_index'] for s in specs], [12, 13, 14])
        self.assertEqual([s['stimulus'] for s in specs], list(design.STIMULI))
        for spec in specs:
            self.assertEqual((spec['hardware_group'], spec['parallel_cells'], spec['source_ohm'],
                              spec['hold_fF'], spec['diagnostic_only']), ('L1100_D250_X4', 4, 1, 5, False))
        for bad in (-1, 3, True, 1., None):
            with self.assertRaises(ValueError):
                design.case_spec(bad)

    def test_all_three_histories_exactly_match_control_outside_four_cell_change(self):
        pins = []
        for index in design.case_ids():
            spec = design.case_spec(index)
            control, old = design.parent_design().build(spec['parent_case_index'])
            changed, new = design.build(index)
            ctrl_lines = control.decode('ascii').splitlines(keepends=True)
            additions, resistors = {}, {}
            # Enumerate every expected additional card from the existing
            # device templates, independently of the drive generator.
            for line in ctrl_lines:
                m = re.match(r'^(?:MTI(?:in|tail)\d[pn]|RTIdeg\d)_0 ', line)
                if m:
                    for cell in (2, 3):
                        duplicate = re.sub(r'_0(?=[ )])', '_' + str(cell), line)
                        additions[duplicate.split()[0]] = duplicate
                if re.match(r'^RTIload\d[pn] ', line):
                    self.assertTrue(line.endswith('resistor r=550\n'))
                    resistors[line.split()[0]] = line
            self.assertEqual((len(additions), len(resistors)), (80, 16))

            original_order = []
            for line in changed.decode('ascii').splitlines(keepends=True):
                name = line.partition(' ')[0]
                if name in additions:
                    self.assertTrue(line == additions.pop(name), 'Unexpected replicated transistor or resistor')
                elif name in resistors:
                    old_line = resistors.pop(name)
                    self.assertTrue(line == old_line.replace('r=550\n', 'r=275\n'), 'Unexpected output loading')
                    original_order.append(old_line)
                else:
                    original_order.append(line)
            self.assertFalse(additions or resistors, 'Missing physical cell or scaled output resistor')
            self.assertTrue(''.join(original_order).encode('ascii') == control, 'Changed full-load topology or protocol')
            self.assertEqual(len(re.findall(rb'^XTIproxy\d+[pn] ', changed, re.M)), 126)
            pin = sha256(changed).hexdigest()
            pins.append(pin)
            expected_meta = deepcopy(old)
            expected_meta['portable_sha256'] = pin
            expected_meta['diagnostic'].update(case=spec, parent_portable_sha256=design.CONTROL_PINS[index])
            expected_meta['diagnostic']['cml'].update(pairs_per_bank=4, load_per_output_ohm=275)
            self.assertTrue(new == expected_meta, 'Modified acquisition or scorekeeping metadata')
        self.assertEqual(len(set(pins)), 3)
        self.assertFalse(set(pins) & set(design.CONTROL_PINS))

    def test_changed_full_load_control_is_rejected(self):
        parent = design.parent_design()
        original, meta = parent.build(12)
        with patch.object(parent, 'build', return_value=(original + b'\n', meta)):
            with self.assertRaisesRegex(ValueError, 'reference input'):
                design.build(0)


if __name__ == '__main__':
    unittest.main()

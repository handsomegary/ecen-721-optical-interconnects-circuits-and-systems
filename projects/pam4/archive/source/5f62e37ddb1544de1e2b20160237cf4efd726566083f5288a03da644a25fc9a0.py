"""Cross-check the physical grid against an independent edit of the sealed X2 control."""
from hashlib import sha256
from itertools import product
import re
import unittest

import grid_design as design


def expected_deck(original, settings):
    """Only these primary and CML cards are allowed to differ from X2."""
    tg = settings['primary_tg_parallel']
    cells = settings['parallel_cells']
    cap = settings['hold_fF']
    deg = settings['degeneration_ohm']
    output_r = settings['load_per_cell_ohm'] / cells
    changed = []
    expanded = dict(gates=0, loads=0, caps=0, cell_pairs=0, resistors=0)

    def clone_cell(line, cell):
        return re.sub(rb'_1(?=[ )])', b'_' + str(cell).encode('ascii'), line)

    input_templates = {}
    for line in original.splitlines(keepends=True):
        name, space, rest = line.partition(b' ')
        if re.fullmatch(rb'MTI1[NP][0-7][pn]', name):
            changed.append(line)
            for copy in range(2, tg + 1):
                changed.append(name + f'_hold{copy}'.encode() + space + rest)
            expanded['gates'] += 1
        elif re.fullmatch(rb'CTI1[0-7][pn]', name):
            assert line.endswith(b'capacitor c=5e-15\n')
            changed.append(line.removesuffix(b'c=5e-15\n') + f'c={cap}e-15\n'.encode())
            expanded['caps'] += 1
        elif re.fullmatch(rb'RTIload[0-7][pn]', name):
            assert line.endswith(b'resistor r=550\n')
            changed.append(line.removesuffix(b'r=550\n') + f'r={output_r:g}\n'.encode())
            expanded['loads'] += 1
        elif re.fullmatch(rb'MTIin[0-7][pn]_1', name):
            input_templates[name[len(b'MTIin'):]] = line
            changed.append(line)
        elif re.fullmatch(rb'MTItail[0-7][pn]_1', name):
            changed.append(line)
            pair = input_templates.pop(name[len(b'MTItail'):])
            for cell in range(2, cells):
                changed.extend((clone_cell(pair, cell), clone_cell(line, cell)))
            expanded['cell_pairs'] += 1
        elif re.fullmatch(rb'RTIdeg[0-7]_[01]', name):
            assert line.endswith(b'resistor r=250\n')
            deg_line = line.removesuffix(b'r=250\n') + f'r={deg}\n'.encode()
            changed.append(deg_line)
            if name.endswith(b'_1'):
                for cell in range(2, cells):
                    changed.append(clone_cell(deg_line, cell))
            expanded['resistors'] += 1
        else:
            changed.append(line)
    assert not input_templates
    assert expanded == dict(gates=32, loads=16, caps=16, cell_pairs=16, resistors=16)
    return b''.join(changed)


class GridDesignTests(unittest.TestCase):
    def test_matched_three_history_groups_and_complementary_stage_b(self):
        self.assertEqual(design.case_ids(), tuple(range(216)))
        self.assertEqual(design.CASES_PER_STAGE, 108)
        all_tuples = set()
        for group in range(72):
            specs = [design.case_spec(i) for i in range(3*group, 3*group+3)]
            self.assertEqual([s['stimulus'] for s in specs], list(design.STIMULI))
            self.assertEqual([s['parent_case_index'] for s in specs], [12, 13, 14])
            self.assertEqual([s['x4_control_case_index'] for s in specs], [0, 1, 2])
            self.assertEqual({s['group_index'] for s in specs}, {group})
            self.assertEqual({s['stage'] for s in specs}, {'A' if group < 36 else 'B'})
            self.assertEqual(len({s['hardware_group'] for s in specs}), 1)
            for s in specs:
                self.assertEqual(s['source_ohm'], 1)
                self.assertIs(s['diagnostic_only'], False)
            all_tuples.add(tuple(specs[0][k] for k in ('load_per_cell_ohm', 'degeneration_ohm',
                                'parallel_cells', 'primary_tg_parallel', 'hold_fF')))
        stage_a = set(product((1100,), (125,250), (3,4,6), (2,3), (2.5,5,7.5)))
        stage_b = set(product((1060,1140), (250,), (3,4,6), (2,3), (2.5,5,7.5)))
        self.assertEqual(all_tuples, stage_a | stage_b)
        self.assertFalse(stage_a & stage_b)
        for invalid in (True, -1, 216, 1.5, None):
            with self.assertRaises(ValueError):
                design.case_spec(invalid)

    def test_every_grid_input_only_changes_named_primary_and_cml_devices(self):
        old = design.drive_design().parent_design()
        controls = [old.build(12+i) for i in range(3)]
        pins = set()
        for i in design.case_ids():
            with self.subTest(index=i):
                spec = design.case_spec(i)
                before, base_meta = controls[i % 3]
                data, meta = design.build(i)
                # A boolean assertion avoids printing proprietary netlist text on failure.
                self.assertTrue(data == expected_deck(before, spec), 'Changed acquisition, load or SAR circuit')
                self.assertEqual(meta['wave'], base_meta['wave'])
                self.assertEqual(meta['diagnostic']['case'], spec)
                self.assertEqual(meta['diagnostic']['parent_portable_sha256'], sha256(before).hexdigest())
                for k in base_meta['diagnostic']:
                    if k not in ('case','cml'):
                        self.assertEqual(meta['diagnostic'][k], base_meta['diagnostic'][k])
                cml = meta['diagnostic']['cml']
                self.assertEqual(cml['pairs_per_bank'], spec['parallel_cells'])
                self.assertEqual(cml['source_degeneration_per_pair_ohm'], spec['degeneration_ohm'])
                self.assertEqual(cml['load_per_output_ohm'],
                                 float(format(spec['load_per_cell_ohm']/spec['parallel_cells'], 'g')))
                self.assertEqual(len(re.findall(rb'^XTIproxy\d+[pn] ', data, re.M)), 126)
                pin = sha256(data).hexdigest()
                self.assertEqual(meta['portable_sha256'], pin)
                pins.add(pin)
        self.assertEqual(len(pins), 216)
        self.assertEqual(len(design.prior_input_hashes()),87)
        self.assertFalse(pins & design.prior_input_hashes())

    def test_metadata_is_independent_and_partial_sampler_is_rejected(self):
        data, meta = design.build(0)
        meta['wave']['saved_signals'].clear()
        meta['diagnostic']['cml'].clear()
        repeated, fresh = design.build(0)
        self.assertTrue(repeated == data)
        self.assertTrue(fresh['wave']['saved_signals'])
        self.assertEqual(fresh['diagnostic']['cml']['pairs_per_bank'], 3)
        with self.assertRaisesRegex(ValueError, 'Incomplete primary sampler'):
            design._parallel_gates(b'', 3)


if __name__ == '__main__':
    unittest.main()


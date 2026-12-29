"""Physical topology and byte-for-byte control comparisons for both interventions."""

from hashlib import sha256
import json
import re
import unittest

import hold_design as hold


class HoldDesignTests(unittest.TestCase):
    def test_six_complete_histories_and_index_validation(self):
        for group in hold.CML_GROUP_IDS:
            cases = [hold.case_spec(group, i) for i in hold.case_ids()]
            for variant, (tg, cap) in enumerate(((2, 5), (1, 2.5))):
                trio = cases[3*variant:3*variant+3]
                self.assertEqual([c['stimulus'] for c in trio], list(hold.STIMULI))
                self.assertEqual([c['parent_case_index'] for c in trio], list(range(group*3, group*3+3)))
                self.assertEqual({(c['source_ohm'], c['primary_tg_parallel'], c['hold_fF']) for c in trio},
                                 {(1, tg, cap)})
                self.assertEqual(len({c['hardware_group'] for c in trio}), 1)
            self.assertNotEqual(cases[0]['hardware_group'], cases[3]['hardware_group'])
        for bad in (-1, 6, True, 0.0, '2'):
            with self.assertRaises(ValueError):
                hold.case_spec(bad, 0)
            with self.assertRaises(ValueError):
                hold.case_spec(0, bad)

    def test_only_intended_devices_change_for_all_possible_parents(self):
        source = hold.parent_design()
        auth = json.loads((hold.base_package()/'AUTHORIZATION.json').read_bytes())
        old_pins = set(auth['portable_sha256'].values()) | set(auth['excluded_prior_inputs'])
        new_pins = set()
        for group in hold.CML_GROUP_IDS:
            for index in hold.case_ids():
                spec = hold.case_spec(group, index)
                parent, original = source.build(spec['parent_case_index'])
                data, result = hold.build(group, index)
                pin = sha256(data).hexdigest()
                self.assertEqual(pin, result['portable_sha256'])
                self.assertNotIn(pin, old_pins | new_pins)
                new_pins.add(pin)
                self.assertEqual(result['wave'], original['wave'])
                diagnostic = dict(result['diagnostic'])
                self.assertEqual(diagnostic.pop('parent_portable_sha256'), sha256(parent).hexdigest())
                self.assertEqual(diagnostic.pop('case'), spec)
                self.assertEqual(diagnostic, {k:v for k,v in original['diagnostic'].items() if k != 'case'})
                if index < 3:
                    # Each new device has the complete original terminals and card.
                    pattern = rb'^(MTI1[NP][0-7][pn])( [^\r\n]+)\n\1_hold2\2$'
                    restored, edits = re.subn(pattern, rb'\1\2', data, flags=re.M)
                    self.assertEqual(edits, 32)
                else:
                    pattern = rb'^(CTI1([0-7])([pn]) \(ti_h1\3\2 0\) capacitor c=)2\.5e-15$'
                    restored, edits = re.subn(pattern, rb'\g<1>5e-15', data, flags=re.M)
                    self.assertEqual(edits, 16)
                self.assertEqual(restored, parent)
        self.assertEqual(len(new_pins), 36)

    def test_missing_or_rewired_primary_element_is_rejected(self):
        data, _ = hold.parent_design().build(0)
        for index, anchor in ((0, b'MTI1P7n '), (3, b'CTI17n ')):
            spec = hold.case_spec(0, index)
            with self.assertRaises(ValueError):
                hold._edit_sampler(data.replace(anchor, b'missing ', 1), spec)
            with self.assertRaises(ValueError):
                hold._edit_sampler(data.replace(anchor+b'(ti_h1n7 ', anchor+b'(ti_h1p7 ', 1), spec)


if __name__ == '__main__':
    unittest.main()

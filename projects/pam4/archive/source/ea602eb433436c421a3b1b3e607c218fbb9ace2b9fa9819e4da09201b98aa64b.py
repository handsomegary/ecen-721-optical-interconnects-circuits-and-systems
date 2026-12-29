"""Check the diagnostic input against its matched sealed parent for every history."""

from copy import deepcopy
from hashlib import sha256
import json
import re
import unittest

import load_design as design


class LoadDesignTests(unittest.TestCase):
    def test_history_mapping_and_bounds(self):
        for group in design.CML_GROUP_IDS:
            specs = [design.case_spec(group, i) for i in design.case_ids()]
            self.assertEqual([c['stimulus'] for c in specs], list(design.STIMULI))
            self.assertEqual([c['parent_case_index'] for c in specs], list(range(3*group, 3*group+3)))
            for spec in specs:
                self.assertEqual((spec['source_ohm'],spec['hold_fF'],spec['diagnostic_only']), (1,5,True))
        for bad in (-1, 6, True, 1., None):
            with self.assertRaises(ValueError):
                design.case_spec(bad, 0)
        for bad in (-1, 3, True, 1., None):
            with self.assertRaises(ValueError):
                design.case_spec(0, bad)

    def test_all_paired_inputs_remove_only_the_selected_bank_proxy_cards(self):
        auth = json.loads((design.base_package()/'AUTHORIZATION.json').read_bytes())
        controls = set(auth['portable_sha256'].values()) | set(auth['excluded_prior_inputs'])
        unique = set()
        all_proxies = {(i,s) for i in range(1,64) for s in (b'p',b'n')}
        remove = {(i,s) for i,s in all_proxies if i % 8 == 0}
        prefix = re.compile(rb'^XTIproxy(\d+)([pn]) ')
        for group in design.CML_GROUP_IDS:
            for i in design.case_ids():
                spec = design.case_spec(group, i)
                original, meta0 = design.parent_design().build(spec['parent_case_index'])
                reduced, meta = design.build(group, i)
                expected, proxy_ids = [], []
                for line in original.splitlines(keepends=True):
                    m = prefix.match(line)
                    if m:
                        key = (int(m[1]), m[2])
                        proxy_ids.append(key)
                        if key in remove:
                            continue
                    expected.append(line)
                self.assertEqual(set(proxy_ids), all_proxies)
                self.assertEqual(len(proxy_ids), 126)
                self.assertEqual(len(remove), 14)
                # A byte mismatch here covers modifications to any SAR element,
                # stimulus, phase, CML element or observation in the control.
                self.assertTrue(reduced == b''.join(expected), (group, i))
                other_proxies = [prefix.match(l) for l in reduced.splitlines() if l.startswith(b'XTIproxy')]
                self.assertEqual({(int(m[1]),m[2]) for m in other_proxies}, all_proxies-remove)
                self.assertEqual(len(other_proxies), 112)
                pin = sha256(reduced).hexdigest()
                self.assertNotIn(pin, controls|unique)
                unique.add(pin)
                expected_meta = deepcopy(meta0)
                expected_meta['diagnostic']['case'] = spec
                expected_meta['diagnostic']['parent_portable_sha256'] = meta0['portable_sha256']
                expected_meta['portable_sha256'] = pin
                self.assertTrue(meta == expected_meta, 'Metadata outside the diagnostic input binding changed')
        self.assertEqual(len(unique), 18)

    def test_rewired_or_duplicate_proxy_aborts_before_build(self):
        original, _ = design.parent_design().build(0)
        for invalid in (original.replace(b'XTIproxy8p (inp ',b'XTIproxy8p (inn ',1),
                        original + b'\nXTIproxy8p duplicate\n'):
            with self.assertRaisesRegex(ValueError, 'topology'):
                design._remove_bank0_proxies(invalid)


if __name__ == '__main__':
    unittest.main()

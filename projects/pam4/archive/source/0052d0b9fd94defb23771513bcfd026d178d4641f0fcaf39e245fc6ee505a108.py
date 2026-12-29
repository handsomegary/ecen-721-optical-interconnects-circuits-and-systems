"""Test added capacitance matrices and preserve all native waveforms and scoring inputs."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import unittest

import study_case as case
import study_design as design

CAP = re.compile(rb"^CTIcancel([BH])([0-7])([pn]) \((\w+) (\w+)\) capacitor c=0\.15f$", re.M)


class PrimaryCancellation(unittest.TestCase):
    def test_complete_bound_control_and_signed_load_matrix(self):
        auth = json.loads((Path(__file__).parent/"AUTHORIZATION.json").read_bytes())
        original_pins = design.prior_input_hashes()
        fresh = set()
        controls = set()
        for i in design.case_ids():
            pin = auth["portable_sha256"][str(i)]
            data, meta = case.bound_input(i, pin)
            spec = design.case_spec(i)
            base, baseline, native_pin = design._control(spec["control_case_index"])
            self.assertEqual(native_pin, auth["controls"][str(i)]["control_sha256"])
            self.assertEqual(spec["cancel_cap_fF"], 0.15)
            self.assertEqual(meta["wave"], baseline["wave"])
            # Remove only marked capacitor cards; all native source/clock/SAR/loading bytes must match.
            self.assertEqual(re.sub(rb"^CTIcancel[^\r\n]*\n", b"", data, flags=re.M), base)
            caps = CAP.findall(data)
            mode = spec["study_mode"]
            self.assertEqual(len(caps), 32 if mode == "DIAG" else 16)
            diagonal_units = Counter()
            for kind, bank, side, node, partner in caps:
                bus = b"ti_bus"+side
                hold = b"ti_h1"+side+bank
                if kind == b"B":
                    self.assertEqual((mode, node, partner), ("DIAG", bus, b"0"))
                else:
                    self.assertEqual(node, hold)
                    other = b"ti_bus"+(b"p" if side == b"n" else b"n")
                    self.assertEqual(partner, {"SAME":bus,"CROSS":other,"DIAG":b"0"}[mode])
                diagonal_units[node] += 1
                if partner != b"0":
                    diagonal_units[partner] += 1
            expected = {b"ti_h1"+s+str(bank).encode():1 for bank in range(8) for s in (b"p",b"n")}
            expected.update({b"ti_busp":8,b"ti_busn":8})
            self.assertEqual(dict(diagonal_units), expected)
            self.assertEqual(sha256(data).hexdigest(), pin)
            controls.add(native_pin)
            fresh.add(pin)
        self.assertEqual((len(controls),len(fresh),len(original_pins)), (24,72,1959))
        self.assertTrue(fresh.isdisjoint(original_pins))

    def test_wiring_validation_rejects_truncated_or_rewired_bank(self):
        base, _, _ = design._control(0)
        with self.assertRaisesRegex(ValueError,"inventory"):
            design.add_primary_caps(design.PRIMARY_UNIT.sub(b"",base,count=1),"DIAG")
        first = design.PRIMARY_UNIT.search(base)
        altered = first[0].replace(b"ti_busp",b"ti_busn")
        self.assertNotEqual(first[0], altered)
        with self.assertRaisesRegex(ValueError,"wiring"):
            design.add_primary_caps(base.replace(first[0],altered,1),"CROSS")
        with self.assertRaises(ValueError):
            design.add_primary_caps(base,"UNKNOWN")
        with self.assertRaises(ValueError):
            design.add_primary_caps(design.add_primary_caps(base,"DIAG"),"SAME")

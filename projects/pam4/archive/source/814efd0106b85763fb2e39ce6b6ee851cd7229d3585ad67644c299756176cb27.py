import unittest
from hashlib import sha256
import study_case as case
import study_design as design


class PhysicalTransfer(unittest.TestCase):
    def test_physical_decks(self):
        parent,_=design.dummy_package()
        acquisition,_=parent._parent()
        pins=set()
        for i in range(72):
            spec=design.case_spec(i)
            original,_,_=design._control(spec["control_case_index"])
            expected=acquisition.resize_secondary(original)
            if spec["study_mode"] in ("PARK","ANTI"):
                expected=parent.add_dummies(expected,spec["study_mode"])
            pin=sha256(expected).hexdigest()
            actual,meta=case.bound_input(i,pin)
            self.assertEqual(actual,expected)
            self.assertFalse(meta["diagnostic"]["case"]["diagnostic_only"])
            self.assertNotIn(pin, design.prior_input_hashes())
            self.assertNotIn(pin,pins)
            pins.add(pin)
        self.assertEqual(len(pins),72)

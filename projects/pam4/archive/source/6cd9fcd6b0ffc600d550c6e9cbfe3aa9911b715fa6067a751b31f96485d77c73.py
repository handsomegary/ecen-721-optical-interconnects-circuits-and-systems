from hashlib import sha256
from pathlib import Path
import unittest
from unittest.mock import patch

import audit


class ChronologyTests(unittest.TestCase):
    def test_missing_prefix_is_not_a_known_correct_prefix(self):
        bits = [0, 1, 0, None, 0, 0, 0]
        result = audit.prefix_status(bits, 42, 1)
        self.assertFalse(result["known"])
        self.assertEqual(result["missing_bits"], [3])
        self.assertEqual(result["mismatched_known_bits"], [])
        self.assertFalse(result["fully_correct"])

    def test_absent_register_and_invalid_raw_are_preserved_or_rejected(self):
        arm = {"registered_error": None, "raw_bits_msb_to_lsb": [None]*7}
        rows = [{"conversion":index,"expected_code":42,"registered_565_code":None,"registered_error":None} for index in range(12)]
        raw = [{"conversion":index,"bits_msb_to_lsb":[None]*7} for index in range(12)]
        case = {"codes":rows,"raw_decisions":raw}
        self.assertIsNone(audit.code_record(case,0,arm,42)["registered"])
        raw[0]["bits_msb_to_lsb"][0] = True
        with self.assertRaises(ValueError):
            audit.code_record(case,0,arm,42)

    def test_changed_digest_fails_before_parsing(self):
        data = b'{"measurement":42}'
        with patch.object(Path,"read_bytes",return_value=data):
            self.assertEqual(audit.read_pinned(Path("source.json"),sha256(data).hexdigest()),{"measurement":42})
            with self.assertRaises(ValueError):
                audit.read_pinned(Path("source.json"),"0"*64)

    def test_sparse_command_preserves_indeterminate_state(self):
        voltage = dict(mp=0.7,mn=0.7,sensep=0.8,sensen=0.8,c2z=0.778,cb2z=0.186,
                       c2o=0.085,cb2o=0.803,b2p=0.415,b2n=0.470,rhi=0.482,rlo=0.418)
        point = dict(time_s=453.5e-12,trace_bracket_s=[453.4e-12,453.6e-12],
                     voltage_V=voltage,mp_minus_mn_V=0.0,sensep_minus_sensen_V=0.0,rawp_minus_rawn_V=0.0)
        record = audit.point_record(point,0.0,1)
        self.assertEqual(record["offset_ps"],453.5)
        self.assertEqual(record["command"],"indeterminate")
        self.assertIsNone(record["bottom_minus_selected_mV"])
        self.assertIsNone(record["bottom_on_selected_side"])
        point["sensep_minus_sensen_V"] = float("nan")
        with self.assertRaises(ValueError):
            audit.point_record(point,0.0,1)

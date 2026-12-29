"""Verify replica polarity, disabled gates, geometry, pin bindings and unchanged native signal path."""
from hashlib import sha256
import json
from pathlib import Path
import re
import unittest

import study_case as case
import study_design as design

REPLICA = re.compile(
    rb"^MTIreplica([NP])([0-7])([pn])_([123]) \(([^)]+)\) ([^\r\n]+)$", re.M)


class OffSwitchReplica(unittest.TestCase):
    def test_all_cases_preserve_native_sampling_and_match_replica_geometry(self):
        auth = json.loads((Path(__file__).parent/"AUTHORIZATION.json").read_bytes())
        fresh, controls = set(), set()
        for i in range(72):
            spec = design.case_spec(i)
            mode = spec["study_mode"]
            native, native_meta, native_pin = design._control(spec["control_case_index"])
            pin = auth["portable_sha256"][str(i)]
            trial, meta = case.bound_input(i, pin)
            self.assertEqual(meta["wave"], native_meta["wave"])
            self.assertEqual(spec["replica_crossed"], mode != "SAME3")
            self.assertEqual(spec["replica_tg_parallel"], 1 if mode == "CROSS1" else 3)
            native_parts = {}
            for m in design.PRIMARY_UNIT.finditer(native):
                num = m[4][-1:] if m[4] else b"1"
                native_parts[m[1], m[2], m[3], num] = m[6]
            expected = {key for key in native_parts if mode != "CROSS1" or key[-1] == b"1"}
            seen = set()
            for m in REPLICA.finditer(trial):
                kind, bank, side, num = key = m.group(1, 2, 3, 4)
                rail = b"0" if kind == b"N" else b"vdd"
                peer = side if mode == "SAME3" else {b"p":b"n", b"n":b"p"}[side]
                self.assertEqual(m[5].split(), [b"ti_h1"+side+bank, rail, b"ti_bus"+peer, rail])
                self.assertTrue(m[6] == native_parts[key], "Replica sizing/model differs from its native unit")
                self.assertNotIn(key, seen)
                seen.add(key)
            self.assertEqual(seen, expected)
            self.assertEqual(len(seen), 32 if mode == "CROSS1" else 96)
            stripped = re.sub(rb"^MTIreplica[^\r\n]*\n", b"", trial, flags=re.M)
            self.assertEqual(sha256(stripped).hexdigest(), native_pin)
            self.assertEqual(sha256(trial).hexdigest(), pin)
            controls.add(native_pin)
            fresh.add(pin)
        prior = design.prior_input_hashes()
        self.assertEqual((len(fresh), len(controls), len(prior)), (72,24,2031))
        self.assertTrue(fresh.isdisjoint(prior))

    def test_unknown_wiring_duplicate_addition_and_missing_geometry_fail_closed(self):
        base, _, _ = design._control(design.case_spec(0)["control_case_index"])
        with self.assertRaisesRegex(ValueError,"inventory"):
            design.add_off_replicas(design.PRIMARY_UNIT.sub(b"",base,count=1),"CROSS1")
        m = design.PRIMARY_UNIT.search(base)
        changed = m[0].replace(b"ti_busp", b"ti_busn")
        self.assertNotEqual(changed, m[0])
        with self.assertRaisesRegex(ValueError,"wiring"):
            design.add_off_replicas(base.replace(m[0],changed,1),"SAME3")
        with self.assertRaisesRegex(ValueError,"collision"):
            design.add_off_replicas(design.add_off_replicas(base,"SAME3"),"CROSS3")
        with self.assertRaises(ValueError):
            design.add_off_replicas(base,"unknown")

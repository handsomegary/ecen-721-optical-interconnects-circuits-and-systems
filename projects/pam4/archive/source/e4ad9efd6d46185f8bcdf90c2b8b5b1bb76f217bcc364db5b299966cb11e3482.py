"""Verify every 794080 control, generated bridge, historical pin and unchanged deck."""
from collections import Counter, defaultdict
from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
from itertools import product
import re
import unittest
from unittest.mock import patch

import shunt_design as design


BRIDGE = re.compile(rb"^RTIshunt([0-7]) \((\w+) (\w+)\) resistor r=([0-9.]+)\n", re.M)


class ShuntDesignTests(unittest.TestCase):
    def test_physical_factorial_and_sealed_control_mapping(self):
        rc, _ = design._parent()
        controls, histories = Counter(), defaultdict(set)
        self.assertEqual(design.case_ids(), tuple(range(72)))
        for index in design.case_ids():
            case = design.case_spec(index)
            control = case["control_case_index"]
            factors = tuple(case[key] for key in ("degeneration_ohm", "parallel_cells", "hold_fF", "shunt_ratio"))
            histories[factors].add(case["stimulus"])
            controls[control] += 1
            parent = rc.case_spec(control)
            self.assertEqual(case["control_global_index"], control)
            self.assertEqual(case["control_local_index"], control)
            self.assertEqual(case["control_stage"], "A")
            self.assertEqual(case["control_hardware_group"], parent["hardware_group"])
            for key in ("stage", "source_ohm", "stimulus", "bypass_tau_ps", "bypass_fF", "primary_tg_parallel",
                        "load_per_cell_ohm", "parallel_cells", "hold_fF", "degeneration_ohm"):
                self.assertEqual(case[key], parent[key])
            self.assertEqual(case["bypass_tau_ps"], 4)
        self.assertEqual(set(histories), set(product((125, 250), (4, 6), (2.5, 5), (6, 10, 18))))
        self.assertTrue(all(s == {"plateau", "alternate", "multilevel"} for s in histories.values()))
        self.assertEqual(set(controls), {9 * i + history for i in range(8) for history in range(3)})
        self.assertEqual(set(controls.values()), {3})
        for index in (-1, 72, "0", False, 0.0):
            with self.assertRaises(ValueError):
                design.build(index)

    def test_all_inputs_add_eight_bridges_and_restore_the_exact_control(self):
        rc, pins = design._parent()
        prior = design.prior_input_hashes()
        self.assertEqual(len(prior), 879)
        self.assertEqual(len(prior & rc.prior_input_hashes()), 735)
        self.assertTrue(set(pins.values()) <= prior)
        generated = set()
        for idx in design.case_ids():
            with self.subTest(idx=idx):
                netlist, meta = design.build(idx)
                case = design.case_spec(idx)
                ref = case["control_case_index"]
                original, original_meta = rc.build(ref)
                ratio = case["shunt_ratio"]
                side = Decimal("275" if case["parallel_cells"] == 4 else "183.333")
                shunt_ohm = side * ratio
                self.assertEqual(Decimal(str(case["shunt_ohm"])), shunt_ohm)
                self.assertEqual(case["nominal_diff_fraction"], ratio / (ratio + 2))
                self.assertEqual(sha256(original).hexdigest(), pins[str(ref)])
                self.assertEqual(meta["diagnostic"]["control_sha256"], pins[str(ref)])
                self.assertEqual(meta["diagnostic"]["case"], case)
                self.assertEqual(meta["wave"], original_meta["wave"])
                actual_banks = []
                for match in BRIDGE.finditer(netlist):
                    bank = int(match[1])
                    actual_banks.append(bank)
                    p = ("inp" if bank == 0 else f"ti_bufp{bank}").encode()
                    n = ("inn" if bank == 0 else f"ti_bufn{bank}").encode()
                    self.assertEqual((match[2], match[3]), (p, n))
                    self.assertEqual(Decimal(match[4].decode()), shunt_ohm)
                    for label, node in ((b"n", p), (b"p", n)):
                        original_load = b"RTIload%d%s (vdd %s) resistor r=%s\n" % (bank, label, node, str(side).encode())
                        self.assertEqual(netlist.count(original_load), 1)
                self.assertEqual(sorted(actual_banks), list(range(8)))
                self.assertEqual(netlist.count(b"\nRTIshunt"), 8)
                self.assertEqual(BRIDGE.sub(b"", netlist), original)
                checksum = sha256(netlist).hexdigest()
                self.assertEqual(checksum, meta["portable_sha256"])
                self.assertNotIn(checksum, prior)
                self.assertNotIn(checksum, generated)
                generated.add(checksum)
        self.assertEqual(len(generated), 72)

    def test_invalid_loads_collisions_and_wrong_sizing(self):
        case = design.case_spec(0)
        base, _, _, _ = design._control(case["control_case_index"])
        load = b"RTIload0n (vdd inp) resistor r=275"
        for bad in (base.replace(load, b""), base.replace(load, load + b"\n" + load),
                    base.replace(load, load.replace(b" inp", b" inn")),
                    base.replace(load, load.replace(b"275", b"270")),
                    base + b"\nRTIload8n (vdd inp) resistor r=275\n",
                    base + b"\nRTIshunt0 (inp inn) resistor r=1000\n"):
            with self.assertRaises(ValueError):
                design._shunt(bad, case)
        for key, value in (("shunt_ratio", 0), ("shunt_ratio", 6.0), ("shunt_ohm", 275),
                           ("nominal_diff_fraction", 0.5)):
            with self.assertRaises(ValueError):
                design._shunt(base, dict(case, **{key: value}))

    def test_changed_control_hash_and_duplicate_portable_rejected(self):
        rc, pins = design._parent()
        index = design.case_spec(0)["control_case_index"]
        data, meta = rc.build(index)
        dirty_meta = deepcopy(meta)
        dirty_meta["portable_sha256"] = "0" * 64
        with patch.object(rc, "build", return_value=(data, dirty_meta)):
            with self.assertRaises(ValueError):
                design._control.__wrapped__(index)
        wrong_pins = dict(pins, **{str(index): "0" * 64})
        with patch.object(design, "_parent", return_value=(rc, wrong_pins)):
            with self.assertRaises(ValueError):
                design._control.__wrapped__(index)
        current = design.build(0)[1]["portable_sha256"]
        with patch.object(design, "prior_input_hashes", return_value={current}):
            with self.assertRaises(ValueError):
                design.build(0)

    def test_parent_and_inventory_guards(self):
        for variable in ("RC_MANIFEST", "RC_AUTH", "INVENTORY_SHA"):
            with patch.object(design, variable, "0" * 64):
                with self.assertRaises(ValueError):
                    if variable == "INVENTORY_SHA":
                        design.prior_input_hashes.__wrapped__()
                    else:
                        design._parent.__wrapped__()

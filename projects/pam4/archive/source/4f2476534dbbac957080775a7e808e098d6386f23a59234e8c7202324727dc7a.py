"""Check every diagnostic against its physical control and read back the VCVS equations."""
from collections import Counter, defaultdict
from copy import deepcopy
from hashlib import sha256
from itertools import product
import re
import unittest
from unittest.mock import patch

import iso_design as design


class IsolationDesignTests(unittest.TestCase):
    def test_factorial_sealed_controls_and_diagnostic_scope(self):
        self.assertEqual(design.case_ids(), tuple(range(72)))
        rc, _ = design._parent()
        controls, groups = Counter(), defaultdict(set)
        for index in design.case_ids():
            case = design.case_spec(index)
            control = case["control_case_index"]
            controls[control] += 1
            parent = rc.case_spec(control)
            self.assertTrue(case["diagnostic_only"])
            self.assertFalse(parent["diagnostic_only"])
            for key in ("stage", "stimulus", "source_ohm", "load_per_cell_ohm", "primary_tg_parallel",
                        "parallel_cells", "degeneration_ohm", "hold_fF", "bypass_tau_ps", "bypass_fF"):
                self.assertEqual(case[key], parent[key])
            self.assertEqual((case["index"], case["control_global_index"], case["control_local_index"],
                              case["control_stage"], case["control_hardware_group"]),
                             (index, control, control, "A", parent["hardware_group"]))
            self.assertEqual(case["bypass_tau_ps"], 4)
            config = tuple(case[key] for key in ("degeneration_ohm", "parallel_cells", "hold_fF", "isolation_mode"))
            groups[config].add((case["hardware_group"], case["stimulus"]))
        self.assertEqual(set(groups), set(product((125, 250), (4, 6), (2.5, 5), ("follow", "nominal", "high"))))
        self.assertEqual(len({group for family in groups.values() for group, hist in family}), 24)
        for family in groups.values():
            self.assertEqual({hist for group, hist in family}, {"plateau", "alternate", "multilevel"})
            self.assertEqual(len({group for group, hist in family}), 1)
        self.assertEqual(set(controls), {9 * group + hist for group in range(8) for hist in range(3)})
        self.assertEqual(set(controls.values()), {3})
        for bad in (-1, 72, False, 1.0, "0"):
            with self.assertRaises(ValueError):
                design.build(bad)

    def test_all_netlists_are_reversible_to_the_authorized_controls(self):
        rc, pins = design._parent()
        prior = design.prior_input_hashes()
        self.assertEqual(len(prior), 951)
        self.assertTrue(rc.prior_input_hashes() <= prior)
        self.assertTrue(set(pins.values()) <= prior)
        generated = set()
        for index in design.case_ids():
            with self.subTest(index=index):
                data, meta = design.build(index)
                case = design.case_spec(index)
                ref = case["control_case_index"]
                base, original = rc.build(ref)
                self.assertEqual(meta["diagnostic"]["control_sha256"], pins[str(ref)])
                self.assertEqual(sha256(base).hexdigest(), pins[str(ref)])
                self.assertEqual(meta["diagnostic"]["case"], case)
                pin = sha256(data).hexdigest()
                self.assertEqual(meta["portable_sha256"], pin)
                self.assertNotIn(pin, prior)
                self.assertNotIn(pin, generated)
                generated.add(pin)

                drivers, changed_inputs, saved_pairs = {}, set(), []
                restored = []
                cells, mode = case["parallel_cells"], case["isolation_mode"]
                bank = original["diagnostic"]["active_bank"]
                pair = [f"ti_iso_gp{bank}", f"ti_iso_gn{bank}"]
                self.assertEqual(meta["diagnostic"]["cml_input_pair"], pair)
                wave = deepcopy(original["wave"])
                wave["saved_signals"].extend(pair)
                self.assertEqual(meta["wave"], wave)
                for line in data.decode("ascii").splitlines(keepends=True):
                    if line.startswith(("VTIiso", "ETIiso")):
                        label, terminals, parameters = re.fullmatch(r"(\w+) \(([^)]+)\) (.+)\n", line).groups()
                        self.assertNotIn(label, drivers)
                        drivers[label] = (terminals.split(), parameters)
                    elif line.startswith("MTIin"):
                        label, b, side, c, drain, gate, source, bulk = re.match(
                            r"(MTIin(\d+)([pn])_(\d+)) \((\w+) (\w+) (\w+) (\w+)\) ", line).groups()
                        b, c = int(b), int(c)
                        opposite = {"p": "n", "n": "p"}[side]
                        output = f"in{opposite}" if b == 0 else f"ti_buf{opposite}{b}"
                        self.assertEqual((drain, gate, source, bulk), (output, f"ti_iso_g{side}{b}",
                                         f"ti_emit{side}{b}_{c}", "0"))
                        self.assertNotIn((b, side, c), changed_inputs)
                        changed_inputs.add((b, side, c))
                        restored.append(line.replace(f" {gate} ", f" ti_h1{side}{b} "))
                    elif line.startswith("save "):
                        saved_pairs.append(line.rsplit(" ", 2)[1:])
                        self.assertEqual(line.split()[1:], wave["saved_signals"])
                        restored.append(line.rsplit(" ", 2)[0] + "\n")
                    else:
                        restored.append(line)
                self.assertEqual(len(saved_pairs), 1)
                self.assertEqual(changed_inputs, set(product(range(8), "pn", range(cells))))
                self.assertEqual("".join(restored).encode("ascii"), base)
                self._verify_driver_equations(drivers, mode, case, original)
        self.assertEqual(len(generated), 72)

    def _verify_driver_equations(self, drivers, mode, case, original):
        nominal = original["diagnostic"]["cml"]["target_common_mode_V"]
        cm = {"follow": None, "nominal": nominal, "high": 0.815}[mode]
        self.assertEqual(case["cml_input_cm_V"], cm)
        if cm is None:
            self.assertNotIn("VTIisoCM", drivers)
        else:
            terminals, parameters = drivers.pop("VTIisoCM")
            self.assertEqual(terminals, ["ti_iso_cm", "0"])
            self.assertEqual(parameters, f"vsource dc={cm}")
        self.assertEqual(len(drivers), 16)
        for bank in range(8):
            held = [f"ti_h1p{bank}", f"ti_h1n{bank}"]
            for p, n in ((0.81, 0.74), (0.73, 0.82), (0.68, 0.68)):
                voltages = {held[0]: p, held[1]: n, "ti_iso_cm": cm, "0": 0.0}
                actual = []
                for side, idx in (("p", 0), ("n", 1)):
                    terminals, parameters = drivers[f"ETIiso{bank}{side}"]
                    out, reference, control_p, control_n = terminals
                    self.assertEqual(out, f"ti_iso_g{side}{bank}")
                    inputs = [held[idx], "0" if cm is None else held[1 - idx]]
                    self.assertEqual([control_p, control_n], inputs)
                    self.assertEqual(reference, "0" if cm is None else "ti_iso_cm")
                    gain = float(re.fullmatch(r"vcvs gain=([\d.]+)", parameters)[1])
                    self.assertEqual(gain, 1 if cm is None else 0.5)
                    actual.append(voltages[reference] + gain * (voltages[control_p] - voltages[control_n]))
                self.assertAlmostEqual(actual[0] - actual[1], p - n)
                self.assertAlmostEqual(sum(actual) / 2, (p + n) / 2 if cm is None else cm)

    def test_refuse_collisions_extra_inputs_missing_cells_and_wrong_connections(self):
        base, _, _ = design._control(0)
        case = design.case_spec(0)
        original = b"MTIin0p_0 (inn ti_h1p0 ti_emitp0_0 0)"
        self.assertEqual(base.count(original), 1)
        for bad in (base + b"\nVextra (ti_iso_gp0 0) vsource dc=0\n",
                    base + b"\nETIiso1p (a 0 b 0) vcvs gain=1\n",
                    base + b"\nVTIisoCM (c 0) vsource dc=0\n",
                    base.replace(original, original.replace(b"inn", b"inp")),
                    base.replace(original, original.replace(b"ti_h1p0", b"ti_h1n0")),
                    base.replace(original, original.replace(b"ti_emitp0_0", b"ti_emitp0_1")),
                    base.replace(original, original.replace(b" 0)", b" vdd)")),
                    base.replace(original, original.replace(b"MTIin0p_0", b"MTIin0p_1")),
                    base.replace(original, b""),
                    base + b"\nMTIin99p_0 (out h e 0) bogus\n"):
            with self.assertRaises(ValueError):
                design._isolate(bad, case)

    def test_tamper_rejection(self):
        rc, pins = design._parent()
        with patch.object(design, "_parent", return_value=(rc, dict(pins, **{"0": "0" * 64}))):
            with self.assertRaises(ValueError):
                design._control.__wrapped__(0)
        for variable in ("RC_MANIFEST", "RC_AUTH", "INVENTORY_SHA"):
            with patch.object(design, variable, "0" * 64):
                with self.assertRaises(ValueError):
                    if variable == "INVENTORY_SHA":
                        design.prior_input_hashes.__wrapped__()
                    else:
                        design._parent.__wrapped__()
        pin = design.build(0)[1]["portable_sha256"]
        with patch.object(design, "prior_input_hashes", return_value={pin}):
            with self.assertRaises(ValueError):
                design.build(0)

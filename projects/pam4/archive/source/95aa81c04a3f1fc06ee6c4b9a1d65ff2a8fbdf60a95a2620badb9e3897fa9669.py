"""Check per-bank switch counts and reconstruct all original drive/degeneration inputs."""
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import product
import re
import unittest

import primary_design as design


GATE = re.compile(rb"^(MTI1([NP])([0-7])([pn]))(?:_hold(\d+))?( \([^\n]+)\n", re.M)


def check_and_restore(test, data, p_count):
    replicas = defaultdict(dict)

    def restore(match):
        name, kind, bank, side, number, body = match.groups()
        index = int(number or b"1")
        test.assertNotIn(index, replicas[name])
        replicas[name][index] = body
        clock, bulk = (b"ti_phi1_", b"0") if kind == b"N" else (b"ti_phi1b_", b"vdd")
        nodes = b" (" + b" ".join([b"ti_h1" + side + bank, clock + bank, b"ti_bus" + side, bulk]) + b") "
        test.assertTrue(body.startswith(nodes), "Primary switch terminal mismatch")
        if kind == b"N":
            return match[0]
        if index == 2 and p_count == 2:
            return match[0] + name + b"_hold3" + body + b"\n"
        if index > 3:
            return b""
        return match[0]

    restored = GATE.sub(restore, data)
    test.assertEqual(len(replicas), 32)
    for bank, side, kind in product(range(8), "pn", "NP"):
        entries = replicas[f"MTI1{kind}{bank}{side}".encode("ascii")]
        count = p_count if kind == "P" else 2
        test.assertEqual(set(entries), set(range(1, count + 1)))
        test.assertTrue(all(b == entries[1] for b in entries.values()), "Primary branch geometry or terminals changed")
    return restored


class PrimaryDesignTests(unittest.TestCase):
    def test_full_factorial_control_binding(self):
        self.assertEqual(design.case_ids(), tuple(range(72)))
        coords, controls = set(), Counter()
        for i in design.case_ids():
            s = design.case_spec(i)
            coords.add((s["parallel_cells"], s["primary_pmos_parallel"], s["hold_fF"], s["stimulus"]))
            self.assertEqual(s["group_index"], i // 3)
            self.assertEqual((s["load_per_cell_ohm"], s["degeneration_ohm"], s["source_ohm"]), (1100, 300, 1))
            self.assertEqual((s["stage"], s["control_stage"], s["primary_nmos_parallel"]), ("A", "A", 2))
            j = s["control_case_index"]
            self.assertEqual(j, s["control_global_index"])
            self.assertEqual(j, s["control_local_index"])
            parent, _ = design._parent()
            control = parent.case_spec(j)
            self.assertEqual(control["primary_pmos_parallel"], 3)
            self.assertEqual(s["control_hardware_group"], control["hardware_group"])
            for k in ("hold_fF", "stimulus", "parallel_cells", "degeneration_ohm", "load_per_cell_ohm",
                      "primary_nmos_parallel", "source_ohm"):
                self.assertEqual(s[k], control[k])
            controls[j] += 1
        self.assertEqual(coords, set(product((6, 8, 10), (2, 4, 6, 8), (2.5, 5), design.STIMULI)))
        self.assertEqual(controls, {i: 4 for i in [*range(6), *range(24, 30), *range(48, 54)]})
        for invalid in (-1, 72, 1.0, False, "0"):
            with self.assertRaises(ValueError):
                design.case_spec(invalid)

    def test_reconstruct_all_72_physical_controls(self):
        historical = design.prior_input_hashes()
        self.assertEqual(len(historical), 663)
        seen = set()
        _, control_hashes = design._parent()
        for i in design.case_ids():
            with self.subTest(index=i):
                data, meta = design.build(i)
                spec = design.case_spec(i)
                j = spec["control_case_index"]
                diag = meta["diagnostic"]
                control_sha = control_hashes[str(j)]
                rebuilt = check_and_restore(self, data, spec["primary_pmos_parallel"])
                # Full-input identity checks source/target, clocks, CML, 64
                # secondary loads, SAR and simulator settings at every case.
                self.assertEqual(sha256(rebuilt).hexdigest(), control_sha)
                self.assertEqual(control_sha, diag["control_sha256"])
                self.assertIn(control_sha, historical)
                pin = sha256(data).hexdigest()
                self.assertEqual(pin, meta["portable_sha256"])
                self.assertNotIn(pin, historical)
                self.assertNotIn(pin, seen)
                seen.add(pin)
                control_meta = design._control(j)[1]
                self.assertEqual(diag["case"], spec)
                self.assertEqual(diag["cml"], control_meta["diagnostic"]["cml"])
                self.assertEqual(meta["wave"], control_meta["wave"])
        self.assertEqual(len(seen), 72)

    def test_missing_or_extra_original_branch_rejected(self):
        base = design._control(0)[0]
        for broken in (base.replace(b"MTI1P0p_hold3 ", b"changed ", 1),
                       base + b"\nMTI1P1p_hold4 invalid\n",
                       base.replace(b"MTI1P4n_hold2 (", b"MTI1P4n_hold2 (wrong_", 1)):
            with self.assertRaises(ValueError):
                design._change_p_count(broken, 6)
        with self.assertRaises(ValueError):
            design._change_p_count(base, 3)


if __name__ == "__main__":
    unittest.main()


"""Structural checks against every pinned, previously measured parent input."""
from collections import Counter, defaultdict
from decimal import Decimal
from hashlib import sha256
import re
import unittest

import fanout_design as design


TO_CHECK = re.compile(
    rb"^(RTI(?:odd)?load[0-7][pn]|MTIin[0-7][pn]_\d+|XTIproxy\d+[pn]|save) ([^\n]+)\n",
    re.MULTILINE)


def even_node(bank, side):
    return "in" + side if bank == 0 else f"ti_buf{side}{bank}"


class FanoutTests(unittest.TestCase):
    def restore_and_check(self, data, case):
        cells = case["parallel_cells"]
        original_resistance = format(case["load_per_cell_ohm"] / cells, "g")
        pair_resistance = Decimal(original_resistance) * 2
        load_counts, counts = Counter(), Counter()
        driver_groups, branches = defaultdict(set), defaultdict(set)
        # Lane 0 is the reference real slice. All other lanes have proxy inputs.
        branches[(0, "p", 0)].add(0)
        branches[(0, "n", 0)].add(0)

        def restore(match):
            name, body = [part.decode("ascii") for part in match.groups()]
            if name == "save":
                counts["save"] += 1
                self.assertEqual(body.split()[-2:], ["ti_odd0p", "ti_odd0n"])
                restored = body.rsplit(" ", 2)[0]
            elif name.startswith("RTI"):
                odd = "odd" in name
                bank, gate = int(name[-2]), name[-1]
                side = {"p":"n", "n":"p"}[gate]
                load_counts[(bank, side, odd)] += 1
                original = even_node(bank, side)
                node = f"ti_odd{bank}{side}" if odd else original
                connection, value = body.rsplit("=", 1)
                self.assertEqual(connection, f"(vdd {node}) resistor r")
                self.assertEqual(Decimal(value), pair_resistance)
                if odd:
                    return b""
                restored = f"(vdd {original}) resistor r={original_resistance}"
            elif name.startswith("MTI"):
                bank, gate, cell = re.fullmatch(r"MTIin(\d)([pn])_(\d+)", name).groups()
                bank, cell = int(bank), int(cell)
                self.assertLess(cell, cells)
                side = {"p":"n", "n":"p"}[gate]
                odd = int(cell >= cells // 2)
                original = even_node(bank, side)
                node = f"ti_odd{bank}{side}" if odd else original
                terminal, rest = body.split(" ", 1)
                self.assertEqual(terminal, "(" + node)
                self.assertTrue(rest.startswith(f"ti_h1{gate}{bank} ti_emit{gate}{bank}_{cell} 0) "))
                driver_groups[(bank, side, odd)].add(cell)
                restored = "(" + original + " " + rest
            else:
                lane, side = re.fullmatch(r"XTIproxy(\d+)([pn])", name).groups()
                lane = int(lane)
                self.assertIn(lane, range(1, 64))
                branch, bank = divmod(lane, 8)
                terminal, rest = body.split(" ", 1)
                odd = branch % 2
                original = even_node(bank, side)
                node = f"ti_odd{bank}{side}" if odd else original
                self.assertEqual(terminal, "(" + node)
                self.assertEqual(rest, f"ti_tm_{lane} ti_tmb_{lane} ti_tl_{lane} ti_tlb_{lane} vdd rcm) TIProxy")
                branches[(bank, side, odd)].add(lane)
                restored = "(" + original + " " + rest
            return f"{name} {restored}\n".encode("ascii")

        original = TO_CHECK.sub(restore, data)
        self.assertEqual(counts["save"], 1)
        self.assertEqual(len(re.findall(rb"^MTItail\d[pn]_\d+ ", data, re.M)), 16*cells)
        for bank in range(8):
            for side in ("p", "n"):
                for half in range(2):
                    key = bank, side, half
                    start = half*cells//2
                    self.assertEqual(load_counts[key], 1)
                    self.assertEqual(driver_groups[key], set(range(start, start + cells//2)))
                    self.assertEqual(branches[key], {bank + 8*j for j in range(half, 8, 2)})
        return original

    def test_all_inputs_reconstruct_measured_controls_exactly(self):
        grid, pins = design._grid()
        seen, controls = set(), set()
        previous = design.prior_input_hashes()
        self.assertEqual(len(previous), 591)
        for index in design.case_ids():
            with self.subTest(index=index):
                case = design.case_spec(index)
                data, meta = design.build(index)
                diagnostic = meta["diagnostic"]
                pin = sha256(data).hexdigest()
                self.assertEqual(pin, meta["portable_sha256"])
                self.assertNotIn(pin, seen)
                self.assertNotIn(pin, previous)
                seen.add(pin)
                control = case["control_case_index"]
                self.assertNotIn(control, controls)
                controls.add(control)
                self.assertEqual(case["control_stage"], "B" if control >= 108 else "A")
                self.assertEqual(case["control_local_index"], control % 108)
                self.assertEqual(case["stimulus"], grid.case_spec(control)["stimulus"])
                self.assertEqual(diagnostic["control_sha256"], pins[str(control)])
                restored = self.restore_and_check(data, case)
                # Matching the full measured input checks all clocks, the real SAR,
                # every original bias/tail and all device suffixes and probe ports.
                self.assertEqual(sha256(restored).hexdigest(), pins[str(control)])
                self.assertIn(pins[str(control)], previous)
                self.assertEqual(diagnostic["odd_handoff_pair"], ["ti_odd0p", "ti_odd0n"])
                self.assertEqual(diagnostic["handoff_pair"], ["inp", "inn"])
                self.assertEqual(meta["wave"]["saved_signals"][-2:], diagnostic["odd_handoff_pair"])
                self.assertEqual(diagnostic["active_bank"], 0)
                self.assertEqual(diagnostic["active_branch"], 0)
        self.assertEqual(len(seen), 72)
        self.assertEqual(len(controls), 72)

    def test_full_factorial_one_split_per_control(self):
        specs = [design.case_spec(i) for i in design.case_ids()]
        groups = defaultdict(set)
        for case in specs:
            self.assertEqual(case["degeneration_ohm"], 250)
            self.assertEqual(case["source_ohm"], 1)
            key = tuple(case[k] for k in ("load_per_cell_ohm", "parallel_cells", "primary_tg_parallel", "hold_fF"))
            groups[key].add(case["stimulus"])
        self.assertEqual(set(groups), {(r, x, tg, cap) for r in (1060, 1100, 1140)
                                       for x in (4, 6) for tg in (2, 3) for cap in (2.5, 7.5)})
        self.assertTrue(all(v == {"plateau", "alternate", "multilevel"} for v in groups.values()))
        self.assertEqual(Counter(c["control_stage"] for c in specs), {"A": 24, "B": 48})
        for index in (-1, 72, True, 1.5, "0"):
            with self.assertRaises(ValueError):
                design.case_spec(index)

    def test_reject_incomplete_input_and_node_collision(self):
        case = design.case_spec(0)
        grid, _ = design._grid()
        base, _ = grid.build(case["control_case_index"])
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            design._split_outputs(base.replace(b"XTIproxy1p ", b"damaged ", 1), case)
        with self.assertRaisesRegex(ValueError, "already exist"):
            design._split_outputs(base + b"\n// ti_odd0p\n", case)


if __name__ == "__main__":
    unittest.main()

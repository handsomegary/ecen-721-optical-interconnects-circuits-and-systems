"""Validate physical edits, controls, metadata and invariants for the entire local array."""
from hashlib import sha256
from itertools import product
import re
import unittest

import study_design as design


def checksum(data):
    return sha256(data).hexdigest()


def proxy_inventory(data):
    matches = re.findall(rb"^XTIproxy([0-9]+)([pn]) \(([^()]+)\) TIProxy$", data, re.M)
    actual = {(int(lane), side.decode()): pins.decode() for lane, side, pins in matches}
    expected = {}
    for lane, side in product(range(1, 64), "pn"):
        bank = lane % 8
        out = f"ti_buf{side}{bank}" if bank else "in" + side
        expected[lane, side] = f"{out} ti_tm_{lane} ti_tmb_{lane} ti_tl_{lane} ti_tlb_{lane} vdd rcm"
    if len(matches) != len(expected) or actual != expected:
        raise ValueError("63 two-sided native proxy loads must remain connected")


class StudyDesignTests(unittest.TestCase):
    def test_control_factorial_and_historical_inventory(self):
        ids = design.case_ids()
        self.assertEqual(tuple(ids), tuple(range(72)))
        all_cases = [design.case_spec(i) for i in ids]
        pairs = {(c["control_case_index"], c["study_mode"]) for c in all_cases}
        originals = {c["control_case_index"] for c in all_cases}
        self.assertEqual((len(pairs), len(originals)), (72, 24))
        self.assertEqual(len({c["hardware_group"] for c in all_cases}), 24)
        for c in all_cases:
            rc = design._parent()[0].case_spec(c["control_case_index"])
            self.assertEqual(rc["index"], c["control_global_index"])
            self.assertEqual(rc["hardware_group"], c["control_hardware_group"])
            self.assertEqual((rc["stimulus"], rc["bypass_tau_ps"]), (c["stimulus"], design.CONTROL_TAU_PS))
            self.assertEqual(c["diagnostic_only"], design.STAGE == "A")
        self.assertEqual(len(design.prior_input_hashes()), 1167)
        for index in (-1, 72, True, "0"):
            with self.assertRaises(ValueError):
                design.build(index)

    def assert_transfer(self, data, base, case, saved, extra):
        ratio = {"R0": 0., "Rhalf": .5, "Rload": 1.}[case["study_mode"]]
        r_native = float(format(1100 / case["parallel_cells"], "g"))
        r = r_native * ratio
        self.assertEqual(r, case["output_resistance_ohm"])
        lines = data.splitlines(keepends=True)
        no_drivers = []
        drivers = set()
        resistors = set()
        for line in lines:
            if line.startswith(b"ETIXfer"):
                drivers.add(line.strip().decode())
            elif line.startswith(b"RTIXfer"):
                resistors.add(line.strip().decode())
            else:
                no_drivers.append(line)
        draft = b"".join(no_drivers)
        save_tail = (" " + " ".join(extra) + "\n").encode()
        self.assertEqual(draft.count(save_tail), 1)
        draft = draft.replace(save_tail, b"\n")
        for bank, side in product(range(8), "pn"):
            original = ("in" + side if bank == 0 else f"ti_buf{side}{bank}")
            drain = f"ti_xfer_{side}{bank}"
            drv = f"ti_xdrv_{side}{bank}" if ratio else original
            self.assertIn(f"ETIXfer{bank}{side} ({drv} 0 {drain} 0) vcvs gain=1", drivers)
            if ratio:
                self.assertIn(f"RTIXfer{bank}{side} ({drv} {original}) resistor r={r:.12g}", resistors)
            # Once the ideal driver and its extra save probes are removed,
            # the moved drain exists precisely once per load and once per parallel input transistor.
            self.assertEqual(draft.count(drain.encode()), 1 + case["parallel_cells"])
            draft = draft.replace(drain.encode(), original.encode())
        self.assertEqual((len(drivers), len(resistors)), (16, 16 if ratio else 0))
        self.assertEqual(checksum(draft), checksum(base))
        self.assertEqual(extra, ["ti_xfer_p0", "ti_xfer_n0"])
        self.assertEqual(saved[-2:], extra)

    def assert_secondary(self, data, base, case):
        main, low = {"M1L1": (1, 1), "M3L1": (3, 1), "M2L2": (2, 2)}[case["study_mode"]]
        self.assertEqual((case["secondary_main_parallel"], case["secondary_low_parallel"]), (main, low))
        self.assertIsNone(case["output_resistance_ohm"])
        # Count complete native terminal lists independently in each scope. Only the baseline second
        # main gate can disappear, and only the third main gate or second low gate can appear.
        proxy = re.search(rb"^subckt TIProxy\b.*?^ends TIProxy$", data, re.M | re.S)
        self.assertIsNotNone(proxy)
        active = data[:proxy.start()] + data[proxy.end():]
        sections = [(proxy[0], "XTIM", "XTIL", "m out tm tmb supply", "l out tl tlb supply", ("1", "2", "3"))]
        sections.extend((active, f"XTrack{s}", f"XLowTrack{s}", f"m{s} in{s} track trackb vdd",
                         f"l{s} in{s} lowtrack lowtrackb vdd", ("A", "B", "C")) for s in "pn")
        omit_from_base = []
        omit_from_trial = []
        for body, mx, lx, mp, lp, suffix in sections:
            for j, su in enumerate(suffix):
                line = f"{mx}{su} ({mp}) SAR_TG\n".encode()
                self.assertEqual(body.count(line), int(j < main))
                if j == 1 and main == 1:
                    omit_from_base.append(line)
                if j == 2 and main == 3:
                    omit_from_trial.append(line)
            self.assertEqual(body.count(f"{lx} ({lp}) SAR_TG\n".encode()), 1)
            line = f"{lx}_2 ({lp}) SAR_TG\n".encode()
            self.assertEqual(body.count(line), int(low == 2))
            if low == 2:
                omit_from_trial.append(line)
        for line in omit_from_base:
            base = base.replace(line, b"")
        for line in omit_from_trial:
            data = data.replace(line, b"")
        self.assertEqual(checksum(data), checksum(base))

    def test_all_72_decks_have_only_commanded_changes(self):
        seen = set()
        for i in design.case_ids():
            with self.subTest(case=i):
                case = design.case_spec(i)
                data, meta = design.build(i)
                base, native, pin = design._control(case["control_case_index"])
                self.assertEqual(checksum(base), pin)
                self.assertEqual(checksum(data), meta["portable_sha256"])
                self.assertNotIn(meta["portable_sha256"], seen | design.prior_input_hashes())
                seen.add(meta["portable_sha256"])
                diagnostic = meta["diagnostic"]
                self.assertEqual(diagnostic["control_sha256"], pin)
                self.assertEqual(diagnostic["case"], case)
                self.assertEqual(diagnostic["handoff_pair"], ["inp", "inn"])
                self.assertEqual(diagnostic["secondary_low_pair"], ["lp", "ln"])
                self.assertEqual(diagnostic["secondary_main_pair"], ["mp", "mn"])
                for key in set(native["diagnostic"]) - {"case", "control_sha256"}:
                    self.assertEqual(diagnostic[key], native["diagnostic"][key])
                wave = meta["wave"]
                for key in set(wave) - {"saved_signals"}:
                    self.assertEqual(wave[key], native["wave"][key])
                proxy_inventory(data)
                if design.STAGE == "A":
                    self.assertEqual(wave["saved_signals"][:-2], native["wave"]["saved_signals"])
                    self.assert_transfer(data, base, case, wave["saved_signals"], diagnostic["cml_output_pair"])
                else:
                    self.assertEqual(wave["saved_signals"], native["wave"]["saved_signals"])
                    self.assertEqual(diagnostic["cml_output_pair"], ["inp", "inn"])
                    self.assert_secondary(data, base, case)
        self.assertEqual(len(seen), 72)

    def test_changed_connections_are_rejected(self):
        case = design.case_spec(0)
        base, _, _ = design._control(case["control_case_index"])
        if design.STAGE == "A":
            for bad in (base.replace(b"RTIload0p (vdd inn)", b"RTIload0p (vdd inp)", 1),
                        base.replace(b"MTIin0n_0 ", b"MTIin0p_0 ", 1)):
                with self.assertRaises(ValueError):
                    design._isolate(bad, case)
        else:
            for bad in (base.replace(b"XTrackpB (mp inp track trackb vdd)", b"XTrackpB (mp inn track trackb vdd)", 1),
                        base.replace(b"XTIL (l out tl tlb supply)", b"XTIL (m out tl tlb supply)", 1)):
                with self.assertRaises(ValueError):
                    design._secondary(bad, case)


if __name__ == "__main__":
    unittest.main()


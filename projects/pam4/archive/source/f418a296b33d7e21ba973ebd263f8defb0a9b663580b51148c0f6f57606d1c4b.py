"""Verify each portable deck against its matched 793925 control and analytic clock schedule."""
from bisect import bisect_right
from collections import Counter
from hashlib import sha256
from itertools import product
import math
import re
import unittest

import acquisition_design as design


EXPECTED_TIMINGS = ((-2., 1.), (.375, 1.), (2., 1.))
UI = 1 / 112e9
PERIOD = 8 * UI
FRAME = 64 * UI
CLOCK = re.compile(rb"^V(ti_phi1b?_[0-7]) [^\n]*?wave=\[([^\]]+)\]$", re.M)
INPUT = re.compile(rb"^V_src([pn]) [^\n]*?wave=\[([^\]]+)\]$", re.M)
TIME_EPS = 1e-20


def parse_points(raw):
    nums = list(map(float, raw.replace(b"\\", b" ").split()))
    if len(nums) % 2:
        raise ValueError("Unpaired time and voltage")
    return nums[::2], nums[1::2]


def voltage(wave, time):
    ts, vs = wave
    upper = bisect_right(ts, time)
    if upper == 0:
        return vs[0]
    if upper == len(ts):
        return vs[-1]
    t0, t1 = ts[upper - 1], ts[upper]
    v0, v1 = vs[upper - 1], vs[upper]
    return v0 + (v1 - v0) * (time - t0) / (t1 - t0)


def schedule_voltage(time, close, fall):
    # Time since the beginning of the most recent rising transition, modulo one period.
    x = (time - (close - PERIOD / 2 - .5e-12)) % PERIOD
    if x < 1e-12:
        return .9 * x / 1e-12
    start_fall = PERIOD / 2 + .5e-12 - fall / 2
    if x <= start_fall:
        return .9
    return .9 * max(0., 1 - (x - start_fall) / fall)


class AcquisitionDesignTests(unittest.TestCase):
    def test_grid_and_matched_case_indices(self):
        self.assertEqual(design.case_ids(), tuple(range(72)))
        self.assertEqual(design.TIMINGS, EXPECTED_TIMINGS)
        cases, refs = set(), Counter()
        parent, _ = design._parent()
        for i in range(72):
            c = design.case_spec(i)
            timing = (c["primary_phase_shift_ps"], c["primary_turnoff_slew_ps"])
            cases.add((c["parallel_cells"], c["primary_pmos_parallel"], c["hold_fF"], timing, c["stimulus"]))
            j = c["control_case_index"]
            refs[j] += 1
            b = parent.case_spec(j)
            self.assertEqual((c["group_index"], c["index"], c["stage"]), (i // 3, i, "A"))
            self.assertEqual((c["control_stage"], c["control_global_index"], c["control_local_index"]), ("A", j, j))
            self.assertEqual(c["control_hardware_group"], b["hardware_group"])
            self.assertEqual(c["timing_sensitivity_only"], abs(timing[0]) > .5)
            for name in ("stage", "parallel_cells", "stimulus", "source_ohm", "load_per_cell_ohm",
                         "degeneration_ohm", "hold_fF", "primary_nmos_parallel", "primary_pmos_parallel"):
                self.assertEqual(b[name], c[name])
        self.assertEqual(cases, set(product((6, 10), (2, 4), (2.5, 5), EXPECTED_TIMINGS,
                                           ("plateau", "alternate", "multilevel"))))
        self.assertEqual(refs, {j: 3 for j in (*range(12), *range(48, 60))})
        self.assertEqual(len({design.case_spec(i)["hardware_group"] for i in range(72)}), 24)
        for invalid in (-1, 72, True, 4.0, "0"):
            with self.assertRaises(ValueError):
                design.build(invalid)

    def check_clock_train(self, clocks, bank, stop, shift, slew):
        true = clocks[f"ti_phi1_{bank}".encode("ascii")]
        comp = clocks[f"ti_phi1b_{bank}".encode("ascii")]
        ts, vs = true
        self.assertEqual(ts, comp[0])
        self.assertTrue(all(abs(a + b - .9) < 1e-12 for a, b in zip(vs, comp[1], strict=True)))
        self.assertEqual(ts[0], 0.)
        self.assertTrue(ts[-2] < stop <= ts[-1])
        self.assertTrue(all(t < u for t, u in zip(ts, ts[1:])))
        close = 38e-12 + bank * UI + shift * 1e-12
        fall = slew * 1e-12
        self.assertAlmostEqual(vs[0], schedule_voltage(0., close, fall), delta=1e-10)
        self.assertAlmostEqual(voltage(true, stop), schedule_voltage(stop, close, fall), delta=1e-10)
        falls, rises = [], []
        for j in range(1, len(ts)):
            t0, t1, v0, v1 = ts[j - 1], ts[j], vs[j - 1], vs[j]
            if v0 == v1:
                continue
            nominal_slew = 1e-12 if v1 > v0 else fall
            self.assertAlmostEqual((t1 - t0) * .9 / abs(v1 - v0), nominal_slew, delta=TIME_EPS)
            edge = t0 + (.45 - v0) * (t1 - t0) / (v1 - v0)
            if t0 <= edge <= min(t1, stop):
                (rises if v1 > v0 else falls).append(edge)
        cycles = range(-2, math.ceil(stop / PERIOD) + 2)
        for measured, first in ((falls, close), (rises, close - PERIOD / 2)):
            expected = [first + k * PERIOD for k in cycles if 0 < first + k * PERIOD <= stop]
            self.assertEqual(len(measured), len(expected))
            for actual, nominal in zip(measured, expected, strict=True):
                self.assertAlmostEqual(actual, nominal, delta=TIME_EPS)
        return falls

    def test_restore_and_measure_each_of_72_decks(self):
        seen = set()
        historical = design.prior_input_hashes()
        self.assertEqual(len(historical), 1023)
        for index in range(72):
            with self.subTest(index=index):
                data, meta = design.build(index)
                diag, wave = meta["diagnostic"], meta["wave"]
                case = design.case_spec(index)
                original, source, control_sha = design._control(case["control_case_index"])
                controls = {m[1]: m[0] for m in CLOCK.finditer(original)}
                changed = list(CLOCK.finditer(data))
                self.assertEqual(len(controls), 16)
                self.assertEqual(len(changed), 16)
                self.assertEqual({m[1] for m in changed}, controls.keys())
                self.assertTrue(all(m[0] != controls[m[1]] for m in changed))
                self.assertEqual(CLOCK.sub(lambda m: controls[m[1]], data), original)
                self.assertEqual(sha256(original).hexdigest(), control_sha)
                self.assertIn(control_sha, historical)
                self.assertEqual(meta["wave"], source["wave"])
                self.assertEqual(diag["case"], case)
                self.assertEqual(diag["control_sha256"], control_sha)
                for key in ("primary_phase_shift_ps", "primary_turnoff_slew_ps", "timing_sensitivity_only"):
                    self.assertEqual(diag[key], case[key])
                for key, value in source["diagnostic"].items():
                    if key not in ("case", "control_sha256"):
                        self.assertEqual(diag[key], value)
                shift, slew = case["primary_phase_shift_ps"], case["primary_turnoff_slew_ps"]
                clocks = {m[1]: parse_points(m[2]) for m in changed}
                falls = sorted((t, bank) for bank in range(8) for t in
                               self.check_clock_train(clocks, bank, wave["stop_s"], shift, slew))
                for (t, bank), (u, next_bank) in zip(falls, falls[1:]):
                    self.assertAlmostEqual(u - t, UI, delta=TIME_EPS)
                    self.assertEqual(next_bank, (bank + 1) % 8)
                source_waves = {m[1]: parse_points(m[2]) for m in INPUT.finditer(data)}
                for j, nominal in enumerate(diag["aperture_s"]):
                    self.assertAlmostEqual(nominal, 38e-12 + j * FRAME, delta=TIME_EPS)
                    for offset in (shift - slew / 2, shift, shift + slew / 2):
                        t = nominal + offset * 1e-12
                        diff = voltage(source_waves[b"p"], t) - voltage(source_waves[b"n"], t)
                        self.assertAlmostEqual(diff, diag["source_targets_V"][j], delta=1e-12)
                pin = sha256(data).hexdigest()
                self.assertEqual(pin, meta["portable_sha256"])
                self.assertNotIn(pin, seen | historical)
                seen.add(pin)
        self.assertEqual(len(seen), 72)

    def test_missing_altered_and_duplicate_source_rejected(self):
        original, source, _ = design._control(0)
        clock = CLOCK.search(original)
        stop = source["wave"]["stop_s"]
        for broken in (original[:clock.start()] + original[clock.end():], original + b"\n" + clock[0],
                       original.replace(clock[0], clock[0].replace(b"wave=[0 ", b"wave=[1e-18 ", 1), 1)):
            with self.assertRaises(ValueError):
                design._set_clocks(broken, *EXPECTED_TIMINGS[0], stop)


if __name__ == "__main__":
    unittest.main()

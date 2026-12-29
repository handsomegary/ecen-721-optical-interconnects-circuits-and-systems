from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
import json
import os
import unittest

import study_design as design


def pulse_edges(line):
    words = line.decode("ascii").split()
    fields = dict(t.split("=") for t in words[4:])
    delay, rise, width, fall = (Decimal(fields[key]) * Decimal("1e12")
                                for key in ("delay","rise","width","fall"))
    return words[:4], {k:v for k,v in fields.items() if k not in ("delay","width")}, delay+rise/2, delay+rise+width+fall/2


class DesignTests(unittest.TestCase):
    def test_all_matched_inputs_and_only_two_edits(self):
        auth = json.loads((design.HERE/"AUTHORIZATION.json").read_bytes())
        control_dir = design.HERE.parent/(design.ASSIST_NAME+"_RESULTS")/"collect_834006"
        controls = design.verify_evidence(os.getenv("PAM4_CONTROL_REPORT", control_dir/"study_report.json"))
        history = design.prior_input_hashes()
        self.assertEqual(len(history), 2847)
        self.assertEqual(len(set(auth["portable_sha256"].values())), 24)
        self.assertTrue(history.isdisjoint(auth["portable_sha256"].values()))
        expected_rise = {b"V_clk1":Decimal("453.5"), b"V_clk1_boost":Decimal("463.5")}
        for i in range(24):
            with self.subTest(case=i):
                j = 6*(i//3)+3+i%3
                native, before, pin = design._control(j)
                trial, after = design.build(i)
                self.assertEqual(sha256(trial).hexdigest(), auth["portable_sha256"][str(i)])
                ref = controls[str(j)]
                self.assertEqual(auth["controls"][str(i)], {
                    "control_case_index":j,"control_sha256":pin,
                    "control_phase_sha256":ref["phase_sha256"],"control_measurements_sha256":ref["measurements_sha256"]})
                self.assertEqual(after["diagnostic"]["case"]["control_case_index"], j)
                self.assertEqual(after["diagnostic"]["case"]["study_mode"], "B1_SETUP4")
                raw_lines, new_lines = native.splitlines(keepends=True), trial.splitlines(keepends=True)
                self.assertEqual(len(raw_lines),len(new_lines))
                changed = [(a,b) for a,b in zip(raw_lines,new_lines) if a!=b]
                self.assertEqual(len(changed),2)
                self.assertEqual({a.split()[0] for a,b in changed},set(expected_rise))
                for a,b in changed:
                    head1, fields1, rise1, fall1 = pulse_edges(a)
                    head2, fields2, rise2, fall2 = pulse_edges(b)
                    self.assertEqual((head2,fields2,fall2),(head1,fields1,fall1))
                    self.assertEqual(rise1,expected_rise[a.split()[0]])
                    self.assertEqual(rise2, rise1+4)
                self.assertEqual(after["diagnostic"]["target_slots"],before["diagnostic"]["target_slots"])
                slots = after["diagnostic"]["target_slots"]
                self.assertEqual(design.command_points(slots,"B1_SETUP4"),
                                 design._parent()[0].command_points(slots,"EARLY_OFF"))
                expected_wave = deepcopy(before["wave"])
                for cv in expected_wave["conversions"]:
                    trial_b1 = next(t for t in cv["trials"] if t["bit"]==1)
                    trial_b1["compare_s"] += 4e-12
                    trial_b1["pre_s"] += 4e-12
                self.assertEqual(expected_wave,after["wave"])

    def test_reject_wrong_pulse_and_control(self):
        raw, native, _ = design._control(3)
        pulse = next(line for line in raw.splitlines(keepends=True) if line.startswith(b"V_clk1_boost "))
        for wrong in (raw+pulse, raw.replace(pulse,pulse.replace(b"period=5.",b"period=6.")),
                      raw.replace(pulse,pulse.replace(b"val1=0.9",b"val1=0.8"))):
            with self.assertRaises(ValueError):
                design.retime_clocks(wrong)
        wave = deepcopy(native["wave"])
        wave["conversions"][0]["trials"][5]["read_s"] -= 1e-12
        with self.assertRaises(ValueError):
            design.retimed_wave(wave)
        for index in (0, 1, 24*2, -1):
            with self.assertRaises(ValueError):
                design._control(index)


if __name__ == "__main__":
    unittest.main()

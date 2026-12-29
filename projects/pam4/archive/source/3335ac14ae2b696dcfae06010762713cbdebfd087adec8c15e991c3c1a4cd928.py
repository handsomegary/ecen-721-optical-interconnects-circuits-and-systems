"""Verify the physical TG edits and the independent phase, rail and control identities."""
from hashlib import sha256
from itertools import product
import json
import os
from pathlib import Path
import re
import unittest

import study_design as design


def logical_lines(raw):
    return raw.decode("ascii").replace(" " + chr(92) + "\n  ", " ").splitlines()


def undo_assist(raw):
    restored = []
    for line in logical_lines(raw):
        if line.startswith("Vti_assist"):
            continue
        if line.startswith(("XTrackpC ", "XTrackpD ", "XTracknC ", "XTracknD ")):
            line = line.replace(" ti_assist ti_assistb ", " track trackb ")
        if line.startswith(("XTIM3 ", "XTIM4 ")):
            line = line.replace(" tm_assist tm_assistb ", " tm tmb ")
        if line.startswith("subckt TIProxy "):
            line = line.replace(" tm_assist tm_assistb)", ")")
        if line.startswith("XTIproxy"):
            lane = re.match(r"XTIproxy(\d+)[pn] ", line).group(1)
            line = line.replace(f" ti_assist_{lane} ti_assistb_{lane})", ")")
        if line.startswith("save "):
            line = line.removesuffix(" trackb ti_assist ti_assistb")
        restored.append(line)
    return restored


def read_clock(line):
    words = line.split("wave=[", 1)[1].removesuffix("]").replace(chr(92), "").split()
    return [(float(t)*1e12, float(v)) for t, v in zip(words[::2], words[1::2])]


class DesignTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.auth = json.loads((design.HERE/"AUTHORIZATION.json").read_bytes())

    def test_pairings_and_only_requested_edits(self):
        pins = self.auth["portable_sha256"]
        history = design.prior_input_hashes()
        self.assertEqual(len(history), 2871)
        self.assertTrue(history.isdisjoint(pins.values()))
        self.assertEqual(len(set(pins.values())), 24)
        native_dir = design.HERE.parent/(design.MAIN_NAME+"_RESULTS")/"collect_834305"
        controls = design.verify_evidence(os.getenv("PAM4_CONTROL_REPORT",native_dir/"study_report.json"))
        for i in range(24):
            family, h = divmod(i,3)
            with self.subTest(index=i):
                raw, meta = design.build(i)
                native, old, control_pin = design._control(i)
                spec = meta["diagnostic"]["case"]
                self.assertEqual(spec["study_mode"], "SCALE_EARLY_OFF")
                self.assertEqual((spec["control_case_index"],spec["scale_control_case_index"],spec["stimulus"]),
                                 (i,6*family+h,design.STIMULI[h]))
                self.assertEqual((spec["secondary_main_parallel"],spec["secondary_low_parallel"],spec["assist_advance_ps"]),
                                 (4,1,6))
                self.assertEqual(self.auth["controls"][str(i)]["control_sha256"], controls[str(i)]["portable_sha256"])
                self.assertEqual(sha256(raw).hexdigest(), pins[str(i)])
                self.assertEqual(undo_assist(raw), logical_lines(native))
                self.assertEqual(meta["wave"],dict(old["wave"],saved_signals=old["wave"]["saved_signals"]+["trackb","ti_assist","ti_assistb"]))
                self.assertEqual(meta["diagnostic"],dict(old["diagnostic"],case=spec,study_mode=spec["study_mode"],control_sha256=control_pin))
                self.assertEqual(spec["buffer_differential_gain"], old["diagnostic"]["case"]["buffer_differential_gain"])
                self.assertEqual(design.command_points(controls[str(i)]["slots"],spec["study_mode"]),
                                 design._parent()[0].command_points(controls[str(i)]["slots"],"SCALE_MAIN4"))

    def test_independent_waveform_for_each_phase_and_arm(self):
        native, meta, _ = design._control(0)
        frame_ps = 64e12/112e9
        ui_ps = 1e12/112e9
        stop_ps = meta["wave"]["stop_s"]*1e12
        # Pulse reopens after 503 ps high-time on its complementary source.
        native_open_ps = 64.5+1+503+0.5-frame_ps
        for mode in design.MODES:
            raw = design.change_clocks(native, mode, meta["wave"])
            lines = {line.split()[0]:line for line in logical_lines(raw) if line.startswith("Vti_assist")}
            self.assertEqual(len(lines), 128)
            for lane in range(64):
                pos, neg = design.assist_nodes(lane)
                p, n = read_clock(lines["V"+pos]), read_clock(lines["V"+neg])
                self.assertEqual([t for t,v in p], [t for t,v in n])
                self.assertTrue(all(abs(v+w-.9)<1e-12 for (_,v),(_,w) in zip(p,n)))
                self.assertEqual(p[0][0], 0)
                self.assertGreaterEqual(p[-1][0]+1e-8, stop_ps)
                # For these 64 phase offsets, time zero is between transition edges.
                self.assertAlmostEqual(p[0][1], .9 if (-(lane*ui_ps+native_open_ps))%frame_ps < 59-native_open_ps else 0, places=10)
                found = []
                for (a,v),(b,w) in zip(p,p[1:]):
                    if abs(v-w) < 1e-10:
                        continue
                    self.assertAlmostEqual(b-a, 1., places=7)
                    self.assertAlmostEqual(abs(v-w), .9, places=10)
                    center = (a+b)/2
                    if center < stop_ps:
                        found.append((w > v,center))
                want = sorted(((rising, center) for q in range(-2,int(stop_ps/frame_ps)+2)
                               for rising, base in ((True,native_open_ps),(False,59))
                               if 0 < (center := base + lane*ui_ps + q*frame_ps) < stop_ps), key=lambda v:v[1])
                self.assertEqual([x for x,t in found], [x for x,t in want])
                for (_,a),(_,b) in zip(found,want):
                    self.assertAlmostEqual(a,b,places=7)

    def test_reject_changed_native_clock_or_electrical_connections(self):
        raw, meta, _ = design._control(0)
        for old, new in ((b"Vti_tm_39 ",b"Vti_changed_39 "), (b"XTIM3 (", b"XTIMextra ("),
                         (b"XTIproxy5n (",b"XTIproxy1n ("), (b"XTracknC (",b"XTracknX (")):
            with self.subTest(record=old):
                self.assertIn(old, raw)
                with self.assertRaises(ValueError):
                    design.change_clocks(raw.replace(old,new), "SCALE_EARLY_OFF", meta["wave"])
        for index in (-1, 24, True):
            with self.assertRaises(ValueError):
                design.case_spec(index)


if __name__ == "__main__":
    unittest.main()

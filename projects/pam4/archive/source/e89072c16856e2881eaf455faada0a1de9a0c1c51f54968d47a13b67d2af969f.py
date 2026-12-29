"""Rebuild native inputs and check the two proposed changes independently."""
import hashlib
import json
import os
from pathlib import Path
import re
import unittest

import study_design as design


class DifferentialScaleDesignTests(unittest.TestCase):
    def test_fit_uses_only_plateau_endpoints_and_reproduces_native_measurements(self):
        default = design.HERE.parent / (design.TRACK_NAME+"_RESULTS") / "collect_832632" / "study_report.json"
        report = Path(os.environ.get("PAM4_CONTROL_REPORT", default))
        paired = Path(os.environ.get("PAM4_TRACK_COMPARISON", report.with_name("paired_comparison.json")))
        controls = design.verify_evidence(report, paired)
        self.assertEqual(len(controls), 24)
        native = json.loads(report.read_bytes())
        cohort = design.calibration()["by_degeneration"]
        for d, expected in [(125, 0.7893458881845794), (250, 0.8537318662209279)]:
            data = cohort[str(d)]
            self.assertAlmostEqual(data["scale"], expected, places=14)
            for o in data["observations"]:
                c = native["cases"][o["case_index"]]
                self.assertEqual(c["design"]["degeneration_ohm"], d)
                self.assertEqual((c["design"]["study_mode"], c["design"]["stimulus"]), ("ISO", "plateau"))
                self.assertIn((o["target_code"], o["conversion"]), [(0,1), (127,2)])
            self.assertEqual(len(set((o["case_index"], o["conversion"], o["edge"]) for o in data["observations"])), 16)
        with self.assertRaises(ValueError):
            design.verify_evidence(paired, report)

    def test_all_48_pinned_netlists_change_only_bank_zero_differential_transfer(self):
        auth = json.loads((design.HERE/"AUTHORIZATION.json").read_bytes())
        hashes = set()
        for i in design.case_ids():
            spec = design.case_spec(i)
            mode, j = spec["study_mode"], spec["control_case_index"]
            self.assertEqual(j, 9*(i//6)+3+i%3)
            self.assertEqual(mode, ("SCALE", "SHUNT")[(i//3)%2])
            self.assertEqual(spec["stimulus"], design.STIMULI[i%3])
            original, baseline, pin = design._control(j)
            raw, meta = design.build(i)
            self.assertEqual(hashlib.sha256(raw).hexdigest(), auth["portable_sha256"][str(i)])
            self.assertEqual(auth["controls"][str(i)]["control_sha256"], pin)
            self.assertEqual(meta["wave"], baseline["wave"])
            self.assertEqual(meta["diagnostic"]["freeze_slots"], baseline["diagnostic"]["freeze_slots"])
            self.assertEqual(meta["diagnostic"]["cml_output_pair"], baseline["diagnostic"]["cml_output_pair"])
            old = original.splitlines(keepends=True)
            new = raw.splitlines(keepends=True)
            scale = spec["differential_scale"]
            if mode == "SHUNT":
                added = [l for l in new if l.startswith(b"RTIScaleShunt ")]
                self.assertEqual(len(added), 1)
                match = re.fullmatch(rb"RTIScaleShunt \(ti_xfer_p0 ti_xfer_n0\) resistor r=([\d.e+-]+)\n", added[0])
                self.assertIsNotNone(match)
                rsh = float(match.group(1))
                self.assertEqual(rsh, spec["shunt_ohm"])
                load = spec["load_per_cell_ohm"]/spec["parallel_cells"]
                self.assertAlmostEqual(rsh/(rsh+2*load), scale)
                self.assertEqual(spec["buffer_differential_gain"], 1.0)
                self.assertEqual([l for l in new if l != added[0]], old)
            else:
                trim = [l for l in new if l.startswith((b"ETIScaleP ", b"ETIScaleN "))]
                self.assertEqual(len(trim), 2)
                seen_gains = []
                for l,side,other in zip(trim, ("p","n"), ("n","p")):
                    prefix = f"ETIScale{side.upper()} (ti_scale_adj_{side} 0 ti_xfer_{other}0 ti_xfer_{side}0) vcvs gain=".encode()
                    self.assertTrue(l.startswith(prefix))
                    seen_gains.append(float(l[len(prefix):]))
                restored = [l.replace(b"(inp ti_scale_adj_p ", b"(inp 0 ").replace(b"(inn ti_scale_adj_n ", b"(inn 0 ")
                            for l in new if l not in trim]
                self.assertEqual(restored, old)
                self.assertEqual(spec["buffer_differential_gain"], scale)
                self.assertIsNone(spec["shunt_ohm"])
                for vp,vn in [(0.74,0.74), (0.71,0.79), (0.82,0.68)]:
                    op = vp + seen_gains[0]*(vn-vp)
                    on = vn + seen_gains[1]*(vp-vn)
                    self.assertAlmostEqual(op-on, scale*(vp-vn))
                    self.assertAlmostEqual(op+on, vp+vn)
            hashes.add(meta["portable_sha256"])
        self.assertEqual(len(hashes), 48)
        self.assertEqual(len(design.prior_input_hashes()), 2727)
        self.assertTrue(hashes.isdisjoint(design.prior_input_hashes()))

    def test_rejects_wrong_source_or_ambiguous_driver(self):
        for index in (True,-1,48):
            with self.assertRaises(ValueError):
                design.case_spec(index)
        with self.assertRaises(ValueError):
            design._control(0)
        raw, _, _ = design._control(3)
        for i in (0,3):
            spec = design.case_spec(i)
            with self.assertRaises(ValueError):
                design.change_transfer(raw+raw,spec)
            with self.assertRaises(ValueError):
                design.change_transfer(raw.replace(b"ETIXfer0p", b"changed"),spec)


if __name__ == "__main__":
    unittest.main()

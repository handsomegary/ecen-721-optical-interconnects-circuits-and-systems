"""Check the active SAR and every proxy lane against the measured SCALE controls."""
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
from unittest import TestCase

import study_design as d


class ScaleMainDesign(TestCase):
    def test_controls_and_24_distinct_trial_inputs(self):
        default = d.HERE.parent / (d.SCALE_NAME+"_RESULTS") / "collect_833918" / "study_report.json"
        evidence = d.verify_evidence(Path(os.environ.get("PAM4_CONTROL_REPORT", default)))
        auth = json.loads((d.HERE/"AUTHORIZATION.json").read_bytes())
        self.assertEqual(len(d.prior_input_hashes()), 2823)
        self.assertEqual(set(map(int, evidence)), set(d.SCALE_INDICES))
        results = {}
        for i in d.case_ids():
            spec = d.case_spec(i)
            f, h = divmod(i,3)
            j = 6*f+h
            self.assertEqual((spec["index"],spec["control_case_index"],spec["stimulus"]),
                             (i,j,d.STIMULI[h]))
            control, original, pin = d._control(j)
            trial, meta = d.build(i)
            self.assertEqual(pin, auth["controls"][str(i)]["control_sha256"])
            self.assertEqual(meta["wave"], original["wave"])
            self.assertEqual(meta["diagnostic"], dict(original["diagnostic"],
                             case=spec,study_mode="SCALE_MAIN4",control_sha256=pin))
            self.assertEqual(spec["buffer_differential_gain"], original["diagnostic"]["case"]["buffer_differential_gain"])
            self.assertEqual(d.command_points(evidence[str(j)]["slots"],spec["study_mode"]),
                             d._parent()[0].command_points(evidence[str(j)]["slots"],"SCALE"))
            self.verify_only_new_main_units(control, trial)
            results[str(i)] = sha256(trial).hexdigest()
            self.assertEqual(meta["portable_sha256"], results[str(i)])
        self.assertEqual(results, auth["portable_sha256"])
        self.assertEqual(len(set(results.values())), 24)
        self.assertTrue(set(results.values()).isdisjoint(d.prior_input_hashes()))

    def verify_only_new_main_units(self, control, trial):
        # Independently remove the new instances and compare the rest of the circuit byte for byte.
        new = {name.encode() for name in ("XTIM3","XTIM4","XTrackpC","XTrackpD","XTracknC","XTracknD")}
        kept = []
        added = Counter()
        lines = trial.splitlines(keepends=True)
        control_lines = set(control.splitlines(keepends=True))
        for line in lines:
            name = line.partition(b" ")[0]
            if name not in new:
                kept.append(line)
                continue
            added[name] += 1
            prefix = name[:-1]
            original = prefix + (b"2" if name.startswith(b"XTIM") else b"B")
            self.assertIn(original + line[len(name):], control_lines)
        self.assertEqual(added, dict.fromkeys(new,1))
        self.assertEqual(b"".join(kept), control)
        proxies = {line for line in lines if line.endswith(b") TIProxy\n")}
        for lane in range(1,64):
            for side in ("p","n"):
                strength_node = f"ti_buf{side}{lane%8}" if lane%8 else f"in{side}"
                exact = (f"XTIproxy{lane}{side} ({strength_node} ti_tm_{lane} ti_tmb_{lane} "
                         f"ti_tl_{lane} ti_tlb_{lane} vdd rcm) TIProxy\n")
                self.assertIn(exact.encode(),proxies)
        self.assertEqual(len(proxies),126)

    def test_wrong_switch_and_proxy_are_rejected(self):
        raw = d._control(0)[0]
        for old, new in [(b"XTrackpB (mp inp ", b"XTrackpB (lp inp "),
                         (b"XTIproxy63p (ti_bufp7 ", b"XTIproxy63p (ti_bufp2 "),
                         (b"XTIL (l out tl tlb ", b"XTIL (m out tl tlb "),
                         (b"XTIM2 (", b"XTIM4 (")]:
            with self.subTest(original=old):
                self.assertEqual(raw.count(old),1)
                with self.assertRaises(ValueError):
                    d.strengthen_main(raw.replace(old,new))

    def test_rejects_wrong_measured_arm(self):
        for index in (3,4,5,45):
            with self.assertRaises(ValueError):
                d._control(index)
        for index in (-1, 24, True):
            with self.assertRaises(ValueError):
                d.case_spec(index)

from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import unittest

import study_design as design


class SplitSwitchDesignTests(unittest.TestCase):
    def test_native_reports_bind_both_endpoints(self):
        default = design.HERE.parent / (design.TARGET_NAME + "_RESULTS") / "collect_817838" / "study_report.json"
        report = Path(os.environ.get("PAM4_CONTROL_REPORT", default))
        self.assertEqual(design.verify_evidence(report), design.evidence())
        wrong = design.HERE / "capture_evidence.json"
        with self.assertRaises(ValueError):
            design.verify_evidence(wrong)
        with self.assertRaises(ValueError):
            design.verify_evidence(report, wrong)

    def test_complete_factorial_with_native_clocks_and_mirrored_loads(self):
        auth = json.loads((design.HERE / "AUTHORIZATION.json").read_bytes())
        groups = set()
        pins = set()
        added_main = {b"XTrackpC", b"XTrackpD", b"XTracknC", b"XTracknD", b"XTIM3", b"XTIM4"}
        added_low = {b"XLowTrackp_2", b"XLowTrackn_2", b"XTIL_2"}
        for f in range(8):
            for h, stimulus in enumerate(design.STIMULI):
                j, k = 9*f + 6+h, 9*f + 3+h
                native, meta, native_pin, both = design._endpoints(j, k)
                base_lines = native.splitlines(keepends=True)
                native_counter = Counter(base_lines)
                all_added = Counter()
                for arm, mode in enumerate(("MAIN_ONLY", "LOW_ONLY")):
                    i = 6*f + 3*arm + h
                    data, trial = design.build(i)
                    case = trial["diagnostic"]["case"]
                    self.assertEqual((case["index"], case["group_index"], case["study_mode"], case["stimulus"],
                                      case["control_case_index"], case["strong_control_case_index"]),
                                     (i, 2*f+arm, mode, stimulus, j, k))
                    self.assertEqual((case["secondary_main_parallel"], case["secondary_low_parallel"]),
                                     ((4, 1), (2, 2))[arm])
                    self.assertEqual(case["control_hardware_group"], meta["diagnostic"]["case"]["hardware_group"])
                    groups.add(case["hardware_group"])
                    self.assertEqual(trial["wave"], meta["wave"])
                    self.assertEqual(trial["diagnostic"]["control_sha256"], native_pin)
                    self.assertEqual(trial["diagnostic"]["target_slots"], design.evidence()[str(j)]["slots"])
                    self.assertEqual(design.command_points(trial["diagnostic"]["target_slots"], mode),
                                     design._acquisition()[0].command_points(trial["diagnostic"]["target_slots"], "STRONG"))
                    self.assertTrue(case["diagnostic_only"])
                    pin = sha256(data).hexdigest()
                    self.assertEqual(pin, trial["portable_sha256"])
                    self.assertEqual(pin, auth["portable_sha256"][str(i)])
                    for key, idx, entry in [("controls", j, design.evidence()[str(j)]),
                                            ("strong_controls", k, design.strong_evidence()[str(k)])]:
                        self.assertEqual(auth[key][str(i)], dict(control_case_index=idx,
                                         control_sha256=entry["portable_sha256"], control_phase_sha256=entry["phase_sha256"],
                                         control_measurements_sha256=entry["measurements_sha256"]))
                    pins.add(pin)
                    names = (added_main, added_low)[arm]
                    lines = data.splitlines(keepends=True)
                    increments = [line for line in lines if line.strip() and line.split(None, 1)[0] in names]
                    self.assertEqual({line.split()[0] for line in increments}, names)
                    self.assertEqual(len(increments), len(names))
                    self.assertEqual([line for line in lines if line not in increments], base_lines)
                    all_added.update(increments)
                self.assertEqual(native_counter + all_added, Counter(both.splitlines(keepends=True)))
        self.assertEqual(len(groups), 16)
        self.assertEqual(len(pins), 48)
        prior = design.prior_input_hashes()
        self.assertEqual(len(prior), auth["prior_input_count"])
        self.assertFalse(prior & pins)

    def test_split_refuses_invalid_cases_and_unrelated_differences(self):
        for i in (-1, 48, 1.0, True):
            with self.assertRaises(ValueError):
                design.case_spec(i)
        native, _, _, strong = design._endpoints(6, 3)
        for data in (native, strong + b"changed\n", strong.replace(b"XLowTrackp_2", b"XOther", 1)):
            with self.assertRaises(ValueError):
                design.split_input(native, data, "MAIN_ONLY")
        with self.assertRaises(ValueError):
            design.split_input(native, strong, "STRONG")


if __name__ == "__main__":
    unittest.main()

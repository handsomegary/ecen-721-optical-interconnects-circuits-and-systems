"""Verify the measured single-factor controls, native mapping and independently composed circuit inputs."""
from collections import Counter
from hashlib import sha256
import re
import unittest

import study_design as design


class TestPhysicalInteraction(unittest.TestCase):
    def test_native_families_and_measured_arms(self):
        self.assertEqual(design.case_ids(), tuple(range(72)))
        self.assertEqual(len(design.prior_input_hashes()), 1743)
        variable, variable_pins = design.source(design.VARIABLE)
        fixed, fixed_pins = design.source(design.FIXED)
        families = Counter()
        histories = Counter()
        for i in design.case_ids():
            case = design.case_spec(i)
            vi, fi = case["variable_case_index"], case["fixed_case_index"]
            v, f = variable.case_spec(vi), fixed.case_spec(fi)
            with self.subTest(i=i):
                self.assertEqual(v["control_case_index"], f["control_case_index"])
                self.assertEqual(case["control_case_index"], v["control_case_index"])
                self.assertEqual(case["stimulus"], f["stimulus"])
                self.assertEqual(case["stimulus"], v["stimulus"])
                self.assertEqual(case["variable_portable_sha256"], variable_pins[str(vi)])
                self.assertEqual(case["fixed_portable_sha256"], fixed_pins[str(fi)])
                self.assertEqual(case["bypass_tau_ps"], design.CONTROL_TAU_PS)
                self.assertEqual((case["study_mode"], case["fixed_mode"]), (v["study_mode"], f["study_mode"]))
                self.assertFalse(case["diagnostic_only"])
            families[(case["control_hardware_group"], case["study_mode"])] += 1
            histories[(case["control_hardware_group"], case["study_mode"], case["stimulus"])] += 1
        self.assertEqual(len(families), 24)
        self.assertEqual(set(families.values()), {3})
        self.assertEqual(len(histories), 72)
        with self.assertRaises(ValueError):
            design.case_spec(True)
        with self.assertRaises(ValueError):
            design.case_spec(72)

    def test_all_72_physical_inputs_and_native_probes(self):
        variable, vpins = design.source(design.VARIABLE)
        fixed, fpins = design.source(design.FIXED)
        native, native_pins = design._parent()
        pins = set()
        for i in design.case_ids():
            data, metadata = design.build(i)
            d = metadata["diagnostic"]
            case = d["case"]
            fi = case["fixed_case_index"]
            fixed_bytes, fm = design.fixed_arm(fi)
            var_bytes, vm = variable.build(i)
            with self.subTest(i=i):
                self.assertEqual(sha256(var_bytes).hexdigest(), vpins[str(i)])
                self.assertEqual(sha256(fixed_bytes).hexdigest(), fpins[str(fi)])
                self.assertEqual(d["control_sha256"], native_pins[str(case["control_case_index"])])
                self.assertEqual(fm["diagnostic"]["control_sha256"], d["control_sha256"])
                self.assertEqual(metadata["wave"], vm["wave"])
                self.assertEqual((d["active_bank"], d["active_branch"]), (0, 0))
                self.assertEqual(d["cml_output_pair"], ["inp", "inn"])
                self.assertEqual(d["secondary_main_pair"], ["mp", "mn"])
                self.assertEqual(d["secondary_low_pair"], ["lp", "ln"])
                self.assertEqual(len(re.findall(rb"^XTIproxy\d+[pn] ", data, re.M)), 126)
                branches = re.compile(rb"^CTINeu[^\n]+\n", re.M)
                self.assertEqual(len(branches.findall(data)), 16)
                self.assertEqual(branches.findall(data), branches.findall(fixed_bytes))
                self.assertEqual(branches.sub(b"", data), var_bytes)
                self.assertEqual(d["cml"], vm["diagnostic"]["cml"])
                self.assertEqual(d["cml"]["tail_gate_bias_V"], case["trial_tail_gate_bias_V"])
                self.assertEqual(d["cml"]["load_per_output_ohm"], case["trial_load_per_output_ohm"])
                self.assertEqual(case["branch_capacitance_fF"], case["parallel_cells"]/20)
                pin = sha256(data).hexdigest()
                self.assertEqual(metadata["portable_sha256"], pin)
                pins.add(pin)
        self.assertEqual(len(pins), 72)
        self.assertTrue(pins.isdisjoint(design.prior_input_hashes()))


if __name__ == "__main__":
    unittest.main()

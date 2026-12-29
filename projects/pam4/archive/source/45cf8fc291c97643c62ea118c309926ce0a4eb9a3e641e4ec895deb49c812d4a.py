import copy
import unittest
from unittest.mock import patch

import admission as gate


def fixture():
    ref = gate.pinned(gate.HERE / "transfer_baseline.json", gate.BASELINE)
    report = dict(schema=gate.SCHEMA, status="complete", accepted_arrays={"A": "834782"},
                  execution_account="second", stage="A", planned_cases=24, completed_cases=24, diagnostic_only=True,
                  stage_frontend_pass=None, full_112gs_adc_pass=None, authorization_sha256=gate.AUTH,
                  manifest_sha256=gate.MANIFEST, approval_sha256=gate.APPROVAL, submission_sha256=gate.SUBMISSION,
                  control_report_sha256=gate.CONTROL, cases=[])
    for i in range(24):
        report["cases"].append(dict(case_index=i, array_id="834782", state="measured",
                                    portable_sha256=ref["portable_sha256"][str(i)],
                                    design={"study_mode": "B2_Z_SWITCH2"}, codes=[], raw_decisions=[]))
    pair = dict(schema=gate.SCHEMA + "_paired", trial_array="834782", trial_sha256="a"*64, control_array="834006",
                control_sha256=gate.CONTROL, discovery_array="834550", discovery_pair_sha256=ref["discovery_pair_sha256"],
                matched_conversions=288, planned_apertures=576, fully_comparable_apertures=576,
                diagnostic_only=True, stage_frontend_pass=None, full_112gs_adc_pass=None, slots=[])
    for base in ref["fixed"]:
        f, h, n = base["key"]
        case = report["cases"][3*f + gate.HISTORIES.index(h)]
        arm = copy.deepcopy(base["old"])
        q = dict(time_s=0.0, gate="Z", b2_minus_selected_reference_mV=-12.0)
        slot = dict(family=f, history=h, conversion=n, target_code=base["target"],
                    arms={"EARLY_OFF": base["old"], "B2_Z_SWITCH2": arm},
                    trial_original_b1_clock=dict(pre_original_rise=q, original_rise={"b1_sense_target_side": "correct"}),
                    discovery_different_b1_clock=dict(pre_original_rise=dict(q, b2_minus_selected_reference_mV=-18.0)))
        pair["slots"].append(slot)
        case["codes"].append(dict(conversion=n, expected_code=base["target"], registered_error=arm["registered_error"],
                                  comparator_error=arm["comparator_error"]))
        case["raw_decisions"].append(dict(conversion=n,bits_msb_to_lsb=list(arm["raw_bits_msb_to_lsb"])))
    return ref, report, pair


class DecisionTests(unittest.TestCase):
    def setUp(self):
        self.ref, self.report, self.pair = fixture()
        self.index = next(i for i,b in enumerate(self.ref["fixed"]) if b["shared_b1"])
        self.slot = self.pair["slots"][self.index]
        self.arm = self.slot["arms"]["B2_Z_SWITCH2"]

    def decide(self):
        return gate.adjudicate(self.report, self.pair, self.ref, "a"*64, "b"*64)

    def set_result(self, err, raw):
        f, h, n = self.ref["fixed"][self.index]["key"]
        case = self.report["cases"][3*f + gate.HISTORIES.index(h)]
        self.arm["registered_error"] = err
        self.arm["raw_bits_msb_to_lsb"][5] = raw
        row = next(row for row in case["codes"] if row["conversion"] == n)
        row["registered_error"] = err
        bits = next(row for row in case["raw_decisions"] if row["conversion"] == n)
        bits["bits_msb_to_lsb"] = self.arm["raw_bits_msb_to_lsb"][:]

    def test_shared_intersection_and_no_electrical_change(self):
        from collections import Counter
        self.assertEqual(Counter(v["target"] for v in self.ref["fixed"] if v["shared_b1"]), {42:16,96:8})
        self.assertFalse(self.decide()["execute"])

    def test_positive_same_clock_bit_and_analog_support(self):
        self.set_result(0, (self.slot["target_code"] >> 1) & 1)
        self.assertTrue(self.decide()["execute"])
        self.slot["trial_original_b1_clock"]["original_rise"]["b1_sense_target_side"] = "wrong"
        self.assertFalse(self.decide()["execute"])

    def test_b0_tolerance_or_missing_raw_is_insufficient(self):
        target = self.slot["target_code"]
        original_bit = ((target + self.arm["registered_error"]) >> 1) & 1
        self.set_result(1, original_bit)
        self.assertFalse(self.decide()["execute"])
        self.set_result(0, None)
        self.assertFalse(self.decide()["execute"])

    def test_mismatch_missing_or_foreign_native_evidence(self):
        self.arm["registered_error"] = 37
        with self.assertRaises(ValueError):
            self.decide()
        self.pair["slots"].pop()
        with self.assertRaises(ValueError):
            self.decide()
        self.report["submission_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            self.decide()

    def test_missing_or_unpinned_exports(self):
        with patch.dict("os.environ", {}, clear=True), self.assertRaises(KeyError):
            gate.verified_decision()
        with self.assertRaises(ValueError):
            gate.pinned(gate.HERE / "transfer_baseline.json", "0"*64)

import unittest

import gain_evidence as evidence


class QualificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.transfer = evidence.read_source("transfer")
        cls.aperture = evidence.read_source("aperture")

    def test_native_reports_reproduce_frozen_evidence(self):
        self.assertEqual(evidence.verify_qualification(), evidence.verify_qualification(deep=False))

    def test_physical_winner_stops_followup(self):
        passed = dict(self.aperture, stage_frontend_pass=True, passing_hardware_groups=["winner"])
        with self.assertRaises(ValueError):
            evidence.qualify(self.transfer, passed)

    def test_missing_endpoint_family_is_rejected(self):
        incomplete = dict(self.transfer, cases=self.transfer["cases"][1:])
        with self.assertRaises(ValueError):
            evidence.qualify(incomplete, self.aperture)

    def test_endpoints_must_be_original_target_codes(self):
        slots = list(self.transfer["cases"][0]["slots"])
        slots[1] = dict(slots[1], target_code=1)
        with self.assertRaises(ValueError):
            evidence.span(slots, "low", "trial")

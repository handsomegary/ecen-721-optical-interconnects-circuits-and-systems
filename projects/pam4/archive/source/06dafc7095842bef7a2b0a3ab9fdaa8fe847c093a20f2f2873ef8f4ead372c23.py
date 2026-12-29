"""Exercise acceptance, pairing, and the no-physical-winner decision without a solver."""
import json
import unittest
from unittest.mock import patch

import qualify as q


class RetainedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old = q.read(q.OUTPUTS / q.OLD / "study_report.json")
        cls.ideal = q.pair_index(cls.old, q.read(q.OUTPUTS / q.OLD / "paired_comparison.json"))

    def test_current_dependencies_and_receipts(self):
        auth, _, _ = q.verify_inputs(q.OUTPUTS)
        self.assertEqual(auth["array"],"828131")
        self.assertEqual(auth["solver_runs"],0)

    def test_matched_coverage_and_treatment_direction(self):
        # Fixture uses old numerical readings in both arms; CAP explicitly reuses the old RC8 control.
        cap = {}
        for key, slot in self.ideal.items():
            mode = key[-1]
            new_name = {"L1ps":"CAP","L3ps":"PEAK3","L6ps":"PEAK6"}[mode]
            copy = json.loads(json.dumps(slot))
            if new_name == "CAP":
                for edge in ("low","main"):
                    node = copy["edges"][edge]["nodes"]["handoff"]
                    node["trial"] = node["control"]
            cap[(*key[:-1],new_name)] = copy
        audit = q.joined_effects(self.ideal,cap)
        self.assertEqual(audit["matched_aperture_pairs"],1152)
        self.assertEqual(audit["jointly_available_pairs"],1152)
        self.assertEqual(len(audit["by_history_time_and_edge"]),12)
        self.assertTrue(all(r["ideal_rc8_reduction_lsb"] == r["loaded_rc4_reduction_lsb"] for r in audit["rows"]))
        next(v for k,v in cap.items() if k[-1]=="CAP")["target_code"] = -5
        with self.assertRaisesRegex(ValueError,"different target"):
            q.joined_effects(self.ideal,cap)

    def test_missing_apertures_keep_full_roster_and_joint_denominator(self):
        alternate = {"L1ps":"CAP","L3ps":"PEAK3","L6ps":"PEAK6"}
        new = {(*k[:-1],alternate[k[-1]]):json.loads(json.dumps(slot))
               for k,slot in self.ideal.items()}
        # Remove all 96 loaded PEAK3 MAIN apertures for plateau plus a single LOW aperture.
        removed_low = False
        for key,slot in new.items():
            if key[-1] == "PEAK3" and key[3] == "plateau":
                slot["edges"]["main"]["nodes"]["handoff"]["trial"] = None
                if not removed_low:
                    slot["edges"]["low"]["nodes"]["handoff"]["trial"] = None
                    removed_low = True
        audit = q.joined_effects(self.ideal,new)
        self.assertEqual((audit["matched_aperture_pairs"],audit["jointly_available_pairs"],audit["unavailable_pairs"]),
                         (1152,1055,97))
        strata = {(x["history"],x["tau_ps"],x["edge"]):x for x in audit["by_history_time_and_edge"]}
        empty = strata["plateau",3,"main"]
        self.assertEqual((empty["slots"],empty["jointly_available"],empty["unavailable"]),(96,0,96))
        self.assertEqual(empty["effects"]["ideal_rc8_reduction_lsb"]["available_in_study"],96)
        self.assertIsNone(empty["effects"]["loaded_rc4_reduction_lsb"]["median"])
        self.assertIsNone(empty["worst_loaded_delta"])
        mixed = strata["plateau",3,"low"]
        self.assertEqual(mixed["effects"]["loaded_rc4_reduction_lsb"]["joint_denominator"],95)

    def test_manifest_rejects_missing_duplicate_and_traversal(self):
        p = q.OUTPUTS / (q.PARENT + "_RESULTS") / "submit_828131"
        names = {"submission.json", "approval.json"}
        seal = q.digest(p/"SHA256SUMS.txt")
        good = (p/"SHA256SUMS.txt").read_text(encoding="ascii")
        for text in (good + good, good.replace("submission.json","../submission.json"), ""):
            with patch.object(q.Path, "read_text", return_value=text):
                with self.assertRaises(ValueError):
                    q.verify_manifest(p,seal,names)
        self.assertEqual(set(q.verify_manifest(p,seal,names)),names)

    def test_only_a_complete_group_advances(self):
        cases = [{"design":{"hardware_group":str(i),"stimulus":h},"stage_case_pass":i==0}
                 for i in range(24) for h in q.HISTORIES]
        fixture = dict(cases=cases,stage_frontend_pass=True,passing_hardware_groups=["0"],full_112gs_adc_pass=None)
        self.assertTrue(q.verdict(fixture)["disposition"].startswith("qualify_1ohm"))
        cases[0]["stage_case_pass"] = False
        with self.assertRaisesRegex(ValueError,"mismatch"):
            q.verdict(fixture)
        fixture.update(stage_frontend_pass=False,passing_hardware_groups=[])
        self.assertEqual(q.verdict(fixture)["disposition"],"close_peaking_branch")

    def test_older_similarly_shaped_collection_is_not_new_parent(self):
        old = q.OUTPUTS / "PAM4_TI112_DRAIN_EQUALIZATION_ACCT1_TT_20261207_RESULTS" / "collect_827604"
        with self.assertRaisesRegex(ValueError,"828131"):
            q.collect(q.OUTPUTS,old,q.digest(old/"SHA256SUMS.txt"))

    def test_real_case_provenance_and_changed_aperture(self):
        old = q.OUTPUTS / "PAM4_TI112_DRAIN_EQUALIZATION_ACCT1_TT_20261207_RESULTS" / "collect_827604"
        report = q.read(old / "study_report.json")
        auth = dict(array="827604",approval=report["approval_sha256"],submission=report["submission_sha256"])
        case = report["cases"][0]
        pins = {"case-0/"+n:q.digest(old/"case-0"/n) for n in q.ARTIFACTS}
        q.validate_case(old,case,pins,auth)
        case["rows"][0]["target_code"] = -1
        with self.assertRaisesRegex(ValueError,"apertures differ"):
            q.validate_case(old,case,pins,auth)


if __name__ == "__main__":
    unittest.main()


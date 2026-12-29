import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

import neutral_summary as summary


def family_fixture():
    cases, controls = [], {}
    for h, history in enumerate(summary.HISTORIES):
        controls[h] = dict(design=dict(hardware_group="TEST", stimulus=history),
                           checks={"slice": False}, stage_case_pass=False)
        for i, mode in enumerate(summary.ARMS[1:]):
            slots = []
            for k in range(12):
                edges = {}
                for edge in summary.EDGES:
                    values = [-4, -2, 3, -1]
                    if k == 7 and history == "alternate" and edge == "main":
                        values = [1, 2, -4, -7]
                    if k == 9 and history == "plateau":
                        values = [v + 0.5 for v in values]
                    nodes = {}
                    for node in ("hold", "handoff"):
                        scale = 0.5 if node == "hold" else 1
                        def reading(v):
                            return dict(target_error_lsb=scale*v, cm_error_mV=-2*scale*v)
                        nodes[node] = {"trial":reading(values[i+1]), "control":reading(values[0])}
                    edges[edge] = dict(trial_time_s=(k+1)*1e-9, control_time_s=(k+1)*1e-9, nodes=nodes)
                slots.append(dict(conversion=k, target_code=1 if k==9 else k+5, edges=edges))
            cases.append(dict(mode=mode, history=history, case=3*h+i, control=h, checks={"slice":False},
                              stage_case_pass=False, slots=slots))
    return cases, controls


class NeutralSummaryTests(unittest.TestCase):
    def test_signed_vs_absolute_effects_and_peak_locations(self):
        cases, controls = family_fixture()
        f = summary.family_summary("TEST", cases, controls)
        self.assertEqual(len(f["slots"]),72)
        first = f["slots"][0]["contrasts"]
        self.assertEqual(first["DIAG_minus_IN"]["handoff_error_lsb"],
                         {"signed_change":5, "abs_error_reduction":-1})
        self.assertEqual(first["IN_minus_native"]["hold_cm_error_mV"],
                         {"signed_change":-2, "abs_error_reduction":2})
        self.assertEqual(first["NEUT_minus_DIAG"]["handoff_error_lsb"],
                         {"signed_change":-4, "abs_error_reduction":2})
        peak = f["worst_over_three_histories"]["NEUT"]["handoff_error_lsb"]
        self.assertEqual(peak["slot"], dict(history="alternate",conversion=7,edge="main",target_code=12))
        self.assertEqual(peak["signed_value"],-7)
        effect = f["same_slot_effects"]["NEUT_minus_DIAG"]["handoff_error_lsb"]
        self.assertEqual(effect["strongest_worsening"]["slot"], peak["slot"])
        self.assertEqual(effect["strongest_worsening"]["abs_error_reduction"], -3)
        self.assertGreater(effect["strongest_improvement"]["abs_error_reduction"], 0)
        self.assertEqual(effect["measured"],72)
        self.assertEqual(f["c9_history_by_edge"]["low"]["plateau_minus_alternate"]["NEUT"]["handoff_error_lsb"],0.5)
        self.assertFalse(any(f["all_three_histories_pass"].values()))

    def test_missing_reading_preserved_and_excluded_only_where_needed(self):
        cases, controls = family_fixture()
        edge = cases[0]["slots"][3]["edges"]["main"]
        edge["trial_time_s"] = None
        for node in edge["nodes"].values():
            node["trial"] = None
        f = summary.family_summary("TEST", cases, controls)
        contrasts = f["slots"][7]["contrasts"]
        self.assertIsNone(contrasts["IN_minus_native"]["handoff_error_lsb"]["signed_change"])
        self.assertEqual(f["same_slot_effects"]["DIAG_minus_IN"]["handoff_cm_error_mV"]["measured"],71)
        self.assertEqual(f["same_slot_effects"]["NEUT_minus_DIAG"]["handoff_cm_error_mV"]["measured"],72)
        self.assertFalse(f["original_case_gates"]["IN"]["plateau"]["stage_case_pass"])

    def test_incomplete_or_duplicate_treatment_rejected(self):
        cases, controls = family_fixture()
        for invalid in (cases[:-1], cases+[cases[0]]):
            with self.assertRaises(ValueError):
                summary.family_summary("TEST", invalid, controls)

    def test_shared_native_observation_must_be_identical(self):
        cases, controls = family_fixture()
        cases[1]["slots"][0]["edges"]["low"]["nodes"]["hold"]["control"]["cm_error_mV"] += 1
        with self.assertRaisesRegex(ValueError,"Native measurement"):
            summary.family_summary("TEST", cases, controls)

    def test_paired_json_tampering_rejected(self):
        paired = Mock(spec=Path)
        obj = {"trial_to_control_slots":864, "stage_frontend_pass":False}
        paired.read_bytes.return_value = json.dumps(dict(obj,stage_frontend_pass=0)).encode()
        module = Mock()
        module.compare.return_value = obj
        with patch.dict(sys.modules, {"compare_study":module}):
            with self.assertRaisesRegex(ValueError,"differs from verified"):
                summary.verified_summary(paired, Path("trial"), Path("control"), "1"*64)


if __name__ == "__main__":
    unittest.main()

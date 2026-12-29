"""Regression cases for the two closing apertures and retained SAR outcomes."""
from copy import deepcopy
import unittest

import compare_study as comparison
import target_summary as summary


def analog(v, cm, target):
    p,n = cm+v/2,cm-v/2
    return dict(positive_V=p, negative_V=n, diff_V=v, cm_V=cm, target_error_lsb=(v-target)/0.001,
                cm_error_mV=0.0, bracket_voltage={"positive_V":[p,p], "negative_V":[n,n]})


def frame(mode):
    target = 0.023
    row = dict(conversion=0, target_code=93, target_diff_V=target, intended_edges_s=[38e-12,55e-12,65e-12],
               measured_edges_s=[38e-12,55e-12,65e-12], sample_path={}, edges_pass=True, source_target_pass=True)
    for edge,at in zip(comparison.EDGES,row["measured_edges_s"]):
        active = edge != "master" and mode in (edge.upper(),"BOTH")
        nodes = {node:analog(0.006,0.75,target) for node in comparison.NODES}
        nodes["handoff"] = analog(target if active else 0.006,0.75,target)
        row["sample_path"][edge] = dict(time_s=at, trace_bracket_s=[at-0.125e-12,at+0.125e-12],strobe_s=0.25e-12,
            fixture_bracket=dict(zip(comparison.design.CONTROL_NODES,([int(active)]*2,[target]*2))), nodes=nodes)
        if edge != "master":
            row["handoff_at_"+edge] = nodes["handoff"]
    return row


class TargetApertures(unittest.TestCase):
    def test_schedules_match_independent_inactive_and_active_edge_laws(self):
        control = frame("R0")
        for mode in ("LOW","MAIN","BOTH"):
            slot=comparison.match_rows(frame(mode),control,{"study_mode":mode})
            self.assertTrue(slot["fixture_valid"])
            self.assertEqual(summary.edge_class(slot,"trial"),{"LOW":"low_only","MAIN":"main_only","BOTH":"both"}[mode])
            self.assertEqual(summary.edge_class(slot,"control"),"neither")

    def test_wrong_unselected_edge_and_cm_are_ineligible(self):
        row,control = frame("BOTH"),frame("R0")
        main=row["sample_path"]["main"]
        bad=comparison.match_rows(row,control,{"study_mode":"LOW"})
        self.assertIn("wrong_window",bad["edges"]["main"]["issues"])
        main["nodes"]["handoff"] = analog(row["target_diff_V"],0.77,row["target_diff_V"])
        row["handoff_at_main"]=main["nodes"]["handoff"]
        bad=comparison.match_rows(row,control,{"study_mode":"BOTH"})
        self.assertFalse(bad["fixture_valid"])
        self.assertIn("common_mode",bad["edges"]["main"]["issues"])

    def test_missing_and_shifted_edges_excluded(self):
        row,control = frame("MAIN"),frame("R0")
        row["sample_path"]["master"]["time_s"] = row["measured_edges_s"][0] = None
        row["edges_pass"] = False
        control["measured_edges_s"][2] += 0.5e-12
        control["sample_path"]["main"]["time_s"] = control["measured_edges_s"][2]
        slot=comparison.match_rows(row,control,{"study_mode":"MAIN"})
        self.assertFalse(slot["fixture_valid"])
        self.assertIn("missing_edge",slot["edges"]["master"]["issues"])
        self.assertIn("edge_alignment",slot["edges"]["main"]["issues"])

    def test_codes_keep_availability_exact_within_one_and_agreement_distinct(self):
        slots = []
        for comp,reg in ((63,63),(64,64),(None,64),(65,62)):
            code=dict(expected_code=64,comparator_code=comp,registered_565_code=reg,
                      comparator_error=None if comp is None else comp-64,registered_error=reg-64,
                      comparator_registered_agreement=comp is not None and comp==reg)
            slots.append({"trial_code":comparison.code_evidence(code,64)})
        counts=summary.code_counts(slots,"trial_code")
        self.assertEqual([counts[k] for k in ("slots","comparator_available","register_available","agreements",
                                              "agreed_exact","agreed_within_one","register_exact","register_within_one")],
                         [4,3,4,2,1,2,2,3])
        wrong=deepcopy(slots[2]["trial_code"])
        wrong["comparator_registered_agreement"]=True
        with self.assertRaises(ValueError): comparison.code_evidence(wrong,64)


if __name__ == "__main__":
    unittest.main()

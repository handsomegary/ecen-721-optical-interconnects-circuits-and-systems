from copy import deepcopy
import unittest

import compare_primary as match


def fixture(history="alternate"):
    d = {k:1 for k in match.FACTORS}
    d.update(stimulus=history, primary_nmos_parallel=2, primary_pmos_parallel=3)
    edge = 38e-12
    rows = [dict(conversion=i, target_code=i, target_diff_V=0.001*i,
                 measured_edges_s=[edge,55e-12,65e-12], intended_edges_s=[edge,55e-12,65e-12],
                 **{k:{"target_error_lsb":0.0} for k in match.POINTS}) for i in range(12)]
    ref = dict(rows=rows, case_index=0, array_id="792686", design=d, state="measured", portable_sha256="old")
    trial = deepcopy(ref)
    trial["design"].update(primary_pmos_parallel=4, hardware_group="test", control_case_index=0)
    trial.update(control_sha256="old", stage_case_pass=False)
    for row in trial["rows"]:
        row["handoff_at_low"]["target_error_lsb"]=-2
        samples = []
        for dt in match.OFFSETS:
            t = edge + dt*1e-12
            samples.append(dict(offset_ps=dt,time_s=t,trace_bracket_s=[t,t],bus_target_lsb=-1.0,
                                hold_target_lsb=dt-1,hold_minus_bus_lsb=dt,hold_cm_V=0.75))
        row["primary_track_window"] = dict(measured_edge_s=edge,strobe_s=0.25e-12,samples=samples)
    return trial, ref, 0, "old"


class CompareTests(unittest.TestCase):
    def test_signed_delta_and_worst_across_histories(self):
        cases = [match.compare(*fixture(h)) for h in sorted(match.HISTORIES)]
        g = match.group_summary(cases)
        self.assertEqual(g["change_in_worst_lsb"], 2)
        sentinel = g["alternate_conversion_2"]
        self.assertEqual(sentinel["points"]["handoff_at_low"]["change_lsb"], -2)
        self.assertEqual(sentinel["event"]["hold_bus_change_across_slew_lsb"], 1)
        self.assertFalse(g["stage_group_pass"])

    def test_unobserved_gate_not_counted_as_zero(self):
        trial, ref, i, pin = fixture()
        trial["rows"][0]["handoff_at_main"]=None
        c = match.compare(trial, ref, i, pin)
        self.assertIsNone(match.peak([c], "trial_lsb", "handoff_at_main"))

    def test_mismatched_control_and_unbracketed_event_rejected(self):
        for key in ("control","event"):
            trial, ref, i, pin = fixture()
            if key == "control":
                ref["design"]["hold_fF"] = 77
            else:
                trial["rows"][0]["primary_track_window"]["samples"][0]["trace_bracket_s"] = None
            with self.assertRaises(ValueError):
                match.compare(trial,ref,i,pin)


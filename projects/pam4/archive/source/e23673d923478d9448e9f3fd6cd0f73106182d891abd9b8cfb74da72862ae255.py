import unittest
from copy import deepcopy

import compare_dummy as compare


def event(offsets):
    edge = 38e-12
    samples=[]
    for dt in offsets:
        time=edge+dt*1e-12
        samples.append(dict(time_s=time,trace_bracket_s=[time,time],offset_ps=dt,hold_target_lsb=-3,
                            bus_target_lsb=-1,hold_minus_bus_lsb=-2,hold_cm_V=0.75))
    return dict(measured_edge_s=edge,strobe_s=0.25e-12,samples=samples)


def fixture(history="alternate"):
    design=dict(primary_nmos_parallel=2,primary_pmos_parallel=4,source_ohm=1,load_per_cell_ohm=1100,
                degeneration_ohm=300,parallel_cells=6,hold_fF=5,stimulus=history,hardware_group="control")
    fields=("primary_hold_at_master","primary_hold_at_low","primary_hold_at_main","handoff_at_low","handoff_at_main")
    rows=[dict(conversion=i,target_code=i,target_diff_V=i/128,intended_edges_s=[38e-12,55e-12,65e-12],
               measured_edges_s=[38e-12,55e-12,65e-12],primary_track_window=event(compare.EARLY),
               **{k:dict(target_error_lsb=-4,cm_error_mV=3) for k in fields}) for i in range(12)]
    ref=dict(case_index=30,design=design,rows=rows,portable_sha256="ref",state="measured",
             array_id="793925",stage_case_pass=False)
    arms=[]
    for mode,i,pair in (("clocked",0,3),("static",3,0)):
        c=deepcopy(ref)
        c.update(case_index=i,control_sha256="ref",array_id="999")
        c["design"].update(paired_case_index=pair,control_case_index=30,control_hardware_group="control",
                           hardware_group="test_"+mode,dummy_mode=mode,dummy_count=1)
        for row in c["rows"]:
            row["post_master_window"]=event(compare.LATE)
            if mode=="clocked":
                row["handoff_at_low"]["target_error_lsb"]=-6
                row["handoff_at_main"]["cm_error_mV"]=-7
        arms.append(c)
    return *arms,ref


class ComparisonTests(unittest.TestCase):
    def test_three_arm_signed_deltas_and_both_aperture_peaks(self):
        cases=[compare.compare(*fixture(h)) for h in sorted(compare.HISTORIES)]
        slot=cases[0]["slots"][0]
        self.assertEqual(slot["handoff_at_low"]["target_error_lsb"]["clocked_minus_static"],-2)
        self.assertEqual(len(slot["early_window"]),7)
        self.assertEqual(len(slot["post_master_window"]),5)
        self.assertIn("no_dummy",slot["early_window"][0]["hold_minus_bus_lsb"])
        self.assertNotIn("no_dummy",slot["post_master_window"][0]["hold_minus_bus_lsb"])
        group=compare.group_summary(cases)
        self.assertEqual(group["target_error_lsb"]["worst_and_changes"]["clocked_minus_static"],2)
        self.assertEqual(group["cm_error_mV"]["worst_and_changes"]["clocked_minus_no_dummy"],4)
        self.assertFalse(group["stage_group_pass"]["clocked"])

    def test_missing_is_unknown(self):
        clocked,static,ref=fixture()
        row=clocked["rows"][0]
        row["handoff_at_low"]=None
        s=row["post_master_window"]["samples"][0]
        s.update(trace_bracket_s=None,**dict.fromkeys(compare.EVENT_FIELDS))
        c=compare.compare(clocked,static,ref)
        self.assertIsNone(compare.worst([c],"clocked","target_error_lsb"))
        self.assertIsNone(c["slots"][0]["post_master_window"][0]["hold_target_lsb"]["clocked_minus_static"])

    def test_wrong_pair_history_and_timing_rejected(self):
        for key in ("index","mode","history","nominal","offset","ratio"):
            clocked,static,ref=fixture()
            if key=="index":
                static["design"]["paired_case_index"]=6
            elif key=="mode":
                static["design"]["dummy_mode"]="clocked"
            elif key=="history":
                ref["design"]["stimulus"]="plateau"
            elif key=="nominal":
                static["rows"][0]["intended_edges_s"][0]+=1e-12
            elif key=="offset":
                clocked["rows"][0]["primary_track_window"]["samples"][0]["offset_ps"]=-4
            else:
                clocked["design"]["dummy_count"]=3
            with self.assertRaises(ValueError):
                compare.compare(clocked,static,ref)


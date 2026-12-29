"""Aperture, SAR decoding and matched-factor summaries."""
import unittest
import compare_study as comparison
import acquisition_summary as summary


def node(v,cm,target):
    p,n = cm+v/2,cm-v/2
    return dict(diff_V=v, cm_V=cm, target_error_lsb=(v-target)/0.001, cm_error_mV=(cm-.75)*1000,
                positive_V=p, negative_V=n, bracket_voltage={"positive_V":[p,p],"negative_V":[n,n]})


def row(early):
    target=.023
    result=dict(conversion=0, target_code=93, target_diff_V=target, intended_edges_s=[38e-12,55e-12,65e-12],
                measured_edges_s=[38e-12,55e-12,65e-12], sample_path={}, edges_pass=True, source_target_pass=True)
    for edge,at in zip(comparison.EDGES,result["measured_edges_s"]):
        active=early or edge!="master"
        nodes={n:node(.006,.75,target) for n in comparison.NODES}
        nodes["handoff"]=node(target if active else .006,.75,target)
        result["sample_path"][edge]=dict(time_s=at,trace_bracket_s=[at,at],strobe_s=.25e-12,
              fixture_bracket=dict(zip(comparison.design.CONTROL_NODES,([int(active)]*2,[target]*2))),nodes=nodes)
        if edge!="master":
            result["handoff_at_"+edge]=nodes["handoff"]
    return result


class SecondaryAcquisition(unittest.TestCase):
    def test_control_and_timing_modes(self):
        for mode in summary.MODES:
            early=False
            s=comparison.match_rows(row(early),row(False),dict(study_mode=mode))
            self.assertTrue(s["fixture_valid"])
            self.assertIs(s["edges"]["master"]["active"],early)
            self.assertTrue(all(s["edges"][e]["active"] for e in ("low","main")))
        wrong=comparison.match_rows(row(True),row(False),dict(study_mode="ANTI"))
        self.assertFalse(wrong["fixture_valid"])
        self.assertIn("wrong_window",wrong["edges"]["master"]["issues"])

    def test_missing_or_shifted_edge(self):
        r=row(True)
        r["measured_edges_s"][0]=r["sample_path"]["master"]["time_s"]=None
        b=row(False)
        b["measured_edges_s"][1]+=1e-12
        b["sample_path"]["low"]["time_s"]=b["measured_edges_s"][1]
        s=comparison.match_rows(r,b,dict(study_mode="SYNC"))
        self.assertFalse(s["fixture_valid"])
        self.assertIn("missing_edge",s["edges"]["master"]["issues"])
        self.assertIn("edge_alignment",s["edges"]["low"]["issues"])

    def test_signed_readback_and_unresolved_word(self):
        self.assertEqual(comparison.checked_decision([1,0,0,0,0,0,1],dict(comparator_code=65)),[1,0,0,0,0,0,1])
        self.assertIsNone(comparison.checked_decision([1,None,0,0,0,0,1],dict(comparator_code=None))[1])
        with self.assertRaises(ValueError):
            comparison.checked_decision([0]*7,dict(comparator_code=127))
        with self.assertRaises(ValueError):
            comparison.checked_decision([None,2],dict(comparator_code=None))

    def test_paired_errors_and_bit_counts(self):
        cases={"STRONG":6,"ANTI":0}
        base=dict(code=dict(comparator_error=None,registered_error=7,comparator_registered_agreement=False),
                  bits=[1,1,1,None,1,1,1],low_plate=-5,main_plate=2,sampled_dac=-4)
        current=dict(code=dict(comparator_error=1,registered_error=1,comparator_registered_agreement=True),
                     bits=[1,1,1,0,1,1,1],low_plate=-1,main_plate=3,sampled_dac=-2)
        f=dict(cases=cases,history="alternate",control_case=6,conversion=2,target_code=127,arms={"STRONG":base,"ANTI":current})
        for sample in (base,current):
            sample.update(dict.fromkeys(summary.CM,0.0))
        current["readout_565_change_mV"] = 12.0
        b=summary.mode_stats([f],"STRONG")
        self.assertEqual(b["unresolved_trials_by_bit"]["b3"],1)
        self.assertEqual(b["registered"]["outside_one"],1)
        self.assertEqual(b["codes_by_sampled_dac_error_at_67ps"]["outside_one_lsb"]["register_outside_one"],1)
        self.assertEqual(b["codes_by_sampled_dac_error_at_67ps"]["within_one_lsb"]["conversions"],0)
        self.assertEqual(b["samples"]["low_plate"]["worst"]["signed_error_lsb"],-5)
        self.assertEqual(summary.mode_stats([f],"ANTI")["outside_native_common_mode_gate"],1)
        effect=summary.paired_effect([f],"ANTI","STRONG")
        self.assertEqual(effect["low_plate"]["improved_by_at_least_one_lsb"],1)
        self.assertEqual(effect["main_plate"]["worsened_by_at_least_one_lsb"],1)
        self.assertEqual(effect["registered_error"]["moved_into_one"],1)
        self.assertEqual(effect["comparator_error"]["newly_available"],1)


if __name__=="__main__":
    unittest.main()

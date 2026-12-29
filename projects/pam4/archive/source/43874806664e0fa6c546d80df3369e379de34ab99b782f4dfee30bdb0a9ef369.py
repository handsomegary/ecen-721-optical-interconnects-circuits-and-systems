import unittest

import compare_study as comparison


def synthetic_cases():
    result=[]
    for history,shift in zip(("plateau","alternate","multilevel"),[0,1,2]):
        for mode,delta in (("OFF",0.),("EARLY",-1.1),("LATE",2.)):
            rows=[]
            for i in range(12):
                new=4.+shift+delta
                node={"trial":{"target_error_lsb":new}, "control":{"target_error_lsb":5.+shift}}
                rows.append(dict(conversion=i,target_code=i,edges={k:{"nodes":{"handoff":node}} for k in comparison.EDGES},
                     equalizer_snapshots={k:{"diff_V":new*.00078} for k in ("-33","-21","-19","-9","-7")}))
            result.append(dict(history=history,mode=mode,hardware_group="family_DRAINEQ_"+mode,slots=rows))
    return result


class PairedEqualizer(unittest.TestCase):
    def test_fixed_target_spread_and_same_slot_penalty(self):
        result=comparison.paired_slots(synthetic_cases())["family"]
        self.assertEqual(len(result["slot_changes"]),36)
        change=result["slot_changes"][0]["changes_vs_off"]
        self.assertFalse(change["EARLY"]["low"]["worsened_by_at_least_one"])
        self.assertTrue(change["LATE"]["low"]["worsened_by_at_least_one"])
        self.assertEqual(result["history_ranges"][0]["history_range_lsb_except_marked_V"]["OFF"]["main"],2.)

    def test_missing_arm_is_rejected_missing_edge_is_unmeasured(self):
        rows=synthetic_cases()
        with self.assertRaises(ValueError):comparison.paired_slots(rows[:-1])
        rows[0]["slots"][0]["edges"]["master"]={"nodes":{"handoff":{"trial":None,"control":None}}}
        r=comparison.paired_slots(rows)["family"]["history_ranges"][0]["history_range_lsb_except_marked_V"]
        self.assertIsNone(r["OFF"]["master"]);self.assertIsNone(r["native"]["master"])

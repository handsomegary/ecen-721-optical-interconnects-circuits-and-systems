from copy import deepcopy
import unittest

import compare_rc as rc


def fixture(history="plateau"):
    factors = {k:1 for k in rc.FACTORS}
    factors.update(stimulus=history, hardware_group="shared", degeneration_ohm=125)
    rows = [dict(conversion=i,target_code=i,target_diff_V=i/128,intended_edges_s=[0,1,2],measured_edges_s=[0,1,2],
                 **{k:{"target_error_lsb":-3 if k=="handoff_at_low" else 1} for k in rc.POINTS}) for i in range(12)]
    old = dict(case_index=30, stage="A",array_id="790971",state="measured",design=factors,rows=rows)
    new = deepcopy(old)
    new.update(case_index=0,control_sha256="pin",stage_case_pass=False)
    new["design"].update(control_hardware_group="shared", hardware_group="rc", control_case_index=30,
                         bypass_tau_ps=8,bypass_fF=64)
    for row in new["rows"]:
        row["rc_transient"] = {"strobe_s":0.25e-12,"master_to_low":None,"low_to_main":None}
        row["handoff_at_low"]["target_error_lsb"]=-2
    return new,old,dict(control_case_index=30,control_sha256="pin")


class CompareTests(unittest.TestCase):
    def test_directional_and_absolute_change(self):
        cases = [rc.compare(*fixture(h)) for h in rc.HISTORIES]
        s = rc.group_summary(cases)
        self.assertEqual(s["change_in_worst_lsb"],-1)
        self.assertEqual(cases[0]["slots"][0]["handoff_minus_hold"]["low"]["change_lsb"],1)
        self.assertFalse(s["original_gate_pass"])

    def test_missing_aperture_not_treated_as_zero(self):
        new,old,pin = fixture("plateau")
        new["rows"][6]["handoff_at_main"]=None
        cases=[rc.compare(new,old,pin)]+[rc.compare(*fixture(h)) for h in ("alternate","multilevel")]
        self.assertIsNone(rc.group_summary(cases)["change_in_worst_lsb"])

    def test_wrong_control_or_cap_rejected(self):
        for err in ("history","cap","slot"):
            new,old,pin=fixture()
            if err=="history":
                new["design"]["stimulus"]="alternate"
            elif err=="cap":
                new["design"]["bypass_fF"]=32
            else:
                old["rows"][4]["target_code"]+=1
            with self.assertRaises(ValueError):
                rc.compare(new,old,pin)


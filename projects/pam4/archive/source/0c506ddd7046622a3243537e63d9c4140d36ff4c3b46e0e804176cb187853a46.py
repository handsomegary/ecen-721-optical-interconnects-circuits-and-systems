import json
from pathlib import Path
import tempfile
import shutil
from uuid import uuid4
import unittest
from unittest.mock import patch

import neutral_gate as gate


def gain_fixture(winner=False):
    """Construct complete synthetic groups for exercising both sides of the execution gate."""
    evidence=gate.verify_qualification(deep=False)
    families=sorted({s["family"] for s in evidence["supporting_slots"]})
    arms,groups=[],[]
    for family in families:
        for mode in gate.GAIN_MODES:
            group=family+"_"+mode
            passed=winner and not groups
            groups.append(dict(hardware_group=group,complete=True,stage_group_pass=bool(passed)))
            for history in ("plateau","alternate","multilevel"):
                selected=[s for s in evidence["supporting_slots"] if s["family"]==family and s["history"]==history]
                codes={s["conversion"]:s["target_code"] for s in selected}
                rows=[dict(conversion=k,target_code=codes.get(k,0),**{
                    ptr+"_"+edge:dict(target_error_lsb=2) for ptr in ("primary_hold_at","handoff_at")
                    for edge in ("low","main")}) for k in range(12)]
                arms.append(dict(design=dict(control_hardware_group=family,stimulus=history,study_mode=mode,
                               hardware_group=group),control_case_index=selected[0]["native_id"] if selected else -1,
                               state="measured",array_id="809483",rows=rows,stage_case_pass=bool(passed)))
    return dict(accepted_arrays={"A":"809483"},execution_account="first",diagnostic_only=False,
                full_112gs_adc_pass=None,parent_array_id="805033",status="complete",completed_cases=72,
                planned_cases=72,control_report_sha256=gate.CONTROL_SHA,manifest_sha256=gate.GAIN_SEAL,
                submission_sha256=gate.GAIN_TICKET,approval_sha256=gate.GAIN_APPROVAL,cases=arms,
                hardware_groups=groups,stage_frontend_pass=winner,
                passing_hardware_groups=[g["hardware_group"] for g in groups if g["stage_group_pass"]])


class GateTests(unittest.TestCase):
    def test_frozen_evidence_reproduces(self):
        q=gate.verify_qualification()
        self.assertEqual(len(q["supporting_slots"]),211)
        self.assertEqual(q["apertures"],576)
        self.assertLess(q["max_abs_high_minus_nominal_handoff_lsb"],0.81)

    def test_winner_skips_before_matching(self):
        result=gate.verdict(gain_fixture(True),gate.verify_qualification(False))
        self.assertEqual(result["action"],"SKIP")
        self.assertEqual(len(result["passing_hardware_groups"]),1)

    def test_all_three_gain_settings_still_fail(self):
        result=gate.verdict(gain_fixture(),gate.verify_qualification(False))
        self.assertEqual(result["action"],"RUN")
        self.assertEqual(result["residual_witness_slots"],211)

    def test_gain_improvement_and_incomplete_measurements(self):
        report=gain_fixture()
        for c in report["cases"]:
            if c["design"]["study_mode"]=="RD80":
                for row in c["rows"]:
                    for edge in ("low","main"):
                        row["handoff_at_"+edge]={"target_error_lsb":1.0}
        q=gate.verify_qualification(False)
        self.assertEqual(gate.verdict(report,q)["action"],"SKIP")
        for c in report["cases"]:
            for row in c["rows"]:
                row["primary_hold_at_low"]=None
        with self.assertRaisesRegex(ValueError,"Missing data"):
            gate.verdict(report,q)

    def test_incomplete_predecessor_and_mismatched_target(self):
        report=gain_fixture()
        q=gate.verify_qualification(False)
        with self.assertRaises(ValueError):
            gate.verdict(dict(report,completed_cases=71),q)
        slot=q["supporting_slots"][0]
        with self.assertRaises(ValueError):
            gate.verdict(report,dict(q,supporting_slots=[dict(slot,target_code=-1)]))

    def test_immutable_gate_bound_to_this_submission(self):
        from contextlib import nullcontext
        root=Path(tempfile.gettempdir()).resolve()/("ti112-neutral-gate-"+uuid4().hex)
        root.mkdir()
        self.addCleanup(shutil.rmtree,root)
        for n in ("approval.json","submission.json"):
            (root/n).write_text("{}",encoding="ascii")
        ticket=dict(job_id="12345",root=str(root),parent_array_id="809483",parent_manifest_sha256=gate.GAIN_SEAL)
        self.assertIsNone(gate.decision(root,ticket,readonly=True))
        with patch.object(gate,"exclusive",return_value=nullcontext()), patch.object(
                gate,"gain_report",return_value=(gain_fixture(),"0"*64)) as collect:
            a=gate.decision(root,ticket)
            self.assertEqual(gate.decision(root,ticket),a)
            self.assertEqual(collect.call_count,1)
        self.assertEqual(a["action"],"RUN")
        with self.assertRaises(ValueError):
            gate.decision(root,dict(ticket,job_id="55555"),readonly=True)
        packet=json.loads((root/gate.RECEIPT).read_bytes())
        packet["action"]="SKIP"
        (root/gate.RECEIPT).write_text(json.dumps(packet))
        with self.assertRaises(ValueError):
            gate.decision(root,ticket)

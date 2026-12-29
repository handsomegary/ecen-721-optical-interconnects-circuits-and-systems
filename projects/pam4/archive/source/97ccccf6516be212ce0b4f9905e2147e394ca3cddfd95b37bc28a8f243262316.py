"""Reproduce gate choices with small paired measurements; no solver runs."""
from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path
import shutil
import tempfile
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import study_gate as gate
import study_run as core


def row(low,main,excursion=2):
    return dict(conversion=0,target_code=64,target_diff_V=0.001,intended_edges_s=[1,2,3],measured_edges_s=[1,2,3],
                source_target_pass=True,edges_pass=True,handoff_at_low=dict(target_error_lsb=low),
                handoff_at_main=dict(target_error_lsb=main),
                rc_transient={e:dict(handoff_peak_to_peak_lsb=excursion) for e in ("master_to_low","low_to_main")})


def fixture():
    control=dict(case_index=0,design=dict(stimulus="plateau",hardware_group="D125_X4",bypass_tau_ps=8),
                 state="measured",portable_sha256="native",phase_sha256="phase",measurements_sha256="measured",
                 rows=[row(4,-3)])
    def arm(low,main):
        return dict(design=dict(control_hardware_group="D125_X4",stimulus="plateau"),
                    control_sha256="native",control_phase_sha256="phase",control_measurements_sha256="measured",
                    rows=[row(low,main)])
    a={(0,m):arm(x,-3) for m,x in (("R0",0),("Rhalf",1),("Rload",5))}
    b={(0,m):arm(4,x) for m,x in (("M2L2",-3),("M1L1",-1),("M3L1",-4))}
    return a,b,dict(status="complete",accepted_arrays={"A":"794080"},cases=[control])


class GateTests(TestCase):
    def test_same_aperture_dynamic_and_resistance_required(self):
        a,b,c=fixture()
        record=gate.evidence("A",a,b,c)
        self.assertEqual(record["supporting_slots"],1)
        self.assertEqual(record["witness"]["edge"],"low")
        self.assertEqual(record["witness"]["r0_abs_improvement_lsb"],5)
        c["cases"][0]["rows"][0]["rc_transient"]["master_to_low"]["handoff_peak_to_peak_lsb"]=0.5
        self.assertEqual(gate.evidence("A",a,b,c)["supporting_slots"],0)

    def test_secondary_switch_span_compares_only_relevant_clock(self):
        a,b,c=fixture()
        result=gate.evidence("B",a,b,c)
        self.assertEqual(result["supporting_slots"],1)
        self.assertEqual(result["witness"]["edge"],"main")
        self.assertEqual(result["witness"]["span_lsb"],3)
        b[(0,"M1L1")]["rows"][0]=row(16,-3)
        b[(0,"M3L1")]["rows"][0]=row(20,-3)
        self.assertEqual(gate.evidence("B",a,b,c)["supporting_slots"],0)

    def test_missing_data_cannot_be_interpreted_as_absence(self):
        a,b,c=fixture()
        a[(0,"R0")]["rows"][0]["handoff_at_low"]=None
        with self.assertRaisesRegex(ValueError,"unresolved"):
            gate.evidence("A",a,b,c)
        a[(0,"R0")]["rows"][0]["source_target_pass"]=False
        with self.assertRaisesRegex(ValueError,"No valid"):
            gate.evidence("A",a,b,c)

    def test_same_target_case_and_attested_control_required(self):
        a,b,c=fixture()
        wrong=deepcopy(a)
        wrong[(0,"R0")]["rows"][0]["target_code"]=11
        with self.assertRaisesRegex(ValueError,"schedule mismatch"):
            gate.evidence("B",wrong,b,c)
        b[(0,"M2L2")]["control_phase_sha256"]="unmatched"
        with self.assertRaisesRegex(ValueError,"receipt mismatch"):
            gate.evidence("A",a,b,c)

    def test_one_cached_decision_replay_and_tamper_rejection(self):
        root=Path(tempfile.gettempdir()).resolve()/("pam4-gate-"+uuid4().hex)
        root.mkdir()
        self.addCleanup(shutil.rmtree,root)
        ticket=dict(job_id="123",parent_array_id="120",parent_manifest_sha256="a"*64)
        env=(root,None,"A",ticket,"b"*64,"c"*64)
        with patch.object(gate,"exclusive",return_value=nullcontext()), patch.object(gate,"measure",
                         return_value=dict(action="skip",reason="805030_physical_frontend_pass")) as verifier:
            self.assertIsNone(gate.get(*env,readonly=True))
            first=gate.get(*env)
            second=gate.get(*env)
        self.assertEqual(first,second)
        verifier.assert_called_once()
        receipt=root/gate.RECEIPT
        receipt.write_bytes(receipt.read_bytes().replace(b'"skip"',b'"run"'))
        with self.assertRaisesRegex(ValueError,"lineage differs"):
            gate.get(*env,readonly=True)

    def test_array_skip_completes_without_solver_and_preserves_null_verdict(self):
        root=Path(tempfile.gettempdir()).resolve()/("pam4-skip-"+uuid4().hex)
        root.mkdir()
        self.addCleanup(shutil.rmtree,root)
        for f in ("approval.json","submission.json","gate_receipt.json"):
            (root/f).write_bytes(b"{}")
        ticket=dict(job_id="120000",approval_sha256=core.digest(root/"approval.json"),terminal_command=None)
        approval=dict(authorization_sha256="b"*64,manifest_sha256="c"*64)
        decision=dict(action="skip",reason="no_measured_stage_signature")
        with patch.object(core,"verify_approval",return_value=approval), patch.object(core.queue,"checked_receipt",return_value=ticket), \
             patch.object(core,"gate_for",return_value=decision), patch.object(core.parent,"case_lock",return_value=nullcontext()), \
             patch.object(core.case,"execute") as solver:
            for i in range(72):
                with patch.object(core,"lane_job",return_value=str(121000+i)):
                    row=core.run(root,i)
                    self.assertEqual(row["state"],"skipped")
                if i==0:
                    self.assertEqual(core.report(root)["status"],"in_progress")
            rpt=core.report(root)
        solver.assert_not_called()
        self.assertEqual((rpt["status"],rpt["skipped_cases"],rpt["completed_cases"]),("skipped",72,0))
        self.assertEqual(rpt["passing_hardware_groups"],[])
        self.assertIsNone(rpt["stage_frontend_pass"])
        self.assertIsNone(rpt["full_112gs_adc_pass"])

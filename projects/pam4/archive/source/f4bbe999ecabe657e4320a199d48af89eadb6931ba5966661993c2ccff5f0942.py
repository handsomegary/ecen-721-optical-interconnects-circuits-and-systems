from contextlib import nullcontext
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import pair_gate as g


def fixture():
    def row(k, amplitude):
        return dict(conversion=k,target_code=k,target_diff_V=k/100,intended_edges_s=[1,2,3],
                    handoff_at_low=dict(target_error_lsb=amplitude),handoff_at_main=dict(target_error_lsb=amplitude))
    native=[]
    factors={}
    for kind,(job,name,seal,approval,ticket) in g.SOURCES.items():
        modes=list(g.MODES) if kind=="variable" else [g.FIXED,"ctrl_b","ctrl_c"]
        cases=[]
        for j in range(24):
            family,history=f"f{j//3}",g.FULL[j%3]
            if kind=="variable":
                native.append(dict(case_index=j,state="measured",design=dict(hardware_group=family,stimulus=history),
                                 rows=[row(k,8 if k==0 else 9) for k in range(12)],portable_sha256=str(j),
                                 phase_sha256=str(100+j),measurements_sha256=str(200+j)))
            for mode in modes:
                amp=(3,7) if kind=="variable" else (6,5)
                cases.append(dict(state="measured",array_id=job,stage_case_pass=False,
                    design=dict(control_hardware_group=family,stimulus=history,study_mode=mode,hardware_group=family+"_"+mode),
                    control_case_index=j,control_sha256=str(j),control_phase_sha256=str(j+100),
                    control_measurements_sha256=str(j+200),rows=[row(k,amp[0 if k==0 else 1]) for k in range(12)]))
        factors[kind]=dict(schema=name.lower(),accepted_arrays={"A":job},control_report_sha256=g.CONTROL,
                        planned_cases=72,completed_cases=72,execution_account=g.ACCOUNT,study_stage="B",
                        diagnostic_only=False,approval_sha256=approval,submission_sha256=ticket,manifest_sha256=seal,
                        full_112gs_adc_pass=None,status="complete",cases=cases,stage_frontend_pass=False,passing_hardware_groups=[])
    return factors,dict(accepted_arrays={"A":"794080"},status="complete",cases=native)


class PairGateTests(unittest.TestCase):
    def test_historical_qualification(self):
        self.assertEqual(g.verify_qualification(),g.verify_qualification(deep=False))

    def test_matched_peak_witnesses(self):
        factors,native=fixture()
        decision=g.evaluate(factors["variable"],factors["fixed"],native)
        self.assertEqual(decision["action"],"RUN")
        self.assertEqual(len(decision["supporting_families"]),8)
        a=decision["groups"]["f0"][g.MODES[0]]
        self.assertEqual(a["variable_worst_slot"]["conversion"],1)
        self.assertEqual(a["fixed_worst_slot"]["conversion"],0)
        self.assertEqual(a["variable_worst_slot"]["abs_improvement_by_other_lsb"],4)

    def test_unreplicated_improvement_skips_or_flags_missing_witness(self):
        factors,native=fixture()
        f=factors["fixed"]
        for c in f["cases"]:
            if c["design"]["control_hardware_group"]!="f0":
                for row in c["rows"]:
                    row["handoff_at_low"]["target_error_lsb"]=10
        self.assertEqual(g.evaluate(factors["variable"],f,native)["action"],"SKIP")
        next(c for c in f["cases"] if c["design"]["control_hardware_group"]=="f1" and c["design"]["study_mode"]==g.FIXED)["rows"][0]["handoff_at_main"]=None
        with self.assertRaisesRegex(ValueError,"Missing aperture"):
            g.evaluate(factors["variable"],f,native)

    def test_physically_passing_group_or_verified_skipped_factor(self):
        factors,native=fixture()
        v,f=factors.values()
        group=v["cases"][0]["design"]["hardware_group"]
        for c in v["cases"]:
            c["stage_case_pass"]=c["design"]["hardware_group"]==group
        v.update(passing_hardware_groups=[group],stage_frontend_pass=True)
        self.assertEqual(g.evaluate(v,f,native)["reason"],"existing_physical_winner")
        f.update(status="skipped",completed_cases=0,skipped_cases=72,stage_frontend_pass=None,
                 predecessor_gate={"action":"skip"},cases=[{"state":"skipped"} for _ in range(72)])
        self.assertEqual(g.evaluate(fixture()[0]["variable"],f,native)["reason"],"single_factor_skipped")
        f["skipped_cases"]=71
        with self.assertRaises(ValueError):
            g.evaluate(v,f,native)

    def test_wrong_parent_or_misaligned_targets(self):
        factors,native=fixture()
        v,f=factors.values()
        bad=dict(f,approval_sha256="f"*64)
        with self.assertRaises(ValueError):
            g.evaluate(v,bad,native)
        v["cases"][0]["rows"][0]["target_code"]=-1
        with self.assertRaisesRegex(ValueError,"schedule"):
            g.evaluate(v,f,native)

    def test_decision_binds_both_report_files_and_array(self):
        factors,native=fixture()
        root=Path(tempfile.gettempdir()).resolve()/("ti112-pair-test-"+uuid4().hex)
        root.mkdir()
        self.addCleanup(shutil.rmtree,root)
        for name in ("approval.json","submission.json"):
            (root/name).write_text("{}",encoding="ascii")
        control=g.canonical(native)
        cf=root/"native.json"
        cf.write_bytes(control)
        ticket=dict(root=str(root),parent_array_id=g.PARENT,job_id="12345",
                    parent_manifest_sha256=g.SOURCES["fixed" if g.FIRST else "variable"][2])
        self.assertIsNone(g.decision(root,ticket,readonly=True))
        for f in factors.values():
            f["control_report_sha256"]=g.digest(control)
        with patch.object(g,"CONTROL",g.digest(control)),patch.object(g,"exclusive",return_value=nullcontext()),patch.object(
                g,"verify_qualification",return_value={}),patch.dict(g.os.environ,PAM4_CONTROL_REPORT=str(cf)),patch.object(
                g,"collect",side_effect=lambda k,_:g.canonical(factors[k])) as collect:
            d=g.decision(root,ticket)
            self.assertEqual(d,g.decision(root,ticket))
            self.assertEqual(collect.call_count,2)
            for k in factors:
                self.assertEqual(d["factor_reports_sha256"][k],g.digest((root/f"pair_{k}_report.json").read_bytes()))
        with self.assertRaises(ValueError):
            g.decision(root,dict(ticket,job_id="55555"),readonly=True)

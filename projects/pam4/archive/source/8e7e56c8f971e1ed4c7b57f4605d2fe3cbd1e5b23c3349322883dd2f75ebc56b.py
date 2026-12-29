"""Replay only the six retained switch cases in a synthetic trial receipt tree."""
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import compare_study as cmp
import study_design as design


def write(path, value):
    data = (json.dumps(value,separators=(",",":"),allow_nan=False)+"\n").encode("utf-8")
    path.write_bytes(data)
    return cmp.sha256(data).hexdigest()


class PairedStudy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        parent = Path(tempfile.gettempdir()).resolve(strict=True)
        cls.root = parent/("pam4-unilateral-"+uuid4().hex)
        cls.root.mkdir()
        if cls.root.resolve(strict=True).parent != parent:
            raise ValueError("Redirected paired test directory")
        cls.addClassCleanup(shutil.rmtree,cls.root)
        cls.pkg = cls.root/cmp.HERE.name
        cls.pkg.mkdir()
        cls.control = Path(os.environ.get("PAM4_CONTROL_REPORT",
            cmp.HERE.parent/(cmp.PARENT+"_RESULTS")/("collect_"+cmp.JOB)/"study_report.json"))
        native = cmp.early_reader().reader().native_reader()
        orig = native.pinned(cls.control,cmp.CONTROL)
        cls.path = cls.root/"study_report.json"
        auth = native.read(cmp.HERE/"AUTHORIZATION.json")
        auth_sha = write(cls.pkg/"AUTHORIZATION.json",auth)
        manifest = cls.pkg/"SHA256SUMS.txt"
        manifest.write_bytes((auth_sha+"  AUTHORIZATION.json\n").encode("ascii"))
        approval = write(cls.root/"approval.json",dict(approved=True))
        submission = write(cls.root/"submission.json",dict(state="accepted",job_id="980000",approval_sha256=approval))
        groups,cases={},[]
        for i,j in enumerate(cmp.CONTROL_IDS):
            old=orig["cases"][j]
            _,h = divmod(i,3)
            job = str(980001+i)
            src = cls.control.parent/f"case-{j}"
            dst = cls.root/f"case-{i}"
            dst.mkdir()
            def load(name):
                return native.read(src/(name+".json"))
            _,meta = design.build(i)
            spec = meta["diagnostic"]["case"]
            # The off-account mirror only needs measurements and phase receipts.
            fake = cmp.sha256(("synthetic"+str(i)).encode("ascii")).hexdigest()
            facts = dict(execution_account=cmp.ACCOUNT,bench_sha256=fake)
            facts.update(case_index=i,array_task_id=i,campaign_schema=cmp.HERE.name.lower(),array_id="980000",slurm_job_id=job,
                         settings=meta["diagnostic"],wave=meta["wave"],portable_sha256=meta["portable_sha256"],
                         approval_sha256=approval,submission_sha256=submission)
            facts_sha = write(dst/"case.json",facts)
            run = dict(status="spectre_completed",exit_code=0,
                       input_deck_sha256_before=fake,input_deck_sha256_after=fake)
            run.update(format=cmp.HERE.name.lower(),case_id=cmp.HERE.name.lower()+"_"+str(i),slurm_job_id=job,
                       case_sha256=facts_sha,design_source_sha256=native.sha(manifest))
            run_sha = write(dst/"run_status.json",run)
            phase = load("phase_receipt")
            m = load("measurements")
            m["case"] = spec
            # Both new study arms follow the live hold. Replay the complete
            # native waveform evidence, including all unresolved raw decisions.
            mpin = write(dst/"measurements.json",m)
            phase.update(case_index=i,array_task_id=i,array_id="980000",job_id=job,portable_sha256=meta["portable_sha256"],approval_sha256=approval,
                         submission_sha256=submission,measurements_sha256=mpin)
            ppin = write(dst/"phase_receipt.json",phase)
            retired = dict(output_sha256={})
            retired["output_sha256"].update({"case.json":facts_sha,"run_status.json":run_sha,
                                             "measurements.json":mpin,"phase_receipt.json":ppin})
            rpin = write(dst/"retirement_receipt.json",retired)
            write(dst/"raw_cleanup_complete.json",dict(retirement_sha256=rpin))
            c = dict(old,assist_clock_train=m["assist_clock_train"], execution_account=cmp.ACCOUNT,
                     control_global_index=j,control_local_index=j)
            c.update(auth["controls"][str(i)],case_index=i,local_index=i,design=spec,array_id="980000",job_id=job,
                     portable_sha256=meta["portable_sha256"],measurements_sha256=mpin,phase_sha256=ppin,
                     retirement_sha256=rpin,rows=[dict(a,**b) for a,b in zip(old["rows"],m["rows"],strict=True)])
            cases.append(c)
            groups.setdefault(spec["hardware_group"],{})[cmp.HISTORIES[h]]=i
        cls.report = dict(orig,schema=cmp.HERE.name.lower(),cases=cases,control_array=cmp.JOB,
                          planned_cases=6,completed_cases=6,execution_account=cmp.ACCOUNT,control_report_sha256=cmp.CONTROL,
                          hardware_groups=[dict(hardware_group=k,histories=v,complete=True,diagnostic_only=True,stage_group_pass=all(cases[j]["stage_case_pass"] for j in v.values()))
                                           for k,v in groups.items()], predecessor_comparison_sha256=cmp.PAIR,
                          accepted_arrays={"A":"980000"},authorization_sha256=auth_sha,manifest_sha256=native.sha(manifest),
                          approval_sha256=approval,submission_sha256=submission)
        cls.report["diagnostic_groups_meeting_original_gates"]=sorted(k for k,v in groups.items()
                                 if all(cases[j]["stage_case_pass"] for j in v.values()))
        cls.pin = write(cls.path,cls.report)

    def paired(self,path=None,pin=None):
        with patch.object(cmp,"HERE",self.pkg):
            return cmp.compare(path or self.path,pin or self.pin,self.control)

    def test_separate_one_lsb_over_limit_and_missing(self):
        rows=[dict(registered_error=e,comparator_error=None) for e in [-1,1,-1,1,-1,1,1,0,0,0,0,0]]
        profile=cmp.code_profile(rows)
        self.assertEqual(profile["registered_error"],dict(exact=5,one_lsb=7,over_one=0,nonzero=7,missing=0))
        self.assertEqual(profile["comparator_error"],dict(exact=0,one_lsb=0,over_one=0,nonzero=0,missing=12))
        rows[0]["registered_error"]=-2
        self.assertEqual(cmp.code_profile(rows)["registered_error"],dict(exact=5,one_lsb=6,over_one=1,nonzero=7,missing=0))

    def test_paired_replay(self):
        result = self.paired()
        self.assertEqual(result["matched_conversions"],72)
        self.assertEqual(result["matched_apertures"],144)
        self.assertEqual(result["fully_comparable_apertures"],144)
        self.assertEqual(len(result["case_gates"]),12)
        self.assertEqual(len(result["clock_evidence"]),12)
        self.assertEqual(result["missing_apertures"],[])
        self.assertIsNone(result["stage_frontend_pass"])
        self.assertIsNone(result["full_112gs_adc_pass"])
        self.assertEqual(result["passing_hardware_groups"],[])
        self.assertEqual(result["diagnostic_groups_meeting_original_gates"],[])
        self.assertEqual(len(result["by_family"]),2)
        self.assertEqual(len(result["by_history"]),3)
        self.assertEqual(result["execution_account"],cmp.ACCOUNT)
        self.assertEqual(result["trial_mode"],cmp.NEW)
        self.assertEqual([s["control_slot"] for s in result["slots"]],
                         [[cmp.JOB,j,n] for j in range(6) for n in range(12)])
        for arm in cmp.ARMS:
            out=result["overall"]["arms"][arm]
            self.assertAlmostEqual(out["master_delta_vs_control_lsb"]["worst_abs"],0.)
            self.assertEqual(out["code_profile"]["registered_error"]["one_lsb"],21 if cmp.OLD=="PARK" else 20)
            self.assertEqual(out["unresolved_bits_msb_to_lsb"],[3,0,0,12,3,9,3] if cmp.OLD=="PARK" else [5,0,0,10,3,8,2])
            self.assertEqual(out["code_profile"]["comparator_error"]["missing"],25 if cmp.OLD=="PARK" else 24)
            for key in ("hold_41_lsb","master_cm_mV","hold_41_cm_mV","hold_minus_bus_38_lsb",
                        "drift_41_to_55_lsb","readout_cm_mV","readout_565_secondary_diff_V"):
                self.assertEqual(out[key]["available"],72)
            fits=[(-.00048367,-.23891243,.36927679),(-.00049722,-.21321571,.37374221)] if cmp.OLD=="PARK" else [
                  (-.00038459,-.57402088,.12542907),(-.00035794,-.39688976,.12095593)]
            for f,(slope,drain,residual) in zip(("0","1"),fits):
                fit=result["drain_hold_fit"][f]
                self.assertEqual((fit["training_history"],fit["held_out_history"]),("alternate","multilevel"))
                self.assertFalse(fit["applied_to_scores"])
                data=fit["arms"][arm]
                self.assertEqual(data["training"]["available"],12)
                self.assertAlmostEqual(data["training"]["slope"],drain,places=6)
                self.assertEqual(data["held_out_residual_lsb"]["available"],12)
                self.assertAlmostEqual(data["held_out_residual_lsb"]["worst_abs"],residual,places=6)
                trained=result["by_family"][f]["plateau_slopes"]["fits"][arm]["main"]["live_hold_lsb"]
                self.assertEqual(trained["available"],12)
                self.assertAlmostEqual(trained["slope"],slope,places=4)
                proj=result["plateau_projection"][f]["arms"][arm]["alternate"]["65"]
                self.assertEqual(proj["slope"],trained["slope"])
                self.assertEqual(proj["summary"]["available"],12)
                self.assertFalse(result["plateau_projection"][f]["applied_to_scores"])
        cohort=result["overall"]["large_bus_step"]
        self.assertEqual((cohort["selected"],cohort["paired"]),(36,36))
        self.assertEqual(cohort["missing"],[])
        self.assertTrue(all(g["large_bus_step"]["selected"]==18 for g in result["by_family"].values()))
        self.assertEqual(result["by_history"]["plateau"]["large_bus_step"]["selected"],0)
        for s in result["slots"]:
            self.assertEqual(s["join_key"],list(cmp.slot_key(s)))
            for arm in cmp.ARMS:
                p=s["transfer"][arm]
                self.assertAlmostEqual(p["drain_change_lsb"],p["drain_41_lsb"]-p["drain_38_lsb"])
                self.assertAlmostEqual(p["hold_41_time_s"]-p["master_time_s"],3e-12,places=17)
                self.assertAlmostEqual(p["hold_65_minus_55_lsb"],p["main"]["live_hold_lsb"]-p["low"]["live_hold_lsb"])
                self.assertAlmostEqual(p["drift_41_to_55_lsb"],p["low"]["live_hold_lsb"]-p["hold_41_lsb"])
                self.assertEqual(p["registered_code"],s["arms"][arm]["edges"]["main"]["registered_code"])
                for edge in cmp.EDGES:
                    live=p[edge]
                    self.assertAlmostEqual(live["cml_input_lsb"],live["live_hold_lsb"],places=5)
                    self.assertAlmostEqual(live["drift_from_master_lsb"],live["live_hold_lsb"]-p["master_lsb"])
                    self.assertAlmostEqual(live["drift_from_41_lsb"],live["live_hold_lsb"]-p["hold_41_lsb"])
                    self.assertEqual(s["contrasts"][cmp.CONTRAST][edge]["handoff_lsb"],0)
        step=next(s for s in result["slots"] if s["large_control_bus_step"])
        with patch.dict(step["transfer"][cmp.NEW],hold_65_minus_55_lsb=None):
            limited=cmp.large_bus(result["slots"])
            self.assertEqual((limited["selected"],limited["paired"]),(36,35))
            self.assertEqual(limited["missing"],[[*cmp.slot_key(step),cmp.NEW]])
            for arm in cmp.ARMS:
                self.assertEqual(limited["arms"][arm]["signed_hold_change_lsb"]["available"],35)
        path=result["slots"][0]["transfer"][cmp.NEW]["main"]
        with patch.dict(path,complete=False,handoff_lsb=None):
            coverage=cmp.coverage(result["slots"])
            self.assertEqual(coverage["missing_apertures"],[[0,"plateau",0,"main",[cmp.NEW]]])
            self.assertEqual(coverage["fully_comparable_apertures"],143)
            data=cmp.summarize(result["slots"])["arms"][cmp.NEW]["main"]
            self.assertEqual(data["handoff_lsb"]["missing"],1)
            self.assertEqual(data["outside_one_lsb"]+data["within_one_lsb"],71)
        s=result["slots"][0]
        with self.assertRaisesRegex(ValueError,"Retained master"):
            cmp.make_slot(0,"plateau",0,s["arms"],s["transfer"],s["reference_master_V"]+.001)
        with patch.dict(s["arms"][cmp.NEW],target_code=11), self.assertRaisesRegex(ValueError,"Unmatched"):
            cmp.make_slot(0,"plateau",0,s["arms"],s["transfer"],s["reference_master_V"])

    def test_plateau_fit_does_not_drop_missing_slots(self):
        self.assertIsNone(cmp.fit([(-1,-1),(2,None)])["slope"])
        self.assertAlmostEqual(cmp.fit([(-1,-1),(2,1)])["slope"],.6)

    def test_drain_fit_missing_train_and_validation(self):
        synthetic=[]
        for history in ("alternate","multilevel"):
            for n in range(12):
                synthetic.append(dict(history=history,conversion=n,
                    transfer={a:dict(drain_change_lsb=n,drift_38_to_41_lsb=-n if history=="alternate" else n) for a in cmp.ARMS}))
        def get():
            return cmp.drain_fit(synthetic)["arms"][cmp.NEW]
        self.assertEqual(get()["training"]["slope"],-1.)
        self.assertEqual(get()["held_out_residual_lsb"]["worst_abs"],22.)
        with patch.dict(synthetic[0]["transfer"][cmp.NEW],drain_change_lsb=None):
            self.assertIsNone(get()["training"]["slope"])
            self.assertEqual(get()["held_out_residual_lsb"]["missing"],12)
        with patch.dict(synthetic[-1]["transfer"][cmp.NEW],drift_38_to_41_lsb=None):
            self.assertEqual(get()["training"]["slope"],-1.)
            self.assertEqual(get()["held_out_residual_lsb"]["missing"],1)

    def test_wrong_case_order_or_report_hash(self):
        cases=self.report["cases"]
        swapped=dict(self.report,cases=[cases[1],cases[0],*cases[2:]])
        path=self.root/"swapped.json"
        digest=write(path,swapped)
        with self.assertRaisesRegex(ValueError,"Wrong array element"):
            self.paired(path,digest)
        with self.assertRaisesRegex(ValueError,"digest"):
            self.paired(path,self.pin)

    def test_incomplete_original_gate_is_a_result(self):
        native=cmp.early_reader().reader().native_reader()
        control=native.pinned(self.control,cmp.CONTROL)
        c=control["cases"][1]
        self.assertFalse(c["stage_case_pass"])
        slots=cmp.early_reader().reader().measured_slots(self.control,c,control,False,native.native_analyzer())
        cmp.check_counts(c,slots)
        with patch.dict(c["slice_gate"]["checks"],wrong_code_limit=True), self.assertRaisesRegex(ValueError,"SAR gates"):
            cmp.check_counts(c,slots)

    def test_witness_and_cm_guards(self):
        native=cmp.early_reader().reader().native_reader()
        row=native.read(self.root/"case-0"/"measurements.json")["rows"][0]
        reference=row["primary_hold_at_master"]["diff_V"]
        path=Path(os.environ.get("PAM4_SWITCH_COMPARISON", self.control.with_name("paired_comparison.json")))
        sample=native.pinned(path,cmp.PAIR)["slots"][0]["arms"][cmp.OLD]
        post=row["track_witness"]["after_standard"]
        with patch.dict(post,time_s=post["time_s"]+1e-12), self.assertRaisesRegex(ValueError,"41 ps"):
            cmp.transfer(row,sample,reference)
        with patch.dict(post["nodes"]["hold"],cm_error_mV=2.), self.assertRaisesRegex(ValueError,"common-mode"):
            cmp.transfer(row,sample,reference)
        for w in (row["sample_path"]["master"],post,row["sample_path"]["low"],row["sample_path"]["main"]):
            with patch.dict(w["nodes"]["cml_input"],positive_V=-1.), self.assertRaisesRegex(ValueError,"CML gate"):
                cmp.transfer(row,sample,reference)
        with patch.dict(row["primary_hold_at_low"],target_error_lsb=2.), self.assertRaisesRegex(ValueError,"transfer"):
            cmp.transfer(row,sample,reference)

    def test_phase_and_source_binding(self):
        path = self.root/"case-0"/"phase_receipt.json"
        real = path.read_bytes()
        try:
            path.write_bytes(real+b" ")
            with self.assertRaisesRegex(ValueError,"digest"):
                self.paired()
        finally:
            path.write_bytes(real)
        c = self.report["cases"][0]
        with patch.dict(c,control_sha256="0"*64):
            path = self.root/"unbound.json"
            h = write(path,self.report)
            with self.assertRaisesRegex(ValueError,"Wrong control"):
                self.paired(path,h)



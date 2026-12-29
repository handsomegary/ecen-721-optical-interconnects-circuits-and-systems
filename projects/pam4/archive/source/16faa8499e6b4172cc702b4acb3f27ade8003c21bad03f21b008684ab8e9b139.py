"""Exercise the complete CML measurement join using retained and synthetic voltage evidence."""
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
        from test_study_run import synthetic_decisions, synthetic_zero, synthetic_clock_train, synthetic_assist
        parent = Path(tempfile.gettempdir()).resolve(strict=True)
        cls.root = parent/("pam4-cml-release-pair-"+uuid4().hex)
        cls.root.mkdir()
        if cls.root.resolve(strict=True).parent != parent:
            raise ValueError("Redirected paired test directory")
        cls.addClassCleanup(shutil.rmtree,cls.root)
        cls.pkg = cls.root/cmp.HERE.name
        cls.pkg.mkdir()
        cls.control = Path(os.environ.get("PAM4_CONTROL_REPORT",
            cmp.HERE.parent/(cmp.PARENT+"_RESULTS")/"collect_848355"/"study_report.json"))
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
        for i in range(24):
            j=i%12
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
            facts = load("case")
            facts.update(case_index=i,array_task_id=i,campaign_schema=cmp.HERE.name.lower(),array_id="980000",slurm_job_id=job,
                         settings=meta["diagnostic"],wave=meta["wave"],portable_sha256=meta["portable_sha256"],
                         approval_sha256=approval,submission_sha256=submission)
            facts_sha = write(dst/"case.json",facts)
            run = load("run_status")
            run.update(format=cmp.HERE.name.lower(),case_id=cmp.HERE.name.lower()+"_"+str(i),slurm_job_id=job,
                       case_sha256=facts_sha,design_source_sha256=native.sha(manifest))
            run_sha = write(dst/"run_status.json",run)
            phase = load("phase_receipt")
            m = load("measurements")
            m["case"] = spec
            m["assist_clock_train"] = synthetic_clock_train(meta["wave"])
            for row in m["rows"]:
                n = row["conversion"]
                bits = phase["scoring"]["raw_decisions"][n]["bits_msb_to_lsb"]
                synthetic_zero(row, meta)
                row["assist_witness"] = synthetic_assist(meta["wave"],n,row["sampled_dac"],
                    phase["scoring"]["common_mode_records"][n],spec["buffer_differential_gain"])
                row["decision_witness"] = synthetic_decisions(meta["wave"],n,bits=bits)
            mpin = write(dst/"measurements.json",m)
            phase.update(case_index=i,array_task_id=i,array_id="980000",job_id=job,portable_sha256=meta["portable_sha256"],approval_sha256=approval,
                         submission_sha256=submission,measurements_sha256=mpin)
            ppin = write(dst/"phase_receipt.json",phase)
            retired = load("retirement_receipt")
            retired["output_sha256"].update({"case.json":facts_sha,"run_status.json":run_sha,
                                             "measurements.json":mpin,"phase_receipt.json":ppin})
            rpin = write(dst/"retirement_receipt.json",retired)
            write(dst/"raw_cleanup_complete.json",dict(retirement_sha256=rpin))
            c = dict(old,assist_clock_train=m["assist_clock_train"])
            c.update(auth["controls"][str(i)],case_index=i,local_index=i,design=spec,array_id="980000",job_id=job,
                     portable_sha256=meta["portable_sha256"],measurements_sha256=mpin,phase_sha256=ppin,
                     retirement_sha256=rpin,rows=[dict(a,**b) for a,b in zip(old["rows"],m["rows"],strict=True)])
            cases.append(c)
            groups.setdefault(spec["hardware_group"],{})[cmp.HISTORIES[h]]=i
        cls.report = dict(orig,schema=cmp.HERE.name.lower(),cases=cases,control_array="848355",control_report_sha256=cmp.CONTROL,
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

    def test_three_way_replay(self):
        result = self.paired()
        self.assertEqual(result["matched_triplets"],144)
        self.assertEqual(result["matched_conversions"],288)
        self.assertEqual(result["fully_comparable_apertures"],576)
        self.assertEqual(result["fully_comparable_triplet_apertures"],288)
        self.assertEqual(len(result["case_gates"]),36)
        self.assertEqual(result["missing_apertures"],[])
        self.assertIsNone(result["stage_frontend_pass"])
        self.assertIsNone(result["full_112gs_adc_pass"])
        self.assertEqual(result["passing_hardware_groups"],[])
        self.assertEqual(len(result["diagnostic_groups_meeting_original_gates"]),8)
        self.assertEqual(len(result["by_family"]),4)
        self.assertEqual(len(result["by_history"]),3)
        for arm in cmp.ARMS:
            out=result["overall"]["arms"][arm]
            self.assertAlmostEqual(out["master_delta_vs_848355_lsb"]["worst_abs"],0.)
            self.assertEqual(out["code_profile"]["registered_error"]["one_lsb"],60)
            self.assertEqual(out["unresolved_bits_msb_to_lsb"],[0]*7)
        for s in result["slots"]:
            for edge in cmp.EDGES:
                live=s["transfer"]["FOLLOW"][edge]
                frozen=s["transfer"]["CAPTURE"][edge]
                self.assertAlmostEqual(live["cml_input_lsb"],live["live_hold_lsb"],places=5)
                self.assertAlmostEqual(frozen["cml_input_lsb"],s["transfer"]["MIDPOINT"]["master_lsb"],places=5)
        path=result["slots"][0]["transfer"]["CAPTURE"]["main"]
        with patch.dict(path,complete=False,handoff_lsb=None):
            coverage=cmp.coverage(result["slots"])
            self.assertEqual(coverage["missing_apertures"],[[0,"plateau",0,"CAPTURE","main"]])
            self.assertEqual(coverage["fully_comparable_apertures"],575)
            self.assertEqual(coverage["fully_comparable_triplet_apertures"],287)
            data=cmp.summarize(result["slots"])["arms"]["CAPTURE"]["main"]
            self.assertEqual(data["handoff_lsb"]["missing"],1)
            self.assertEqual(data["outside_one_lsb"]+data["within_one_lsb"],143)
        s=result["slots"][0]
        with self.assertRaisesRegex(ValueError,"Retained capture"):
            cmp.make_slot(0,"plateau",0,s["arms"],s["transfer"],s["capture_command_V"]+.001)
        with patch.dict(s["arms"]["CAPTURE"],target_code=11), self.assertRaisesRegex(ValueError,"Unmatched"):
            cmp.make_slot(0,"plateau",0,s["arms"],s["transfer"],s["capture_command_V"])

    def test_incomplete_original_gate_is_a_result(self):
        native=cmp.early_reader().reader().native_reader()
        control=native.pinned(self.control,cmp.CONTROL)
        c=control["cases"][13]
        self.assertFalse(c["stage_case_pass"])
        slots=cmp.early_reader().reader().measured_slots(self.control,c,control,False,native.native_analyzer())
        cmp.check_counts(c,slots)
        with patch.dict(c["slice_gate"]["checks"],wrong_code_limit=True), self.assertRaisesRegex(ValueError,"SAR gates"):
            cmp.check_counts(c,slots)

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


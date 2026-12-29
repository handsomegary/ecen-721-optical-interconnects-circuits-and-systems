"""Exercise the 833918 control receipts and full synthetic trial integration."""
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
    path.write_bytes((json.dumps(value, separators=(",",":"), allow_nan=False)+"\n").encode())
    return cmp.native_reader().sha(path)


class PairedEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        native = cmp.native_reader()
        cls.temp = Path(tempfile.gettempdir()).resolve()/("pam4-main4-paired-"+uuid4().hex)
        cls.temp.mkdir()
        cls.addClassCleanup(shutil.rmtree, cls.temp)
        cls.pkg = cls.temp/cmp.HERE.name
        cls.pkg.mkdir()
        cls.controls = Path(os.environ.get("PAM4_CONTROL_REPORT",
                            cmp.HERE.parent/(cmp.PARENT+"_RESULTS")/"collect_833918"/"study_report.json"))
        controls=native.pinned(cls.controls,cmp.CONTROL)
        cls.path=cls.temp/"study_report.json"
        auth=native.read(cmp.HERE/"AUTHORIZATION.json")
        auth_sha=write(cls.pkg/"AUTHORIZATION.json",auth)
        manifest=cls.pkg/"SHA256SUMS.txt"
        manifest.write_bytes((auth_sha+"  AUTHORIZATION.json\n").encode())
        groups,cases={},[]
        for i in range(24):
            f,h=divmod(i,3)
            old=controls["cases"][6*f+h]
            link=auth["controls"][str(i)]
            job=str(980001+i)
            src=cls.controls.parent/("case-"+str(old["case_index"]))
            dst=cls.temp/("case-"+str(i))
            dst.mkdir()
            _,meta=design.build(i)
            pin=meta["portable_sha256"]
            spec=meta["diagnostic"]["case"]
            facts=native.read(src/"case.json")
            facts.update(settings=meta["diagnostic"],wave=meta["wave"],case_index=i,array_task_id=i,
                         array_id="980000",slurm_job_id=job,portable_sha256=pin,
                         approval_sha256="a"*64,submission_sha256="b"*64)
            facts_sha=write(dst/"case.json",facts)
            run=native.read(src/"run_status.json")
            run.update(slurm_job_id=job,case_sha256=facts_sha)
            run_sha=write(dst/"run_status.json",run)
            measured=native.read(src/"measurements.json")
            # The synthetic trial retains all native voltages, codes and common modes.
            measured["case"]=spec
            mpin=write(dst/"measurements.json",measured)
            phase=native.read(src/"phase_receipt.json")
            phase.update(case_index=i,array_task_id=i,array_id="980000",job_id=job,portable_sha256=pin,
                         approval_sha256=facts["approval_sha256"],submission_sha256=facts["submission_sha256"],
                         measurements_sha256=mpin)
            ppin=write(dst/"phase_receipt.json",phase)
            rpin=write(dst/"retirement_receipt.json",{"output_sha256":{"case.json":facts_sha,
                       "run_status.json":run_sha,"measurements.json":mpin,"phase_receipt.json":ppin}})
            write(dst/"raw_cleanup_complete.json",{"retirement_sha256":rpin})
            c=dict(old)
            c.update(link,design=spec,case_index=i,local_index=i,array_id="980000",job_id=job,
                     portable_sha256=pin,measurements_sha256=mpin,phase_sha256=ppin,retirement_sha256=rpin,
                     raw_decisions=phase["scoring"]["raw_decisions"])
            cases.append(c)
            groups.setdefault(spec["hardware_group"],{})[cmp.HISTORIES[h]]=i
        cls.report=dict(controls,schema=cmp.HERE.name.lower(),cases=cases,completed_cases=24,planned_cases=24,
                        hardware_groups=[dict(hardware_group=g,histories=m,complete=True,diagnostic_only=True,stage_group_pass=False)
                                         for g,m in groups.items()],
                        control_array="833918",control_report_sha256=cmp.CONTROL,accepted_arrays={"A":"980000"},
                        approval_sha256="a"*64,submission_sha256="b"*64,authorization_sha256=auth_sha,
                        manifest_sha256=native.sha(manifest))
        cls.pin=write(cls.path,cls.report)

    def paired(self,path=None,pin=None):
        with patch.object(cmp,"HERE",self.pkg):
            return cmp.compare(path or self.path,pin or self.pin,self.controls)

    def test_native_control_and_synthetic_transplant(self):
        data=self.paired()
        self.assertEqual((data["matched_conversions"],data["fully_comparable_apertures"]),(288,576))
        self.assertEqual(len(data["case_gates"]),48)
        self.assertEqual([len(g["members"]) for g in data["fixed_scale_cohorts"].values()],[112,8])
        for arm in cmp.ARMS:
            summary=data["overall"]["arms"][arm]
            self.assertEqual(summary["registered_error"]["outside_limit"],120)
            self.assertEqual(summary["comparator_error"]["available"],180)
            self.assertEqual(summary["unresolved_bits"],130)
            self.assertEqual(summary["dac_67ps_lsb"]["outside_limit"],144)
            self.assertEqual(summary["active_cm_mV"]["outside_limit"],0)
            self.assertEqual(summary["readout_cm_mV"]["outside_limit"],0)
        self.assertEqual(data["overall"]["error_transitions"]["registered_error"],
                         {"within_one_to_within_one":168,"over_one_to_over_one":120})
        self.assertIsNone(data["full_112gs_adc_pass"])

    def test_changed_source_link_and_family_gate_rejected(self):
        for field in ("control_sha256","portable_sha256"):
            cases=list(self.report["cases"])
            cases[0]=dict(cases[0],**{field:"f"*64})
            p=self.temp/("altered-"+field+".json")
            pin=write(p,dict(self.report,cases=cases))
            with self.assertRaisesRegex(ValueError,"Source case"):
                self.paired(p,pin)
        p=self.temp/"false-winner.json"
        pin=write(p,dict(self.report,diagnostic_groups_meeting_original_gates=["invented"]))
        with self.assertRaisesRegex(ValueError,"pass list"):
            self.paired(p,pin)

    def test_receipt_digest_is_required(self):
        p=self.temp/"case-0"/"phase_receipt.json"
        saved=p.read_bytes()
        try:
            p.write_bytes(saved+b" ")
            with self.assertRaisesRegex(ValueError,"digest"):
                self.paired()
        finally:
            p.write_bytes(saved)

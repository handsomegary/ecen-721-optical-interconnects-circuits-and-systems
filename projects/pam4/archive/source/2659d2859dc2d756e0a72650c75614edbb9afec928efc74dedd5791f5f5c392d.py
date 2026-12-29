"""Exercise all 288 real SCALE and MAIN4 conversions with a synthetic early-off trial."""
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
from tempfile import gettempdir
import unittest
from unittest.mock import patch
from uuid import uuid4

import compare_study as cmp
import study_design as design
from test_study_run import synthetic_assist, synthetic_clock_train


def write(path, value):
    data = (json.dumps(value,separators=(",",":"),allow_nan=False)+"\n").encode()
    path.write_bytes(data)
    return cmp.sha256(data).hexdigest()


class PairedEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        native = cmp.reader().native_reader()
        temp_root = Path(gettempdir()).resolve(strict=True)
        cls.temp = temp_root/("pam4-scale-early-paired-"+uuid4().hex)
        cls.temp.mkdir()
        if cls.temp.resolve(strict=True).parent != temp_root:
            raise ValueError("Redirected fixture directory")
        cls.addClassCleanup(shutil.rmtree,cls.temp)
        cls.pkg = cls.temp/cmp.HERE.name
        cls.pkg.mkdir()
        cls.control = Path(os.environ.get("PAM4_CONTROL_REPORT",
                       cmp.HERE.parent/(cmp.PARENT+"_RESULTS")/"collect_834305"/"study_report.json"))
        controls = native.pinned(cls.control,cmp.CONTROL)
        cls.path = cls.temp/"study_report.json"
        auth = native.read(cmp.HERE/"AUTHORIZATION.json")
        auth_sha = write(cls.pkg/"AUTHORIZATION.json",auth)
        manifest = cls.pkg/"SHA256SUMS.txt"
        manifest.write_bytes((auth_sha+"  AUTHORIZATION.json\n").encode())
        groups,cases={},[]
        train = None
        for i,old in enumerate(controls["cases"]):
            family,h = divmod(i,3)
            job = str(980001+i)
            src = cls.control.parent/("case-"+str(i))
            dst = cls.temp/("case-"+str(i))
            dst.mkdir()
            def load(name):
                return native.read(src/(name+".json"))
            _,meta = design.build(i)
            wave, settings = meta["wave"], meta["diagnostic"]
            spec = settings["case"]
            if train is None:
                train = synthetic_clock_train(wave)
            facts = load("case")
            facts.update(settings=settings,wave=wave,case_index=i,array_task_id=i,
                         campaign_schema=cmp.HERE.name.lower(),array_id="980000",slurm_job_id=job,
                         portable_sha256=meta["portable_sha256"],approval_sha256="a"*64,submission_sha256="b"*64)
            facts_sha = write(dst/"case.json",facts)
            run = load("run_status")
            run.update(format=cmp.HERE.name.lower(),slurm_job_id=job,case_sha256=facts_sha,
                       design_source_sha256=native.sha(manifest))
            run_sha = write(dst/"run_status.json",run)
            phase = load("phase_receipt")
            measure = load("measurements")
            measure.update(case=spec,assist_clock_train=train)
            for row in measure["rows"]:
                n = row["conversion"]
                row["assist_witness"] = synthetic_assist(wave,n,row["sampled_dac"],
                      phase["scoring"]["common_mode_records"][n],spec["buffer_differential_gain"])
            mpin = write(dst/"measurements.json",measure)
            phase.update(case_index=i,array_task_id=i,array_id="980000",job_id=job,portable_sha256=meta["portable_sha256"],
                         approval_sha256=facts["approval_sha256"],submission_sha256=facts["submission_sha256"],
                         measurements_sha256=mpin)
            ppin = write(dst/"phase_receipt.json",phase)
            rpin = write(dst/"retirement_receipt.json",dict(output_sha256={
                         "case.json":facts_sha,"run_status.json":run_sha,"measurements.json":mpin,"phase_receipt.json":ppin}))
            write(dst/"raw_cleanup_complete.json",dict(retirement_sha256=rpin))
            c = dict(old)
            c.update(auth["controls"][str(i)],design=spec,array_id="980000",job_id=job,
                     portable_sha256=meta["portable_sha256"],measurements_sha256=mpin,phase_sha256=ppin,
                     retirement_sha256=rpin, assist_clock_train=train,
                     rows=[dict(a,**b) for a,b in zip(old["rows"],measure["rows"],strict=True)])
            cases.append(c)
            groups.setdefault(spec["hardware_group"],{})[cmp.HISTORIES[h]]=i
        cls.report = dict(controls,schema=cmp.HERE.name.lower(),cases=cases,
                      hardware_groups=[dict(hardware_group=k,histories=v,complete=True,diagnostic_only=True,stage_group_pass=False)
                                       for k,v in groups.items()], control_array="834305",control_report_sha256=cmp.CONTROL,
                      predecessor_comparison_sha256=cmp.PAIR,accepted_arrays={"A":"980000"},approval_sha256="a"*64,
                      submission_sha256="b"*64,authorization_sha256=auth_sha,manifest_sha256=native.sha(manifest))
        cls.pin=write(cls.path,cls.report)

    def paired(self, path=None, pin=None):
        with patch.object(cmp,"HERE",self.pkg):
            return cmp.compare(path or self.path,pin or self.pin,self.control)

    def test_native_control_full_trial_and_cm_overlaps(self):
        data = self.paired()
        self.assertEqual((data["matched_conversions"],data["fully_comparable_apertures"]),(288,576))
        self.assertEqual(len(data["case_gates"]),72)
        fixed = data["fixed_predecessor_cohorts"]
        self.assertEqual({k:len(v["members"]) for k,v in fixed.items()},cmp.COHORT_COUNTS)
        self.assertEqual(fixed["repaired_112"]["overlap"]["read_cm_exceeded"],32)
        self.assertEqual(fixed["new_42_85"]["overlap"]["read_cm_exceeded"],0)
        self.assertEqual(fixed["persistent_96"]["overlap"]["read_cm_exceeded"],0)
        for arm in (cmp.MAIN,cmp.EARLY):
            counts = data["overall"]["arms"][arm]
            self.assertEqual(counts["registered_error"]["outside_limit"],39)
            self.assertEqual(counts["registered_error"]["missing"],1)
            self.assertEqual(counts["readout_cm_mV"]["outside_limit"],48)
            self.assertEqual(counts["dac_67ps_cm_mV"]["outside_limit"],288)
            self.assertEqual(fixed["new_42_85"]["summary"]["arms"][arm]["b1_raw_registered"]["agree_wrong"],31)
        self.assertEqual(data["overall"]["main4_to_early"]["registered_error"],
                         {"within_one_to_within_one":248,"over_one_to_over_one":39,"unresolved_to_unresolved":1})
        self.assertEqual(data["new_registered_errors_vs_main4"],[])
        slot=data["slots"][0]
        self.assertIsNone(slot["early_off_witness"]["opens_mid"])
        self.assertAlmostEqual(slot["early_off_witness"]["early_mid"]["clock_V"]["ti_assist"],.45)
        self.assertEqual(slot["early_off_steps_V"]["early"]["secondary_main"]["cm_V"],0)
        self.assertIsNone(data["full_112gs_adc_pass"])
        # Vary only new output classifications to test repair, regression and loss explicitly.
        modified=deepcopy(data["slots"])
        target=next(s for s in modified if "new_42" in cmp.groups_from_controls(s))
        target["arms"][cmp.EARLY]["registered_error"]=0
        unknown=next(s for s in modified if "unresolved_85" in cmp.groups_from_controls(s))
        unknown["arms"][cmp.EARLY]["registered_error"]=2
        lost=next(s for s in modified if "repaired_112" in cmp.groups_from_controls(s))
        lost["arms"][cmp.EARLY]["registered_error"]=None
        changed=cmp.fixed(modified)
        for cohort,label in (("new_42","over_one_to_within_one"),("unresolved_85","unresolved_to_over_one"),
                             ("repaired_112","within_one_to_unresolved")):
            self.assertEqual(changed[cohort]["registered_transitions"]["counts"][label],1)

    def test_trial_identity_and_completed_family(self):
        cases=list(self.report["cases"])
        cases[0]=dict(cases[0],control_sha256="f"*64)
        p=self.temp/"altered.json"
        pin=write(p,dict(self.report,cases=cases))
        with self.assertRaisesRegex(ValueError,"Source case"):
            self.paired(p,pin)
        pin=write(p,dict(self.report,diagnostic_groups_meeting_original_gates=["unexpected"]))
        with self.assertRaisesRegex(ValueError,"family pass list"):
            self.paired(p,pin)

    def test_phase_digest_is_required(self):
        path=self.temp/"case-0"/"phase_receipt.json"
        saved=path.read_bytes()
        try:
            path.write_bytes(saved+b" ")
            with self.assertRaisesRegex(ValueError,"digest"):
                self.paired()
        finally:
            path.write_bytes(saved)

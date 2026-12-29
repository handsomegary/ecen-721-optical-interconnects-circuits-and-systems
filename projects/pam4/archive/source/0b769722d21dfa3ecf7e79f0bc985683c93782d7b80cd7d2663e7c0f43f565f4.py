"""Replay the 24 native EARLY_OFF cases alongside a synthetic 4 ps retimed trial."""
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
import study_run


def write(path, obj):
    data = (json.dumps(obj, separators=(",",":"), allow_nan=False)+"\n").encode("utf8")
    path.write_bytes(data)
    return cmp.sha256(data).hexdigest()


class PairedStudy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from test_study_run import synthetic_decisions
        temp_root = Path(gettempdir()).resolve(strict=True)
        cls.temp = temp_root/("pam4-b1-setup-paired-"+uuid4().hex)
        cls.temp.mkdir()
        if cls.temp.resolve(strict=True).parent != temp_root:
            raise ValueError("Redirected synthetic fixture directory")
        cls.addClassCleanup(shutil.rmtree,cls.temp)
        cls.pkg = cls.temp/cmp.HERE.name
        cls.pkg.mkdir()
        cls.controls = Path(os.environ.get("PAM4_CONTROL_REPORT",
                            cmp.HERE.parent/(cmp.PARENT+"_RESULTS")/"collect_834006"/"study_report.json"))
        native = cmp.native_reader()
        source, controls = native.load_report(cls.controls,cmp.CONTROL,cmp.PARENT.lower(),"834006",48)
        cls.path = cls.temp/"study_report.json"
        auth_data = (cmp.HERE/"AUTHORIZATION.json").read_bytes()
        (cls.pkg/"AUTHORIZATION.json").write_bytes(auth_data)
        auth_sha = cmp.sha256(auth_data).hexdigest()
        auth = json.loads(auth_data)
        manifest = cls.pkg/"SHA256SUMS.txt"
        manifest.write_bytes((auth_sha+"  AUTHORIZATION.json\n").encode("ascii"))
        manifest_sha = cmp.sha256(manifest.read_bytes()).hexdigest()
        groups, cases = {}, []
        schema = cmp.HERE.name.lower()
        for i in range(24):
            f,h = divmod(i,3)
            old = controls[6*f+3+h]
            link = auth["controls"][str(i)]
            job = str(980001+i)
            src = cls.controls.parent/("case-"+str(old["case_index"]))
            dst = cls.temp/("case-"+str(i))
            dst.mkdir()
            def load(name):
                return json.loads((src/(name+".json")).read_bytes())
            _,meta = design.build(i)
            spec = meta["diagnostic"]["case"]
            facts = load("case")
            facts.update(settings=meta["diagnostic"],wave=meta["wave"],case_index=i,array_task_id=i,
                         campaign_schema=schema,array_id="980000",slurm_job_id=job,portable_sha256=meta["portable_sha256"],
                         approval_sha256="a"*64,submission_sha256="b"*64)
            facts_sha = write(dst/"case.json",facts)
            run = load("run_status")
            run.update(format=schema,case_id=schema+"_"+str(i),slurm_job_id=job,case_sha256=facts_sha,
                       design_source_sha256=manifest_sha)
            run_sha = write(dst/"run_status.json",run)
            phase = load("phase_receipt")
            measured = load("measurements")
            measured["case"] = spec
            for row in measured["rows"]:
                conv = row["conversion"]
                bits = phase["scoring"]["raw_decisions"][conv]["bits_msb_to_lsb"]
                row["decision_witness"] = synthetic_decisions(meta["wave"], conv, bits=bits)
            mpin = write(dst/"measurements.json",measured)
            phase.update(case_index=i,array_task_id=i,array_id="980000",job_id=job,portable_sha256=meta["portable_sha256"],
                         approval_sha256=facts["approval_sha256"],submission_sha256=facts["submission_sha256"],
                         measurements_sha256=mpin)
            ppin = write(dst/"phase_receipt.json",phase)
            retired = load("retirement_receipt")
            retired["output_sha256"].update({"case.json":facts_sha,"run_status.json":run_sha,
                                            "measurements.json":mpin,"phase_receipt.json":ppin})
            rpin = write(dst/"retirement_receipt.json",retired)
            write(dst/"raw_cleanup_complete.json",{"retirement_sha256":rpin})
            c = dict(old)
            c.update(link,design=spec,case_index=i,local_index=i,array_id="980000",job_id=job,
                     portable_sha256=meta["portable_sha256"],measurements_sha256=mpin,phase_sha256=ppin,
                     retirement_sha256=rpin,rows=[study_run.with_handoff_residual(row) for row in measured["rows"]],
                     raw_decisions=phase["scoring"]["raw_decisions"])
            cases.append(c)
            groups.setdefault(spec["hardware_group"],{})[cmp.HISTORIES[h]]=i
        cls.report = dict(source,schema=schema,cases=cases,completed_cases=24,planned_cases=24,
                          hardware_groups=[dict(hardware_group=g,histories=m,complete=True,diagnostic_only=True,stage_group_pass=False)
                                           for g,m in groups.items()],
                          control_array="834006",control_report_sha256=cmp.CONTROL,accepted_arrays={"A":"980000"},
                          predecessor_comparison_sha256=design.PAIRED_SHA,diagnostic_groups_meeting_original_gates=[],
                          approval_sha256="a"*64,submission_sha256="b"*64,authorization_sha256=auth_sha,
                          manifest_sha256=manifest_sha)
        cls.pin = write(cls.path,cls.report)

    def paired(self, path=None, pin=None):
        with patch.object(cmp,"HERE",self.pkg):
            return cmp.compare(path or self.path,pin or self.pin,self.controls)

    def test_native_24_controls_and_full_synthetic_trial(self):
        data = self.paired()
        self.assertEqual((data["matched_conversions"],data["fully_comparable_apertures"]),(288,576))
        self.assertEqual((len(data["case_gates"]),len(data["by_family"]),len(data["by_history"])),(48,8,3))
        cohorts = data["fixed_control_cohorts"]
        self.assertEqual([len(g["members"]) for g in cohorts.values()],[32,16,20,12])
        for name in ("dac_good_b1_only_register_error","dac_bad_register_error"):
            g = cohorts[name]
            self.assertEqual(g["outcomes"]["error_transitions"]["registered_error"],
                             {"over_one_to_over_one":len(g["members"])})
            self.assertFalse(g["new_over_one_in_original_dac_stratum"])
        for arm in cmp.ARMS:
            summary = data["overall"]["arms"][arm]
            self.assertEqual(summary["registered_error"]["outside_one"],48)
            self.assertEqual(summary["registered_error"]["available_conversions"],287)
            self.assertEqual(summary["comparator_error"]["available_conversions"],214)
            self.assertEqual(summary["comparator_error"]["outside_one"],8)
            self.assertEqual(summary["active_cm_mV"]["outside_10mV"],0)
            self.assertEqual(summary["readout_cm_mV"]["outside_10mV"],0)
        self.assertEqual(data["overall"]["error_transitions"]["registered_error"],
                         {"within_one_to_within_one":239,"over_one_to_over_one":48,"unresolved_to_unresolved":1})
        self.assertIsNone(data["full_112gs_adc_pass"])
        self.assertIsNone(data["stage_frontend_pass"])
        slot = data["slots"][0]
        self.assertIsNone(slot["b1_setup_witness"]["EARLY_OFF"])
        b1 = slot["b1_setup_witness"]["B1_SETUP4"]["b1"]
        self.assertAlmostEqual((b1["compare"]["time_s"]-b1["native_compare"]["time_s"])*1e12,4)
        self.assertAlmostEqual(b1["read"]["time_s"]*1e12,497.5)
        # Exercise repairs, newly introduced failures and lost availability as distinct transitions.
        slots = data["slots"]
        for label, want_good in (("dac_good_b1_only_register_error",True),("dac_bad_register_error",False)):
            def choose(over_one):
                return next(r for r in slots if (abs(r["arms"][cmp.ARMS[0]]["sampled_dac_lsb"]) <= 1) == want_good
                            and r["arms"][cmp.ARMS[0]]["registered_error"] is not None
                            and (abs(r["arms"][cmp.ARMS[0]]["registered_error"]) > 1) == over_one)
            repaired, regressed = choose(True), choose(False)
            with patch.dict(repaired["arms"][cmp.ARMS[1]],registered_error=0), patch.dict(regressed["arms"][cmp.ARMS[1]],registered_error=2):
                after = cmp.fixed_cohorts(slots)[label]
                self.assertEqual(after["outcomes"]["error_transitions"]["registered_error"]["over_one_to_within_one"],1)
                self.assertEqual(after["new_over_one_in_original_dac_stratum"],
                                 [[regressed["family"],regressed["history"],regressed["conversion"]]])
            with patch.dict(repaired["arms"][cmp.ARMS[1]],registered_error=None):
                self.assertEqual(cmp.fixed_cohorts(slots)[label]["outcomes"]["error_transitions"]
                                 ["registered_error"]["over_one_to_unresolved"],1)

    def test_receipt_digest_and_control_link(self):
        p = self.temp/"case-0"/"phase_receipt.json"
        saved = p.read_bytes()
        try:
            p.write_bytes(saved+b" ")
            with self.assertRaisesRegex(ValueError,"SHA-256"):
                self.paired()
        finally:
            p.write_bytes(saved)
        c = self.report["cases"][0]
        with patch.dict(c,control_sha256="f"*64):
            path = self.temp/"wrong-control.json"
            pin = write(path,self.report)
            with self.assertRaisesRegex(ValueError,"Wrong native control"):
                self.paired(path,pin)

    def test_false_family_pass_and_boundary_projection(self):
        groups = self.report["hardware_groups"]
        expected = {g["hardware_group"]:g["histories"] for g in groups}
        with patch.dict(groups[0],stage_group_pass=True), self.assertRaisesRegex(ValueError,"three-history"):
            cmp.check_families(self.report,expected)
        self.assertFalse(cmp.ideal_b1(42,-.51)["target_side"])
        self.assertTrue(cmp.ideal_b1(42,-.49)["target_side"])
        self.assertIsNone(cmp.ideal_b1(42,None))

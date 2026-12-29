"""Pair a synthetic bit-1 trial assist trial with native EARLY_OFF and archived timing evidence."""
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
        cls.temp = temp_root/("pam4-ideal-trial-paired-"+uuid4().hex)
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
                          analog_reference_report_sha256=cmp.B1_REPORT, analog_reference_comparison_sha256=cmp.B1_PAIR,
                          predecessor_comparison_sha256=design.PAIRED_SHA,diagnostic_groups_meeting_original_gates=[],
                          approval_sha256="a"*64,submission_sha256="b"*64,authorization_sha256=auth_sha,
                          manifest_sha256=manifest_sha)
        cls.pin = write(cls.path,cls.report)

    def paired(self, path=None, pin=None):
        with patch.object(cmp,"HERE",self.pkg):
            return cmp.compare(path or self.path,pin or self.pin,self.controls)

    def test_original_clock_comparison_and_discovery(self):
        data=self.paired()
        self.assertEqual((data["matched_conversions"],data["fully_comparable_apertures"]),(288,576))
        self.assertEqual((len(data["case_gates"]),len(data["by_family"]),len(data["by_history"])),(48,8,3))
        groups=data["fixed_control_cohorts"]
        self.assertEqual({k:len(v["members"]) for k,v in groups.items()},cmp.COHORT_SIZES)
        self.assertEqual(groups["persistent_42_96"]["paired_same_clock"]["transitions"]["register"],
                         {"over_one_to_over_one":24})
        self.assertEqual(groups["discovery_z_flip"]["different_clock_discovery_registered"]["within_one"],143)
        self.assertEqual(data["overall"]["transitions"]["register"],
                         {"within_one_to_within_one":239,"over_one_to_over_one":48,"unresolved_to_unresolved":1})
        groups=data["trial_cohorts"]
        self.assertEqual([len(g["members"]) for g in groups.values()],[16,16,8])
        self.assertEqual(groups["persistent42"]["joint_repair_slots"],[])
        self.assertEqual(groups["guard85"]["paired"]["transitions"]["raw_b3"],{"unresolved_to_unresolved":16})
        demo=next(x for x in data["slots"] if cmp.key(x)==(0,"plateau",8))
        self.assertIsNone(demo["decision"]["b3"]["read"]["raw"])
        self.assertEqual(data["trial_points"]["compare"]["n"],288)
        self.assertTrue(demo["b1_trial"]["compare"]["trial_high"])
        self.assertFalse(demo["b1_trial"]["next_compare"]["trial_high"])
        self.assertIsNone(demo["b1_trial"]["next_compare"]["b1"]["residual_to_trial_O_mV"])
        with patch.dict(demo["arms"][cmp.NEW],registered_error=0,raw_bits_msb_to_lsb=[0,1,0,None,0,1,0]):
            self.assertEqual(cmp.trial_groups(data["slots"])["persistent42"]["joint_repair_slots"],[[0,"plateau",8]])
            with patch.dict(demo["arms"][cmp.NEW],raw_bits_msb_to_lsb=[0,1,0,1,0,None,0]):
                self.assertEqual(cmp.trial_groups(data["slots"])["persistent42"]["joint_repair_slots"],[])
        with patch.dict(demo["arms"][cmp.NEW],registered_error=-1):
            group=cmp.trial_groups(data["slots"])["persistent42"]
            self.assertEqual(group["joint_repair_slots"],[])
            self.assertEqual(group["b0_only_return_slots"],[[0,"plateau",8]])
        self.assertIsNone(data["stage_frontend_pass"])
        self.assertIsNone(data["full_112gs_adc_pass"])
        self.assertFalse(data["analog_evidence_scope"]["same_clock_control_bit2_analog_available"])
        v=data["slots"][0]["trial_original_b1_clock"]
        self.assertAlmostEqual(v["original_rise"]["time_s"]*1e12,453.5)
        self.assertAlmostEqual(v["original_plus4"]["time_s"]*1e12,457.5)
        self.assertAlmostEqual(v["original_read"]["time_s"]*1e12,497.5)
        slot=next(r for r in data["slots"] if r["in_original_fixed32"] and r["target_code"]==85)
        trial=slot["arms"][cmp.NEW]
        with patch.dict(trial,registered_error=1):
            a=cmp.summary([slot])
            self.assertEqual(a["repairs_by_register_bit_change"],{"b0_only_change":1})
            self.assertEqual(a["transitions"]["reg_b1"],{"wrong_to_wrong":1})
        with patch.dict(trial,registered_error=0):
            a=cmp.summary([slot])
            self.assertEqual(a["repairs_by_register_bit_change"],{"registered_b1_corrected":1})
        with patch.dict(trial,registered_error=None):
            self.assertEqual(cmp.summary([slot])["transitions"]["register"],{"over_one_to_unresolved":1})

    def test_trial_intent_and_physical_response_are_distinct(self):
        v=dict(trial1=.9,c1o=.9,cb1o=0,c1z=0,cb1z=.9,c2o=0,cb2o=.9,c2z=.9,cb2z=0,
               rhi=.482,rlo=.418, b1p=.49,b1n=.41,b2p=.42,b2n=.48,b0p=.46,b0n=.44,
               sensep=.451,sensen=.45,mp=.48,mn=.42,lp=.48,ln=.42,trial0=0)
        def at():
            return cmp.trial_probe(dict(time_s=453.5e-12,voltage_V=v),.9)["b1"]
        self.assertEqual(at()["command"],"O")
        self.assertFalse(at()["on_selected_side"])
        self.assertAlmostEqual(at()["residual_to_trial_O_mV"],144.)
        with patch.dict(v,b1p=.418,b1n=.482):
            self.assertTrue(at()["on_selected_side"])
            self.assertAlmostEqual(at()["residual_to_trial_O_mV"],0.)
        with patch.dict(v,c1z=.42):
            self.assertEqual(at()["command"],"indeterminate")
            self.assertIsNone(at()["residual_to_selected_mV"])

    def test_reference_polarity_and_invalid_controls(self):
        v={"c2o":.84,"cb2o":.06,"c2z":.07,"cb2z":.83}
        self.assertEqual(cmp.classify_reference(v),"O")
        with patch.dict(v,c2z=.82):
            self.assertEqual(cmp.classify_reference(v),"indeterminate")
        dc=cmp.read_discovery()
        path=dc[0].parent/"case-0"/"measurements.json"
        point=json.loads(path.read_bytes())["rows"][4]["decision_witness"]["b1"]["native_pre"]
        a=cmp.probe(point,96)
        self.assertEqual(a["gate"],"Z")
        self.assertFalse(a["plate_on_selected_side"])
        self.assertAlmostEqual(a["b2_minus_selected_reference_mV"],
                              a["b2p_minus_target_rail_mV"]-a["b2n_minus_target_rail_mV"])
        rows=self.report["hardware_groups"]
        expected={g["hardware_group"]:g["histories"] for g in rows}
        with patch.dict(rows[0],stage_group_pass=True), self.assertRaisesRegex(ValueError,"three-history"):
            cmp.predecessor().check_families(self.report,expected)

    def test_pins_and_phase_binding(self):
        p=self.temp/"case-0"/"phase_receipt.json"
        before=p.read_bytes()
        try:
            p.write_bytes(before+b" ")
            with self.assertRaisesRegex(ValueError,"SHA-256"):
                self.paired()
        finally:
            p.write_bytes(before)
        c=self.report["cases"][0]
        with patch.dict(c,control_sha256="0"*64):
            path=self.temp/"bad-index.json"
            h=write(path,self.report)
            with self.assertRaisesRegex(ValueError,"Wrong native control"):
                self.paired(path,h)

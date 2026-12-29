"""Compare a synthetic receipt set against all retained native RESTORE controls."""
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
        from test_study_run import synthetic_decisions, synthetic_zero, synthetic_witness, synthetic_train
        import study_case
        temp_root = Path(gettempdir()).resolve(strict=True)
        cls.temp = temp_root/("pam4-ideal-midpoint-paired-"+uuid4().hex)
        cls.temp.mkdir()
        if cls.temp.resolve(strict=True).parent != temp_root:
            raise ValueError("Redirected synthetic fixture directory")
        cls.addClassCleanup(shutil.rmtree,cls.temp)
        cls.pkg = cls.temp/cmp.HERE.name
        cls.pkg.mkdir()
        cls.controls = Path(os.environ.get("PAM4_CONTROL_REPORT",
                            cmp.HERE.parent/(cmp.PARENT+"_RESULTS")/"collect_847724"/"study_report.json"))
        native = cmp.native_reader()
        source, controls = native.load_report(cls.controls,cmp.CONTROL,cmp.PARENT.lower(),"847724",24)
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
            old = controls[i]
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
            if i==0:
                times,levels=synthetic_train(meta["wave"])
                train=study_case.clock_train(times,levels,meta["wave"],"MIDPOINT")
            measured["assist_clock_train"]=train
            for row in measured["rows"]:
                synthetic_zero(row,meta)
                synthetic_witness(row,meta)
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
            c.update(link,assist_clock_train=train,design=spec,case_index=i,local_index=i,array_id="980000",job_id=job,
                     portable_sha256=meta["portable_sha256"],measurements_sha256=mpin,phase_sha256=ppin,
                     retirement_sha256=rpin,rows=[study_run.with_handoff_residual(row) for row in measured["rows"]],
                     raw_decisions=phase["scoring"]["raw_decisions"])
            cases.append(c)
            groups.setdefault(spec["hardware_group"],{})[cmp.HISTORIES[h]]=i
        cls.report = dict(source,schema=schema,cases=cases,completed_cases=24,planned_cases=24,
                          hardware_groups=[dict(hardware_group=g,histories=m,complete=True,diagnostic_only=True,stage_group_pass=False)
                                           for g,m in groups.items()],
                          control_array="847724",control_report_sha256=cmp.CONTROL,accepted_arrays={"A":"980000"},
                          predecessor_comparison_sha256=design.PAIRED_SHA,diagnostic_groups_meeting_original_gates=[],
                          approval_sha256="a"*64,submission_sha256="b"*64,authorization_sha256=auth_sha,
                          manifest_sha256=manifest_sha)
        cls.pin = write(cls.path,cls.report)

    def paired(self, path=None, pin=None):
        with patch.object(cmp,"HERE",self.pkg):
            return cmp.compare(path or self.path,pin or self.pin,self.controls)

    def test_native_spans_and_matched_registers(self):
        data=self.paired()
        self.assertEqual((data["matched_conversions"],data["fully_comparable_apertures"]),(288,576))
        self.assertEqual((len(data["case_gates"]),len(data["by_family"]),len(data["by_history"])),(48,8,3))
        self.assertEqual(data["overall"]["transitions"]["register"],
                         {"within_one_to_within_one":280,"over_one_to_over_one":8})
        for g in data["case_gates"]:
            for k in ("registered","comparator"):
                s=g["code_counts"][k]
                self.assertEqual(s["exact"]+s["nonzero"]+s["missing"],12)
                self.assertEqual(s["abs_one"]+s["outside_one"],s["nonzero"])
        for slot in data["slots"]:
            for bit in ("b5","b1","b0"):
                sample=slot["decision"][bit]["read"]
                self.assertAlmostEqual(sample["reference_span_V"],1.02*.06374163008917902)
                self.assertAlmostEqual(sample["reference_common_V"],.45)
        for bit in ("b5","b1","b0"):
            diagnostic=data["trim_comparison"][bit]
            self.assertEqual(len(diagnostic["records"]),288)
            self.assertEqual(diagnostic["overall"]["sign_vs_register_565"][cmp.OLD]["agree"],288)
            self.assertEqual(diagnostic["overall"]["measures"]["raw_margin_mV"]["paired"],288)
            self.assertEqual(sum(group["n"] for group in diagnostic["by_code"].values()),288)
            self.assertEqual(diagnostic["overall"]["changes"].get("newly_unresolved",0),0)
            for stage in ("pre","compare","read"):
                witness=data["slots"][0]["control_decision"][bit][stage]
                self.assertEqual(witness["precharge_min_V"],min(witness["x_V"],witness["y_V"]))
                self.assertAlmostEqual(1000*(witness["x_V"]-witness["y_V"]),witness["regen_mV"])
            for rec in diagnostic["records"]:
                for info in rec["arms"].values():
                    self.assertEqual(info["raw_margin_mV"]<0, info["raw"] is None)
        r=data["slots"][0]["decision"]["b5"]["read"]
        with patch.dict(r,time_s=r["time_s"]+1e-12),self.assertRaisesRegex(ValueError,"Shifted"):
            cmp.trim_comparison(data["slots"][:1])
        with patch.dict(r,raw=None),self.assertRaisesRegex(ValueError,"Read witness"):
            cmp.trim_comparison(data["slots"][:1])
        for bit,expected,opp,weak in (("b5",96,42,0),("b1",42,64,0),("b0",126,31,0)):
            polarity=data["polarity"][bit]
            self.assertEqual(polarity["focus"]["target_code"],expected)
            self.assertEqual(polarity["focus"]["arms"][cmp.OLD]["weak"],weak)
            self.assertEqual(polarity["opposite"]["target_code"],opp)
            self.assertEqual(polarity["opposite"]["arms"][cmp.OLD]["raw_at_expected"],48 if opp==64 else 16 if opp==31 else 24)
        self.assertEqual(data["polarity"]["b5"]["focus"]["arms"][cmp.OLD]["register_histogram"],{"94":8,"95":16})
        self.assertEqual(data["polarity"]["b0"]["focus"]["arms"][cmp.OLD]["register_histogram"],{"126":24})
        self.assertEqual(data["polarity"]["b1"]["also_65"]["arms"][cmp.OLD]["raw_at_expected"],24)
        self.assertEqual(data["polarity"]["b0"]["also_96"]["arms"][cmp.OLD]["weak"],0)
        for h in cmp.HISTORIES:
            for arm in cmp.ARMS:
                self.assertEqual(data["passing_by_history"][h][arm],list(range(8)) if h=="multilevel" else [])
        for t in ("0","11"):
            self.assertEqual(data["by_64_slot"][t]["paired"]["conversions"],24)
            self.assertEqual(data["by_64_slot"][t]["history_comparison"]["triples"],8)
        for ps in ("38","40","41","44","49","53","55","59","65","67"):
            trace=data["clear_trace_summary"][ps]
            for node in ("secondary_main","secondary_low","handoff"):
                for m in ("diff_V","cm_V"):
                    self.assertEqual(trace[node][m]["span"]["available"],96)
                    self.assertEqual(trace[node][m]["span"]["median"],0.)
        measured=data["reference_transfer"]["126"]
        self.assertEqual(measured["matched_upper_bits"]["b0"]["n"],24)
        self.assertEqual(data["polarity"]["b0"]["also_127"]["arms"][cmp.OLD]["weak"],8)
        for k in ("sense_mV","plus5_sense_mV","read_p_minus_n_mV","read_margin_mV"):
            self.assertEqual(measured["matched_upper_bits"]["b0"][k]["paired"],24)
        probe=next(r for r in data["slots"] if r["target_code"]==126)
        before=probe["arms"][cmp.NEW]["raw_bits_msb_to_lsb"]
        for upper in (None,1-before[0]):
            from copy import deepcopy
            slot=deepcopy(probe)
            slot["arms"][cmp.NEW]["raw_bits_msb_to_lsb"]=[upper]+before[1:]
            cnt=cmp.reference_transfer([slot])["126"]
            self.assertEqual(cnt["n"],1)
            self.assertEqual(cnt["matched_upper_bits"]["b0"]["n"],0)
            self.assertIsNone(cnt["matched_upper_bits"]["b0"]["read_margin_mV"])
        self.assertAlmostEqual(measured["all_rows"]["b0_compare_sense_mV"]["control"]["median"],.232,delta=.002)
        self.assertEqual(measured["all_rows"]["pre_b5_minus_b6_main_mV"]["trial"]["median"],0.)
        self.assertEqual(data["control_clear_trace_summary"]["38"]["secondary_main"]["diff_V"]["span"]["available"],96)
        s0=data["slots"][0]
        for side,ref in (("decision",.06374163008917902),("control_decision",.06374163008917902)):
            with patch.dict(s0[side]["b0"]["compare"],reference_span_V=ref),self.assertRaisesRegex(ValueError,"Wrong paired reference"):
                cmp.reference_transfer([s0])
        memory=data["history_comparison"]
        self.assertEqual(memory["triples"],96)
        for site,x in zip(cmp.SITES,(1.554,.115,.015,.172,.203),strict=True):
            record=memory["measurements"][site]["target_error_lsb"]
            self.assertAlmostEqual(record["span"]["control"]["median"],x,delta=.001)
            self.assertEqual(record["span"]["unchanged"],96)
            self.assertEqual(record["absolute_error"]["paired"],288)
            self.assertEqual(memory["measurements"][site]["cm_error_mV"]["span"]["paired"],96)
        self.assertEqual(set(data["focus_codes"]),{"42","85","31","96","64","65","126","127"})
        self.assertTrue(all(g["history_comparison"]["triples"]==(16 if code=="64" else 8) for code,g in data["focus_codes"].items()))
        self.assertIsNone(data["stage_frontend_pass"])
        self.assertIsNone(data["full_112gs_adc_pass"])
        sample=data["slots"][0]
        with patch.dict(sample["readings"][cmp.NEW]["main65"],target_error_lsb=None):
            values=cmp.history_comparison(data["slots"])["measurements"]["main65"]["target_error_lsb"]
            self.assertEqual(values["span"]["paired"],95)
            self.assertEqual(values["absolute_error"]["paired"],287)
            self.assertEqual(values["new_missing"],[list(cmp.key(sample))])
        with self.assertRaises(ValueError):
            cmp.history_comparison(data["slots"][1:])
        for code,bit,missing in ((96,5,0),(96,0,0),(42,1,0),(42,3,0),(126,0,0),(127,0,8),(31,0,8),(85,3,0),(64,1,0)):
            cohort=data["focus_codes"][str(code)]["paired"]["raw_bit_transitions"]["b"+str(bit)]
            self.assertEqual(cohort["transitions"].get("unresolved_to_unresolved",0),missing)
            self.assertEqual(cohort["new_unresolved"],[])
        slot=next(r for r in data["slots"] if r["history"]=="plateau" and r["target_code"]==85)
        trial=slot["arms"][cmp.NEW]
        with patch.dict(trial,registered_error=2):
            self.assertEqual(cmp.summary([slot])["transitions"]["register"],{"within_one_to_over_one":1})
        with patch.dict(trial,registered_error=None):
            self.assertEqual(cmp.summary([slot])["transitions"]["register"],{"within_one_to_unresolved":1})
        changed=trial["raw_bits_msb_to_lsb"].copy()
        changed[1]=None
        with patch.dict(trial,raw_bits_msb_to_lsb=changed):
            self.assertEqual(cmp.bit_transitions([slot])["b5"]["new_unresolved"],[list(cmp.key(slot))])

    def test_false_family_pass(self):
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

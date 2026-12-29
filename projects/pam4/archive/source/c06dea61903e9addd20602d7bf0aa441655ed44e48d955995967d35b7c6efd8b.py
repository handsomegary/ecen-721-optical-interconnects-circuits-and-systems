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
        cls.root = parent/("pam4-cml-midpoint-pair-"+uuid4().hex)
        cls.root.mkdir()
        if cls.root.resolve(strict=True).parent != parent:
            raise ValueError("Redirected paired test directory")
        cls.addClassCleanup(shutil.rmtree,cls.root)
        cls.pkg = cls.root/cmp.HERE.name
        cls.pkg.mkdir()
        cls.control = Path(os.environ.get("PAM4_CONTROL_REPORT",
            cmp.HERE.parent/(cmp.PARENT+"_RESULTS")/"collect_847713"/"study_report.json"))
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
        for i,old in enumerate(orig["cases"]):
            _,h = divmod(i,3)
            job = str(980001+i)
            src = cls.control.parent/f"case-{i}"
            dst = cls.root/f"case-{i}"
            dst.mkdir()
            def load(name):
                return native.read(src/(name+".json"))
            _,meta = design.build(i)
            spec = meta["diagnostic"]["case"]
            facts = load("case")
            facts.update(campaign_schema=cmp.HERE.name.lower(),array_id="980000",slurm_job_id=job,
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
            phase.update(array_id="980000",job_id=job,portable_sha256=meta["portable_sha256"],approval_sha256=approval,
                         submission_sha256=submission,measurements_sha256=mpin)
            ppin = write(dst/"phase_receipt.json",phase)
            retired = load("retirement_receipt")
            retired["output_sha256"].update({"case.json":facts_sha,"run_status.json":run_sha,
                                             "measurements.json":mpin,"phase_receipt.json":ppin})
            rpin = write(dst/"retirement_receipt.json",retired)
            write(dst/"raw_cleanup_complete.json",dict(retirement_sha256=rpin))
            c = dict(old,assist_clock_train=m["assist_clock_train"])
            c.update(auth["controls"][str(i)],design=spec,array_id="980000",job_id=job,
                     portable_sha256=meta["portable_sha256"],measurements_sha256=mpin,phase_sha256=ppin,
                     retirement_sha256=rpin,rows=[dict(a,**b) for a,b in zip(old["rows"],m["rows"],strict=True)])
            cases.append(c)
            groups.setdefault(spec["hardware_group"],{})[cmp.HISTORIES[h]]=i
        cls.report = dict(orig,schema=cmp.HERE.name.lower(),cases=cases,control_array="847713",control_report_sha256=cmp.CONTROL,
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

    def test_margin_sign_and_unresolved_stay_separate(self):
        from test_study_run import synthetic_decisions
        from copy import deepcopy
        wave=design.build(0)[1]["wave"]
        bits=[0,0,1,0,1,None,0]
        obs=dict(target_code=42,registered_error=0,raw_bits_msb_to_lsb=bits)
        row=dict(target_code=42,decision_witness=synthetic_decisions(wave,0,bits))
        q=row["decision_witness"]["b1"]["read"]
        q["voltage_V"].update(q1p=.71,q1n=.11)
        q["rawp_minus_rawn_V"]=.6
        w=cmp.precharge_readout(row,obs,.9)["b1"]
        self.assertIsNone(w["raw_bit"])
        self.assertEqual(w["raw_sign_bit"],1)
        self.assertTrue(w["sign_matches_register"])
        self.assertAlmostEqual(w["raw_margin_mV"],-10.)
        self.assertIsNone(cmp.precharge_readout(row,dict(obs,registered_error=None),.9)["b1"]["sign_matches_register"])
        bad=deepcopy(obs)
        bad["raw_bits_msb_to_lsb"][5]=1
        with self.assertRaisesRegex(ValueError,"scored bit"):
            cmp.precharge_readout(row,bad,.9)
        for field in ("XCMP1.x","rlo"):
            with patch.dict(q["voltage_V"],{field:.123}):
                with self.assertRaisesRegex(ValueError,"regeneration"):
                    cmp.precharge_readout(row,obs,.9)

    def test_reject_changed_reference_and_differential(self):
        from test_study_run import synthetic_decisions
        bits=[0,0,1,0,1,None,0]
        obs=dict(target_code=42,registered_error=0,raw_bits_msb_to_lsb=bits)
        row=dict(target_code=42,decision_witness=synthetic_decisions(design.build(0)[1]["wave"],0,bits))
        with patch.dict(row["decision_witness"]["b0"]["compare"]["voltage_V"],rhi=.41), self.assertRaisesRegex(ValueError,"reference"):
            cmp.precharge_readout(row,obs,.9,cmp.OLD)
        with patch.dict(row["decision_witness"]["b0"]["compare"]["voltage_V"],sensep=.11):
            with self.assertRaisesRegex(ValueError,"differential"):
                row["sampled_dac"]=dict(diff_V=.04)
                cmp.transfer_path(row)

    def test_frozen_control_and_complete_trial(self):
        r = self.paired()
        self.assertEqual((r["matched_conversions"],r["fully_comparable_apertures"],len(r["case_gates"])),(288,576,48))
        block=r["history_spread"]
        self.assertEqual(len(block["groups"]),96)
        for tag,ref in [('main_38', 1.272671676628789), ('low_55', 0.20908234987004448), ('main_65', 0.14180325932002802), ('dac_67', 0.17663735742793563)]:
            for suffix in ("_lsb","_cm_mV"):
                q=block["overall"][tag+suffix]
                self.assertEqual((q["paired"],q["unchanged"],q["missing"],q["absolute_regressions"]),(96,96,[],[]))
                self.assertEqual(q["arms"][cmp.NEW],q["arms"][cmp.OLD])
                if suffix=="_lsb":
                    self.assertAlmostEqual(q["arms"][cmp.OLD]["median_span"],ref,places=5)
        for code in ("31","96","42","85","126","127"):
            self.assertEqual(block["by_code"][code]["main_38_lsb"]["paired"],8)
            self.assertEqual(r["by_code"][code]["conversions"],24)
        self.assertEqual(set(r["case_code_profiles"]),set(map(str,range(24))))
        for i,profiles in r["case_code_profiles"].items():
            for arm in (cmp.OLD,cmp.NEW):
                profile = profiles[arm]["registered_error"]
                self.assertEqual(profile["exact"]+profile["nonzero"]+profile["missing"],12)
                self.assertEqual(profile["nonzero"],profile["one_lsb"]+profile["over_one"])
            self.assertEqual(profiles[cmp.OLD],profiles[cmp.NEW])
        self.assertEqual(r["precharge_bits"],[5,1,0])
        self.assertEqual(r["trim_pq_aF"],{"b0":[8.5,1.5],"b1":[4,6],"b5":[6,4]})
        self.assertEqual(r["control_trim_pq_aF"],{"b0":[9,1],"b1":[4,6],"b5":[6,4]})
        focus=r["trim_contrast"]
        self.assertEqual(len(focus),10)
        self.assertEqual(len(r["decision_transfer"]),12)
        for code,bit,hits,missing in ((126,0,24,0),(127,0,20,4),(31,0,8,10),(96,0,17,7),(96,5,24,0),
                                      (42,1,24,0),(42,5,24,0),(64,1,48,0),(65,1,24,0),(85,0,0,0)):
            z=focus[f"{code}_b{bit}"]
            self.assertEqual(z["guard_losses"],[])
            for arm in (cmp.NEW,cmp.OLD):
                self.assertEqual(z["arms"][arm]["raw_match"],hits)
                self.assertEqual(z["arms"][arm]["unresolved"],missing)
        for code in (126,127,31,96):
            cohort=r["b0_directional"][str(code)]
            for g,n in (("0_2",6),("5_7",6),("all",24)):
                rows=cohort["groups"][g]
                self.assertEqual((rows["total"],rows["eligible"],rows["excluded"]),(n,n,[]))
            margin=cohort["groups"]["all"]["same_prefix"]
            for metric in ("sense_b0_compare_mV","sense_b0_plus5_mV","read_b0_p_minus_n_mV",
                           "read_b0_toward_0_mV","read_b0_toward_1_mV"):
                self.assertTrue(all(margin[metric][arm] is not None for arm in (cmp.OLD,cmp.NEW,"delta")))
            self.assertEqual(cohort["groups"]["all"]["arms"][cmp.OLD]["raw_match"],focus[f"{code}_b0"]["arms"][cmp.OLD]["raw_match"])
        self.assertGreater(r["b0_directional"]["126"]["groups"]["all"]["same_prefix"]["read_b0_toward_0_mV"][cmp.OLD]["minimum"],0.)
        self.assertEqual(r["b0_directional"]["96"]["groups"]["all"]["arms"][cmp.OLD]["register_565_expected"],23)
        self.assertEqual(r["b0_directional"]["96"]["groups"]["all"]["arms"][cmp.OLD]["original_exact_565_all"],0)
        self.assertEqual(r["b0_directional"]["31"]["groups"]["all"]["arms"][cmp.OLD]["register_565_missing"],1)
        for diag in r["decision_transfer"].values():
            self.assertEqual(diag["matching_resolved_b6_b1"],24)
        for i in ("0","11"):
            self.assertEqual(r["decision_transfer"][i]["target_code"],64)
            self.assertEqual(r["decision_transfer"][i]["exact_registers"][cmp.OLD],24)
        self.assertEqual((r["reference_span_scale"],r["control_reference_span_scale"]),(1.02,1.02))
        self.assertEqual(r["by_code"]["64"]["conversions"],48)
        for label,expected in (("trim_complete",12),("trim_partial",8)):
            summary=r["transfer_summary"][label]
            self.assertEqual(summary["lost_cases"],[])
            self.assertEqual(summary["gained_cases"],[])
            self.assertEqual(len(summary["masked_passes"]),expected)
            for arm in (cmp.OLD,cmp.NEW):
                self.assertEqual(summary["arms"][arm]["complete_families"],[])
                self.assertEqual(len(summary["arms"][arm]["passing_cases"]),4 if label=="trim_complete" else 3)
        for label in ("main_38","low_55","main_65","dac_67"):
            self.assertEqual(block["families_4_7"][label+"_lsb"]["paired"],48)
            self.assertEqual(block["families_0_3"][label+"_cm_mV"]["paired"],48)
        self.assertEqual(r["masked_reference"]["array"],"846395")
        for s in r["slots"]:
            for arm in (cmp.OLD,cmp.NEW):
                self.assertEqual(set(s["plate_path"][arm]),{f"{b}_{t}" for b in ("main","low") for t in (38,40,55,65,67)})
                v=s["decision_path"][arm]
                self.assertAlmostEqual(v["read_b0_p_mV"]-v["read_b0_n_mV"],v["read_b0_p_minus_n_mV"])
                self.assertAlmostEqual(max(v["read_b0_toward_0_mV"],v["read_b0_toward_1_mV"]),s["precharge"][arm]["b0"]["raw_margin_mV"])
        self.assertEqual(focus["96_b5"]["arms"][cmp.OLD]["registered_error_histogram"],{"-1":23,"-2":1})
        slot = next(z for z in r["slots"] if z["target_code"]==96 and z["arms"][cmp.NEW]["raw_bits_msb_to_lsb"][6] is None)
        new=slot["arms"][cmp.NEW]
        shift=list(new["raw_bits_msb_to_lsb"])
        shift[1],shift[6]=None,1
        with patch.dict(new,raw_bits_msb_to_lsb=shift):
            with patch.dict(slot,change=cmp.changes(slot)):
                key=list(cmp.slot_key(slot))
                updated=cmp.summarize([slot])
                self.assertEqual(updated["newly_unresolved"]["raw_b5"],[key])
                self.assertEqual(updated["newly_resolved"]["raw_b0"],[key])
                cut=cmp.b0_directional(r["slots"])["96"]["groups"]["all"]
                self.assertEqual((cut["eligible"],cut["excluded"]),(23,[key]))
                self.assertEqual(cmp.transfer_by_code(r["slots"])["4"]["matching_resolved_b6_b1"],23)
        self.assertIsNone(cmp.paired_margins([])["read_b0_toward_1_mV"][cmp.OLD])
        entry=r["slots"][0]["history_sample"][cmp.NEW]
        with patch.dict(entry, main_38_lsb=None, dac_67_lsb=999):
            z=cmp.history_spread(r["slots"])["overall"]
            self.assertEqual(z["main_38_lsb"]["missing"],[[0,0]])
            self.assertEqual(z["dac_67_lsb"]["absolute_regressions"],[[0,"plateau",0]])
            self.assertEqual(z["dac_67_lsb"]["wider"],1)
        with self.assertRaises(ValueError):
            cmp.history_spread(r["slots"][:-1])
        self.assertEqual(r["overall"]["transitions"]["register"],
                         {"within_one_to_within_one":286,"over_one_to_over_one":1,"unresolved_to_unresolved":1})
        self.assertEqual(r["overall"]["arms"][cmp.NEW]["dac_67ps_cm_mV"]["outside_limit"],0)
        self.assertEqual(len(r["fixed_control_cohorts"]["early_off_regressions_16"]["members"]),16)
        self.assertEqual(len(r["fixed_control_cohorts"]["persistent_42_96"]["members"]),24)
        fixed = r["fixed_control_cohorts"]
        self.assertEqual(fixed["zero_guard_85"]["paired"]["transitions"]["register"],{"within_one_to_within_one":24})
        for code,n,missing in ((127,0,4),(31,0,10),(96,0,7)):
            group = fixed[f"restore_{code}_b{n}"]
            self.assertEqual(group["paired"]["transitions"][f"raw_b{n}"],{"unresolved_to_unresolved":missing})
            self.assertEqual(len(group["members"]),missing)
        self.assertEqual(r["overall"]["arms"][cmp.NEW]["unresolved_bits_msb_to_lsb"],[0,0,0,0,0,0,21])
        self.assertFalse(any(r["overall"]["newly_unresolved"].values()))
        self.assertFalse(any(r["overall"]["newly_resolved"].values()))
        obs=r["slots"][0]["trial_original_b1_clock"]
        self.assertAlmostEqual(obs["release"]["time_s"]*1e12,499.5)
        self.assertAlmostEqual(obs["b0_compare"]["time_s"]*1e12,504.)
        self.assertAlmostEqual(obs["original_plus5"]["time_s"]*1e12,458.5)
        self.assertEqual(obs["original_rise"]["b1_gate"],"indeterminate")
        self.assertAlmostEqual(obs["original_rise"]["b1_minus_O_mV"],1000*(design.REF_HI-design.REF_LO))
        self.assertEqual(fixed["persistent_42"]["trial_b1_analog"]["original_rise"]["b1_O_side"],0)
        self.assertTrue(r["control_original_b1_analog_available"])
        self.assertIsNotNone(r["slots"][0]["control_original_b1_clock"])
        self.assertAlmostEqual(r["slots"][0]["trial_original_b1_clock"]["original_rise"]["time_s"]*1e12,453.5)
        self.assertEqual(r["new_wrong_from_within_one"],[])
        self.assertIsNone(r["full_112gs_adc_pass"])
        self.assertIsNone(r["stage_frontend_pass"])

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

    def test_bit_repair_and_regressions(self):
        def result(target,old,new,old_raw,new_raw):
            def arm(code,raw):
                return {"target_code":target,"registered_error":None if code is None else code-target,
                        "comparator_error":None,"raw_bits_msb_to_lsb":[None]*5+[raw,None]}
            return cmp.changes({"target_code":target,"arms":{cmp.OLD:arm(old,old_raw),cmp.NEW:arm(new,new_raw)}})
        self.assertEqual(result(85,87,86,1,1)["tolerance_repair"],"b0_only_tolerance_repair")
        fixed = result(42,40,42,0,1)
        self.assertEqual(fixed["tolerance_repair"],"b1_corrected_raw_and_registered")
        self.assertTrue(fixed["raw_and_registered_b1_both_wrong_to_correct"])
        self.assertEqual(result(42,40,42,0,None)["tolerance_repair"],"registered_b1_corrected_without_raw_confirmation")
        self.assertEqual(result(42,41,46,0,0)["transitions"]["register"],"within_one_to_over_one")
        self.assertEqual(result(42,41,None,0,None)["transitions"]["register"],"within_one_to_unresolved")


    def test_joint_repair_and_b0_only(self):
        def arm(error, bits):
            return dict(target_code=42,registered_error=error,comparator_error=None,raw_bits_msb_to_lsb=bits)
        a = arm(-2,[0,1,0,None,0,0,0])
        b = arm(0,[0,1,0,None,0,1,0])
        slot=dict(target_code=42,family=0,history="plateau",conversion=8,arms={cmp.OLD:a,cmp.NEW:b})
        for error,raw_b1,n,m in [(0,1,1,0),(1,1,1,0),(0,None,0,0),(0,0,0,0),(-2,0,0,0),(-1,0,0,1),(None,1,0,0)]:
            b["registered_error"]=error
            b["raw_bits_msb_to_lsb"][5]=raw_b1
            slot["change"]=cmp.changes(slot)
            self.assertEqual(len(cmp.repair_keys([slot])),n)
            self.assertEqual(len(cmp.b0_keys([slot])),m)
        a["registered_error"]=-9
        b["registered_error"]=0
        slot["change"]=cmp.changes(slot)
        self.assertFalse(cmp.repair_keys([slot]))

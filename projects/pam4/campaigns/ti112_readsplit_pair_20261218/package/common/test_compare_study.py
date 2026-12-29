"""Replay only the six native control cases in a synthetic trial receipt tree."""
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
        # The synthetic receipt tree only replays measurements from the legacy control.
        context = patch.object(design,"GAIN",design.COARSE_GAIN)
        context.start()
        cls.addClassCleanup(context.stop)
        parent = Path(tempfile.gettempdir()).resolve(strict=True)
        cls.root = parent/("pam4-pmos-"+uuid4().hex)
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
            # Bind the synthetic receipt to the native control evidence.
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
            # Replay the native observations at the same differential gain, including all unresolved bits.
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
        self.assertTrue(all(not g["passed"] for g in result["case_gates"]))
        self.assertEqual((result["control_array"], result["control_mode"]), (cmp.JOB,cmp.OLD))
        self.assertEqual((result["reference_array"],result["reference_mode"]), (cmp.JOB,cmp.OLD))
        self.assertEqual(result["reference_portable_sha256"],design.REFERENCE_PINS)
        self.assertEqual(len(result["by_family"]),2)
        self.assertEqual(len(result["by_history"]),3)
        self.assertEqual(result["execution_account"],cmp.ACCOUNT)
        self.assertEqual(result["trial_mode"],cmp.NEW)
        b0 = result["b0_diagnostic"]
        self.assertFalse(b0["applied_to_scores"])
        self.assertEqual((b0["reference_array"],b0["reference_mode"]),(cmp.JOB,cmp.OLD))
        self.assertEqual(b0["control_confounding"],True)
        self.assertEqual(set(b0["by_target"]),{"31","126","42","127","96"})
        for code,n in ((31,3),(126,10),(42,8),(127,2),(96,4)):
            focus = b0["by_target"][str(code)]
            self.assertEqual(focus["join_keys"],[[f,h,n] for f in range(2) for h in cmp.HISTORIES])
            self.assertEqual(focus["summary"]["conversions"],6)
        total = b0["overall"]
        self.assertEqual(total["prefix_different"],0)
        self.assertEqual(total["prefix_equal"]+total["prefix_unresolved"],72)
        self.assertEqual(total["prefix_unresolved"],26)
        for arm in cmp.ARMS:
            summary=total["arms"][arm]
            self.assertEqual(summary["raw_unresolved"],0 if cmp.OLD=="TGONLY" else 6)
            self.assertEqual(summary["raw_wrong"],34)
            self.assertEqual(summary["registered_wrong"],34 if cmp.OLD=="TGONLY" else 36)
            self.assertEqual(summary["registered_missing"],0 if cmp.OLD=="TGONLY" else 1)
            self.assertEqual(summary["code_profile"],result["overall"]["arms"][arm]["code_profile"])
        for s in result["slots"]:
            self.assertEqual((s["reference_array"],s["reference_mode"]),(cmp.JOB,cmp.OLD))
            self.assertEqual(s["control_master_V"],s["transfer"][cmp.OLD]["master_diff_V"])
            self.assertNotIn("reference_master_V",s)
            self.assertEqual(s["reference_portable_sha256"],design.REFERENCE_PINS[str(s["trial_case_index"])])
            r=s["b0"][cmp.NEW]
            self.assertEqual(r,s["b0"][cmp.OLD])
            self.assertEqual(r["raw_bit"],s["arms"][cmp.NEW]["raw_bits_msb_to_lsb"][-1])
            read=r["read"]
            p,n=read["q0p_V"],read["q0n_V"]
            self.assertAlmostEqual(read["positive_margin_V"],min(p-.72,.18-n))
            self.assertAlmostEqual(read["negative_margin_V"],min(n-.72,.18-p))
            self.assertEqual(read["best_margin_V"]<0,r["raw_bit"] is None)
            self.assertEqual(r["raw_wrong"] is None,r["raw_bit"] is None)
            self.assertAlmostEqual(read["time_s"]-r["compare"]["time_s"],48e-12,places=18)
            self.assertAlmostEqual(r["plus5"]["time_s"]-r["compare"]["time_s"],5e-12,places=18)
            for key in ("compare","plus5","read"):
                view=r[key]
                self.assertEqual(set(view["bracket_voltage_V"]),{"q0p","q0n"})
                self.assertLessEqual(view["trace_bracket_s"][0],view["time_s"])
                self.assertGreaterEqual(view["trace_bracket_s"][1],view["time_s"])
                for field in cmp.B0_FIELDS:
                    self.assertEqual(s["b0_contrast"][key][field],0.)
        diag = result["release_diagnostic"]
        self.assertFalse(diag["applied_to_scores"])
        self.assertEqual(diag["offsets_ps"],[37.5,38,38.25,38.5,38.75,39,39.5,40,41])
        for code,n in (("85",7),("42",8)):
            focus = diag["by_target"][code]
            self.assertEqual(focus["join_keys"],[[f,h,n] for f in range(2) for h in cmp.HISTORIES])
            self.assertEqual(focus["summary"]["arms"][cmp.NEW]["release"]["39.5"]["bus_lsb"]["available"],6)
        for key in cmp.RELEASE_KEYS:
            for field in cmp.RELEASE_FIELDS:
                calc = result["overall"]["contrasts"][cmp.CONTRAST]["release"][key][field]
                self.assertEqual((calc["available"],calc["missing"],calc["worst_abs"]),(72,0,0))
        self.assertEqual([s["control_slot"] for s in result["slots"]],
                         [[cmp.JOB,j,n] for j in range(6) for n in range(12)])
        for arm in cmp.ARMS:
            out=result["overall"]["arms"][arm]
            self.assertAlmostEqual(out["master_delta_vs_control_lsb"]["worst_abs"],0.)
            if cmp.OLD=="TGONLY":
                registered=(18,22,32,0,54)
                comparator=(16,20,10,26,30)
                unresolved=[4,0,0,12,4,10,0]
                early,low,main=9.976615964,56.388451850,57.463773647
            else:
                registered=(17,23,31,1,54)
                comparator=(14,19,7,32,26)
                unresolved=[5,0,0,14,3,6,6]
                early,low,main=16.665633701,36.072260100,36.771141629
            for key,counts in (("registered_error",registered),("comparator_error",comparator)):
                self.assertEqual(out["code_profile"][key],
                                 dict(zip(("exact","one_lsb","over_one","missing","nonzero"),counts,strict=True)))
            self.assertEqual(out["unresolved_bits_msb_to_lsb"],unresolved)
            for metric,peak in ((out["release"]["37.5"]["hold_minus_bus_lsb"],early),
                                (out["low"]["hold_cm_mV"],low),(out["main"]["hold_cm_mV"],main)):
                self.assertEqual((metric["available"],metric["missing"]),(72,0))
                self.assertAlmostEqual(metric["worst_abs"],peak,places=6)
            for key in ("hold_41_lsb","master_cm_mV","hold_41_cm_mV","hold_minus_bus_38_lsb",
                        "drift_41_to_55_lsb","readout_cm_mV","readout_565_secondary_diff_V"):
                self.assertEqual(out[key]["available"],72)
            gains=result["overall"]["raw_gain_fit"]
            self.assertFalse(gains["applied_to_scores"])
            for edge in cmp.EDGES:
                fit=gains["arms"][arm][edge]
                self.assertEqual(fit["drain_vs_input"]["available"],72)
                self.assertAlmostEqual(fit["handoff_vs_drain"]["slope"],.7893458881845794,places=6)
            fits = ([(.092349222,.024139887,.402090473),(.077031935,.077908003,.413833373)]
                    if cmp.OLD=="TGONLY" else
                    [(.068126935,.077359512,.387017835),(.058080276,.130659971,.371190281)])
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
                self.assertAlmostEqual(trained["slope"],slope,places=7)
                proj=result["plateau_projection"][f]["arms"][arm]["alternate"]["65"]
                self.assertEqual(proj["slope"],trained["slope"])
                self.assertEqual(proj["summary"]["available"],12)
                self.assertFalse(result["plateau_projection"][f]["applied_to_scores"])
        for f in range(2):
            for history in cmp.HISTORIES:
                data=result["by_family_history"][str(f)][history]["late_feedthrough"]
                self.assertFalse(data["applied_to_scores"])
                for arm in cmp.ARMS:
                    view=data["arms"][arm]
                    paths=[s["transfer"][arm] for s in result["slots"]
                           if s["family"]==f and s["history"]==history]
                    x=[p["main"]["bus_lsb"]-p["low"]["bus_lsb"] for p in paths]
                    y=[p["main"]["live_hold_lsb"]-p["low"]["live_hold_lsb"] for p in paths]
                    self.assertEqual((view["n"],view["available"],view["missing"]),(12,12,0))
                    self.assertTrue(view["through_origin"])
                    self.assertAlmostEqual(view["hold_change_lsb"]["worst_abs"],max(map(abs,y)))
                    self.assertAlmostEqual(view["slope"],sum(a*b for a,b in zip(x,y))/sum(a*a for a in x))
        cohort=result["overall"]["large_bus_step"]
        self.assertEqual((cohort["selected"],cohort["paired"]),(36,36))
        self.assertEqual(cohort["missing"],[])
        self.assertTrue(all(g["large_bus_step"]["selected"]==18 for g in result["by_family"].values()))
        self.assertEqual(result["by_history"]["plateau"]["large_bus_step"]["selected"],0)
        for s in result["slots"]:
            self.assertEqual(s["join_key"],list(cmp.slot_key(s)))
            diffs=s["contrasts"][cmp.CONTRAST]
            self.assertEqual(diffs["change_38_25_to_39_5"]["hold_lsb"],0.)
            for first,second in cmp.SHIFT_PAIRS:
                self.assertEqual(float(second)-float(first),1.5)
                actual=diffs["shifted_release"][first+"_to_"+second]
                for field in cmp.RELEASE_FIELDS:
                    self.assertEqual(actual[field],s["transfer"][cmp.NEW]["release"][second][field]
                                     -s["transfer"][cmp.OLD]["release"][first][field])
            for arm in cmp.ARMS:
                p=s["transfer"][arm]
                self.assertEqual(tuple(p["release"]),cmp.RELEASE_KEYS)
                self.assertAlmostEqual(p["release"]["38"]["bus_lsb"],p["bus_lsb"],places=5)
                self.assertAlmostEqual(p["release"]["41"]["hold_lsb"],p["hold_41_lsb"],places=5)
                if s["history"]=="alternate" and s["family"]==0 and s["target_code"] in (85,42):
                    sign=-1 if s["target_code"]==85 else 1
                    self.assertLess(abs(p["release"]["38.25"]["bus_lsb"]),.2)
                    self.assertGreater(sign*p["release"]["39.5"]["bus_lsb"],1.4)
                self.assertAlmostEqual(p["drain_change_lsb"],p["drain_41_lsb"]-p["drain_38_lsb"])
                self.assertAlmostEqual(p["hold_41_time_s"]-p["master_time_s"],3e-12,places=17)
                self.assertAlmostEqual(p["hold_65_minus_55_lsb"],p["main"]["live_hold_lsb"]-p["low"]["live_hold_lsb"])
                self.assertAlmostEqual(p["drain_65_minus_55_lsb"],p["main"]["cml_output_lsb"]-p["low"]["cml_output_lsb"])
                self.assertAlmostEqual(p["handoff_65_minus_55_lsb"],p["main"]["handoff_lsb"]-p["low"]["handoff_lsb"])
                self.assertAlmostEqual(p["drift_41_to_55_lsb"],p["low"]["live_hold_lsb"]-p["hold_41_lsb"])
                self.assertEqual(p["registered_code"],s["arms"][arm]["edges"]["main"]["registered_code"])
                for edge in cmp.EDGES:
                    live=p[edge]
                    self.assertAlmostEqual(live["drain_minus_hold_lsb"]+live["handoff_minus_drain_lsb"],
                                           live["handoff_minus_hold_lsb"])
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
            cmp.make_slot(0,"plateau",0,s["arms"],s["transfer"],s["control_master_V"]+.001)
        with patch.dict(s["arms"][cmp.NEW],target_code=11), self.assertRaisesRegex(ValueError,"Unmatched"):
            cmp.make_slot(0,"plateau",0,s["arms"],s["transfer"],s["control_master_V"])

    def test_late_feedthrough_signed_complete_pairs(self):
        def run(points):
            slots=[dict(transfer={a:dict(bus_65_minus_55_lsb=x,hold_65_minus_55_lsb=y)
                                  for a in cmp.ARMS}) for x,y in points]
            return cmp.late_feedthrough(slots)["arms"][cmp.NEW]
        full=run([(1.,2.),(-2.,3.)])
        self.assertAlmostEqual(full["slope"],-.8)
        self.assertAlmostEqual(full["peak_abs_residual_lsb"],2.8)
        self.assertEqual(full["hold_change_lsb"]["worst_abs"],3.)
        self.assertIsNone(run([(0.,1.)])["slope"])
        for point in [(None,1.),(1.,None)]:
            partial=run([(1.,-2.),point])
            self.assertEqual((partial["n"],partial["available"],partial["missing"]),(2,1,1))
            self.assertIsNone(partial["slope"])

    def test_gain_missing_drain_keeps_input_to_handoff(self):
        slots = [dict(target_diff_V=cmp.LSB, transfer={arm:{edge:dict(cml_input_lsb=1.,cml_output_lsb=y,handoff_lsb=3.)
                  for edge in cmp.EDGES} for arm in cmp.ARMS}) for y in (2.,None)]
        fits = cmp.raw_gain_fit(slots)["arms"][cmp.NEW]["main"]
        self.assertIsNone(fits["drain_vs_input"]["slope"])
        self.assertIsNone(fits["handoff_vs_drain"]["slope"])
        self.assertEqual(fits["handoff_vs_input"]["slope"],2.)

    def test_b0_prefix_and_margin(self):
        point=dict(voltage_V=dict(q0p=.73,q0n=.21,sensep=.001,sensen=.002),time_s=552e-12,
                   trace_bracket_s=[552e-12,552e-12],bracket_voltage_V=dict(q0p=[.73]*2,q0n=[.21]*2),
                   x_minus_y_V=.003)
        view=cmp.b0_sample(point,1)
        self.assertAlmostEqual(view["target_margin_V"],-.03)
        self.assertAlmostEqual(view["sense_diff_V"],-.001)
        self.assertIsNone(view["qdecode_diff_V"])
        old=dict(prefix_b6_to_b1=[1]*6,raw_bit=1,registered_bit=1,compare=view,plus5=view,read=view)
        new=dict(old,prefix_b6_to_b1=[0]*6,raw_bit=None)
        changed=cmp.b0_contrast({cmp.OLD:old,cmp.NEW:new})
        self.assertFalse(changed["prefix_equivalent"])
        self.assertIsNone(changed["raw_bit_change"])
        old["prefix_b6_to_b1"]=new["prefix_b6_to_b1"]=[None]*6
        self.assertIsNone(cmp.b0_contrast({cmp.OLD:old,cmp.NEW:new})["prefix_equivalent"])

    def test_shifted_and_same_time_differences(self):
        paths = {a:dict(release={k:dict.fromkeys(cmp.RELEASE_FIELDS,0.) for k in cmp.RELEASE_KEYS})
                 for a in cmp.ARMS}
        paths[cmp.OLD]["release"]["38"]["bus_lsb"]=-2.
        paths[cmp.OLD]["release"]["38.25"]["bus_lsb"]=-3.
        paths[cmp.NEW]["release"]["39.5"]["bus_lsb"]=-2.
        paths[cmp.NEW]["release"]["38.25"]["hold_lsb"]=1.
        c=cmp.release_contrast(paths)
        self.assertEqual(c["release"]["38.25"]["bus_lsb"],3.)
        self.assertEqual(c["release"]["39.5"]["bus_lsb"],-2.)
        self.assertEqual(c["shifted_release"]["38_to_39.5"]["bus_lsb"],0.)
        self.assertEqual(c["change_38_25_to_39_5"]["bus_lsb"],-5.)
        self.assertEqual(c["change_38_25_to_39_5"]["hold_lsb"],-1.)

    def test_release_guards(self):
        native=cmp.early_reader().reader().native_reader()
        row=native.read(self.root/"case-0"/"measurements.json")["rows"][0]
        facts=native.read(self.root/"case-0"/"case.json")
        path=Path(os.environ.get("PAM4_TG_COMPARISON", self.control.with_name("paired_comparison.json")))
        sample=native.pinned(path,cmp.PAIR)["slots"][0]["arms"][cmp.OLD]
        points=row["release_witness"]["points"]
        for key in ("38.25","39.5"):
            point=points[key]
            with patch.dict(point,time_s=point["time_s"]+1e-12), self.assertRaisesRegex(ValueError,"Misaligned"):
                cmp.release_trace(row,sample)
            with patch.dict(point["nodes"]["bus"],target_error_lsb=12.), self.assertRaisesRegex(ValueError,"transfer"):
                cmp.release_trace(row,sample)
            raw=point["bracket_voltage"]
            with patch.dict(raw,ti_busp=[v+.001 for v in raw["ti_busp"]]), self.assertRaisesRegex(ValueError,"Release"):
                cmp.release_witness.verify([row],facts["wave"],facts["settings"])
        with patch.dict(points):
            del points["38.25"]
            with self.assertRaisesRegex(ValueError,"Unmatched"):
                cmp.release_trace(row,sample)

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

    def test_topology_and_gain_guards(self):
        native=cmp.early_reader().reader().native_reader()
        base=native.pinned(self.control,cmp.CONTROL)["cases"][0]["design"]
        spec=self.report["cases"][0]["design"]
        cmp.check_topology(base,spec)
        for config,key in ((base,"active_bank_clocked_tg_units"),(base,"active_bank_replica_units"),
                           (spec,"active_bank_clocked_tg_units"),(spec,"active_bank_replica_units"),
                           (spec,"active_bank_clocked_pmos_units"),(spec,"active_bank_parked_nmos_units"),(spec,"hold_dummy_nmos_width_nm"),(spec,"hold_dummy_nmos_units"),(spec,"active_bank_pmos_replica_units"),
                           (spec,"buffer_differential_gain")):
            with self.subTest(key=key,mode=config["study_mode"]),patch.dict(config,{key:1-config[key]}):
                with self.assertRaisesRegex(ValueError,"topology or gain"):
                    cmp.check_topology(base,spec)

    def test_original_gate_is_a_result(self):
        native=cmp.early_reader().reader().native_reader()
        control=native.pinned(self.control,cmp.CONTROL)
        c=control["cases"][0]
        self.assertFalse(c["stage_case_pass"])
        slots=cmp.early_reader().reader().measured_slots(self.control,c,control,False,native.native_analyzer())
        cmp.check_counts(c,slots)
        with patch.dict(c["slice_gate"]["checks"],wrong_code_limit=not c["slice_gate"]["checks"]["wrong_code_limit"]), self.assertRaisesRegex(ValueError,"SAR gates"):
            cmp.check_counts(c,slots)

    def test_witness_and_cm_guards(self):
        native=cmp.early_reader().reader().native_reader()
        row=native.read(self.root/"case-0"/"measurements.json")["rows"][0]
        reference=row["primary_hold_at_master"]["diff_V"]
        path=Path(os.environ.get("PAM4_TG_COMPARISON", self.control.with_name("paired_comparison.json")))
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

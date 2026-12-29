"""Admission, measured control clocks, midpoint evidence and native-coupling regressions."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import isolation_summary as summary
import study_case as case
import study_design as design
import study_run as run
import submit_study as queue
from test_study_design import rail_tables, sample


class TemporaryRoot(unittest.TestCase):
    def setUp(self):
        self.home=Path(tempfile.gettempdir()).resolve()/("primaryiso-test-"+uuid4().hex)
        self.home.mkdir()
        self.addCleanup(shutil.rmtree,self.home)


class Admission(TemporaryRoot):
    def setUp(self):
        super().setUp()
        self.assertEqual(queue.HERE.name,queue.PACKAGE)
        self.assertEqual(queue.PACKAGE.lower()+".",queue.PREFIX)
        self.root=self.home/"ecen720_28nm"/"runs"/(queue.PREFIX+"abc")
        self.pkg=self.home/queue.PACKAGE
        self.guard=self.home/"ECEN721"/queue.provider.GUARD
        for folder in (self.pkg,self.root,self.guard):
            folder.mkdir(parents=True)
        self.enterContext(patch.object(queue,"HERE",self.pkg))
        self.enterContext(patch.object(queue,"provider_path",self.pkg.parent/"scheduler"))
        self.enterContext(patch.object(queue.io,"local_identity",return_value=("tester",self.home)))
        self.proof=self.enterContext(patch.object(queue.provider,"second_account",return_value="native-test-proof"))
        self.pins={str(i):sha256(str(i).encode()).hexdigest() for i in range(72)}
        auth=self.pkg/"AUTHORIZATION.json"
        queue.io.atomic(auth,dict(stage="B",execution_account="second",portable_sha256=self.pins))
        auth_sha=queue.io.sha(auth)
        manifest=self.pkg/"SHA256SUMS.txt"
        manifest.write_text(auth_sha+"  AUTHORIZATION.json\n",encoding="ascii")
        self.approval=dict(schema="test",approved=True,root=str(self.root),cases=72,stage="B",
                           **queue.account_fields("tester",self.home),max_concurrent_cpus=6,
                           manifest_sha256=queue.io.sha(manifest),authorization_sha256=auth_sha,portable_sha256=self.pins)
        queue.io.atomic(self.root/"approval.json",self.approval)
        self.rows=""
        self.ack="888888;cluster\n"
        self.log=[]
        self.core=Mock()

    def fake_command(self,argv,**kwargs):
        self.log.append(argv)
        if argv[0]=="squeue":
            return SimpleNamespace(returncode=0,stdout=self.rows.encode(),stderr=b"")
        self.assertEqual(argv[0],"sbatch")
        self.assertEqual(kwargs["env"]["PAM4_STUDY_ROOT"],str(self.root))
        self.assertEqual(queue.io.read(self.guard/queue.REGISTRY)["state"],"submitting")
        return SimpleNamespace(returncode=0,stdout=self.ack.encode(),stderr=b"")

    def submit(self,limit=6):
        return queue.Submitter(self.core,self.root,self.fake_command).submit(limit)

    def test_independent_slurm_array_and_idempotent_native_receipt(self):
        self.rows="777|other-project|RUNNING|12|tester\n"
        result=self.submit()
        self.assertEqual((result["job_id"],result["array"],result["dependency"]),("888888","0-71%6",None))
        self.core.verify_approval.assert_called_once_with(self.root,deep=True)
        self.proof.assert_called_with("tester",self.home)
        argv=self.log[-1]
        for arg in ("--cpus-per-task=1","--ntasks=1","--array=0-71%6","--time=02:00:00","--mem=8G",
                    "--qos=olympus-academic","--nodes=1","--job-name=pam4-ti112-primary-iso-acct2"):
            self.assertIn(arg,argv)
        self.assertFalse(any(a.startswith("--dependency") for a in argv))
        self.assertEqual(argv[-1],str(self.pkg/"study.sbatch"))
        ticket=queue.checked_receipt(self.root)
        self.assertEqual(ticket["execution_account"],"second")
        self.assertIsNone(ticket["predecessor_root"])
        (self.root/"submission.json").unlink()
        self.assertEqual(self.submit()["status"],"already_accepted")
        self.assertEqual((self.guard/queue.REGISTRY).read_bytes(),(self.root/"submission.json").read_bytes())
        self.assertEqual([x[0] for x in self.log],["squeue","sbatch"])

    def test_pam4_queue_conflict_ambiguity_and_receipt_binding(self):
        self.rows="800_3|pam4-ti112-old|PENDING|1|tester\n"
        self.assertEqual(self.submit()["status"],"deferred_existing_project")
        self.assertFalse((self.guard/queue.REGISTRY).exists())
        self.rows=""
        self.ack="unconfirmed\n"
        with self.assertRaises(ValueError):
            self.submit()
        with self.assertRaises(ValueError):
            self.submit()
        self.assertEqual(sum(x[0]=="sbatch" for x in self.log),1)

    def test_wrong_account_root_or_input_or_resource_cap(self):
        for invalid in (0,7,True):
            with self.assertRaises(ValueError):
                self.submit(invalid)
        badroot=self.home/(queue.PREFIX+"wrong-location")
        badroot.mkdir()
        with self.assertRaises(ValueError):
            queue.validate_root(badroot,self.home)
        with self.assertRaises(ValueError):
            queue.parent_binding(self.root,self.home,self.guard,{})
        for wrong in (dict(execution_account="first"),dict(approved=False),dict(portable_sha256={"0":"f"*64})):
            queue.io.atomic(self.root/"approval.json",dict(self.approval,**wrong))
            with self.assertRaises(ValueError):
                self.submit()
        self.assertEqual(self.log,[])


class TraceAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data,m=design.build(6)
        cls.settings=m["diagnostic"]
        cls.wave=m["wave"]
        cls.rails=rail_tables(data)

    def example(self):
        step=self.wave["strobe_s"]
        times=[i*step for i in range(321)]
        s=self.settings
        traces={"time":times,s["clamp_ref_node"]:[0.757]*len(times)}
        for node in [s["master_clock_node"],*s["clamp_clock_pair"]]:
            traces[node]=[sample(self.rails[node],t) for t in times]
        row=dict(target_diff_V=0.0004,intended_edges_s=[38e-12,55e-12,65e-12],measured_edges_s=[38e-12,55.1e-12,65e-12])
        return row,traces

    def test_measured_clamp_crossings_and_bad_clock_controls(self):
        s=self.settings
        clock,bar=s["clamp_clock_pair"]
        row,values=self.example()
        case.capture_clamp([row],values,self.wave,s)
        obs=row["clamp_observation"]
        self.assertTrue(obs["commanded_enabled"])
        self.assertAlmostEqual(obs["rise_s"]*1e12,41.,places=6)
        self.assertAlmostEqual(obs["fall_s"]*1e12,70.7142857,places=5)
        self.assertEqual(obs["master_and_clamp_high_s"],0.)
        self.assertEqual(obs["aperture_V"]["main"][s["clamp_ref_node"]],0.757)
        for bad in ("overlap","missing_bar","stuck_low","shift","small_swing"):
            v=deepcopy(values)
            if bad=="overlap":
                v[s["master_clock_node"]]=[0.90]*len(v["time"])
            elif bad=="missing_bar":
                v[bar]=[0.0]*len(v["time"])
            elif bad=="stuck_low":
                v[clock]=[0.0]*len(v["time"])
                v[bar]=[0.9]*len(v["time"])
            elif bad=="small_swing":
                v[clock]=[x/3+0.3 for x in v[clock]]
                v[bar]=[0.9-x for x in v[clock]]
            else:
                v[clock]=[sample(self.rails[clock],t-1e-12) for t in v["time"]]
                v[bar]=[0.9-x for x in v[clock]]
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                case.capture_clamp([deepcopy(row)],v,self.wave,s)

    def test_midpoint_sample_replay_and_tamper(self):
        s,w=self.settings,self.wave
        row,values=self.example()
        case.capture_clamp([row],values,w,s)
        pairs=case.node_pairs(s)
        row["sample_path"]={}
        for edge,at in zip(case.EDGES,row["measured_edges_s"]):
            samples={key:{"positive_V":[0.70,0.72],"negative_V":[0.69,0.69]} for key in pairs}
            samples["primary_mid"]={"positive_V":[0.77,0.79],"negative_V":[0.74,0.74]}
            half=w["strobe_s"]/2
            obs=case.sample_record(at,[at-half,at+half],samples,w,s,row["target_diff_V"])
            row["sample_path"][edge]=obs
            self.assertAlmostEqual(obs["nodes"]["primary_mid"]["diff_V"],0.04)
            row["primary_hold_at_"+edge]=obs["nodes"]["hold"]
            if edge!="master":
                row["handoff_at_"+edge]=obs["nodes"]["handoff"]
        facts=dict(settings=s,wave=w)
        case.verify_sample_path([row],facts)
        for key in ("midpoint","clock"):
            bad=deepcopy(row)
            if key=="midpoint":
                bad["sample_path"]["low"]["nodes"]["primary_mid"]["diff_V"]+=0.003
            else:
                bad["clamp_observation"]["rise_s"]+=2e-12
            with self.assertRaises(ValueError):
                case.verify_sample_path([bad],facts)


class SummaryTests(TemporaryRoot):
    def test_matched_signed_motion_and_missing_edges(self):
        def row(hold,bus):
            return dict(bus_at_low={"target_error_lsb":10}, bus_at_main={"target_error_lsb":10+bus},
                        primary_hold_at_low={"target_error_lsb":3},primary_hold_at_main={"target_error_lsb":3+hold},
                        primary_hold_at_master={"target_error_lsb":1},handoff_at_low=None,handoff_at_main=None,
                        sample_path={e:dict(nodes=dict(primary_mid=None)) for e in case.EDGES})
        comparisons=[]
        native={}
        trials=[]
        for i in range(72):
            spec=design.case_spec(i)
            j,h,mode=spec["control_case_index"],spec["stimulus"],spec["study_mode"]
            if j not in native:
                native[j]=dict(case_index=j,rows=[row(-12,60) for _ in range(12)])
            trial=[]
            for k in range(12):
                v=row(-6,60 if k>0 else 0.1)
                v["clamp_observation"]=dict(commanded_enabled=mode=="CLAMP_ON")
                trial.append(v)
            trials.append(dict(case_index=i, rows=trial))
            comparisons.append(dict(case=i,control=j,mode=mode,history=h))
        t,c=self.home/"trial.json",self.home/"control.json"
        t.write_text(json.dumps(dict(cases=trials)))
        c.write_text(json.dumps(dict(cases=list(native.values()))))
        paired=dict(cases=comparisons,array_id="999000",native_report_sha256="q",groups={},
                    passing_hardware_groups=[],stage_frontend_pass=False)
        with patch.object(summary.comparison,"compare",return_value=paired):
            result=summary.summarize(t,c,"p")
        self.assertEqual(len(result["groups"]),8)
        self.assertIsNone(result["full_112gs_adc_pass"])
        for g in result["groups"].values():
            self.assertEqual(g["native_large_bus_slots"],36)
            for mode in design.MODES:
                self.assertEqual(g["signed_median_hold_motion_over_bus_motion"][mode],-.1)
                self.assertEqual(g["ratios_measured"][mode],33)
            self.assertEqual(g["signed_median_hold_motion_over_bus_motion"]["native"],-.2)
        missing=row(2,60)
        missing["primary_hold_at_low"]=None
        self.assertIsNone(summary.movement(missing))

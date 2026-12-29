"""Synthetic fixtures. Only read the original pair's two pinned arithmetic modules."""
from pathlib import Path
from uuid import uuid4
from hashlib import sha256
import json,sys,unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
import join_local as jl

def store(folder,op,obj):
    path=folder/(op+".json")
    buf=json.dumps(obj,sort_keys=True,allow_nan=False).encode()
    path.write_bytes(buf)
    (folder/(op+".json.sha256")).write_text(sha256(buf).hexdigest()+"  "+path.name+"\n",encoding="ascii")

def fixture(job,root,js):
    cfg=jl.PINS[job]
    folder=root/(cfg["package"]+"_RESULTS")/("witness_"+job)
    folder.mkdir(parents=True)
    arm=cfg["mode"]
    mult=int(arm=="TAPSHIFT")
    def make_case(i):
        slots=[]
        for j,t in enumerate(js.TARGET):
            q=(js.PREVIOUS[i%3][j]-t)/64
            v={"hold38_lsb":i/8+q*mult}
            for ps in (55,65):
                v[f"handoff{ps}_lsb"]=(j-6)/5+mult*(q*(1 if i!=5 else 0.4)+0.012)
                v[f"hold{ps}_lsb"]=i/16+q*mult*ps/70
                v[f"cml_output{ps}_lsb"]=j/20
                v[f"handoff{ps}_cm_mV"]=j/3
            slots.append(dict(conversion=j,target=t,values=v,bits_msb_to_lsb=[0]*6+[None],first_unresolved=0))
        return dict(index=i,hold_fF=2.5 if i<3 else 5,stimulus=("plateau","alternate","multilevel")[i%3],
                    exceptions=[],provisional_only=i==2,original_case_pass=None if i==2 else False,
                    bank4_rise=96,slots=slots,counts={},portable_sha256=cfg["portable"][str(i)])
    cases=list(map(make_case,range(6)))
    core=dict(array=job,arm=arm,diagnostic_only=True,official_recovery=False,stage_frontend_pass=None,
              full_112gs_adc_pass=None,receipts=cfg["receipts"],manifest_sha256=cfg["manifest"],original_status="blocked")
    store(folder,"completed",dict(core,operation="completed",cases=[cases[i] for i in jl.GOOD]))
    events=[]
    for i,j in ((0,153),(2,4725)):
        t=j*2.5e-13
        x=t+4e-18
        ev=dict(conversion=i,target=js.TARGET[i],grid_index=j,nominal_s=t,actual_s=x,
                offset_as=(x-t)*1e18,neighbors_s=[(j-1)*2.5e-13,(j+1)*2.5e-13])
        events.append(ev)
    cases[2]["exceptions"]=events
    audit=dict(per_slot_replay=True,original_rejection="Release witness: multiple off-grid events",
               axis_samples=27404,release_points=108,release_events=events,unique_release_indices=2)
    e=dict(core,operation="events",case_index=2,audit=audit,portable_sha256=cfg["portable"]["2"])
    store(folder,"events",e)
    store(folder,"provisional",dict(e,operation="provisional",provisional_only=cases[2]))
    ref=dict(trial_array=job,mode=arm,bridge_connection="cross",bridge_fF=4.4,
             matched_slots_per_reference=72,matched_apertures=144,original_case_pass=[False]*6,
             stage_frontend_pass=None,full_112gs_adc_pass=None,
             cases=[dict(case_index=c["index"],hold_fF=c["hold_fF"],stimulus=c["stimulus"],
                slots=[dict(conversion=s["conversion"],target_code=s["target"],trial=dict(values=s["values"]))
                       for s in c["slots"]]) for c in cases])
    return folder,ref

class JoinTests(unittest.TestCase):
    def setUp(self):
        self.out=jl.HERE.parent/("test_witness_"+uuid4().hex)
        self.out.mkdir()
        self.addCleanup(self.clean)
        self.init_records()

    def clean(self):
        for name in jl.JOBS:
            d=self.out/(jl.PINS[name]["package"]+"_RESULTS")/("witness_"+name)
            for stem in ("completed","events","provisional"):
                for suffix in (".json",".json.sha256"):
                    (d/(stem+suffix)).unlink(missing_ok=True)
            if d.is_dir(): d.rmdir()
            if d.parent.is_dir(): d.parent.rmdir()
        self.out.rmdir()

    def init_records(self):
        self.js=jl.formulas(jl.HERE.parent)
        (self.a,self.x),(self.b,self.y)=[fixture(job,self.out,self.js) for job in jl.JOBS]
    def calc(self,extra=True):
        with patch.object(jl,"formulas",return_value=self.js):
            return jl.run(self.out,extra)
    def test_exact(self):
        ref=self.js.compare(self.x,self.y)
        r=self.calc()
        c,p=r["completed_only"],r["provisional_only"]
        self.assertEqual(c["stable_plateau"],ref["stable_plateau"])
        self.assertEqual(c["matched_of_six"],4)
        self.assertEqual(c["matched_of_six"]+p["matched_of_two"],ref["matched_response_count"])
        self.assertEqual(c["dynamic_rms_5fF"],ref["dynamic_rms_by_load"]["5"])
        self.assertEqual(p["dynamic_rms_2p5fF"],ref["dynamic_rms_by_load"]["2.5"])
        self.assertIsNone(c["dynamic_rms_2p5fF"])
        self.assertIsNone(p["case_checks"][0]["2"]["original_case_pass"])
        for row in c["rows"]+p["rows"]:
            orig=ref["rows"][row["case"]*2+int(row["ps"]==65)]
            self.assertEqual({k:row[k] for k in orig},orig)
    def test_guard(self):
        for kind in ("receipts","arm","case","slot","status","provisional"):
            op="provisional" if kind=="provisional" else "completed"
            path=self.a/(op+".json")
            old=json.loads(path.read_bytes())
            d=json.loads(path.read_bytes())
            if kind=="receipts": d["receipts"]={}
            if kind=="arm": d["arm"]="TAPSHIFT"
            if kind=="case": d["cases"].reverse()
            if kind=="slot": d["cases"][1]["slots"][0]["target"]=65
            if kind=="status": d["original_status"]="complete"
            if kind=="provisional": d["provisional_only"]["original_case_pass"]=False
            store(self.a,op,d)
            with self.assertRaises(ValueError): self.calc()
            store(self.a,op,old)
    def test_isolated_and_pinned(self):
        d=self.calc()["completed_only"]
        (self.b/"events.json").write_bytes(b"changed")
        self.assertEqual(self.calc(False)["completed_only"],d)
        with self.assertRaises(ValueError): self.calc()
        (self.a/"completed.json").write_bytes(b"changed")
        with self.assertRaises(ValueError): self.calc(False)
    def test_mismatch_events(self):
        data=json.loads((self.b/"events.json").read_bytes())
        data["audit"]["axis_samples"]=27403
        store(self.b,"events",data)
        with self.assertRaises(ValueError): self.calc()
if __name__=="__main__":
    unittest.main(verbosity=2)

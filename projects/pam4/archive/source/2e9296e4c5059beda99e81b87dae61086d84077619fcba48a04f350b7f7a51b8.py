"""Exercise submission with a synthetic account controller and a sealed predecessor."""
from hashlib import sha256
from pathlib import Path
import tempfile
import shutil
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

import submit_study as queue


class InteractionSubmission(unittest.TestCase):
    def setUp(self):
        self.assertEqual(queue.PACKAGE, Path(queue.__file__).resolve().parent.name)
        self.assertEqual(queue.PREFIX, queue.PACKAGE.lower()+".")
        self.home = Path(tempfile.gettempdir()).resolve()/("ti112-neutralization-"+uuid4().hex)
        self.home.mkdir()
        self.addCleanup(shutil.rmtree,self.home)
        runs = self.home/"ecen720_28nm"/"runs"
        self.package = self.home/queue.PACKAGE
        self.root = runs/(queue.PREFIX+"test")
        self.previous = runs/queue.PARENT_ROOT
        self.guard = self.home/"ECEN721"/queue.provider.GUARD
        gain_pkg = runs/queue.PARENT_PACKAGE
        for folder in (self.package,self.root,self.previous,self.guard,gain_pkg):
            folder.mkdir(parents=True)
        self.identity = dict(execution_account=queue.ACCOUNT,first_account_fingerprint="synthetic",
                             first_account_admission_sha256="test")
        for name,path in (("PARENT_SEAL",gain_pkg/"SHA256SUMS.txt"),("PARENT_APPROVAL",self.previous/"approval.json"),
                          ):
            path.write_bytes(name.encode("ascii"))
            self.enterContext(patch.object(queue,name,queue.io.sha(path)))
        (gain_pkg/"study.sbatch").write_text("test", encoding="ascii")
        self.enterContext(patch.dict("os.environ", PAM4_PAIR_PARENT_PACKAGE=str(gain_pkg)))
        pins = {str(i):sha256(str(i).encode()).hexdigest() for i in range(queue.CASES)}
        queue.io.atomic(self.package/"AUTHORIZATION.json",dict(stage=queue.STAGE, execution_account=queue.ACCOUNT,
                        portable_sha256=pins, predecessor_manifest_sha256=queue.PARENT_SEAL))
        auth_sha = queue.io.sha(self.package/"AUTHORIZATION.json")
        (self.package/"SHA256SUMS.txt").write_bytes((auth_sha+"  AUTHORIZATION.json\n").encode("ascii"))
        queue.io.atomic(self.root/"approval.json",dict(approved=True, max_concurrent_cpus=6, stage=queue.STAGE,
                        root=str(self.root), cases=queue.CASES, **self.identity, authorization_sha256=auth_sha,
                        manifest_sha256=queue.io.sha(self.package/"SHA256SUMS.txt"), portable_sha256=pins))
        gain_ticket = dict(job_id=queue.PARENT_JOB,state="accepted",array="0-71%6",execution_account=queue.ACCOUNT,
                            root=str(self.previous),stage="B",parent_array_id="809483",argv=[str(gain_pkg/"study.sbatch")],
                            dependency="afterok:809483",approval_sha256=queue.PARENT_APPROVAL,
                            manifest_sha256=queue.PARENT_SEAL)
        self.gain_ticket = self.previous/"submission.json"
        queue.io.atomic(self.gain_ticket,gain_ticket)
        (self.guard/queue.PARENT_REGISTRY).write_bytes(self.gain_ticket.read_bytes())
        self.enterContext(patch.object(queue,"PARENT_TICKET",queue.io.sha(self.gain_ticket)))
        self.enterContext(patch.object(queue,"HERE",self.package))
        self.enterContext(patch.object(queue.io,"local_identity",return_value=("tester",self.home)))
        self.enterContext(patch.object(queue,"account_fields",return_value=self.identity))
        self.commands = []
        self.rows = "809675_71|"+queue.PARENT_NAME+"|RUNNING|1|tester\n"
        self.control = (1,"","slurm_load_jobs error: Invalid job id specified\n")
        self.accounted = "".join("809675_%d|COMPLETED|0:0\n"%i for i in range(72))
        self.ack = "811111;olympus\n"
        self.registry = self.guard/queue.REGISTRY
        self.mirror = self.root/"submission.json"
        self.core = SimpleNamespace(verify_approval=lambda root, deep: self.assertTrue(deep))

    def command(self,argv,**kwargs):
        self.commands.append(argv)
        result = {"squeue":(0,self.rows,""), "scontrol":self.control, "sacct":(0,self.accounted,""),
                  "sbatch":(0,self.ack,"")}[argv[0]]
        if argv[0] == "sbatch":
            self.assertEqual(queue.io.read(self.registry)["state"],"submitting")
            self.assertEqual(kwargs["env"]["PAM4_STUDY_ROOT"],str(self.root))
            self.assertEqual(kwargs["env"]["PAM4_STUDY_PACKAGE"],str(self.package))
        code,out,err = result
        return SimpleNamespace(returncode=code,stdout=out.encode(),stderr=err.encode())

    def submit(self,throttle=6):
        return queue.Submitter(self.core,self.root,self.command,predecessor_root=self.previous).submit(throttle)

    def test_live_gain_and_other_project_use_dependencies_and_bound_resources(self):
        self.rows += queue.GRANDPARENT_JOB+"_0|"+queue.GRANDPARENT_NAME+"|RUNNING|1|tester\n"
        self.rows += "1121|other-project|RUNNING|12|tester\n"
        self.assertEqual(self.submit()["job_id"],"811111")
        for flag in ("--array=0-71%6","--dependency=afterok:809675","--kill-on-invalid-dep=yes","--nodes=1",
                     "--ntasks=1","--cpus-per-task=1","--mem=8G","--time=02:00:00","--qos=olympus-academic"):
            self.assertIn(flag,self.commands[-1])
        self.assertEqual(queue.checked_receipt(self.root)["parent_array_id"],"809675")
        self.mirror.unlink()
        self.assertEqual(self.submit()["status"],"already_accepted")
        self.assertEqual(self.registry.read_bytes(),self.mirror.read_bytes())
        self.assertEqual([c[0] for c in self.commands],["squeue","sbatch"])

    def test_expired_all_72_cases_terminal_after_controller_expiry(self):
        self.rows = ""
        self.assertIsNone(self.submit(3)["dependency"])
        self.assertEqual([c[0] for c in self.commands],["squeue","scontrol","sacct","sbatch"])
        self.assertIn("--array=0-71%3",self.commands[-1])
        self.assertFalse(any(item.startswith("--dependency") for item in self.commands[-1]))
        self.assertEqual(queue.checked_receipt(self.root)["terminal_command"]["stdout"],self.accounted)

    def test_completed_still_addressable_requires_afterok(self):
        self.rows = ""
        self.control = (0,"JobId=809675 JobName="+queue.PARENT_NAME+" UserId=tester(1234) JobState=COMPLETED\n","")
        self.assertEqual(self.submit()["dependency"],"afterok:809675")
        self.assertEqual([x[0] for x in self.commands],["squeue","scontrol","sbatch"])

    def test_expired_requires_all_and_only_the_gain_elements(self):
        self.rows = ""
        correct = self.accounted
        for bad in (correct.replace("809675_10|","809675_80|"),correct.split("\n",1)[1],correct.replace("COMPLETED","FAILED",1),
                    correct+"809675_72|COMPLETED|0:0\n",correct+correct):
            self.accounted = bad
            with self.subTest(tail=bad[-30:]), self.assertRaises(ValueError):
                self.submit()
            self.assertFalse(self.registry.exists())

    def test_queue_conflict_unknown_parent_and_ambiguity_fail_closed(self):
        self.rows += "99|other-PAM4|PENDING|1|tester\n"
        self.assertEqual(self.submit()["status"],"deferred_existing_project")
        self.assertFalse(self.registry.exists())
        for row in ("809675_72|"+queue.PARENT_NAME+"|RUNNING|1|tester","809675_60|different|RUNNING|1|tester"):
            self.rows = row+"\n"
            with self.assertRaises(ValueError):
                self.submit()
        self.rows = ""
        self.control = (1,"","unreachable")
        with self.assertRaises(ValueError):
            self.submit()
        self.assertFalse(self.registry.exists())
        self.rows = "809675_64|"+queue.PARENT_NAME+"|RUNNING|1|tester\n"
        self.ack = "unparsable"
        with self.assertRaises(ValueError):
            self.submit()
        self.assertEqual(queue.io.read(self.registry)["state"],"ambiguous")
        with self.assertRaises(ValueError):
            self.submit()
        self.assertEqual(sum(x[0]=="sbatch" for x in self.commands),1)

    def test_modified_gain_receipts_or_wrong_predecessor_prevent_submission(self):
        with self.assertRaises(ValueError):
            queue.parent_binding(self.root,self.home,self.guard)
        files = (self.gain_ticket,self.previous/"approval.json",self.guard/queue.PARENT_REGISTRY)
        for path in files:
            original = path.read_bytes()
            path.write_bytes(original+b"\n")
            with self.assertRaises(ValueError):
                self.submit()
            path.write_bytes(original)
        self.assertFalse(self.commands)


if __name__ == "__main__":
    unittest.main()

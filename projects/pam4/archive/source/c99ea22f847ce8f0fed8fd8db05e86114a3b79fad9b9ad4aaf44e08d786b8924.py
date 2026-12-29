"""Check live and terminal dependencies and exactly-once publication with a synthetic Slurm."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

import submit_study as queue

read_legacy_receipt = queue.legacy_receipt


class StudySubmission(unittest.TestCase):
    def setUp(self):
        temporary = Path(tempfile.gettempdir()).resolve()/("ti112-study-"+uuid4().hex)
        temporary.mkdir()
        self.addCleanup(shutil.rmtree, temporary)
        self.home = temporary/queue.ACCOUNT
        self.guard = self.home/"ECEN721"/queue.provider.GUARD
        self.packages, self.roots = {}, {}
        self.proof = dict(execution_account="second", second_account_fingerprint="second",
                          second_account_proof_sha256="second-account-proof")
        self.calls = []
        self.rows = "805030_70|pam4-ti112-aperture-acct2|RUNNING|1|tester\n"
        self.acks = {"A":"881234;olympus\n", "B":"881300\n"}
        self.accounting = None
        self.controller = None
        locations = queue.known_legacy(self.home)
        self.native_root = locations["B_root"]
        self.native_root.mkdir(parents=True)
        self.native_ticket = dict(job_id="805030",parent_array_id="805029",dependency="afterok:805029")
        self.enterContext(patch.object(queue,"legacy_receipt", return_value=(self.native_ticket,self.native_root)))
        for stage in ("A", "B"):
            package = self.home/("unzip-"+stage)/queue.PACKAGES[stage]
            root = self.home/"ecen720_28nm"/"runs"/(queue.PREFIXES[stage]+"test")
            self.packages[stage], self.roots[stage] = package, root
            package.mkdir(parents=True)
            root.mkdir(parents=True)
            pins = {str(i): sha256(f"{stage}{i}".encode()).hexdigest() for i in range(72)}
            auth = dict(stage=stage, execution_account=queue.ACCOUNT, portable_sha256=pins,
                        predecessor_manifest_sha256=queue.LEGACY_B_SHA)
            if stage == "B":
                auth["predecessor_manifest_sha256"] = queue.io.sha(self.packages["A"]/"SHA256SUMS.txt")
            queue.io.atomic(package/"AUTHORIZATION.json", auth)
            auth_sha = queue.io.sha(package/"AUTHORIZATION.json")
            (package/"SHA256SUMS.txt").write_bytes((auth_sha+"  AUTHORIZATION.json\n").encode())
            queue.io.atomic(root/"approval.json", dict(
                stage=stage, root=str(root), approved=True, cases=72, max_concurrent_cpus=6,
                **self.proof,
                authorization_sha256=auth_sha, manifest_sha256=queue.io.sha(package/"SHA256SUMS.txt"), portable_sha256=pins))
        self.enterContext(patch.object(queue.io, "local_identity", return_value=("tester", self.home)))
        self.enterContext(patch.object(queue, "account_fields", return_value=self.proof))
        self.enterContext(patch.dict(os.environ, dict(PAM4_STUDY_PREDECESSOR_PACKAGE=str(self.packages["A"]),
                                                       SBATCH_DEPENDENCY="afterok:2", SQUEUE_USERS="other")))
        self.core = SimpleNamespace(verify_approval=self.verify)

    def verify(self, root, deep):
        self.assertTrue(deep)
        return queue.io.read(root/"approval.json")

    def command(self, argv, **kwargs):
        self.calls.append(argv)
        env = kwargs["env"]
        self.assertNotIn("SBATCH_DEPENDENCY", env)
        self.assertNotIn("SQUEUE_USERS", env)
        if argv[0] == "squeue":
            self.assertIn("--array", argv)
            self.assertIn("tester", argv)
            return SimpleNamespace(returncode=0, stdout=self.rows.encode(), stderr=b"")
        if argv[0] == "scontrol":
            if self.controller is None:
                return SimpleNamespace(returncode=1,stdout=b"",stderr=b"slurm_load_jobs error: Invalid job id specified\n")
            return SimpleNamespace(returncode=0,stdout=self.controller.encode(),stderr=b"")
        if argv[0] == "sacct":
            self.assertIsNotNone(self.accounting)
            return SimpleNamespace(returncode=0,stdout=self.accounting.encode(),stderr=b"")
        self.assertEqual(argv[0], "sbatch")
        for prefix, old in (("TRANSFER","A"),("APERTURE","B")):
            for suffix,key in (("ROOT","root"),("PACKAGE","package")):
                self.assertEqual(env[f"PAM4_DEC1_{prefix}_{suffix}"],str(queue.known_legacy(self.home)[old+"_"+key]))
        stage = queue.package_stage(queue.HERE)
        self.assertEqual(env["PAM4_STUDY_ROOT"], str(self.roots[stage]))
        self.assertEqual(env["PAM4_STUDY_PACKAGE"], str(self.packages[stage]))
        if stage == "B":
            self.assertEqual(env["PAM4_STUDY_PREDECESSOR_PACKAGE"], str(self.packages["A"]))
        self.assertEqual(queue.io.read(self.registry(stage))["state"], "submitting")
        self.assertFalse(self.mirror(stage).exists())
        reply = self.acks[stage]
        if isinstance(reply, Exception):
            raise reply
        if stage == "A" and self.accounting is None:
            self.rows += f"881234_0|{queue.JOB_NAMES[stage]}|PENDING|1|tester\n"
        return SimpleNamespace(returncode=0, stdout=reply.encode(), stderr=b"")

    def registry(self, stage):
        return self.guard/queue.REGISTRIES[stage]

    def mirror(self, stage):
        return self.roots[stage]/"submission.json"

    def submit(self, stage, throttle=6, **overrides):
        options = dict(predecessor_root=self.roots["A"] if stage == "B" else self.native_root)
        options.update(overrides)
        with patch.object(queue, "HERE", self.packages[stage]):
            return queue.Submitter(self.core, self.roots[stage], self.command, **options).submit(throttle)

    def receipt(self, stage):
        with patch.object(queue, "HERE", self.packages[stage]):
            return queue.checked_receipt(self.roots[stage])

    def test_two_independent_seals_and_one_chained_queue_submission(self):
        self.rows += "77|other-project|RUNNING|40|tester\n"
        self.assertEqual(self.submit("A")["dependency"],"afterok:805030")
        first = self.calls[-1]
        self.rows += f"881234_71|{queue.JOB_NAMES['A']}|PENDING|1|tester\n"
        self.assertEqual(self.submit("B", 3)["dependency"], "afterok:881234")
        second = self.calls[-1]
        for stage, argv in (("A", first), ("B", second)):
            for flag in ("--nodes=1", "--ntasks=1", "--cpus-per-task=1", "--mem=8G", "--time=02:00:00",
                         "--partition=adademic", "--qos=olympus-academic", "--account=all", "--no-requeue",
                         "--job-name="+queue.JOB_NAMES[stage]):
                self.assertIn(flag, argv)
            self.assertEqual(argv[-1], str(self.packages[stage]/"study.sbatch"))
            self.assertEqual(self.mirror(stage).read_bytes(), self.registry(stage).read_bytes())
            self.assertEqual(self.receipt(stage)["schema"], queue.SCHEMAS[stage])
            self.assertEqual(self.submit(stage)["status"], "already_accepted")
        self.assertIn("--array=0-71%6", first)
        self.assertIn("--array=0-71%3", second)
        self.assertIn("--dependency=afterok:805030",first)
        self.assertIn("--kill-on-invalid-dep=yes",first)
        self.assertIn("--dependency=afterok:881234", second)
        self.assertIn("--kill-on-invalid-dep=yes", second)
        packet = self.receipt("B")
        self.assertEqual(packet["predecessor_root"], str(self.roots["A"]))
        self.assertEqual(packet["parent_array_id"], self.receipt("A")["job_id"])
        self.assertEqual(packet["parent_submission_sha256"], queue.io.sha(self.registry("A")))
        self.assertEqual(packet["parent_approval_sha256"], queue.io.sha(self.roots["A"]/"approval.json"))
        self.assertEqual(packet["parent_manifest_sha256"], queue.io.sha(self.packages["A"]/"SHA256SUMS.txt"))
        self.assertEqual(len(self.calls), 4)

    def test_wrong_root_missing_registry_and_wrong_predecessor_are_rejected(self):
        for bad in (None, self.roots["A"], self.roots["B"]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.submit("B", predecessor_root=bad)
        with self.assertRaises(ValueError):
            self.submit("A", predecessor_root=self.roots["A"])
        self.assertFalse(self.calls)
        self.submit("A")
        self.registry("A").unlink()
        with self.assertRaises(ValueError):
            self.submit("B")
        with self.assertRaises(ValueError):
            self.submit("A")
        self.assertEqual(len(self.calls), 2)

    def test_other_pam4_job_defers_b_and_foreign_owner_or_wrong_name_fails(self):
        self.submit("A")
        self.rows = f"881234|{queue.JOB_NAMES['A']}|RUNNING|1|tester\n700_3|other-pam4|PENDING|1|tester\n"
        self.assertEqual(self.submit("B"), dict(status="deferred_existing_project", existing_project_jobs=["700_3"]))
        for row in ("881234|stale-id|RUNNING|1|tester", "77|other|RUNNING|1|someone-else"):
            self.rows = row+"\n"
            with self.assertRaises(ValueError):
                self.submit("B")
        self.assertFalse(self.registry("B").exists())

    def test_truncated_or_altered_transfer_records_cannot_be_dependencies(self):
        self.submit("A")
        original = self.registry("A").read_bytes()
        self.mirror("A").write_bytes(b"{}")
        with self.assertRaises(ValueError):
            self.submit("B")
        self.mirror("A").write_bytes(original)
        bad = queue.io.read(self.mirror("A"))
        bad["job_id"] = "98654"
        for path in (self.registry("A"), self.mirror("A")):
            queue.io.atomic(path, bad)
        with self.assertRaises(ValueError):
            self.submit("B")
        self.assertFalse(self.registry("B").exists())

    def test_conflicting_or_mutated_authorization_cannot_release_b(self):
        self.submit("A")
        self.submit("B")
        target = self.packages["A"]/"SHA256SUMS.txt"
        original = target.read_bytes()
        target.write_bytes(original+b"unexpected\n")
        with self.assertRaises(ValueError):
            self.receipt("B")
        target.write_bytes(original)
        approval = self.roots["A"]/"approval.json"
        queue.io.atomic(approval, dict(queue.io.read(approval), **{queue.ACCOUNT+"_account_fingerprint":"other"}))
        with self.assertRaises(ValueError):
            self.receipt("B")
        self.assertEqual(len(self.calls), 4)

    def test_wrong_aperture_flags_even_in_both_receipt_copies_fail(self):
        self.submit("A")
        self.submit("B")
        packet = self.receipt("B")
        packet["argv"].remove("--kill-on-invalid-dep=yes")
        packet["command"]["argv"] = packet["argv"]
        for path in (self.mirror("B"), self.registry("B")):
            queue.io.atomic(path, packet)
        with self.assertRaises(ValueError):
            self.receipt("B")
        with self.assertRaises(ValueError):
            self.submit("B")
        self.assertEqual(len(self.calls), 4)

    def test_ambiguous_transfer_ack_retries_neither_array(self):
        self.acks["A"] = TimeoutError("lost acknowledgement")
        with self.assertRaises(TimeoutError):
            self.submit("A")
        self.assertEqual(queue.io.read(self.registry("A"))["state"], "ambiguous")
        for stage in ("A", "B"):
            with self.assertRaises(ValueError):
                self.submit(stage)
        self.assertEqual(len(self.calls), 2)

    def test_aperture_cannot_accept_same_id_as_predecessor(self):
        self.submit("A")
        self.acks["B"] = self.acks["A"]
        with self.assertRaises(ValueError):
            self.submit("B")
        self.assertEqual(queue.io.read(self.registry("B"))["state"], "ambiguous")
        with self.assertRaises(ValueError):
            self.submit("B")
        self.assertFalse(self.mirror("B").exists())
        self.assertEqual(len(self.calls), 4)

    def test_can_restore_mirror_only_for_original_accepted_root(self):
        self.submit("A")
        self.mirror("A").unlink()
        self.assertEqual(self.submit("A")["status"], "already_accepted")
        self.assertEqual(self.mirror("A").read_bytes(), self.registry("A").read_bytes())
        original = self.roots["A"]
        another = original.with_name(queue.PREFIXES["A"]+"another")
        another.mkdir()
        queue.io.atomic(another/"approval.json", dict(queue.io.read(original/"approval.json"), root=str(another)))
        self.roots["A"] = another
        with self.assertRaises(ValueError):
            self.submit("A")
        self.assertEqual(len(self.calls), 2)

    def test_bad_throttle_or_approval_stops_before_queue(self):
        for throttle in (0, 7, True):
            with self.assertRaises(ValueError):
                self.submit("A", throttle)
        path = self.roots["A"]/"approval.json"
        original = queue.io.read(path)
        for wrong in (dict(stage="B"), dict(approved=False), dict(cases=71),
                      dict(execution_account="other"), dict(portable_sha256={})):
            queue.io.atomic(path, dict(original, **wrong))
            with self.assertRaises(ValueError):
                self.submit("A")
        self.assertFalse(self.calls)

    def test_incomplete_static_pin_inventory_rejected_even_with_matching_approval(self):
        package, root = self.packages["A"], self.roots["A"]
        auth = queue.io.read(package/"AUTHORIZATION.json")
        approval = queue.io.read(root/"approval.json")
        for pins in ({"0": "a"*64}, {str(i): "non-digest" for i in range(72)}):
            auth["portable_sha256"] = pins
            queue.io.atomic(package/"AUTHORIZATION.json", auth)
            checksum = queue.io.sha(package/"AUTHORIZATION.json")
            (package/"SHA256SUMS.txt").write_bytes((checksum+"  AUTHORIZATION.json\n").encode())
            approval.update(portable_sha256=pins, authorization_sha256=checksum,
                            manifest_sha256=queue.io.sha(package/"SHA256SUMS.txt"))
            queue.io.atomic(root/"approval.json", approval)
            with self.assertRaisesRegex(ValueError, "portable input"):
                self.submit("A")
        self.assertFalse(self.calls)

    def test_other_account_predecessor_package_rejected(self):
        self.submit("A")
        other = self.home/"PAM4_TI112_SETTLING_ACCT1_TT_20261202"
        shutil.copytree(self.packages["A"], other)
        with patch.dict(os.environ, PAM4_STUDY_PREDECESSOR_PACKAGE=str(other)), self.assertRaises(ValueError):
            self.submit("B")
        self.assertEqual(len(self.calls), 2)

    def test_worker_reuses_linked_receipts_after_parent_leaves_queue(self):
        self.submit("A")
        self.rows = f"881234_71|{queue.JOB_NAMES['A']}|RUNNING|1|tester\n"
        self.submit("B")
        self.rows = ""
        self.assertEqual(self.receipt("B")["dependency"], "afterok:881234")
        self.assertEqual(self.submit("B")["status"], "already_accepted")
        self.assertEqual(len(self.calls), 4)


    def test_first_stage_rejects_wrong_805030_parent_proof_or_805029_receipt(self):
        for fields in (dict(job_id="805027"),dict(parent_array_id="805026"),dict(dependency=None)):
            with self.subTest(fields), patch.dict(self.native_ticket,fields), self.assertRaises(ValueError):
                self.submit("A")
        self.assertFalse(self.calls)

    @staticmethod
    def complete_accounting(job):
        return "".join(f"{job}_{index}|COMPLETED|0:0\n" for index in range(72))

    def test_completed_native_array_requires_72_distinct_successes_before_immediate_start(self):
        self.rows = ""
        all_rows = self.complete_accounting("805030")
        for bad in ("",all_rows.replace("805030_71","805030_70"),all_rows.replace("0:0","1:0",1),
                    all_rows.replace("COMPLETED","CANCELLED",1),all_rows.replace("805030_0","800351_0",1)):
            self.accounting = bad
            with self.subTest(bad=bad[:20]), self.assertRaises(ValueError):
                self.submit("A")
            self.assertFalse(self.registry("A").exists())
        self.accounting = all_rows
        self.assertIsNone(self.submit("A")["dependency"])
        self.assertEqual(self.receipt("A")["parent_array_id"],"805030")
        self.assertIsNone(self.receipt("A")["dependency"])
        self.assertEqual(self.receipt("A")["terminal_command"]["stdout"],all_rows)
        self.accounting = self.complete_accounting("881234")
        self.assertIsNone(self.submit("B")["dependency"])
        self.assertEqual(self.receipt("B")["parent_array_id"],"881234")

    def test_terminal_receipt_cannot_lose_or_change_its_accounting(self):
        self.rows = ""
        self.accounting = self.complete_accounting("805030")
        self.submit("A")
        packet = self.receipt("A")
        packet["terminal_command"]["stdout"] = packet["terminal_command"]["stdout"].replace("805030_71","805030_70")
        for p in (self.registry("A"),self.mirror("A")):
            queue.io.atomic(p,packet)
        with self.assertRaises(ValueError):
            self.receipt("A")

    def test_recently_completed_controller_job_keeps_real_afterok(self):
        self.rows = ""
        self.controller = "JobId=805030 UserId=tester(1) JobName=pam4-ti112-aperture-acct2 JobState=COMPLETED\n"
        self.assertEqual(self.submit("A")["dependency"],"afterok:805030")
        self.assertEqual(self.receipt("A")["controller_command"]["stdout"],self.controller)
        self.assertIsNone(self.receipt("A")["terminal_command"])
        self.assertNotIn("sacct",[argv[0] for argv in self.calls])

    def test_reused_native_id_or_out_of_range_live_ancestor_is_rejected(self):
        for row in ("805030_71|other|RUNNING|1|tester", "805030_72|pam4-ti112-aperture-acct2|RUNNING|1|tester"):
            self.rows = row+"\n"
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.submit("A")

    def test_forged_source_root_on_the_correct_native_ticket_is_rejected(self):
        with self.assertRaises(ValueError):
            self.submit("A",predecessor_root=self.home/"elsewhere"/self.native_root.name)
        self.assertFalse(self.calls)


    def test_original_two_array_receipt_reader_binds_both_mirrors(self):
        self.guard.mkdir(parents=True,exist_ok=True)
        loc = queue.known_legacy(self.home)
        for p in loc.values():
            p.mkdir(parents=True,exist_ok=True)
        src = Path(os.environ.get("PAM4_DEC1_APERTURE_PACKAGE",
                                  Path(queue.__file__).parent.parent/loc["B_package"].name))
        if not (src/"submit_study.py").is_file():
            src = queue.known_legacy(Path.home())["B_package"]
        shutil.copyfile(src/"submit_study.py",loc["B_package"]/"submit_study.py")
        with patch.dict(os.environ,PAM4_SKEW_PACKAGE=str(queue.provider_path)):
            native = queue.load_file(loc["B_package"]/"submit_study.py",queue.LEGACY_PUBLISHER,"_test_original_dec1")
        parent = native.empty_parent()
        seals,approvals,receipts = {},{},{}
        for stage,job in (("A","805029"),("B","805030")):
            p,r = loc[stage+"_package"],loc[stage+"_root"]
            pins = {str(i):sha256(f"legacy-{stage}-{i}".encode()).hexdigest() for i in range(72)}
            auth = dict(stage=stage,execution_account="second",portable_sha256=pins)
            if stage=="B":
                auth["predecessor_manifest_sha256"]=seals["A"]
            queue.io.atomic(p/"AUTHORIZATION.json",auth)
            pin = queue.io.sha(p/"AUTHORIZATION.json")
            (p/"SHA256SUMS.txt").write_bytes((pin+"  AUTHORIZATION.json\n").encode())
            seals[stage]=queue.io.sha(p/"SHA256SUMS.txt")
            approval = dict(stage=stage,approved=True,cases=72,root=str(r),max_concurrent_cpus=6,
                            authorization_sha256=pin,manifest_sha256=seals[stage],portable_sha256=pins,**self.proof)
            queue.io.atomic(r/"approval.json",approval)
            binding=native.approval_binding(p,r,self.proof)
            approvals[stage]=binding["approval_sha256"]
            comment,argv=native.submission_argv(p,r,binding["approval_sha256"],"0-71%6",parent["dependency"])
            pkt=dict(schema=native.SCHEMAS[stage],state="accepted",stage=stage,execution_account="second",
                     root=str(r),job_id=job,comment=comment,array="0-71%6",initial_throttle=6,argv=argv,
                     command=dict(returncode=0,stdout=job+"\n",stderr="",argv=argv),**parent,**binding)
            registry,mirror=native.receipt_paths(r,self.guard,stage)
            queue.io.atomic(registry,pkt)
            queue.io.atomic(mirror,pkt)
            receipts[stage]=queue.io.sha(mirror)
            parent=dict(predecessor_root=str(r),parent_array_id=job,parent_submission_sha256=receipts[stage],
                        parent_approval_sha256=approvals[stage],parent_manifest_sha256=seals[stage],
                        dependency="afterok:"+job)
        with patch.object(native,"account_fields",return_value=self.proof), patch.object(queue,"load_file",return_value=native), \
                patch.object(queue,"LEGACY_A_SHA",seals["A"]),patch.object(queue,"LEGACY_B_SHA",seals["B"]), \
                patch.object(queue,"LEGACY_RECEIPTS",receipts),patch.object(queue,"LEGACY_APPROVALS",approvals):
            record,root=read_legacy_receipt(self.home)
            self.assertEqual((record["job_id"],record["parent_array_id"],root),("805030","805029",loc["B_root"]))
            (loc["A_root"]/"submission.json").write_bytes(b"{}")
            with self.assertRaises(ValueError):
                read_legacy_receipt(self.home)


if __name__ == "__main__":
    unittest.main()

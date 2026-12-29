"""Verify subset publication, normal-chain admission and already-issued first-account fallback."""
from hashlib import sha256
from pathlib import Path
import json
import os
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

import submit_retry as queue


class RetryQueue(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.gettempdir()).resolve()/("ti112-retry-queue-"+uuid4().hex)
        self.home.mkdir()
        self.addCleanup(shutil.rmtree,self.home)
        self.package = self.home/"ECEN721"/queue.HERE.name
        self.package.mkdir(parents=True)
        self.root = self.home/"ecen720_28nm"/"runs"/(queue.PREFIX+"fixture")
        self.root.mkdir(parents=True)
        self.guard = self.home/"ECEN721"/queue.grid.GUARD
        self.mirror = self.root/"submission.json"
        self.registry = self.guard/queue.REGISTRY
        (self.root/"approval.json").write_bytes(b"fixture original approval")
        (self.package/"SHA256SUMS.txt").write_bytes(b"fixture retry manifest")
        self.bind = dict(indices=list(range(10,72)),cases=62,max_concurrent_cpus=6,original_submission_sha256=queue.SOURCE_TICKET,
                         original_manifest_sha256=queue.SOURCE_MANIFEST,original_approval_sha256=queue.io.sha(self.root/"approval.json"),
                         approval_sha256=queue.io.sha(self.root/"approval.json"),retry_manifest_sha256=queue.io.sha(self.package/"SHA256SUMS.txt"),
                         first_account_fingerprint=sha256(str(self.home).encode()).hexdigest(),
                         portable_sha256={str(i):str(i) for i in range(10,72)})
        queue.io.atomic(self.root/"retry_binding.json",self.bind)
        self.core = SimpleNamespace(verify_approval=lambda root,deep: json.loads((root/"retry_binding.json").read_bytes()))
        self.enterContext(patch.object(queue.io,"local_identity",return_value=("tester",self.home)))
        self.enterContext(patch.object(queue,"HERE",self.package))
        self.enterContext(patch.object(queue,"SOURCE_APPROVAL",self.bind["approval_sha256"]))
        self.enterContext(patch.dict(os.environ,SBATCH_ARRAY_INX="0-71", SQUEUE_USERS="unrelated"))
        self.enterContext(patch.dict("sys.modules",retry_run=self.core))
        self.events, self.rows, self.ack, self.term = [], "", "909300;test\n", ""
        self.previous = dict(legacy_b_root=str(self.home/"b"),legacy_b_job_id="915000",legacy_a_job_id="914000",
                             legacy_submission_sha256="f"*64)

    def runner(self, argv, **kwargs):
        name = argv[0]
        self.events.append(argv)
        self.assertNotIn("SBATCH_ARRAY_INX",kwargs["env"])
        self.assertNotIn("SQUEUE_USERS",kwargs["env"])
        if name == "squeue":
            self.assertIn("tester",argv)
            output = self.rows
        elif name == "sacct":
            self.assertEqual(argv,queue.accounting_argv(self.previous["legacy_b_job_id"]))
            output = self.term
        else:
            self.assertEqual(name,"sbatch")
            self.assertEqual(kwargs["env"]["PAM4_ISO_RETRY_ROOT"],str(self.root))
            self.assertEqual(kwargs["env"]["PAM4_ISO_RETRY_PACKAGE"],str(self.package))
            self.assertEqual(queue.io.read(self.registry)["state"],"submitting")
            if isinstance(self.ack,Exception):
                raise self.ack
            output = self.ack
        return SimpleNamespace(returncode=0,stdout=output.encode(),stderr=b"")

    def submit(self, throttle=6, fallback=False):
        old = self.previous["legacy_b_root"] if fallback else None
        return queue.Submitter(self.core,self.root,self.runner).submit(throttle,old)

    def test_exact_replay_array_native_account_settings_and_idempotence(self):
        self.rows = "100|unrelated-project|RUNNING|50|tester\n"
        first = self.submit()
        self.assertEqual(first,dict(status="accepted",array="10-71%6",cases=62,job_id="909300",dependency=None))
        argv = self.events[-1]
        for flag in ("--array=10-71%6","--ntasks=1","--cpus-per-task=1","--partition=adademic","--mem=8G",
                     "--time=02:00:00","--qos=olympus-academic","--no-requeue","--job-name="+queue.JOB_NAME):
            self.assertIn(flag,argv)
        self.assertFalse(any(flag.startswith("--dependency") for flag in argv))
        self.assertEqual(self.registry.read_bytes(),self.mirror.read_bytes())
        self.assertEqual(queue.checked_receipt(self.root)["indices"],list(range(10,72)))
        # Revised transfer and aperture now have their own acceptance registries.
        for filename in queue.LEGACY_REGISTRIES:
            queue.io.atomic(self.guard/filename,dict(state="accepted"))
        self.mirror.unlink()
        self.assertEqual(self.submit()["status"],"already_accepted")
        self.assertEqual(self.mirror.read_bytes(),self.registry.read_bytes())
        self.assertEqual(len(self.events),2)

    def test_bad_throttle_and_bounds_and_original_binding_refused(self):
        for bad in (0,7,True):
            with self.assertRaises(ValueError):
                self.submit(bad)
        for changed in (dict(indices=list(range(72))),dict(original_submission_sha256="f"*64),
                        dict(first_account_fingerprint="another"),dict(cases=61),dict(portable_sha256={})):
            queue.io.atomic(self.root/"retry_binding.json",dict(self.bind,**changed))
            with self.assertRaises(ValueError):
                self.submit()
        self.assertFalse(self.events)

    def test_existing_other_pam4_project_defers_and_other_chain_registry_fails_closed(self):
        self.rows = "8123_17|other-ti112|PENDING|1|tester\n"
        self.assertEqual(self.submit(),dict(status="deferred_existing_project",existing_project_jobs=["8123_17"]))
        queue.io.atomic(self.guard/queue.LEGACY_REGISTRIES[0],dict(state="accepted"))
        with self.assertRaisesRegex(ValueError,"original chain"):
            self.submit()
        self.assertEqual(len(self.events),1)

    def test_ambiguous_receipt_cannot_send_a_second_array(self):
        self.ack = TimeoutError("lost acknowledgement")
        with self.assertRaises(TimeoutError):
            self.submit()
        self.assertEqual(queue.io.read(self.registry)["state"],"ambiguous")
        with self.assertRaises(ValueError):
            self.submit()
        self.assertFalse(self.mirror.exists())
        self.assertEqual(len(self.events),2)

    def test_successor_reuse_of_original_id_and_changed_mirror_rejected(self):
        self.ack = "800087\n"
        with self.assertRaisesRegex(ValueError,"Invalid retry receipt"):
            self.submit()
        self.assertEqual(queue.io.read(self.registry)["state"],"ambiguous")
        self.assertFalse(self.mirror.exists())

    def test_changed_subset_in_both_receipts_rejected(self):
        self.submit()
        packet = queue.io.read(self.registry)
        packet["indices"] = list(range(72))
        for dest in (self.mirror,self.registry):
            queue.io.atomic(dest,packet)
        with self.assertRaisesRegex(ValueError,"Invalid retry receipt"):
            queue.checked_receipt(self.root)
        with self.assertRaises(ValueError):
            self.submit()
        self.assertEqual(len(self.events),2)

    def test_active_original_chain_fallback_keeps_real_b_dependency(self):
        self.rows = "915000_71|pam4-ti112-aperture-acct1|PENDING|1|tester\n914000_9|pam4-ti112-transfer-acct1|RUNNING|1|tester\n"
        with patch.object(queue,"legacy",return_value=self.previous):
            result = self.submit(fallback=True)
            self.assertEqual(result["dependency"],"afterok:915000")
            self.assertIn("--kill-on-invalid-dep=yes",self.events[-1])
            self.assertEqual(self.submit(fallback=True)["status"],"already_accepted")
            self.assertEqual(queue.checked_receipt(self.root)["legacy_b_job_id"],"915000")
        self.assertEqual(len(self.events),2)

    def test_no_live_original_chain_requires_successful_accounting_for_every_b_slot(self):
        with patch.object(queue,"legacy",return_value=self.previous):
            self.term = "".join(f"915000_{i}|COMPLETED|0:0\n" for i in range(71))
            with self.assertRaisesRegex(ValueError,"all 72"):
                self.submit(fallback=True)
            self.term += "915000_71|FAILED|1:0\n"
            with self.assertRaisesRegex(ValueError,"successful"):
                self.submit(fallback=True)
            self.term = self.term.replace("FAILED|1:0","COMPLETED|0:0")
            done = self.submit(fallback=True)
            self.assertIsNone(done["dependency"])
            proof = queue.checked_receipt(self.root)
            self.assertEqual(proof["legacy_b_terminal_sha256"],sha256(self.term.encode()).hexdigest())
            self.assertEqual(len([c for c in self.events if c[0]=="sbatch"]),1)
            proof["legacy_terminal_command"]["stdout"] = ""
            for path in (self.registry,self.mirror):
                queue.io.atomic(path,proof)
            with self.assertRaises(ValueError):
                queue.checked_receipt(self.root)


if __name__ == "__main__":
    unittest.main()


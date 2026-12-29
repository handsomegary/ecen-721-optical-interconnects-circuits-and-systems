"""Check the original plan/receipt binding, retry boundaries, archive and no-rerun recovery."""
from contextlib import ExitStack, nullcontext
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import retry_run as core


class NativeTests(unittest.TestCase):
    def test_authorized_subset_matches_sealed_native_inputs_and_control(self):
        auth = core.read(core.AUTH)
        native = core.read(core.original.case.AUTH)
        self.assertEqual(core.digest(core.original.case.MANIFEST), core.ORIGINAL_MANIFEST)
        self.assertEqual(core.digest(core.original.case.AUTH), core.ORIGINAL_AUTH)
        self.assertEqual(auth["case_indices"], list(range(10,72)))
        for index in (10, 15, 16, 71):
            pin = auth["portable_sha256"][str(index)]
            portable, meta = core.original.case.bound_input(index, pin)
            self.assertEqual(sha256(portable).hexdigest(), pin)
            self.assertEqual(auth["controls"][str(index)], native["controls"][str(index)])
            self.assertEqual(meta["diagnostic"]["control_sha256"], auth["controls"][str(index)]["control_sha256"])

    def test_reject_completed_and_outside_indices_before_any_io(self):
        with patch.object(core, "verify_approval") as check:
            for index in (0,9,72,-1,True,10.0):
                with self.subTest(index=index), self.assertRaisesRegex(ValueError, "10 through 71"):
                    core.run(Path("."), index)
            check.assert_not_called()


class RetryTests(unittest.TestCase):
    def setUp(self):
        temp = Path(tempfile.gettempdir()).resolve()
        self.base = temp/("pam4-subset-tests-"+uuid4().hex)
        self.base.mkdir()
        self.addCleanup(shutil.rmtree, self.base)
        self.original_root = self.base/core.ORIGINAL_ROOT_NAME
        self.root = self.base/"pam4_ti112_iso_retry_acct1_tt_20261201.new"
        self.original_root.mkdir()
        self.root.mkdir()
        self.mock = self.enterContext(ExitStack())
        self.manifest = self.base/"manifest"
        self.manifest.write_text("retry package", encoding="ascii")
        self.mock.enter_context(patch.object(core,"MANIFEST",self.manifest))
        self.fingerprint = "first"
        self.native = core.read(core.original.case.AUTH)
        self.approval = dict(approved=True, cases=72, root=str(self.original_root),
                       first_account_fingerprint=self.fingerprint,
                       first_account_admission_sha256=core.original.queue.FIRST_ADMISSION,
                       manifest_sha256=core.ORIGINAL_MANIFEST,authorization_sha256=core.ORIGINAL_AUTH,
                       max_concurrent_cpus=6, portable_sha256=self.native["portable_sha256"])
        self.approval_bytes = (json.dumps(self.approval, indent=3)+"\n").encode("ascii")
        (self.original_root/"approval.json").write_bytes(self.approval_bytes)
        pin = sha256(self.approval_bytes).hexdigest()
        self.old_ticket = dict(state="accepted", job_id="800087", root=str(self.original_root),
                               manifest_sha256=core.ORIGINAL_MANIFEST, approval_sha256=pin)
        (self.original_root/"submission.json").write_text(json.dumps(self.old_ticket),encoding="ascii")
        self.auth = dict(original_approval_sha256=pin,
                         original_submission_sha256=core.digest(self.original_root/"submission.json"),
                         portable_sha256={str(i):self.native["portable_sha256"][str(i)] for i in core.INDICES})
        self.mock.enter_context(patch.object(core, "verify", return_value=self.auth))
        self.mock.enter_context(patch.object(core.original.queue.io,"local_identity",return_value=("account",self.base)))
        self.mock.enter_context(patch.object(core.queue,"validate_root",side_effect=lambda root,_: root))
        self.mock.enter_context(patch.object(core.original.queue,"validate_root",side_effect=lambda root,_: root))
        self.mock.enter_context(patch.object(core.original,"verify_approval",return_value=self.approval))
        self.mock.enter_context(patch.object(core.original.queue,"checked_receipt",return_value=self.old_ticket))
        self.mock.enter_context(patch.object(core.original.queue,"first_account",return_value=self.fingerprint))

    def test_prepare_is_idempotent_and_preserves_exact_source_bytes(self):
        original_files = {p.name:p.read_bytes() for p in self.original_root.iterdir()}
        first = core.prepare(self.root,self.original_root)
        self.assertEqual(core.prepare(self.root,self.original_root),first)
        self.assertEqual(core.verify_approval(self.root,deep=False),first)
        self.assertEqual((self.root/"approval.json").read_bytes(),self.approval_bytes)
        self.assertEqual(core.read(self.root/"approval.json")["root"],str(self.original_root))
        self.assertEqual(first["root"],str(self.root))
        self.assertEqual(set(first["portable_sha256"]),{str(i) for i in range(10,72)})
        self.assertEqual(original_files,{p.name:p.read_bytes() for p in self.original_root.iterdir()})

    def test_reject_wrong_old_array_plan_or_source_root(self):
        self.old_ticket["job_id"]="800088"
        with self.assertRaisesRegex(ValueError,"Original 800087"):
            core.prepare(self.root,self.original_root)
        self.old_ticket["job_id"]="800087"
        with self.assertRaises(ValueError):
            core.prepare(self.original_root,self.original_root)
        self.auth["portable_sha256"]["16"]="0"*64
        with self.assertRaisesRegex(ValueError,"Original 800087"):
            core.prepare(self.root,self.original_root)
        self.assertEqual(list(self.root.iterdir()),[])

    def test_never_adopt_unbound_data_or_overwrite_divergent_files(self):
        marker=self.root/"case-10"
        marker.mkdir()
        with self.assertRaisesRegex(ValueError,"fresh retry"):
            core.prepare(self.root,self.original_root)
        marker.rmdir()
        core.prepare(self.root,self.original_root)
        (self.root/"approval.json").write_text("changed", encoding="ascii")
        with self.assertRaisesRegex(ValueError,"approval copy"):
            core.verify_approval(self.root)
        with self.assertRaisesRegex(ValueError,"Existing record differs"):
            core.prepare(self.root,self.original_root)
        self.assertEqual((self.root/"approval.json").read_text(),"changed")
        self.assertEqual((self.original_root/"approval.json").read_bytes(),self.approval_bytes)

    def test_unmodified_original_receipt_required_after_preparation(self):
        core.prepare(self.root,self.original_root)
        (self.original_root/"submission.json").write_text("changed", encoding="ascii")
        with self.assertRaisesRegex(ValueError,"Original 800087"):
            core.verify_approval(self.root)

    def make_ticket(self):
        binding=core.prepare(self.root,self.original_root)
        ticket=dict(state="accepted",root=str(self.root),job_id="912433",indices=list(core.INDICES),cases=62,
                    manifest_sha256=binding["retry_manifest_sha256"],approval_sha256=binding["approval_sha256"],
                    original_submission_sha256=binding["original_submission_sha256"],
                    retry_binding_sha256=core.digest(self.root/"retry_binding.json"))
        (self.root/"submission.json").write_text(json.dumps(ticket),encoding="ascii")
        self.mock.enter_context(patch.object(core.queue,"checked_receipt",return_value=ticket))
        self.mock.enter_context(patch.object(core.original.parent,"case_lock",return_value=nullcontext()))
        return binding,ticket

    def test_accepted_ticket_binds_envelope_range_root_and_new_id(self):
        binding,ticket=self.make_ticket()
        core.assert_ticket(self.root,ticket,binding)
        for key, value in (("job_id","800087"),("indices",list(range(72))),("root",str(self.original_root)),
                           ("retry_binding_sha256","0"*64),("approval_sha256","0"*64),("cases",72)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                core.assert_ticket(self.root,dict(ticket,**{key:value}),binding)

    def test_report_contains_only_native_retry_indices(self):
        core.prepare(self.root,self.original_root)
        report=core.report(self.root)
        self.assertEqual(report["planned_cases"],62)
        self.assertEqual(report["completed_cases"],0)
        self.assertEqual([c["case_index"] for c in report["cases"]],list(range(10,72)))
        self.assertTrue(all(c["state"]=="not_run" for c in report["cases"]))
        self.assertIsNone(report["stage_frontend_pass"])
        self.assertIsNone(report["full_112gs_adc_pass"])
        self.assertEqual(report["original_array_id"],"800087")
        self.assertEqual(report["accepted_arrays"],{})

    def test_recovery_never_starts_a_solver(self):
        self.make_ticket()
        with patch.object(core.original.case,"execute") as solver, self.assertRaisesRegex(ValueError,"before recovery"):
            core.run(self.root,10,recover=True)
        solver.assert_not_called()

    def test_completed_native_case_reuses_phase_and_binds_new_receipt(self):
        binding,ticket=self.make_ticket()
        i=10
        directory=self.root/f"case-{i}"
        directory.mkdir()
        (directory/"phase_receipt.json").write_text("native phase",encoding="ascii")
        phase=dict(array_id=ticket["job_id"],job_id="555",measurements_sha256="a"*64,stage_case_pass=False)
        facts=dict(slurm_job_id="555",stage="A",case_index=i,array_task_id=i,array_id=ticket["job_id"],
                   portable_sha256=binding["portable_sha256"][str(i)],settings={"control_sha256":"c"*64},
                   approval_sha256=binding["approval_sha256"],submission_sha256=core.digest(self.root/"submission.json"))
        self.mock.enter_context(patch.object(core.original.case,"evidence",
            return_value=(directory,facts,{"case_id":"ti112_cml_input_iso_10"})))
        self.mock.enter_context(patch.object(core.original.grid.case,"checked_output",return_value=(phase,{})))
        self.mock.enter_context(patch.object(core.original.grid.case,"checked",return_value=(phase,{})))
        validate=self.mock.enter_context(patch.object(core.original.case,"verify_gate_readback"))
        execute=self.mock.enter_context(patch.object(core.original.case,"execute"))
        analyze=self.mock.enter_context(patch.object(core.original.case,"analyze"))
        def retire(*_):
            self.assertTrue((directory/"retry_case_receipt.json").exists())
            (directory/"raw_cleanup_complete.json").touch()
        retired=self.mock.enter_context(patch.object(core.original.grid.case,"retire",side_effect=retire))
        result=core.run(self.root,i,recover=True)
        self.assertEqual(result["original_array_id"],"800087")
        self.assertEqual(result["retry_array_id"],ticket["job_id"])
        self.assertEqual(core.run(self.root,i,recover=True),result)
        validate.assert_called_once_with(directory)
        retired.assert_called_once()
        execute.assert_not_called()
        analyze.assert_not_called()
        tampered=deepcopy(result)
        tampered["retry_array_id"]="800087"
        (directory/"retry_case_receipt.json").write_text(json.dumps(tampered),encoding="ascii")
        with self.assertRaisesRegex(ValueError,"Wrong retry phase"):
            core.run(self.root,i,recover=True)


if __name__=="__main__":
    unittest.main()

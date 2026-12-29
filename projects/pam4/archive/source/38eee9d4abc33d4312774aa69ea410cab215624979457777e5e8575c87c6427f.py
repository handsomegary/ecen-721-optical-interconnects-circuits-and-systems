"""Exercise the mixed-array proof boundary and the original 72-case comparison."""
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import sys
from tempfile import gettempdir
import unittest
from unittest.mock import patch
from uuid import uuid4

import reconcile_retry as rec


NATIVE = Path(os.environ.get("PAM4_ISO_PACKAGE", rec.HERE.parent / "PAM4_TI112_CML_INPUT_ISOLATION_TT_20261129"))


@contextmanager
def scratch():
    parent = Path(gettempdir()).resolve(strict=True)
    path = parent / ("pam4-reconcile-test-" + uuid4().hex)
    path.mkdir()
    try:
        yield path
    finally:
        if path.resolve(strict=True) == path and path.parent == parent:
            shutil.rmtree(path)


class ReconciliationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.q = rec.read(rec.HERE / "AUTHORIZATION.json")
        cls.cmp = rec.comparator(NATIVE)
        cls.plan = rec.read(NATIVE / "AUTHORIZATION.json")
        with patch.object(sys, "path", [str(NATIVE), *sys.path]):
            import test_compare_iso as fixture
        cls.fixture = fixture

    def test_native_subset_and_archive_bindings(self):
        self.assertEqual(self.q["original_manifest_sha256"], rec.digest(NATIVE / "SHA256SUMS.txt"))
        self.assertEqual(self.q["original_authorization_sha256"], rec.digest(NATIVE / "AUTHORIZATION.json"))
        self.assertEqual(self.q["case_indices"], list(range(10, 72)))
        self.assertEqual(self.q["preserve_indices"], list(range(10)))
        self.assertEqual(self.q["old_raw_cleanup_indices"], list(range(10, 16)))
        self.assertEqual(set(self.q["original_exported_evidence"]), {str(i) for i in range(9)})
        for k in ("portable_sha256", "controls"):
            self.assertEqual(self.q[k], {str(i): self.plan[k][str(i)] for i in range(10, 72)})
        self.assertEqual(self.q["control_report_sha256"], self.cmp.CONTROL_SHA)

    def fixture_reports(self):
        native = self.fixture.native_fixture()
        physical = {c["case_index"]: c for c in native["cases"]}
        cases = []
        plan = {"portable_sha256": {}, "controls": {}}
        for i in range(72):
            pin = self.plan["controls"][str(i)]
            control = physical[pin["control_case_index"]]
            input_hash = self.fixture.pin("trial-" + str(i))
            row = self.fixture.make_trial(control, i, pin["isolation_mode"], input_hash)
            row["array_id"] = "800087" if i < 10 else "820000"
            cases.append(row)
            plan["controls"][str(i)] = dict(pin, control_sha256=control["portable_sha256"])
            plan["portable_sha256"][str(i)] = input_hash
        common = dict(stage="A", diagnostic_only=True, stage_frontend_pass=None, full_112gs_adc_pass=None,
                      approval_sha256=self.q["original_approval_sha256"])
        old = dict(common, cases=cases[:10] + [dict(case_index=i, state="incomplete") for i in rec.RETRY],
                   status="in_progress", planned_cases=72, completed_cases=10, accepted_arrays={"A": "800087"},
                   manifest_sha256=self.q["original_manifest_sha256"], authorization_sha256=self.q["original_authorization_sha256"])
        new = dict(common, cases=cases[10:], schema=rec.SCHEMA, original_array_id="800087", status="complete",
                   planned_cases=62, completed_cases=62, accepted_arrays={"A": "820000"},
                   **{k: self.q[k] for k in ("original_manifest_sha256", "original_submission_sha256", "original_approval_sha256")})
        return old, new, native, plan

    def test_native_gates_and_all_864_comparisons_with_actual_array_per_arm(self):
        old, new, native, plan = self.fixture_reports()
        merged, job = rec.pick_cases(old, new, self.q, self.cmp)
        self.assertEqual((len(merged), job), (72, "820000"))
        out = rec.compare(merged, native, plan, self.cmp)
        self.assertEqual((out["matched_sets"], out["four_arm_slots"], out["trial_to_native_slot_comparisons"]), (24, 288, 864))
        for m in out["cases"]:
            for mode in self.cmp.MODES:
                i = m["case_indices"][mode]
                self.assertEqual(m["array_ids"][mode], "800087" if i < 10 else "820000")
                self.assertEqual(m["task_job_ids"][mode], merged[i]["job_id"])
        self.assertIsNone(out["stage_frontend_pass"])
        merged[13]["portable_sha256"] = "bad"
        with self.assertRaises(ValueError):
            rec.compare(merged, native, plan, self.cmp)

    def test_missing_or_relabelled_cases_are_rejected(self):
        old, new, _, _ = self.fixture_reports()
        patches = [(new, "cases", new["cases"][1:]), (new["cases"][0], "array_id", "800087"),
                   (old["cases"][9], "state", "unverified"), (new, "accepted_arrays", {"A": "800087"}),
                   (new, "original_approval_sha256", "0"*64), (new["cases"][0], "job_id", old["cases"][0]["job_id"])]
        for record, field, value in patches:
            with self.subTest(field=field), patch.dict(record, {field: value}), self.assertRaises(ValueError):
                rec.pick_cases(old, new, self.q, self.cmp)

    def test_old_raw_eligibility_preserves_unmatched_and_unrelated_files(self):
        with scratch() as directory:
            root = Path(directory).resolve()
            p = root / "case-10"
            (p / "raw").mkdir(parents=True)
            source = p / "raw" / "tranResponse.tran.tran"
            source.write_bytes(b"old waveform")
            (p / "raw" / "unrelated.txt").write_bytes(b"preserve")
            row = dict(case_index=10, array_id="820000", job_id="820011", portable_sha256=self.q["portable_sha256"]["10"])
            no_identity = rec.old_raw_entry(root, row, self.q, {})
            self.assertFalse(no_identity["eligible"])
            facts = dict(case_index=10, array_task_id=10, array_id="800087", portable_sha256=row["portable_sha256"],
                         approval_sha256=self.q["original_approval_sha256"], submission_sha256=self.q["original_submission_sha256"])
            (p/"case.json").write_bytes(rec.bytes_for(facts))
            eligible = rec.old_raw_entry(root, row, self.q, {"phase_sha256": "8"*64})
            self.assertEqual(eligible["files"], [dict(path="raw/tranResponse.tran.tran", bytes=12, sha256=rec.digest(source))])
            self.assertEqual(source.read_bytes(), b"old waveform")
            result = rec.old_raw_entry(root, dict(row, portable_sha256="0"*64), self.q, {})
            self.assertFalse(result["eligible"])
            with self.assertRaises(ValueError):
                rec.old_raw_entry(root, dict(row, case_index=9), self.q, {})

    def test_native_proof_chain_and_existing_output(self):
        with scratch() as tmp:
            root = Path(tmp).resolve()
            row = dict(case_index=10, array_id="820000", job_id="820011", portable_sha256=self.q["portable_sha256"]["10"])
            (root/"measurements.json").write_bytes(b"{}")
            measurement = rec.digest(root/"measurements.json")
            phase = dict(row, array_task_id=10, approval_sha256="a"*64, submission_sha256="b"*64, measurements_sha256=measurement)
            (root/"phase_receipt.json").write_bytes(rec.bytes_for(phase))
            phase_pin = rec.digest(root/"phase_receipt.json")
            retire = dict(output_sha256={"measurements.json": measurement, "phase_receipt.json": phase_pin})
            (root/"retirement_receipt.json").write_bytes(rec.bytes_for(retire))
            retire_pin = rec.digest(root/"retirement_receipt.json")
            (root/"raw_cleanup_complete.json").write_bytes(rec.bytes_for(dict(retirement_sha256=retire_pin)))
            row.update(phase_sha256=phase_pin, retirement_sha256=retire_pin, measurements_sha256=measurement)
            pins = rec.bind_case(root, row, "a"*64, "b"*64, None)
            self.assertEqual(rec.bind_case(root, row, "a"*64, "b"*64, pins), pins)
            with self.assertRaises(ValueError):
                rec.bind_case(root, row, "a"*64, "c"*64, None)
            with self.assertRaises(ValueError):
                rec.bind_case(root, row, "a"*64, "b"*64, dict(pins, cleanup_sha256="3"*64))
            (root/"measurements.json").write_bytes(b"null")
            with self.assertRaises(ValueError):
                rec.bind_case(root, row, "a"*64, "b"*64, None)
            rec.persist(root, "audit.json", b"truth")
            rec.persist(root, "audit.json", b"truth")
            with self.assertRaises(ValueError):
                rec.persist(root, "audit.json", b"other")


if __name__ == "__main__":
    unittest.main()

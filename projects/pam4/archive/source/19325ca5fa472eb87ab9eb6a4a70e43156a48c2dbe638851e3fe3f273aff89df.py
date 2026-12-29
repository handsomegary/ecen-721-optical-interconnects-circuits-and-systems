"""Native pin, aperture, boundary and replay tests for the split-switch study."""
from copy import deepcopy
import json
import os
from pathlib import Path
from contextlib import contextmanager
import shutil
from tempfile import gettempdir
from uuid import uuid4
from unittest import TestCase
from unittest.mock import patch

import study_run as run
from study_run import case, design, queue


@contextmanager
def fixture_dir():
    directory = Path(gettempdir()).resolve() / ("split-switch-run-" + uuid4().hex)
    directory.mkdir()
    try:
        yield directory
    finally:
        shutil.rmtree(directory)


class SplitSwitchExecution(TestCase):
    def test_48_native_trial_indices_and_72_case_reference_indices(self):
        self.assertEqual(tuple(design.case_ids()), tuple(range(48)))
        for i in range(48):
            case.check_index(i)
            spec = design.case_spec(i)
            self.assertEqual(case.control_pin(spec), design.evidence()[str(spec["control_case_index"])]["portable_sha256"])
            self.assertEqual(spec["control_case_index"], (i // 6) * 9 + 6 + i % 3)
            self.assertEqual(spec["strong_control_case_index"], (i // 6) * 9 + 3 + i % 3)
        for bad in (True, -1, 48, 71):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                case.check_index(bad)

    def test_per_edge_saved_grid_measures_both_split_arms(self):
        default = design.HERE.parent / (design.ACQUISITION_NAME + "_RESULTS") / "collect_827610" / "study_report.json"
        result = Path(os.environ.get("PAM4_STRONG_REPORT", default)).parent / "case-3"
        measure = result / "measurements.json"
        phase = result / "phase_receipt.json"
        native = design.strong_evidence()["3"]
        self.assertEqual(case.digest(measure), native["measurements_sha256"])
        self.assertEqual(case.digest(phase), native["phase_sha256"])
        rows = case.read(measure)["rows"]
        self.assertEqual(len(rows), 12)
        for i in (0, 3):
            data, metadata = design.build(i)
            _, bound = case.bound_input(i, metadata["portable_sha256"])
            facts = dict(settings=bound["diagnostic"], wave=bound["wave"])
            case.verify_sample_path(rows, facts)
            altered = deepcopy(rows)
            altered[0]["sample_path"]["main"]["nodes"]["hold"]["positive_V"] += 0.01
            with self.assertRaises(ValueError):
                case.verify_sample_path(altered, facts)

    def test_closed_pilot_retry_native_merge_and_wrong_input(self):
        self.assertEqual(run.verify_closed_predecessor(), run.RECOVERY_MERGE)
        with fixture_dir() as tmp:
            wrong = Path(tmp).resolve() / "merge_receipt.json"
            wrong.write_text("{}", encoding="ascii")
            with patch.dict(os.environ, {"PAM4_RECOVERY_MERGE": str(wrong)}), self.assertRaises(ValueError):
                run.verify_closed_predecessor()

    def test_last_case_invokes_native_runner_once_with_9000_seconds(self):
        with fixture_dir() as root:
            (root / "approval.json").write_text("{}", encoding="ascii")
            (root / "submission.json").write_text("{}", encoding="ascii")
            source = case.parent.stack()[3]
            kit = source.base.run.__globals__["original"].model_preflight
            env = {"PAM4_PDK_ROOT": str(root)}
            approval = case.read(case.AUTH)
            # Directory fsync in the native writer is Linux-specific.
            writer = queue.io.atomic if os.name == "nt" else case.save
            with (patch.object(case, "MANIFEST", root / "approval.json"),
                  patch.object(case, "save", writer),
                  patch.dict(os.environ, env),
                  patch.object(kit, "verify_private_kit", return_value={"model_root": "/fixture/models"}),
                  patch.object(source.common, "environment", return_value=("fixture-solver", {})),
                  patch.object(source.common, "run_classic") as solver):
                case.execute(root, 47, "907700", {"job_id": "907001"}, approval)
                solver.assert_called_once()
                args, kwargs = solver.call_args
                self.assertEqual(args[3:5], (9000, "fixture-solver"))
                self.assertEqual(kwargs["max_solver_file_bytes"], case.parent.MAX_FILE)
                facts = case.read(root / "case-47" / "case.json")
                self.assertEqual((facts["case_index"], facts["array_task_id"]), (47, 47))
                self.assertEqual(facts["portable_sha256"], approval["portable_sha256"]["47"])
                self.assertEqual(facts["settings"]["case"]["study_mode"], "LOW_ONLY")
                with self.assertRaises(FileExistsError):
                    case.execute(root, 47, "907701", {"job_id": "907001"}, approval)
                solver.assert_called_once()

    def test_reserved_case_cannot_collide_or_execute_on_recovery(self):
        with fixture_dir() as tmp:
            root = Path(tmp).resolve()
            with run.case_lock(root, 47):
                with self.assertRaises(FileExistsError):
                    with run.case_lock(root, 47):
                        self.fail("duplicate owner")
                with run.case_lock(root, 0):
                    self.assertTrue((root / "target-analyzing-47").is_dir())
            approval = root / "approval.json"
            approval.write_text("{}", encoding="ascii")
            ticket = {"approval_sha256": case.digest(approval)}
            with patch.object(run, "verify_approval", return_value={}), patch.object(queue, "checked_receipt", return_value=ticket), patch.object(case, "execute") as execute:
                with self.assertRaisesRegex(ValueError, "No existing"):
                    run.run(root, 47, recover=True)
                with self.assertRaisesRegex(ValueError, "Unknown"):
                    run.run(root, 48, recover=True)
                execute.assert_not_called()

    def test_root_and_unchanged_approved_template(self):
        with fixture_dir() as tmp:
            home = Path(tmp).resolve()
            root = home / "ecen720_28nm" / "runs" / queue.ROOT_NAME
            root.mkdir(parents=True)
            self.assertEqual(queue.validate_root(root, home), root)
            alt = root.with_name(queue.ROOT_NAME + ".other")
            alt.mkdir()
            with self.assertRaises(ValueError):
                queue.validate_root(alt, home)
            path = root / "approval.json"
            expected = {"approved": False, "root": str(root), "cases": 48}
            approved = dict(expected, approved=True)
            path.write_text(json.dumps(approved), encoding="ascii")
            original = path.read_bytes()
            with patch.object(run, "approval_record", return_value=expected):
                self.assertEqual(run.approval_template(root), approved)
                self.assertEqual(path.read_bytes(), original)
                path.write_text(json.dumps(dict(approved, cases=72)), encoding="ascii")
                with self.assertRaises(ValueError):
                    run.approval_template(root)

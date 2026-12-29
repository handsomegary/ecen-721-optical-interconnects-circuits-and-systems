"""Native pin, aperture, boundary and replay tests for the main-assist study."""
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
    directory = Path(gettempdir()).resolve() / ("main-assist-run-" + uuid4().hex)
    directory.mkdir()
    try:
        yield directory
    finally:
        shutil.rmtree(directory)


class MainAssistExecution(TestCase):
    def test_48_native_trial_indices_and_72_case_reference_indices(self):
        self.assertEqual(tuple(design.case_ids()), tuple(range(48)))
        for i in range(48):
            case.check_index(i)
            spec = design.case_spec(i)
            self.assertEqual(case.control_pin(spec), design.evidence()[str(spec["control_case_index"])]["portable_sha256"])
            self.assertEqual(spec["control_case_index"], (i // 6) * 6 + i % 3)
            self.assertEqual(spec["both_control_case_index"], (i // 6) * 9 + 6 + i % 3)
        for bad in (True, -1, 48, 71):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                case.check_index(bad)

    @staticmethod
    def synthetic_witness(wave, conversion, mode):
        # Independent rail values at each ideal timing point. All source transitions span 1 ps.
        records = {}
        for name, at in case.witness_schedule(wave, conversion).items():
            if at < 0:
                records[name] = None
                continue
            on = 0. if name in ("opens_pre","main_post") else .45 if name in ("opens_mid","main_mid") else .9
            extra = 0.
            if mode == "EARLY_OFF" and name in ("slot_start","opens_post","early_pre"):
                extra = .9
            if mode == "EARLY_OFF" and name in ("opens_mid","early_mid"):
                extra = .45
            levels = dict(zip(case.CLOCK_NODES, (on, .9-on, extra, .9-extra)))
            levels.update(mp=.495, mn=.405, lp=.475, ln=.425, inp=.49, inn=.41)
            sample = {k:[v,v] for k,v in levels.items()}
            records[name] = case.witness_record(at, [at,at], sample, wave, conversion, mode)
        return records

    def test_per_edge_saved_grid_replays_native_and_checks_assist(self):
        result = run.control_report_path().parent / "case-0"
        measure = result / "measurements.json"
        phase = result / "phase_receipt.json"
        native = design.evidence()["0"]
        self.assertEqual(case.digest(measure), native["measurements_sha256"])
        self.assertEqual(case.digest(phase), native["phase_sha256"])
        for i in (0, 3):
            _, metadata = design.build(i)
            _, bound = case.bound_input(i, metadata["portable_sha256"])
            facts = dict(settings=bound["diagnostic"], wave=bound["wave"])
            rows = case.read(measure)["rows"]
            self.assertEqual(len(rows), 12)
            mode = facts["settings"]["study_mode"]
            for row in rows:
                row["assist_witness"] = self.synthetic_witness(facts["wave"], row["conversion"], mode)
            case.verify_sample_path(rows, facts)
            for label in ("clock", "plate", "omitted", "aperture", "wrong_mode"):
                with self.subTest(i=i, test=label):
                    changed = deepcopy(rows)
                    w = changed[1]["assist_witness"]
                    if label == "clock":
                        w["early_mid"]["bracket_voltage"]["ti_assist"][0] += .2
                    elif label == "plate":
                        w["early_post"]["nodes"]["secondary_main"]["cm_V"] += .01
                    elif label == "omitted":
                        del w["opens_mid"]
                    elif label == "aperture":
                        changed[0]["sample_path"]["main"]["nodes"]["hold"]["positive_V"] += .01
                    else:
                        other = "EARLY_OFF" if mode == "PARKED" else "PARKED"
                        changed[1]["assist_witness"] = self.synthetic_witness(facts["wave"],1,other)
                    with self.assertRaises(ValueError):
                        case.verify_sample_path(changed, facts)

    def test_full_train_checks_parked_glitch_and_native_pwl(self):
        _, meta = design.build(3)
        wave = dict(meta["wave"], stop_s=1.2e-9)
        dt = wave["strobe_s"]
        times = [i*dt for i in range(round(wave["stop_s"]/dt)+1)]
        clock = design._clock_library()
        opened = 569e-12 - wave["period_s"]
        main = clock.clock_points(opened, 65e-12-opened, wave["period_s"], wave["stop_s"])
        early = clock.clock_points(opened, 59e-12-opened, wave["period_s"], wave["stop_s"])
        track = [case.point_value(main,t) for t in times]
        for mode in design.MODES:
            aux = [case.point_value(early,t) for t in times] if mode == "EARLY_OFF" else [0.]*len(times)
            values = dict(track=track, trackb=[.9-v for v in track], ti_assist=aux, ti_assistb=[.9-v for v in aux])
            proof = case.clock_train(times, values, wave, mode)
            self.assertEqual(proof["samples"], len(times))
            bad = deepcopy(proof)
            bad["rails"]["track"]["max_error_V"] += .1
            with self.assertRaises(ValueError):
                case.verify_clock_train(bad, wave, mode)
            aux[round(200e-12/dt)] = .8
            with self.assertRaises(ValueError):
                case.clock_train(times, values, wave, mode)

    def test_closed_split_result_and_wrong_comparison(self):
        self.assertEqual(run.verify_closed_predecessor(), run.SPLIT_COMPARISON_SHA)
        with fixture_dir() as tmp:
            wrong = Path(tmp).resolve() / "paired_comparison.json"
            wrong.write_text("{}", encoding="ascii")
            with patch.dict(os.environ, {"PAM4_SPLIT_COMPARISON": str(wrong)}), self.assertRaises(ValueError):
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
                self.assertEqual(facts["settings"]["case"]["study_mode"], "EARLY_OFF")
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

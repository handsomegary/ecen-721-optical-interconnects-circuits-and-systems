"""Use the sealed native PWL points as an independent synthetic PSF fixture for runner tests."""
from bisect import bisect_right
from contextlib import contextmanager, ExitStack, redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import shutil
import sys
from tempfile import gettempdir
import unittest
from unittest import mock
from uuid import uuid4

import vm_clock as vm


@contextmanager
def temporary_run():
    base = Path(gettempdir()).resolve()
    run = base / ("pam4-clock-test-" + uuid4().hex)
    run.mkdir()
    try:
        yield run
    finally:
        if run.resolve().parent != base or run.is_symlink():
            raise ValueError("Unexpected test directory")
        shutil.rmtree(run)


def interpolated(f):
    ts = [i * f["strobe_s"] for i in range(round(f["stop_s"] / f["strobe_s"]) + 1)]
    values = {"time": ts}
    for s in f["sets"]:
        for name, points in s["clocks"].items():
            times = [p[0] for p in points]
            out = []
            for t in ts:
                j = min(len(points) - 1, bisect_right(times, t))
                t0, v0 = points[j - 1]
                t1, v1 = points[j]
                out.append(v0 + (t - t0) / (t1 - t0) * (v1 - v0))
            values[s["label"] + "_" + name] = out
    return values


def write_psf(path, values):
    with path.open("w", encoding="ascii", newline="\n") as out:
        out.write('HEADER\n"PSFversion" "1.00"\nTYPE\n"timeType" FLOAT DOUBLE PROP("units" "s")\n'
                  '"nodeType" FLOAT DOUBLE PROP("units" "V")\nSWEEP\n"time" "timeType"\nTRACE\n')
        for node in values:
            if node != "time":
                out.write(f'"{node}" "nodeType"\n')
        out.write("VALUE\n")
        for i in range(len(values["time"])):
            out.write("".join(f'"{node}" {volts[i]:.16g}\n' for node, volts in values.items()))
        out.write("END\n")


class ClockSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.f = vm.read(vm.HERE / "clock_stimuli.json")
        cls.values = interpolated(cls.f)

    def test_cli_requires_subcommand_and_verifies_package(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            vm.main([])
        self.assertEqual(error.exception.code, 2)
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(vm.main(["verify"]), 0)
        info = json.loads(output.getvalue())
        self.assertEqual(info["python_version"], vm.platform.python_version())
        self.assertEqual((info["sets"], info["primary_clock_sources"]), (7, 112))

    def test_probe_reads_native_subprocess_output_before_solver_launch(self):
        original_run = vm.subprocess.run

        def process(argv, **kwargs):
            if argv == ["spectre", "-W"]:
                self.assertEqual(set(kwargs), {"stdout", "stderr", "universal_newlines", "timeout"})
                return original_run([sys.executable, "-B", "-c",
                                     "import sys; sys.stderr.write('Spectre 18.1.0')"], **kwargs)
            self.assertIn("+mt=1", argv)
            self.assertEqual(kwargs["pass_fds"], (5,))
            return vm.subprocess.CompletedProcess(argv, 17)

        with temporary_run() as root, ExitStack() as mocks:
            args = type("Args", (), dict(busy_solver_cores=1, observed_at=100., cpu=3))()
            mocks.enter_context(mock.patch.object(vm.time, "time", return_value=101))
            mocks.enter_context(mock.patch.object(vm.os, "sched_getaffinity", return_value={3}, create=True))
            mocks.enter_context(mock.patch.object(vm.shutil, "which", return_value="spectre"))
            cmd = mocks.enter_context(mock.patch.object(vm.subprocess, "run", side_effect=process))
            with self.assertRaisesRegex(ValueError, "solver failed"):
                vm.run(root, args, self.f, "test_pin", 5)
            self.assertEqual(cmd.call_count, 2)
            self.assertEqual(vm.read(root / "intent.json")["version"], "Spectre 18.1.0")
            self.assertEqual(vm.read(root / "solver.json")["exit"], 17)
            self.assertFalse((root / "measurements.json").exists())

    def test_failed_atomic_replace_keeps_previous_receipt_and_cleans_temporary(self):
        with temporary_run() as root:
            receipt = root / "receipt.json"
            vm.persist(receipt, {"revision": 1})
            with mock.patch.object(vm.os, "replace", side_effect=OSError("interrupted")):
                with self.assertRaisesRegex(OSError, "interrupted"):
                    vm.persist(receipt, {"revision": 2})
            self.assertEqual(vm.read(receipt), {"revision": 1})
            self.assertEqual(list(root.iterdir()), [receipt])

    def test_112_native_pwls_and_seven_distinct_schedules(self):
        self.assertEqual(vm.digest(vm.HERE / "psf_ascii.py"), vm.READER_PIN)
        deck = vm.render(self.f)
        self.assertEqual(deck.count(b" type=pwl "), 112)
        self.assertEqual(deck.count(b"\nsave "), 112)
        self.assertNotIn(b"include", deck.lower())
        report = vm.measure(self.f, self.values)
        self.assertTrue(report["passed"])
        self.assertEqual({s["label"] for s in report["sets"]}, vm.LEVELS.keys())
        for s in report["sets"]:
            self.assertEqual(set(s["measured_order"]), set(range(8)))
            self.assertGreaterEqual(len(s["edges"]), 16)
            self.assertTrue(all(abs(row["absolute_error_ps"] - s["phase_shift_ps"]) < 1e-6 for row in s["edges"]))
            self.assertTrue(all(abs(row["width_90_10_ps"] - .8 * s["turnoff_slew_ps"]) < 1e-6 for row in s["edges"]))
            for row in s["edges"]:
                for cross, left, right in row["time_and_brackets_s"].values():
                    self.assertTrue(left <= cross <= right)

    def test_wrong_clock_and_strobe_are_detected(self):
        data = dict(self.values)
        data["phase_2_ti_phi1_0"] = data["control_ti_phi1_0"]
        report = vm.measure(self.f, data)
        self.assertFalse(report["passed"])
        self.assertEqual([s["label"] for s in report["sets"] if not s["passed"]], ["phase_2"])
        data["time"] = data["time"][:-2]
        with self.assertRaisesRegex(ValueError, "grid"):
            vm.measure(self.f, data)

    def test_capacity_and_native_version_command(self):
        vm.check_budget(19, 100, 3, 130, {2, 3})
        for args in ((20, 100, 3, 130, {2, 3}), (1, 0, 3, 130, {2, 3}),
                     (1, 140, 3, 130, {2, 3}), (1, 100, 4, 130, {2, 3})):
            with self.assertRaises(ValueError):
                vm.check_budget(*args)
        with temporary_run() as temp, ExitStack() as mocks:
            args = type("Args", (), dict(busy_solver_cores=1, observed_at=100., cpu=3))()
            mocks.enter_context(mock.patch.object(vm.time, "time", return_value=101))
            mocks.enter_context(mock.patch.object(vm.os, "sched_getaffinity", return_value={3}, create=True))
            mocks.enter_context(mock.patch.object(vm.shutil, "which", return_value="spectre"))
            cmd = mocks.enter_context(mock.patch.object(vm.subprocess, "run", return_value=
                                       vm.subprocess.CompletedProcess(["spectre", "-W"], 0, "23.1.0", "")))
            with self.assertRaisesRegex(ValueError, "18.1"):
                vm.run(Path(temp), args, self.f, "test_pin", 5)
            self.assertEqual(cmd.call_count, 1)
            self.assertFalse(list(Path(temp).iterdir()))

    def test_native_ascii_collection_receipt_and_idempotent_cleanup(self):
        with temporary_run() as temp:
            root = Path(temp)
            manifest = "test-manifest"
            (root / "bench.scs").write_bytes(vm.render(self.f))
            vm.persist(root / "intent.json", dict(manifest_sha256=manifest, bench_sha256=vm.digest(root / "bench.scs"),
                                                  version="18.1.0 synthetic fixture"))
            raw = root / "raw"
            raw.mkdir()
            write_psf(raw / "tranResponse.tran", self.values)
            (root / "bench.scs.tranResponse.srf").write_bytes(b"fixture sidecar")
            keep = root / "unrelated.txt"
            keep.write_text("must survive", encoding="ascii")
            vm.persist(root / "solver.json", dict(exit=0, intent_sha256=vm.digest(root / "intent.json"),
                                                  raw_inventory=vm.raw_inventory(root)))
            with mock.patch.object(vm, "retire", side_effect=RuntimeError("interrupted after analysis")):
                with self.assertRaisesRegex(RuntimeError, "interrupted"):
                    vm.collect(root, self.f, manifest)
            extra = raw / "late.asc"
            extra.write_text("do not remove", encoding="ascii")
            with self.assertRaisesRegex(ValueError, "changed waveform"):
                vm.collect(root, self.f, manifest)
            self.assertTrue(extra.exists())
            extra.unlink()
            self.assertTrue(vm.collect(root, self.f, manifest))
            self.assertFalse(raw.exists())
            self.assertFalse((root / "bench.scs.tranResponse.srf").exists())
            self.assertTrue(keep.exists())
            self.assertTrue((root / "retirement.json").exists())
            with mock.patch.object(vm.subprocess, "run", side_effect=AssertionError("duplicate solver")):
                self.assertTrue(vm.run(root, None, self.f, manifest, -1))
            measured = root / "measurements.json"
            measured.write_text(json.dumps(dict(vm.read(measured), passed=False)), encoding="ascii")
            with self.assertRaisesRegex(ValueError, "measurements"):
                vm.collect(root, self.f, manifest)


if __name__ == "__main__":
    unittest.main()

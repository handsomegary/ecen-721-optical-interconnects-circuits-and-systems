"""Run or collect one 1-core native Spectre 18.1 clock fixture on the Linux VM."""
import argparse
import contextlib
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time

import psf_ascii


HERE = Path(__file__).resolve().parent
PROFILE = "ideal_clock_sources"
SCHEMA = "pam4_vm_clock_smoke_20261129"
LEVELS = dict(control=(0., 1.), phase_0=(-2., 1.), phase_1=(.375, 1.), phase_2=(2., 1.),
              edge_0=(0., .5), edge_1=(0., 2.), edge_2=(0., 4.))
NODES = {f"ti_phi1{bar}_{g}" for bar in ("", "b") for g in range(8)}
READER_PIN = "a8aa137139c040525a825c315178cdf6fbcd8708d7eb53747d879faec3f30ad5"
RAW_LIMIT = 64 * 1024 ** 2


def need(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def persist(path, data):
    """Preserve finished artifacts across a partial write."""
    blob = (json.dumps(data, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp_path = Path(temp.name)
        temp.write(blob)
        temp.flush()
        os.fsync(temp.fileno())
    try:
        os.replace(temp_path, path)
        if hasattr(os, "O_DIRECTORY"):
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        with contextlib.suppress(FileNotFoundError):
            temp_path.unlink()


def read(path):
    return json.loads(path.read_bytes())


def sealed_fixture():
    manifest = HERE / "SHA256SUMS.txt"
    seen = set()
    for line in manifest.read_text(encoding="ascii").splitlines():
        pin, name = line.split("  ", 1)
        need(name not in seen and Path(name).name == name and not (HERE / name).is_symlink()
             and digest(HERE / name) == pin, "Invalid package manifest entry")
        seen.add(name)
    need({"AUTHORIZATION.json", "clock_stimuli.json", "vm_clock.py", "psf_ascii.py"} <= seen
         and digest(HERE / "psf_ascii.py") == READER_PIN, "Missing sealed fixture or native PSF reader")
    auth = read(HERE / "AUTHORIZATION.json")
    need(auth["target"] == "vm" and auth["model_profile"] == PROFILE
         and auth["clock_stimuli_sha256"] == digest(HERE / "clock_stimuli.json"),
         "VM authorization, model profile, or fixture identity differs")
    f = read(HERE / "clock_stimuli.json")
    need(f["schema"] == SCHEMA and f["vdd_V"] == .9 and f["ui_s"] == 1 / 112e9
         and f["bank_period_s"] == 8 / 112e9 and f["nominal_master_s"] == 38e-12
         and f["stop_s"] == 210e-12 and f["strobe_s"] == .05e-12, "Unexpected fixture timing")
    need(len(f["sets"]) == 7 and {s["label"] for s in f["sets"]} == LEVELS.keys(), "Missing timing trials")
    for s in f["sets"]:
        need((s["phase_shift_ps"], s["turnoff_slew_ps"]) == LEVELS[s["label"]]
             and set(s["clocks"]) == NODES and re.fullmatch(r"[0-9a-f]{64}", s["portable_sha256"]),
             "Incomplete or unbound clock set")
        for pairs in s["clocks"].values():
            need(len(pairs) >= 3 and pairs[0][0] == 0 and pairs[-2][0] < f["stop_s"] <= pairs[-1][0]
                 and all(math.isfinite(t) and 0 <= v <= .9 for t, v in pairs)
                 and all(a[0] < b[0] for a, b in zip(pairs, pairs[1:])), "Invalid native PWL")
    return f, digest(manifest)


def render(fixture):
    lines = ["simulator lang=spectre", "global 0"]
    for clock_set in fixture["sets"]:
        for short, points in sorted(clock_set["clocks"].items()):
            node = clock_set["label"] + "_" + short
            wave = [f"{t:.17g} {v:.17g}" for t, v in points]
            chunks = [" ".join(wave[i:i + 12]) for i in range(0, len(wave), 12)]
            pwl = (" " + chr(92) + "\n  ").join(chunks)
            lines.extend([f"V_{node} ({node} 0) vsource type=pwl wave=[{pwl}]",
                          f"R_{node} ({node} 0) resistor r=1G", "save " + node])
    lines.extend(["saveOptions options save=selected",
                  "tranResponse tran stop=210p maxstep=50f strobeperiod=50f strobeoutput=strobeonly"])
    return ("\n".join(lines) + "\n").encode("ascii")


def crossing_series(ts, vs, threshold):
    result = []
    for i in range(1, len(ts)):
        v0, v1 = vs[i - 1], vs[i]
        if v0 > threshold >= v1:
            offset = (threshold - v0) / (v1 - v0)
            result.append((ts[i - 1] + offset * (ts[i] - ts[i - 1]), ts[i - 1], ts[i]))
    return result


def measure(fixture, values):
    ts = values["time"]
    stop, step, ui = fixture["stop_s"], fixture["strobe_s"], fixture["ui_s"]
    need(len(ts) == 1 + round(stop / step) and all(abs(t - i * step) <= .005 * step for i, t in enumerate(ts)),
         "PSF strobe grid is incomplete or not at the requested 50 fs")
    reports = []
    for s in fixture["sets"]:
        shift = s["phase_shift_ps"] * 1e-12
        slew = s["turnoff_slew_ps"] * 1e-12
        start = fixture["nominal_master_s"] + shift
        slots = [i for i in range(math.ceil(stop / ui)) if start + i * ui + slew / 2 < stop]
        window = (start - ui / 2, min(stop, start + (slots[-1] + .5) * ui))
        edges, order = [], []
        comp_peak = 0.
        for bank in range(8):
            prefix = s["label"] + "_ti_phi1"
            v, vb = values[f"{prefix}_{bank}"], values[f"{prefix}b_{bank}"]
            need(len(v) == len(vb) == len(ts) and all(math.isfinite(n) for series in (v, vb) for n in series),
                 "Missing or nonfinite clock voltage")
            comp_peak = max(comp_peak, max(abs(a + b - .9) for a, b in zip(v, vb)))
            series = [crossing_series(ts, v, fraction * .9) for fraction in (.9, .5, .1)]
            order.extend((mid, bank) for mid, _, _ in series[1] if window[0] <= mid < window[1])
            for slot in slots[bank::8]:
                command = start + slot * ui
                hits = [[p for p in col if abs(p[0] - command) < ui / 2] for col in series]
                row = dict(slot=slot, bank=bank, nominal_s=command - shift, command_s=command)
                if all(len(h) == 1 for h in hits):
                    high, mid, low = (h[0] for h in hits)
                    width = (low[0] - high[0]) * 1e12
                    error = (mid[0] - command) * 1e12
                    brackets = {"90_percent": list(high), "50_percent": list(mid), "10_percent": list(low)}
                    row.update(midpoint_s=mid[0], time_and_brackets_s=brackets, command_error_ps=error,
                               absolute_error_ps=(mid[0] - row["nominal_s"]) * 1e12, width_90_10_ps=width,
                               pass_timing=abs(error) <= .05 and abs(width - .8 * s["turnoff_slew_ps"]) <= .075)
                else:
                    row.update(pass_timing=False, crossing_counts=[len(h) for h in hits])
                edges.append(row)
        actual = [g for _, g in sorted(order)]
        expected = [i % 8 for i in slots]
        reports.append(dict(label=s["label"], portable_sha256=s["portable_sha256"], measured_order=actual,
                            expected_order=expected, phase_shift_ps=s["phase_shift_ps"],
                            turnoff_slew_ps=s["turnoff_slew_ps"], max_complement_error_V=comp_peak,
                            edges=sorted(edges, key=lambda r: r["slot"]),
                            passed=actual == expected and comp_peak <= .001 and all(r["pass_timing"] for r in edges)))
    return dict(schema=SCHEMA, model_profile=PROFILE, target="vm", solver_threads=1, sets=reports,
                command_midpoint_tolerance_ps=.05, width_90_10_tolerance_ps=.075, complement_tolerance_V=.001,
                passed=all(r["passed"] for r in reports))


def raw_inventory(root):
    raw = root / "raw"
    need(raw.is_dir() and not raw.is_symlink(), "Missing native raw directory")
    paths = list(raw.rglob("*"))
    for name in ("bench.scs.tranResponse.srf", "tranResponse.srf"):
        extra = root / name
        if extra.exists() or extra.is_symlink():
            paths.append(extra)
    need(all(not p.is_symlink() and (p.is_dir() or p.is_file()) for p in paths), "Unexpected raw object")
    files = [p for p in paths if p.is_file()]
    need(sum(p.stat().st_size for p in files) <= 2 * RAW_LIMIT, "Oversized smoke result")
    return {p.relative_to(root).as_posix(): dict(bytes=p.stat().st_size, sha256=digest(p)) for p in files}


def retire(root, inventory, measurement_pin):
    receipt = root / "retirement.json"
    if receipt.exists():
        saved = read(receipt)
        need(saved == dict(measurements_sha256=measurement_pin, removed=inventory),
             "Existing retirement receipt differs")
        return
    need(digest(root / "measurements.json") == measurement_pin, "Measurement identity changed")
    raw = root / "raw"
    current = raw_inventory(root) if raw.exists() or raw.is_symlink() else {}
    for name in ("bench.scs.tranResponse.srf", "tranResponse.srf"):
        extra = root / name
        if extra.exists() and name not in current:
            need(not extra.is_symlink() and extra.is_file(), "Changed extra transient")
            current[name] = dict(bytes=extra.stat().st_size, sha256=digest(extra))
    need(all(inventory.get(k) == v for k, v in current.items()), "New or changed waveform after analysis")
    for name in current:
        (root / name).unlink()
    if raw.is_dir():
        for directory in sorted(raw.rglob("*"), key=lambda p: len(p.parts), reverse=True):
            directory.rmdir()
        raw.rmdir()
    persist(receipt, dict(measurements_sha256=measurement_pin, removed=inventory))


def collect(root, fixture, manifest_pin):
    intent, status = read(root / "intent.json"), read(root / "solver.json")
    need(intent["manifest_sha256"] == manifest_pin and intent["bench_sha256"] == digest(root / "bench.scs")
         and status["intent_sha256"] == digest(root / "intent.json") and status["exit"] == 0,
         "Missing successful run or changed input identity")
    measured = root / "measurements.json"
    verified = root / "analysis_verified.json"
    if verified.exists():
        result = read(measured)
        need(result["solver_sha256"] == digest(root / "solver.json") and result["schema"] == SCHEMA
             and result["manifest_sha256"] == manifest_pin
             and read(verified)["measurements_sha256"] == digest(measured), "Existing measurements differ from run")
    else:
        inventory = status["raw_inventory"]
        need(raw_inventory(root) == inventory, "Native traces changed since solver exit")
        traces = [p for p in inventory if p.startswith("raw/") and p.split("/")[-1] in
                  ("tranResponse.tran", "tranResponse.tran.tran")]
        need(len(traces) == 1, "Expected one native transient")
        psf = psf_ascii.parse_file(root / traces[0])
        clocks = {s["label"] + "_" + n for s in fixture["sets"] for n in NODES}
        need(psf.sha256 == inventory[traces[0]]["sha256"] and psf.sweep_names == ["time"]
             and psf.unit("time") == "s" and all(psf.unit(n) == "V" and n in psf.values for n in clocks),
             "Wrong native PSF sweep, identity, or clock units")
        result = measure(fixture, psf.values)
        result.update(manifest_sha256=manifest_pin, bench_sha256=intent["bench_sha256"], spectre=intent["version"],
                      solver_sha256=digest(root / "solver.json"), trace_sha256=psf.sha256)
        persist(measured, result)
        need(read(measured) == result, "Could not verify durable measurements")
    pin = digest(measured)
    binding = dict(measurements_sha256=pin, solver_sha256=digest(root / "solver.json"))
    if verified.exists():
        need(read(verified) == binding, "Changed verified measurements")
    else:
        # Raw is still intact until this binding has reached durable storage.
        need(raw_inventory(root) == status["raw_inventory"], "Missing raw before measurement verification")
        persist(verified, binding)
    retire(root, status["raw_inventory"], pin)
    return result["passed"]


def check_budget(busy, at, cpu, now, allowed):
    need(0 <= busy <= 24 and 0 <= now - at <= 60 and 24 - busy - 4 >= 1
         and cpu in allowed, "A fresh VM-wide solver count, one available CPU, and four reserved cores are required")


@contextlib.contextmanager
def vm_lock():
    import fcntl
    path = Path.home() / ".ecen721_pam4_vm.lock"
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield fd
    finally:
        os.close(fd)


def run(root, args, fixture, manifest_pin, lock_fd):
    if (root / "solver.json").exists():
        return collect(root, fixture, manifest_pin)
    need(not any(root.iterdir()), "Unfinished or occupied run directory; preserve and inspect its existing artifacts")
    allowed = os.sched_getaffinity(0)
    check_budget(args.busy_solver_cores, args.observed_at, args.cpu, time.time(), allowed)
    executable = shutil.which("spectre")
    need(executable is not None, "Native Spectre is unavailable")
    version = subprocess.run([executable, "-W"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             universal_newlines=True, timeout=30)
    banner = (version.stdout + version.stderr).strip()
    need(version.returncode == 0 and re.search(r"\b18\.1(?:\.\d+)*\b", banner), "Spectre 18.1 is required")
    bench = root / "bench.scs"
    with bench.open("xb") as f:
        f.write(render(fixture))
    check_budget(args.busy_solver_cores, args.observed_at, args.cpu, time.time(), allowed)
    argv = [executable, "-64", "+mt=1", "bench.scs", "-format", "psfascii",
            "-raw", "raw", "+log", "spectre.log", "+lqtimeout", "30"]
    persist(root / "intent.json", dict(manifest_sha256=manifest_pin, bench_sha256=digest(bench), version=banner,
                                      python_version=platform.python_version(), solver_threads=1,
                                      cpu=args.cpu, vm_busy_solver_cores=args.busy_solver_cores,
                                      observation_utc_epoch=args.observed_at, model_profile=PROFILE, argv=argv))
    env = dict(os.environ, OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    with (root / "console.log").open("xb") as log:
        try:
            # A parent interruption also leaves this lock held for the rest of the solver lifetime.
            outcome = subprocess.run(argv, cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT,
                                     timeout=180, pass_fds=(lock_fd,),
                                     preexec_fn=lambda: os.sched_setaffinity(0, {args.cpu}))
            code = outcome.returncode
        except subprocess.TimeoutExpired:
            code = 124
    status = dict(exit=code, intent_sha256=digest(root / "intent.json"))
    if code == 0:
        status["raw_inventory"] = raw_inventory(root)
    persist(root / "solver.json", status)
    need(code == 0, "Native solver failed; retained all artifacts")
    return collect(root, fixture, manifest_pin)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("verify", help="Verify the portable fixture, profile and package without starting a solver")
    for name in ("run", "collect"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--run-dir", required=True, type=Path)
        if name == "run":
            cmd.add_argument("--busy-solver-cores", required=True, type=int)
            cmd.add_argument("--observed-at", required=True, type=float)
            cmd.add_argument("--cpu", required=True, type=int)
    args = parser.parse_args(argv)
    if args.command is None:
        parser.error("choose verify, run, or collect")
    fixture, pin = sealed_fixture()
    if args.command == "verify":
        print(json.dumps(dict(target="vm", python_version=platform.python_version(), model_profile=PROFILE, manifest_sha256=pin,
                              clock_stimuli_sha256=digest(HERE / "clock_stimuli.json"),
                              sets=len(fixture["sets"]), primary_clock_sources=len(NODES) * len(fixture["sets"]))))
        return 0
    need(sys.platform == "linux" and not any(k in os.environ for k in ("SLURM_JOB_ID", "SLURM_ARRAY_JOB_ID")),
         "VM clock smoke runs on native Linux outside Slurm")
    os.umask(0o077)
    root = args.run_dir
    need(not root.is_symlink(), "Unexpected run directory alias")
    root = root.resolve()
    need(root != HERE and HERE not in root.parents, "Use a private run directory outside the package")
    with vm_lock() as lock_fd:
        if args.command == "run":
            root.mkdir(mode=0o700, exist_ok=True)
            passed = run(root, args, fixture, pin, lock_fd)
        else:
            passed = collect(root, fixture, pin)
    print(json.dumps(dict(passed=passed, measurements_sha256=digest(root / "measurements.json"))))
    return 0 if passed else 2


if __name__ == "__main__":
    sys.exit(main())

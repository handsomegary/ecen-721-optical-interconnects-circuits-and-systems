#!/usr/bin/env python3
"""Plot only compact native-r5 collector artifacts; never read original PSF.

Usage: python analysis/plot_compact_results.py --run-dir RUN --out NEW_DIRECTORY

Dependencies: Python 3.10+, NumPy and Matplotlib (headless Agg). No SciPy,
pytest, PDK, original r5 Python methods, simulator or remote access required.
Inputs are measurements.json plus its declared held_sample_csv and available
short_waveform_csv, relocated by basename into RUN and hash/size/row checked.
Units/columns come from native/collect_r5.py's r5 collection-v1 contract.

Distributions are sampled held voltages BEFORE FFE. The phase-folded eye is
the saved/strobed AFE analog input/output over the collector's fixed 64UI
clip, not a continuous post-FFE eye or long-time BER/physical-ADC evidence.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
import hashlib
import io
import json
import math
from pathlib import Path, PurePosixPath

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

UI_S = 1.0 / 112e9  # native/collect_r5.py UI, not inferred from a waveform
FORMAT = "pn_skew_native_r5_collection_v1"
HELD_FIELDS = ("point", "holdout_index", "transmitted_symbol_index", "held_symbol_index",
               "read_s", "primary_close_s", "bank", "held_differential_V", "symbol", "ideal7bit_reconstructed_V")
SHORT_FIELDS = ("time_s", "AFE_differential_V", "AFE_commonmode_V", "AFE_input_differential_V", "CK0_V")
SHORT_UNITS = {"time_s": "s", "AFE_differential_V": "V differential", "AFE_commonmode_V": "V",
               "AFE_input_differential_V": "V differential", "CK0_V": "V"}
LIMIT_BYTES = 64 * 1024 * 1024  # compact-reader resource guard, not a course criterion
LIMITATIONS = [
    "Sampled-level distributions use held samples before FFE; no continuous post-FFE waveform is present.",
    "The analog eye uses only the predeclared 64 UI native saved/strobed AFE clip, not long-time BER evidence.",
    "Phase origin is the collector's frozen expected first validation primary read; no xcorr, phase search, or eye-quality optimization.",
    "Lines between saved samples and at display-window boundaries are display interpolation, not new simulator samples.",
    "These plots do not establish complete ADC, physical PN compensation, PVT, jitter, ENOB or course acceptance.",
    "Compact-file self-consistency checks do not independently authenticate simulator execution.",
]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def _read_bounded(path):
    path = Path(path)
    require(path.is_file() and not path.is_symlink(), "A regular compact artifact is required: " + str(path))
    require(path.stat().st_size <= LIMIT_BYTES, "Refusing oversized non-compact artifact: " + str(path))
    data = path.read_bytes()
    require(len(data) <= LIMIT_BYTES, "Compact artifact grew beyond the reader limit")
    return data


def _reject_nonfinite_json(value):
    if isinstance(value, float):
        require(math.isfinite(value), "Nonfinite measurement JSON value")
    elif isinstance(value, dict):
        for item in value.values():
            _reject_nonfinite_json(item)
    elif isinstance(value, list):
        for item in value:
            _reject_nonfinite_json(item)


def _json(data):
    result = json.loads(data.decode("utf-8-sig"))
    _reject_nonfinite_json(result)
    return result


def _artifact(run_dir, binding, fields):
    declared = binding.get("path")
    require(isinstance(declared, str), "Collector CSV path is missing")
    basename = PurePosixPath(declared.replace("\\", "/")).name
    require(basename and basename.endswith(".csv"), "Declared artifact must be a CSV")
    path = run_dir / basename
    require(path.resolve().parent == run_dir, "Compact artifact must remain in the supplied run directory")
    content = _read_bounded(path)
    sha = hashlib.sha256(content).hexdigest()
    require(sha == binding.get("sha256"), "Collector CSV SHA mismatch: " + basename)
    if "bytes" in binding:
        require(type(binding["bytes"]) is int and len(content) == binding["bytes"], "Collector CSV byte count mismatch: " + basename)
    with io.StringIO(content.decode("utf-8-sig"), newline="") as stream:
        reader = csv.DictReader(stream)
        require(tuple(reader.fieldnames or ()) == fields, "Unexpected collector CSV columns: " + basename)
        rows = list(reader)
    require(type(binding.get("rows")) is int and len(rows) == binding["rows"], "Incomplete collector CSV row count: " + basename)
    require(rows and all(set(row) == set(fields) and None not in row.values() for row in rows), "Malformed CSV row: " + basename)
    return rows, {"path": str(path), "sha256": sha, "bytes": len(content), "declared_bytes_verified": "bytes" in binding, "rows": len(rows)}


def _number(value, field):
    try:
        result = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError("Invalid numeric CSV field: " + field) from error
    require(math.isfinite(result), "Nonfinite CSV field: " + field)
    return result


def _integer(value, field):
    try:
        result = int(value)
    except (TypeError, ValueError) as error:
        raise ValueError("Integer CSV field required: " + field) from error
    return result


@dataclass(frozen=True)
class CompactData:
    measurements: dict
    held: dict
    short: dict | None
    provenance: dict


def read_compact(run_dir):
    """Read exactly the declared compact files; never enumerate or parse raw/."""
    run_dir = Path(run_dir).resolve()
    require(run_dir.is_dir(), "Run directory does not exist")
    content = _read_bounded(run_dir / "measurements.json")
    doc = _json(content)
    require(doc.get("format") == FORMAT, "A PAM4 native-r5 collection-v1 measurement is required")
    require(doc.get("measurement_complete") is True and doc.get("status") == "completed_frozen_numerical_diagnostic", "Incomplete measurement; plotting refused")
    require(doc.get("validation_fitting_performed") is False, "Unexpected validation fitting status")
    require(doc.get("complete_ADC_verified") is False, "Unexpected physical ADC qualification status")
    require(doc.get("units", {}).get("time") == "s" and doc.get("units", {}).get("held_voltage") == "V differential", "Collector voltage/time units do not match the r5 contract")
    require(doc.get("case", {}).get("kind") in ("pam4_noiseless", "pam4_noise"), "PAM4 sampled records are required, not modal probes")
    held_rows, held_proof = _artifact(run_dir, doc["held_sample_csv"], HELD_FIELDS)
    require(doc["held_sample_csv"].get("units") == "voltage V differential; time s; integer symbol indices", "Held CSV unit declaration mismatch")
    groups = {"primary": [], "secondary": []}
    for row in held_rows:
        require(row["point"] in groups, "Unknown native sampled point")
        parsed = {key: _integer(row[key], key) for key in ("holdout_index", "transmitted_symbol_index", "held_symbol_index", "bank")}
        parsed.update({key: _number(row[key], key) for key in ("read_s", "primary_close_s", "held_differential_V", "symbol", "ideal7bit_reconstructed_V")})
        groups[row["point"]].append(parsed)
    label_range = doc["validation_label_index_range"]
    require(isinstance(label_range, list) and len(label_range) == 2, "Validation label range is missing")
    for point, rows in groups.items():
        declared = doc["results"][point]
        n = declared["sample_count"]
        require(type(n) is int and len(rows) == n and n > 0, "Incomplete " + point + " held stream")
        require([row["holdout_index"] for row in rows] == list(range(n)), "Held sample order/index mismatch")
        require([row["transmitted_symbol_index"] for row in rows] == list(range(label_range[0], label_range[1]+1)), "Transmitted validation label mapping differs")
        lag = declared["integer_symbol_lag"]
        require(all(row["held_symbol_index"] == row["transmitted_symbol_index"] + lag for row in rows), "Frozen symbol lag mapping differs")
        read = [row["read_s"] for row in rows]
        require(all(b > a for a, b in zip(read, read[1:])), "Unordered held read times")
        require(math.isclose(read[0], declared["first_read_s"], rel_tol=1e-12, abs_tol=1e-18) and math.isclose(read[-1], declared["last_read_s"], rel_tol=1e-12, abs_tol=1e-18), "Held read-time coverage differs")
        voltage = np.array([row["held_differential_V"] for row in rows])
        require(math.isclose(float(voltage.min()), declared["held_min_V"], rel_tol=1e-12, abs_tol=1e-14) and math.isclose(float(voltage.max()), declared["held_max_V"], rel_tol=1e-12, abs_tol=1e-14), "Held extrema differ from measurement JSON")
        require(len({row["symbol"] for row in rows}) == 4, "Four transmitted PAM4 label classes are required")
    require([row["symbol"] for row in groups["primary"]] == [row["symbol"] for row in groups["secondary"]], "Primary/secondary transmitted labels differ")
    metadata = doc.get("short_waveform_csv", {})
    short = None
    proof = {"measurements_json": {"path": str(run_dir/"measurements.json"), "sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)}, "held_sample_csv": held_proof}
    if metadata.get("available") is True:
        require(tuple(metadata.get("columns", ())) == SHORT_FIELDS and metadata.get("units") == SHORT_UNITS, "Short native waveform columns/units mismatch")
        require(metadata.get("duration_UI") == 64, "Expected the collector's predeclared 64UI clip")
        window = metadata.get("window_s")
        require(isinstance(window, list) and len(window) == 2 and all(math.isfinite(float(x)) for x in window), "Fixed clip window is missing")
        require(math.isclose(window[1]-window[0], 64*UI_S, rel_tol=1e-10, abs_tol=1e-18), "64UI window/unit mismatch")
        rows, short_proof = _artifact(run_dir, metadata, SHORT_FIELDS)
        a = np.array([[_number(row[k], k) for k in SHORT_FIELDS] for row in rows])
        require(len(a) >= 3 and np.all(np.diff(a[:, 0]) > 0), "Short native times must strictly increase")
        require(np.allclose(a[[0,-1],0], window, rtol=1e-12, atol=1e-18), "Incomplete fixed short waveform window")
        if "native_interior_strobe_rows" in metadata:
            require(len(a) == metadata["native_interior_strobe_rows"] + 2, "Missing native interior strobe rows")
        short = {key: a[:, j] for j, key in enumerate(SHORT_FIELDS)}
        short["metadata"] = metadata
        proof["short_waveform_csv"] = short_proof
    else:
        require(metadata.get("available") is False, "Short-waveform availability must be explicit")
        proof["short_waveform_unavailable"] = metadata.get("reason", "No available native short clip")
    return CompactData(doc, groups, short, proof)


def phase_windows(short, field):
    """Fixed two-UI display windows, with no data-derived phase alignment."""
    require(field in ("AFE_differential_V", "AFE_input_differential_V"), "Only native AFE differential eye fields are supported")
    t = short["time_s"]; y = short[field]
    origin, stop = short["metadata"]["window_s"]
    windows = []
    for k in range(63):
        lo, hi = origin+k*UI_S, origin+(k+2)*UI_S
        inside = (t > lo) & (t < hi)
        times = np.concatenate(([lo], t[inside], [hi]))
        values = np.concatenate(([np.interp(lo, t, y)], y[inside], [np.interp(hi, t, y)]))
        windows.append(((times-lo)/UI_S, values))
    require(math.isclose(origin+64*UI_S, stop, rel_tol=1e-12, abs_tol=1e-18), "Fixed folding origin/window differs")
    return origin, windows


def render(run_dir, out, *, voltage_limit_V=None):
    data = read_compact(run_dir)
    output = Path(out)
    require(not output.exists() or (output.is_dir() and not any(output.iterdir())), "Plot output must be new or empty; no evidence is overwritten")
    largest = max(abs(row["held_differential_V"]) for rows in data.held.values() for row in rows)
    if voltage_limit_V is None:
        limit = max(largest*1.05, 1e-9)
    else:
        limit = _number(voltage_limit_V, "voltage_limit_V")
        require(limit > 0 and limit >= largest, "Display voltage limit would hide held samples")
    output.mkdir(parents=True, exist_ok=True)
    labels = sorted({row["symbol"] for row in data.held["primary"]})
    fig, axes = plt.subplots(1, 2, figsize=(11, 4), sharex=True)
    distribution = {}
    bins = np.linspace(-limit, limit, 65)
    for ax, point in zip(axes, ("primary", "secondary")):
        rows = data.held[point];classes = []
        for label in labels:
            samples = np.array([r["held_differential_V"] for r in rows if r["symbol"] == label])
            ax.hist(samples, bins=bins, histtype="step", linewidth=1.5, label=f"transmitted label {label:g}")
            classes.append({"transmitted_label": label, "count": len(samples), "mean_V": float(samples.mean()), "std_V": float(samples.std()), "minimum_V": float(samples.min()), "maximum_V": float(samples.max())})
        distribution[point] = {"sample_count": len(rows), "classes": classes, "units": "V differential; counts", "scope": "held samples before FFE; labels used only to color the distribution"}
        ax.set(title=f"{point}: {len(rows)} sampled holds, BEFORE FFE", xlabel="Held differential voltage (V)", ylabel="Sample count")
        ax.legend(fontsize=7);ax.grid(alpha=.2)
    fig.suptitle("Native sampled-level distributions — no continuous post-FFE eye or ADC/BER qualification")
    fig.tight_layout();fig.savefig(output/"sampled_level_distribution.png", dpi=160);plt.close(fig)
    eye = {"status": "unavailable", "reason": data.provenance.get("short_waveform_unavailable")}
    if data.short is not None:
        fig, axes = plt.subplots(1, 2, figsize=(11, 4))
        for ax, field, title in zip(axes, ("AFE_input_differential_V", "AFE_differential_V"), ("Native AFE input differential", "Native AFE output differential; before sampler/FFE")):
            origin, windows = phase_windows(data.short, field)
            for phase, values in windows:
                ax.plot(phase, values, color="#176b9e", linewidth=.65, alpha=.28)
            ax.set(xlim=(0,2), xlabel="Fixed phase from frozen expected primary read (UI)", ylabel="Differential voltage (V)", title=title)
            ax.axvline(1, color="#333333", linestyle="--", linewidth=.6);ax.grid(alpha=.2)
        fig.suptitle("Fixed-phase analog eye: 64UI native saved/strobed clip — NOT post-FFE continuous eye / BER proof", fontsize=11)
        fig.tight_layout();fig.savefig(output/"fixed_phase_analog_eye.png", dpi=160);plt.close(fig)
        eye = {"status": "plotted", "phase_origin_s": origin, "UI_s": UI_S, "source_window_s": data.short["metadata"]["window_s"],
               "source_duration_UI": 64, "overlapping_two_UI_windows": 63, "source_fields": ["AFE_input_differential_V", "AFE_differential_V"],
               "source_rows": len(data.short["time_s"]), "phase_selection": "collector-predeclared frozen expected primary read; no search/xcorr/recentering",
               "display_interpolation": "linear lines and interpolation only at fixed two-UI window boundaries; no new measurements"}
    report = {"format": "pn_skew_compact_plot_v1", "case": data.measurements["case"], "input_provenance": data.provenance,
              "source_measurement_status": data.measurements["status"], "distribution": distribution, "display_voltage_limit_V": limit,
              "histogram_bin_count": 64, "histogram_bins_are_display_only": True, "analog_eye": eye, "limitations": LIMITATIONS,
              "post_FFE_continuous_eye_available": False, "long_time_BER_evidence": False, "complete_ADC_verified": False,
              "versions": {"numpy": np.__version__, "matplotlib": matplotlib.__version__}}
    (output/"compact_plot_summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--voltage-limit-V", dest="voltage_limit_V", type=float, default=None,
                        help="Optional common histogram range +/-V; refuses to hide observed samples")
    args = parser.parse_args()
    try:
        result = render(args.run_dir, args.out, voltage_limit_V=args.voltage_limit_V)
    except (ValueError, KeyError, TypeError, OSError) as error:
        parser.exit(2, "Compact plotting refused: " + str(error) + "\n")
    print(json.dumps({"out": str(args.out), "analog_eye": result["analog_eye"]["status"],
                      "post_FFE_continuous_eye": False, "long_time_BER_evidence": False}))


if __name__ == "__main__":
    main()

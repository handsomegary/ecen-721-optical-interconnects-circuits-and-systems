#!/usr/bin/env python3
"""Reconstruct illustrative analog eyes from an existing offline model record.

Only three time traces are reconstructed; the scan, FFE fitting, quantizer and
original circuit are not rerun. Requires Python 3.10+, NumPy, SciPy (through
the existing model), Matplotlib. No PSF, PDK, Spectre, native jobs or network.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE / "model"))
import pn_skew as model


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def fixed_windows(trace, tau0_s, start_symbol=200, symbol_count=256):
    """Remove ONE known common latency, then fold at transmitted boundaries."""
    if type(start_symbol) is not int or type(symbol_count) is not int or start_symbol < 0 or symbol_count < 2:
        raise ValueError("fixed integer symbol start/count required")
    deembedded_time = trace.time_s - tau0_s
    end = (start_symbol + symbol_count) * model.UI_S
    if deembedded_time[0] > start_symbol*model.UI_S or deembedded_time[-1] < end:
        raise ValueError("model trace does not cover the fixed selected span")
    windows = []
    for symbol in range(start_symbol, start_symbol+symbol_count-1):
        lo, hi = symbol*model.UI_S, (symbol+2)*model.UI_S
        selected = (deembedded_time > lo) & (deembedded_time < hi)
        times = np.concatenate(([lo], deembedded_time[selected], [hi]))
        voltage = np.concatenate(([np.interp(lo, deembedded_time, trace.vd_V)], trace.vd_V[selected], [np.interp(hi, deembedded_time, trace.vd_V)]))
        windows.append(((times-lo)/model.UI_S, voltage))
    return windows


def render(run_dir, out=None, *, start_symbol=200, symbol_count=256):
    run_dir = Path(run_dir).resolve()
    input_path, symbols_path = run_dir/"inputs.json", run_dir/"test_symbols.csv"
    config = json.loads(input_path.read_text(encoding="utf-8"))
    if config.get("analysis_kind") != "offline_mathematical_and_illustrative_linear_behavior_only" or config.get("not_actual_r3_or_r5_link_simulation") is not True:
        raise ValueError("an explicitly illustrative offline model record is required")
    if config.get("noise") != "none supplied; no invented measured noise, sigma, bandwidth or 20-seed noise claims":
        raise ValueError("this fixed reconstruction supports the recorded noiseless demonstration only")
    if not np.isclose(config["UI_s"], model.UI_S, rtol=1e-13, atol=0) or config["baud_Hz"] != model.BAUD_HZ:
        raise ValueError("recorded UI/baud differs from the existing model")
    source_hash = config.get("implementation_sha256", {}).get("pn_skew.py")
    if source_hash is not None and source_hash != sha(PACKAGE/"model"/"pn_skew.py"):
        raise ValueError("existing model code differs from the recorded implementation SHA")
    with symbols_path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != ["symbol_index", "differential_symbol_V"]:
            raise ValueError("test symbol columns do not match the model output")
        rows = list(reader)
    if [int(row["symbol_index"]) for row in rows] != list(range(len(rows))):
        raise ValueError("test symbol indices are incomplete or reordered")
    symbols = model.finite_array([float(row["differential_symbol_V"]) for row in rows], "recorded test symbols")
    entries = [s for s in config["splits"] if s["role"] == "test"]
    actual_sha = hashlib.sha256(symbols.astype("<f8").tobytes()).hexdigest()
    if len(entries) != 1 or len(symbols) != entries[0]["symbols"] or actual_sha != entries[0]["sha256"]:
        raise ValueError("test symbol count/hash differs from the recorded independent split")
    if not np.isin(symbols, np.array(config["PAM4_levels_differential_V"])).all():
        raise ValueError("test labels differ from declared differential voltage levels")
    if start_symbol+symbol_count > len(symbols):
        raise ValueError("fixed span exceeds the recorded test sequence")
    kind = config["response"]["kind"]
    if kind == "illustrative_matched_two_pole_NO_actual_CTLE":
        response = model.two_pole_response(config["response"]["each_pole_Hz"])
    elif kind == "illustrative_unity_matched_branches":
        response = model.matched_response
    else:
        raise ValueError("only the recorded illustrative matched/two-pole response is supported; no actual H is inferred")
    sps = config["samples_per_UI"];tau0 = config["fixed_extra_common_latency_s"]
    if type(sps) is not int or sps < 4 or not np.isclose(config["sample_interval_s"], model.UI_S/sps, rtol=1e-13, atol=0):
        raise ValueError("sample grid/units mismatch")
    model.validate_skew(.5*model.UI_S, tau0)
    output = Path(out) if out is not None else run_dir/"illustrative_analog_eyes.png"
    metadata_path = output.with_suffix(".metadata.json")
    if output.exists() or metadata_path.exists():
        raise FileExistsError("refuse to overwrite an existing eye or metadata artifact")
    traces = []
    for delta_ui in (-.5, 0., .5):
        trace = model.simulate_time(np.repeat(symbols, sps), config["common_mode_assumption_V"],
                    config["sample_interval_s"], response, delta_ui*model.UI_S, tau0)
        traces.append((delta_ui, fixed_windows(trace, tau0, start_symbol, symbol_count)))
    limit = max(float(np.max(np.abs(voltage))) for _,windows in traces for _,voltage in windows)*1.06
    limit = max(limit, 1e-9)
    fig, axes = plt.subplots(1, 3, figsize=(13, 4), sharex=True, sharey=True)
    for ax, (delta, windows) in zip(axes, traces):
        for phase, voltage in windows:
            ax.plot(phase, voltage, color="#176b9e", alpha=.18, linewidth=.55)
        ax.set(xlim=(0, 2), ylim=(-limit, limit), xlabel="Fixed transmitted-boundary phase (UI)",
               title=f"delta={delta:+g} UI ({delta*model.UI_S*1e12:+.3f} ps)")
        ax.axvline(1, color="#333333", linewidth=.6, linestyle="--");ax.grid(alpha=.2)
    axes[0].set_ylabel("Modeled analog differential voltage (V)")
    fig.suptitle(f"Illustrative analog eye: fixed {symbol_count}UI; no actual CTLE, ADC, FFE, noise or BER proof", fontsize=11)
    fig.tight_layout();output.parent.mkdir(parents=True, exist_ok=True);fig.savefig(output, dpi=160);plt.close(fig)
    metadata = {"format": "pn_skew_illustrative_analog_eye_v1", "scope": "offline linear analog illustration, not actual r3/r5",
        "input_json_sha256": sha(input_path), "test_symbols_csv_sha256": sha(symbols_path), "test_symbol_float64_sha256": actual_sha,
        "model_source_sha256": sha(PACKAGE/"model"/"pn_skew.py"), "plotter_source_sha256": sha(__file__),
        "output_png_sha256": sha(output), "units": {"time": "s", "phase": "UI", "voltage": "V differential"},
        "UI_s": model.UI_S, "fixed_common_delay_deembedded_s": tau0,
        "selection": {"transmitted_symbol_first": start_symbol, "transmitted_symbol_last_inclusive": start_symbol+symbol_count-1,
            "duration_UI": symbol_count, "overlapping_two_UI_windows_per_panel": symbol_count-1,
            "phase_origin_UI": 0., "method": "ONE known constant tau0 subtraction; fold at transmitted NRZ boundaries; identical predeclared span for all three skews; no per-skew phase search/xcorr"},
        "delta_UI": [-.5, 0., .5], "response": config["response"], "noise": "none",
        "actual_CTLE": False, "ADC_applied": False, "FFE_applied": False, "scan_rerun_or_detector_refit": False,
        "recorded_optional_quantizer_ignored_for_this_raw_analog_plot": config.get("optional_ideal_quantizer") is not None,
        "limitations": ["Sampled numerical linear-model analog eye, not native/physical eye evidence.",
            "Fixed 256UI (by default) illustration is not long-time BER evidence.",
            "Only added common tau0 is removed; channel group delay is retained and no skew-specific alignment is performed.",
            "Model source and test sequence hashes are checked; no original scan, ADC or FFE is rerun."]}
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    return metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, default=PACKAGE/"results"/"offline_model_20dB")
    parser.add_argument("--out", type=Path, default=None, help="PNG file; default RUN/illustrative_analog_eyes.png")
    parser.add_argument("--symbol-start", type=int, default=200);parser.add_argument("--symbol-count", type=int, default=256)
    args = parser.parse_args()
    result = render(args.run_dir, args.out, start_symbol=args.symbol_start, symbol_count=args.symbol_count)
    print(json.dumps({"selection": result["selection"], "actual_CTLE_ADC_FFE": False}))


if __name__ == "__main__":
    main()

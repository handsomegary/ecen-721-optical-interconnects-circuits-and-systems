"""Offline PN-skew mathematics and an explicitly illustrative linear receiver.

Voltage convention: vp=vcm+vd/2, vn=vcm-vd/2. Extra branch delays are
tau0+delta/2 and tau0-delta/2; tau0 is fixed for the whole scan. No simulator,
PDK, ADC, physical noise model, or physical compensation is implemented here.
"""
from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
from scipy.fft import next_fast_len
from scipy.linalg import solve

BAUD_HZ = 112e9
UI_S = 1.0 / BAUD_HZ
SIGNAL_NYQUIST_HZ = BAUD_HZ / 2.0
DEFAULT_TWO_POLE_HZ = SIGNAL_NYQUIST_HZ / np.sqrt(10 ** (20 / 20) - 1)
Response = Callable[[np.ndarray], tuple[np.ndarray, np.ndarray]]


def finite_array(value, name: str, *, ndim: int | None = 1, complex_ok=False):
    raw = np.asarray(value)
    if not complex_ok and np.iscomplexobj(raw):
        raise ValueError(f"{name}: real values required")
    array = np.asarray(value, dtype=complex if complex_ok else float)
    if ndim is not None and array.ndim != ndim:
        raise ValueError(f"{name}: expected {ndim} dimensions")
    if not array.size or not np.isfinite(array).all():
        raise ValueError(f"{name}: empty, NaN, or infinite data")
    return array


def scalar(value, name: str, *, positive=False):
    value = float(value)
    if not np.isfinite(value) or (positive and value <= 0):
        raise ValueError(f"{name}: invalid finite scalar")
    return value


def validate_skew(delta_s: float, tau0_s: float):
    delta_s, tau0_s = scalar(delta_s, "delta_s"), scalar(tau0_s, "tau0_s")
    if abs(delta_s) > 0.5 * UI_S * (1 + 1e-12):
        raise ValueError("delta_s exceeds the authorized +/-0.5 UI sweep")
    if tau0_s < 0.25 * UI_S:
        raise ValueError("fixed tau0_s must be >=0.25 UI for both causal branches")
    if tau0_s > 1024 * UI_S:
        raise ValueError("tau0_s exceeds this offline model's 1024-UI resource guard; check time units")
    return delta_s, tau0_s


def mixed_mode_matrix(hp, hn):
    """Return [...,2,2] mapping [Vdin,Vcmin] to [Vdout,Vcmout]."""
    hp, hn = np.broadcast_arrays(np.asarray(hp, complex), np.asarray(hn, complex))
    if not np.isfinite(hp).all() or not np.isfinite(hn).all():
        raise ValueError("nonfinite branch response")
    result = np.empty(hp.shape + (2, 2), complex)
    result[..., 0, 0] = (hp + hn) / 2
    result[..., 0, 1] = hp - hn
    result[..., 1, 0] = (hp - hn) / 4
    result[..., 1, 1] = (hp + hn) / 2
    return result


def delayed_branches(frequency_hz, response: Response, delta_s, tau0_s,
                     *, oracle_inverse=False):
    f = finite_array(frequency_hz, "frequency_hz")
    delta_s, tau0_s = validate_skew(delta_s, tau0_s)
    hp, hn = response(f)
    hp, hn = np.broadcast_arrays(np.asarray(hp, complex), np.asarray(hn, complex), f)[:2]
    if not np.isfinite(hp).all() or not np.isfinite(hn).all():
        raise ValueError("nonfinite supplied branch response")
    hp = hp * np.exp(-2j * np.pi * f * (tau0_s + delta_s / 2))
    hn = hn * np.exp(-2j * np.pi * f * (tau0_s - delta_s / 2))
    if oracle_inverse:
        # Mathematical bound: exact delta, independently accessible branches,
        # perfect inverse delays, including an advance. Not physical circuitry.
        hp *= np.exp(+2j * np.pi * f * delta_s / 2)
        hn *= np.exp(-2j * np.pi * f * delta_s / 2)
    return hp, hn


def matched_analytic_matrix(frequency_hz, h, delta_s, tau0_s):
    f = finite_array(frequency_hz, "frequency_hz")
    delta_s, tau0_s = validate_skew(delta_s, tau0_s)
    common = np.asarray(h, complex) * np.exp(-2j * np.pi * f * tau0_s)
    angle = np.pi * f * delta_s
    out = np.empty(f.shape + (2, 2), complex)
    out[:, 0, 0] = common * np.cos(angle)
    out[:, 1, 1] = common * np.cos(angle)
    out[:, 0, 1] = -2j * common * np.sin(angle)
    out[:, 1, 0] = -0.5j * common * np.sin(angle)
    return out


def matched_response(frequency_hz):
    h = np.ones_like(frequency_hz, dtype=complex)
    return h, h


def two_pole_response(pole_hz=DEFAULT_TWO_POLE_HZ) -> Response:
    pole_hz = scalar(pole_hz, "pole_hz", positive=True)
    def response(f):
        h = (1 + 1j * np.asarray(f) / pole_hz) ** -2
        return h, h
    return response


def ideal_midrise_7bit(samples_V, fullscale_Vpp):
    """Ideal numeric sampler/quantizer only, not a physical ADC model.

    Explicit differential full-scale range [-FS/2,+FS/2], 128 output code
    centers, step=FS/128. Exact thresholds use floor (zero maps positive).
    Inputs outside the range saturate; no inferred FS, noise, INL/DNL or ENOB.
    """
    x=finite_array(samples_V,"quantizer input samples_V")
    fs=scalar(fullscale_Vpp,"quantizer fullscale_Vpp",positive=True)
    step=fs/128
    codes=np.clip(np.floor((x+fs/2)/step),0,127).astype(np.int64)
    quantized=-fs/2+(codes+.5)*step
    return quantized,{"kind":"ideal_numeric_7bit_midrise","bits":7,
        "fullscale_Vpp":fs,"input_range_V":[-fs/2,fs/2],"step_V":step,
        "samples":len(x),"clipped_low_samples":int(np.count_nonzero(x < -fs/2)),
        "clipped_high_samples":int(np.count_nonzero(x > fs/2)),
        "input_out_of_range_policy":"saturate; count strictly outside inclusive full-scale endpoints",
        "threshold_tie_policy":"floor; zero maps to +step/2",
        "physical_ADC_qualification":False}


def ideal_differential_attenuation_db(delta_s, frequency_hz=SIGNAL_NYQUIST_HZ):
    """Relative matched-branch Hdd/Hdd(delta=0), not actual r3/r5 link loss."""
    delta_s = finite_array(np.atleast_1d(delta_s), "delta_s")
    frequency_hz = scalar(frequency_hz, "frequency_hz", positive=True)
    if np.max(np.abs(delta_s)) > 0.5 * UI_S * (1 + 1e-12):
        raise ValueError("delta outside +/-0.5 UI")
    return 20 * np.log10(np.abs(np.cos(np.pi * frequency_hz * delta_s)))


def _metadata(path, expected_units):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("complete") is not True:
        raise ValueError("input metadata must explicitly declare complete=true")
    if data.get("units") != expected_units:
        raise ValueError(f"explicit units required: {expected_units}")
    if not isinstance(data.get("source_id"), str) or not data["source_id"].strip():
        raise ValueError("nonempty source_id required")
    if type(data.get("expected_rows")) is not int or data["expected_rows"] < 2:
        raise ValueError("expected_rows must declare the complete recorded sample count")
    return data


def load_transfer_csv(path, metadata_path) -> tuple[Response, dict]:
    """Unskewed branch H CSV. Reject missing coverage; never extrapolate.

    Header: frequency_Hz,Hp_real,Hp_imag,Hn_real,Hn_imag.
    Metadata units exactly {frequency:Hz,transfer:V/V}; complete=true;
    expected_rows=N and frequency_range_Hz=[0,last_frequency] are mandatory.
    Complex linear interpolation is an explicit behavioral approximation.
    """
    metadata = _metadata(metadata_path, {"frequency": "Hz", "transfer": "V/V"})
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = ["frequency_Hz", "Hp_real", "Hp_imag", "Hn_real", "Hn_imag"]
        if reader.fieldnames != required:
            raise ValueError(f"transfer CSV header must be {required}")
        rows = [[float(row[k]) for k in required] for row in reader]
    a = finite_array(rows, "transfer CSV", ndim=2)
    if len(a) != metadata["expected_rows"]:
        raise ValueError("incomplete transfer record: expected_rows differs")
    coverage = finite_array(metadata.get("frequency_range_Hz", []), "frequency_range_Hz")
    if coverage.shape != (2,) or not np.allclose(a[[0,-1],0], coverage, rtol=1e-12, atol=1e-6):
        raise ValueError("incomplete transfer frequency coverage")
    if len(a) < 2 or a[0, 0] != 0 or not np.all(np.diff(a[:, 0]) > 0):
        raise ValueError("transfer frequency must start at 0 Hz and strictly increase")
    if np.max(np.abs(a[0, [2, 4]])) > 1e-10:
        raise ValueError("real-valued physical waveforms require real DC branch gains")
    def response(f):
        f = finite_array(f, "requested frequency_hz")
        if f.min() < 0 or f.max() > a[-1, 0] * (1 + 1e-12):
            raise ValueError("incomplete measured H bandwidth; extrapolation is forbidden")
        hp = np.interp(f, a[:, 0], a[:, 1]) + 1j * np.interp(f, a[:, 0], a[:, 2])
        hn = np.interp(f, a[:, 0], a[:, 3]) + 1j * np.interp(f, a[:, 0], a[:, 4])
        return hp, hn
    metadata = dict(metadata, csv_sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest(),
                    interpolation="linear complex Cartesian; no extrapolation")
    return response, metadata


def load_time_csv(path, metadata_path):
    """Read uniformly sampled P/N voltages without guessing units or completeness.

    Header: time_s,vp_V,vn_V. Metadata units exactly {time:s,voltage:V};
    expected_rows=N and time_range_s=[first_time,last_time] are mandatory.
    role must be stimulus or observed_output. For observed_output, use unity H
    to model *additional* PN skew; never imply that reapplying H is measured.
    """
    metadata = _metadata(metadata_path, {"time": "s", "voltage": "V"})
    if metadata.get("role") not in ("stimulus", "observed_output"):
        raise ValueError("time CSV requires role=stimulus or observed_output")
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = ["time_s", "vp_V", "vn_V"]
        if reader.fieldnames != required:
            raise ValueError(f"time CSV header must be {required}")
        rows = [[float(row[k]) for k in required] for row in reader]
    a = finite_array(rows, "time CSV", ndim=2)
    if len(a) != metadata["expected_rows"]:
        raise ValueError("incomplete time record: expected_rows differs")
    if len(a) < 4:
        raise ValueError("at least four complete time samples required")
    steps = np.diff(a[:, 0])
    if np.any(steps <= 0) or not np.allclose(steps, steps[0], rtol=1e-7, atol=0):
        raise ValueError("time must strictly increase on a uniform sampled grid")
    coverage = finite_array(metadata.get("time_range_s", []), "time_range_s")
    if coverage.shape != (2,) or not np.allclose(a[[0,-1],0], coverage, rtol=1e-12, atol=steps[0]*1e-7):
        raise ValueError("incomplete declared time coverage")
    metadata = dict(metadata, csv_sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest())
    return a[:, 0], a[:, 1] - a[:, 2], (a[:, 1] + a[:, 2]) / 2, metadata


@dataclass(frozen=True)
class TimeTrace:
    time_s: np.ndarray
    vd_V: np.ndarray
    vcm_V: np.ndarray
    vp_V: np.ndarray
    vn_V: np.ndarray


def simulate_time(vd_V, vcm_V, dt_s, response: Response, delta_s, tau0_s,
                  *, oracle_inverse=False, guard_samples=None):
    """Padded real sampled LTI model. Constant CM extends through the padding.

    The sampled Nyquist bin has the usual real projection for real waveforms.
    Signal Nyquist (56GHz) is separate from numerical sampling Nyquist.
    Scoring must discard guards and use ONE known constant tau0, never xcorr.
    """
    vd = finite_array(vd_V, "vd_V")
    vc = np.full(vd.shape, scalar(vcm_V, "vcm_V")) if np.ndim(vcm_V) == 0 else finite_array(vcm_V, "vcm_V")
    if vd.shape != vc.shape:
        raise ValueError("vd and vcm lengths differ")
    dt_s = scalar(dt_s, "dt_s", positive=True)
    if dt_s > UI_S / 4:
        raise ValueError("112-GBd time model requires >=4 samples/UI; check time units")
    validate_skew(delta_s, tau0_s)
    guard = max(64, int(np.ceil(64 * UI_S / dt_s)), int(np.ceil(tau0_s / dt_s)) + 16)
    if guard_samples is not None:
        guard = max(guard, int(guard_samples))
    nfft = next_fast_len(len(vd) + 3 * guard)
    d = np.zeros(nfft); c = np.full(nfft, vc[0])
    d[guard:guard + len(vd)] = vd
    c[guard:guard + len(vc)] = vc
    f = np.fft.rfftfreq(nfft, dt_s)
    hp, hn = delayed_branches(f, response, delta_s, tau0_s, oracle_inverse=oracle_inverse)
    sd, sc = np.fft.rfft(d), np.fft.rfft(c)
    sp, sn = hp * (sc + sd / 2), hn * (sc - sd / 2)
    vp, vn = np.fft.irfft(sp, nfft), np.fft.irfft(sn, nfft)
    region = slice(guard, guard + len(vd) + guard)
    vp, vn = vp[region], vn[region]
    return TimeTrace(np.arange(len(vp)) * dt_s, vp - vn, (vp + vn) / 2, vp, vn)


@dataclass(frozen=True)
class Pam4Split:
    role: str
    stream_id: str
    symbols_V: np.ndarray
    seed_state: tuple[int, ...]

    @property
    def sha256(self):
        return hashlib.sha256(self.symbols_V.astype("<f8").tobytes()).hexdigest()


def make_pam4_splits(seed=20261111, lengths=(4096, 2048, 4096), peak_V=.2):
    if len(lengths) != 3 or any(int(n) != n or n < 256 for n in lengths):
        raise ValueError("three independent splits of >=256 symbols required")
    peak_V = scalar(peak_V, "peak_V", positive=True)
    levels = np.array([-1, -1 / 3, 1 / 3, 1]) * peak_V
    children = np.random.SeedSequence(int(seed)).spawn(3)
    out = []
    for role, n, child in zip(("training", "validation", "test"), lengths, children):
        symbols = levels[np.random.default_rng(child).integers(0, 4, int(n))]
        symbols.setflags(write=False)
        state = tuple(int(x) for x in child.generate_state(4))
        out.append(Pam4Split(role, f"seed:{seed}/spawn:{child.spawn_key[0]}", symbols, state))
    return tuple(out)


def sample_symbols(trace: TimeTrace, n_symbols, tau0_s, *, phase_ui=.5):
    phase_ui = scalar(phase_ui, "phase_ui")
    if not 0 <= phase_ui < 1:
        raise ValueError("one fixed sampling phase must lie in [0,1) UI")
    times_s = (np.arange(n_symbols) + phase_ui) * UI_S + tau0_s
    if times_s[0] < trace.time_s[0] or times_s[-1] > trace.time_s[-1]:
        raise ValueError("record incomplete for fixed-latency symbol sampling")
    return np.interp(times_s, trace.time_s, trace.vd_V)


def ffe_features(samples, *, n_taps=17, decision_delay=8, guard_symbols=64):
    samples = finite_array(samples, "received symbol samples")
    if n_taps != 17 or not 0 <= decision_delay < n_taps:
        raise ValueError("this handoff uses exactly 17 taps and delay 0..16")
    guard = max(int(guard_symbols), n_taps)
    ids = np.arange(guard, len(samples) - guard)
    if not len(ids):
        raise ValueError("record too short after independent-segment guards")
    positions = ids[:, None] + decision_delay - np.arange(n_taps)
    if positions.min() < 0 or positions.max() >= len(samples):
        raise ValueError("FFE context exceeds the independent record")
    return samples[positions], ids


@dataclass(frozen=True)
class FrozenFFE:
    taps: np.ndarray
    bias_V: float
    decision_delay: int = 8
    phase_ui: float = .5
    provenance: dict | None = None

    def __post_init__(self):
        taps = finite_array(self.taps, "FFE taps").copy()
        if taps.shape != (17,) or not 0 <= self.decision_delay < 17 or not 0 <= self.phase_ui < 1:
            raise ValueError("17 taps, fixed phase in [0,1), delay 0..16 required")
        taps.setflags(write=False)
        object.__setattr__(self, "taps", taps)
        object.__setattr__(self, "bias_V", scalar(self.bias_V, "bias_V"))

    def predict(self, samples):
        x, ids = ffe_features(samples, decision_delay=self.decision_delay)
        return x @ self.taps + self.bias_V, ids

    @property
    def sha256(self):
        encoded = self.taps.astype("<f8").tobytes() + np.array([self.bias_V, self.phase_ui, self.decision_delay], "<f8").tobytes()
        return hashlib.sha256(encoded).hexdigest()

    def to_dict(self):
        return dict(format="pn_skew_frozen_ffe_v1", frozen=True, taps=self.taps.tolist(),
                    bias_V=self.bias_V, decision_delay_symbols=self.decision_delay,
                    sample_phase_ui=self.phase_ui, tap_order="newest_to_oldest",
                    units={"input": "V", "output": "V"}, sha256=self.sha256,
                    provenance=self.provenance)


def load_frozen_ffe(path):
    """Import already frozen coefficients; no fitting, recentering or test alignment."""
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("format") != "pn_skew_frozen_ffe_v1" or d.get("frozen") is not True:
        raise ValueError("explicit frozen detector format required")
    if d.get("tap_order") != "newest_to_oldest" or d.get("units") != {"input": "V", "output": "V"}:
        raise ValueError("detector coefficient order and voltage units must be explicit")
    detector = FrozenFFE(d["taps"], d["bias_V"], int(d["decision_delay_symbols"]),
                         float(d["sample_phase_ui"]), dict(d.get("provenance") or {}, imported_sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest()))
    if "sha256" in d and d["sha256"] != detector.sha256:
        raise ValueError("frozen detector checksum differs")
    return detector


def train_baseline_ffe(training: Pam4Split, validation: Pam4Split,
                       training_samples, validation_samples,
                       ridge_candidates=(0., 1e-7, 1e-5, 1e-3), *, input_conditioning="raw"):
    if training.role != "training" or validation.role != "validation":
        raise ValueError("only training and validation roles may fit/select a baseline FFE")
    if training.stream_id == validation.stream_id or training.sha256 == validation.sha256:
        raise ValueError("training/validation streams must be independently generated")
    if len(training_samples) != len(training.symbols_V) or len(validation_samples) != len(validation.symbols_V):
        raise ValueError("training/validation samples must match their own labeled split lengths")
    finite_array(training.symbols_V, "training labels")
    finite_array(validation.symbols_V, "validation labels")
    xt, it = ffe_features(training_samples); xv, iv = ffe_features(validation_samples)
    yt, yv = training.symbols_V[it], validation.symbols_V[iv]
    xm, ym = xt.mean(axis=0), yt.mean()
    centered, target = xt - xm, yt - ym
    candidates = []
    for ridge in ridge_candidates:
        ridge = scalar(ridge, "ridge")
        if ridge < 0:
            raise ValueError("ridge must be nonnegative")
        if ridge == 0:
            w = np.linalg.lstsq(centered, target, rcond=None)[0]
        else:
            w = solve(centered.T @ centered + ridge * len(yt) * np.eye(17), centered.T @ target, assume_a="pos")
        b = float(ym - xm @ w)
        mse = float(np.mean((xv @ w + b - yv) ** 2))
        candidates.append((mse, ridge, w, b))
    if not candidates:
        raise ValueError("at least one train/validation ridge candidate required")
    mse, ridge, w, b = min(candidates, key=lambda row: row[0])
    return FrozenFFE(w, b, provenance={"origin": "illustrative_behavioral_zero_skew_training",
                     "training_sha256": training.sha256, "validation_sha256": validation.sha256,
                     "training_stream": training.stream_id, "validation_stream": validation.stream_id,
                     "selected_ridge": ridge, "zero_skew_validation_mse_V2": mse,
                     "input_conditioning":input_conditioning,
                     "test_labels_used_for_training_or_selection": False})


def score_symbols(predicted, truth, levels_V):
    predicted, truth = finite_array(predicted, "predicted"), finite_array(truth, "truth")
    levels = finite_array(levels_V, "levels_V")
    if predicted.shape != truth.shape or levels.shape != (4,) or not np.all(np.diff(levels) > 0):
        raise ValueError("matched labels and four ascending levels required")
    if not np.isin(truth, levels).all():
        raise ValueError("truth labels must use the declared PAM4 levels")
    decisions = levels[np.argmin(np.abs(predicted[:, None] - levels), axis=1)]
    groups = [predicted[truth == level] for level in levels]
    if any(len(group) < 8 for group in groups):
        raise ValueError("insufficient evaluated samples for a PAM4 level")
    gaps = [float(np.quantile(groups[k+1], .01) - np.quantile(groups[k], .99)) for k in range(3)]
    errors = int(np.count_nonzero(decisions != truth))
    return {"n_symbols": len(truth), "symbol_errors": errors,
            "observed_symbol_error_fraction": errors / len(truth),
            "mse_V2": float(np.mean((predicted - truth) ** 2)),
            "level_conditioned_1_99_percentile_gaps_V": gaps, "minimum_gap_V": min(gaps),
            "BER": None, "BER_status": "not_estimated_or_qualified", "ADC_status": "not_modeled"}

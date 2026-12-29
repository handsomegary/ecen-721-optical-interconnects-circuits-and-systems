"""Diagnostic-only reconstruction of lane-zero release from existing saved nodes.

Call attach(rows, values, wave, settings) after capturing the native sample path.
Call verify(rows, wave, settings) during replay. Neither operation alters scores.
Each row includes raw brackets, interpolated points and signed end-minus-start
changes (in input LSB, before any output gain correction) in release_witness.
"""
from bisect import bisect_left
from math import isfinite

PS = 1.e-12
OFFSETS_PS = (37.5, 38, 38.25, 38.5, 38.75, 39, 39.5, 40, 41)
PAIRS = dict(source=("srcp", "srcn"), bus=("ti_busp", "ti_busn"),
             hold=("ti_h1p0", "ti_h1n0"), cml_input=("ti_freeze_gp", "ti_freeze_gn"),
             cml_output=("ti_xfer_p0", "ti_xfer_n0"))
PHI = "ti_phi1_0"
REQUIRED_NODES = (PHI, *(n for pair in PAIRS.values() for n in pair))
INTERVALS = ((37.5, 38), (38, 38.25), (38.25, 38.5), (38, 38.5), (38.5, 38.75),
             (38.75, 39), (39, 39.5), (39.5, 40), (40, 41), (38, 41),
             (38.5, 41), (38.75, 41), (39, 41))


def _need(condition, message):
    if not condition:
        raise ValueError("Release witness: " + message)


def _times(row, wave, settings):
    i = row["conversion"]
    _need(type(i) is int and 0 <= i < 12 and settings["active_bank"] == 0
          and settings["active_branch"] == 0 and settings["master_clock_node"] == PHI
          and settings["master_clock_nodes"][0] == PHI, "wrong slot, bank or clock")
    for role, pair in PAIRS.items():
        field = "primary_hold_pair" if role == "hold" else role+"_pair"
        _need(tuple(settings[field]) == pair, "changed polarity for " + role)
    _need(wave["vdd_V"] == .9 and wave["lsb_V"] == .1/128
          and 0 < wave["strobe_s"] <= .25*PS and set(REQUIRED_NODES) <= set(wave["saved_signals"]),
          "changed measurement scale or missing probes")
    slot = settings["freeze_slots"][i]
    native = wave["conversions"][i]
    t0 = wave["period_s"]*i
    _need(slot["conversion"] == native["index"] == i
          and native["expected_code"] == slot["target_code"] == row["target_code"]
          and native["source_diff_V"] == slot["target_diff_V"] == row["target_diff_V"]
          and abs(slot["master_s"]-(t0+38*PS)) <= 1.e-18, "misaligned target or time")
    return {str(ps):t0 + ps*PS for ps in OFFSETS_PS}


def _close(a, b, tolerance=1.e-8):
    return isfinite(a) and isfinite(b) and abs(a-b) <= tolerance


# Only installed trial arms can use this diagnostic rule. Never round a saved
# point or change any scoring threshold. A shared endpoint counts only once.
GUARDED = {"DECODETAP": "first", "LOCALRESET": "second"}
_DT = .25*PS
_STRICT = 1.e-18
_MAX_OFFSET = 6.8e-18
_TARGETS = (64, 0, 127, 31, 96, 63, 65, 85, 42, 1, 126, 64)


def _grid_exception(row, wave, settings, readings, observe):
    """Check one isolated timing residual in the nine release brackets.

    Read both neighboring timestamps and the shifted sample directly by trace
    index at capture. One or both neighbors can be outside the saved brackets,
    so retain those timestamps too. Replay rechecks the stored evidence against
    every occurrence in the brackets and the independent native records.
    """
    dt = wave["strobe_s"]
    axis, found = {}, []
    for key,(pair,_) in readings.items():
        for side,t in enumerate(pair):
            _need(isfinite(t), "nonfinite saved time at "+key)
            idx = round(t/dt)
            _need(axis.setdefault(idx,t) == t, "inconsistent time for shared grid index")
            if abs(t-idx*dt) >= _STRICT:
                found.append((key,side,idx,t))
    if not found:
        return None
    key,side,idx,t = found[0]
    message = "invalid saved bracket at "+key
    mode = settings.get("study_mode")
    spec = settings.get("case", {})
    i = spec.get("index")
    _need(all(index == idx and sample == t for _,_,index,sample in found)
          and dt == _DT and wave["period_s"] == 1./1.75e9 and wave["stop_s"] == 6.85075e-9
          and 0 < idx < 27403 and abs(t-idx*dt) <= _MAX_OFFSET
          and tuple(c["expected_code"] for c in wave["conversions"]) == _TARGETS
          and row["target_diff_V"] == (row["target_code"]-63.5)*wave["lsb_V"]
          and len(settings["freeze_slots"]) == 12
          and mode in GUARDED and spec.get("study_mode") == mode
          and type(i) is int and 0 <= i < 6 and spec.get("study_stage") == "A"
          and spec.get("study_account") == settings.get("study_account") == GUARDED[mode], message)
    # Bind to the actual trial rather than an arbitrary six-case study.
    import study_design as design
    _need(design.MODES == (mode,) and design.ACCOUNT == GUARDED[mode]
          and design.STAGE == "A" and spec == design.case_spec(i), "unbound trial case")
    left,sample,right,rails = observe(idx)
    _need(t == sample and .99*dt <= t-left <= 1.01*dt and .99*dt <= right-t <= 1.01*dt
          and all(abs(v-j*dt) < _STRICT and axis.get(j,v) == v
                  for j,v in ((idx-1,left),(idx+1,right))), "invalid saved neighbors")
    _need(set(rails) == set(REQUIRED_NODES) and
          all(readings[k][1][n][j] == rails[n] for k,j,_,_ in found for n in REQUIRED_NODES),
          "shifted sample differs from saved rails")
    return dict(study_mode=mode, case_index=i, conversion=row["conversion"], target=row["target_code"],
                grid_index=idx, original_sample_s=t, nominal_s=idx*dt, offset_s=t-idx*dt,
                neighbors_s=[left,right], sample_voltage=rails,
                affected_brackets=[k for k,_,_,_ in found],
                endpoint=("left","right")[side] if len(found)==1 else "shared",
                off_grid_samples=1, interpolation="actual recorded endpoints")


def _point(key, at, bracket, volts, row, wave, exception=None):
    left, right = bracket
    dt = wave["strobe_s"]
    _need(0 <= left <= at <= right <= wave["stop_s"] and
          (left == at == right or .99*dt <= right-left <= 1.01*dt)
          and all(abs(t-round(t/dt)*dt) < _STRICT or
                  (exception is not None and key in exception["affected_brackets"]
                   and t == exception["original_sample_s"]) for t in bracket)
          and set(volts) == set(REQUIRED_NODES), "invalid saved bracket at "+key)
    frac = (at-left)/(right-left) if right > left else 0.
    readings = {}
    for node in REQUIRED_NODES:
        x, y = volts[node]
        _need(isfinite(x) and isfinite(y) and (left != right or x == y),
              "invalid rail samples at "+key)
        readings[node] = x + (y-x)*frac
    t0 = row["conversion"] * wave["period_s"]
    # Evaluate the measured clock on each side. At the ramp corner (38.5 ps)
    # interpolating across the corner itself can give a nonzero clock estimate.
    for j,t in enumerate(bracket):
        level = min(1., max(0., 38.5 - (t-t0)/PS))
        _need(_close(volts[PHI][j], wave["vdd_V"]*level, 1.e-6), "unexpected master phase at "+key)
        for src, dst in zip(PAIRS["hold"], PAIRS["cml_input"]):
            _need(_close(volts[src][j], volts[dst][j], 1.e-6), "gate no longer follows hold")
    nodes = {}
    for role,(p,n) in PAIRS.items():
        vp, vn = readings[p], readings[n]
        nodes[role] = dict(diff_V=vp-vn, cm_V=.5*(vp+vn),
                           target_error_lsb=(vp-vn-row["target_diff_V"])/wave["lsb_V"])
    off = max(abs(v) for v in volts[PHI]) <= 1.e-6
    if float(key) >= 38.75:
        _need(off, "post-release bracket still driven")
    # The assist schedule uses the same fixed timestamps and raw samples.
    if key in ("37.5", "38", "38.5", "39", "39.5", "40"):
        assist = row["assist_witness"]["zero_"+key]
        _need(at == assist["time_s"] and bracket == assist["trace_bracket_s"]
              and all(volts[n] == assist["bracket_voltage"][n] for n in PAIRS["cml_output"])
              and all(_close(nodes["cml_output"][k],assist["nodes"]["cml_output"][k])
                      for k in ("diff_V","cm_V")), "drain differs from assist record")
    if key in ("38", "41"):
        # Measured falling threshold and nominal timestamp can lie in
        # neighbouring brackets when the threshold is exactly on a strobe.
        saved = row["sample_path"]["master"] if key == "38" else row["track_witness"]["after_standard"]
        _need(abs(saved["time_s"]-at) <= 1.e-18, "master or 41 ps timestamp mismatch")
        for role in ("hold","cml_input","cml_output"):
            _need(all(_close(nodes[role][k],saved["nodes"][role][k]) for k in ("diff_V","cm_V")),
                  "native path mismatch for "+role)
        if key == "41" and exception is not None and key in exception["affected_brackets"]:
            _need(saved.get("trace_bracket_s") == bracket, "independent 41 ps bracket mismatch")
            for role in ("hold","cml_input","cml_output"):
                p,n = PAIRS[role]
                _need(saved["nodes"][role].get("bracket_voltage") ==
                      dict(positive_V=volts[p], negative_V=volts[n]), "independent 41 ps rail mismatch")
        if key == "38":
            for role in ("source","bus","hold"):
                native = row[("primary_hold" if role == "hold" else role)+"_at_master"]
                _need(all(_close(nodes[role][k],native[k]) for k in ("diff_V","cm_V")),
                      "master readback mismatch for "+role)
    return dict(time_s=at, trace_bracket_s=bracket, bracket_voltage=volts, nodes=nodes,
                phi_V=readings[PHI], clock_low_both_endpoints=off)


def _record(row, wave, settings, samples, observe):
    points, shared = {}, {}
    targets = _times(row, wave, settings)
    readings = {k:samples(k,at) for k,at in targets.items()}
    exception = _grid_exception(row,wave,settings,readings,observe)
    for key, at in targets.items():
        bracket, raw = readings[key]
        points[key] = _point(key, at, bracket, raw, row, wave, exception)
        for j,t in enumerate(bracket):
            rails = tuple(raw[n][j] for n in REQUIRED_NODES)
            _need(shared.setdefault(t,rails) == rails, "different values for a shared sample")
    def delta(start,end):
        a, b = (points[str(ps)]["nodes"] for ps in (start,end))
        return {k:(b[k]["diff_V"]-a[k]["diff_V"])/wave["lsb_V"] for k in PAIRS}
    result = dict(points=points, conversion=row["conversion"],
                  deltas_lsb={f"{a}_to_{b}":delta(a,b) for a,b in INTERVALS})
    if exception is not None:
        result["grid_exception"] = exception
    return result


def attach(rows, values, wave, settings):
    """Capture only existing voltage channels. The caller validates the full saved grid."""
    times = values["time"]
    _need(len(times) >= 2 and all(len(values[n]) == len(times) for n in REQUIRED_NODES),
          "incomplete input trace")
    def saved(key, at):
        right = bisect_left(times, at)
        _need(times[0] <= at and right < len(times), "missing saved-grid coverage")
        left = right if times[right] == at else right-1
        return [times[left],times[right]], {n:[values[n][left], values[n][right]] for n in REQUIRED_NODES}
    rows = list(rows)
    _need(all("release_witness" not in row for row in rows), "refuse to replace prior measurements")
    def observe(idx):
        _need([r["conversion"] for r in rows] == list(range(12)) and len(times) == 27404
              and abs(times[0]) < _STRICT and abs(times[-1]-wave["stop_s"]) < _STRICT
              and all(.99*_DT <= b-a <= 1.01*_DT for a,b in zip(times,times[1:])),
              "unexpected saved axis or conversion coverage")
        return times[idx-1],times[idx],times[idx+1],{n:values[n][idx] for n in REQUIRED_NODES}
    records = [_record(row,wave,settings,saved,observe) for row in rows]
    _need(sum("grid_exception" in r for r in records) <= 1, "multiple off-grid events")
    for row,record in zip(rows,records,strict=True):
        row["release_witness"] = record


def verify(rows, wave, settings):
    """Reconstruct each requested slot independently, including single-row replays."""
    exceptions = 0
    for row in rows:
        try:
            witness = row["release_witness"]
            def saved(key, at):
                entry = witness["points"][key]
                return entry["trace_bracket_s"], entry["bracket_voltage"]
            def observe(idx):
                record = witness["grid_exception"]
                left,right = record["neighbors_s"]
                _need(record["grid_index"] == idx, "changed saved sample index")
                return left,record["original_sample_s"],right,record["sample_voltage"]
            _need(witness == _record(row, wave, settings, saved, observe), "changed measurement or delta")
            exceptions += int("grid_exception" in witness)
            _need(exceptions <= 1, "duplicate exception")
        except (KeyError, IndexError, TypeError, OverflowError) as exc:
            raise ValueError("Malformed release witness") from exc

"""R2 analysis-only derivative of the sealed release_witness.py.
Exact preflight brackets are the only change to the original grid predicate.
Diagnostic-only reconstruction of lane-zero release from existing saved nodes.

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


def _point(key, at, bracket, volts, row, wave, allowed):
    left, right = bracket
    dt = wave["strobe_s"]
    _need(0 <= left <= at <= right <= wave["stop_s"] and
          (left == at == right or .99*dt <= right-left <= 1.01*dt)
          and (all(abs(t-round(t/dt)*dt) < 1.e-18 for t in bracket)
               or (row["conversion"] == 2 and dt == DT and bracket == allowed.get(key)))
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
        if key == "38":
            for role in ("source","bus","hold"):
                native = row[("primary_hold" if role == "hold" else role)+"_at_master"]
                _need(all(_close(nodes[role][k],native[k]) for k in ("diff_V","cm_V")),
                      "master readback mismatch for "+role)
    return dict(time_s=at, trace_bracket_s=bracket, bracket_voltage=volts, nodes=nodes,
                phi_V=readings[PHI], clock_low_both_endpoints=off)


def _record(row, wave, settings, samples, allowed):
    points, shared = {}, {}
    for key, at in _times(row, wave, settings).items():
        bracket, raw = samples(key, at)
        points[key] = _point(key, at, bracket, raw, row, wave, allowed)
        for j,t in enumerate(bracket):
            rails = tuple(raw[n][j] for n in REQUIRED_NODES)
            _need(shared.setdefault(t,rails) == rails, "different values for a shared sample")
    def delta(start,end):
        a, b = (points[str(ps)]["nodes"] for ps in (start,end))
        return {k:(b[k]["diff_V"]-a[k]["diff_V"])/wave["lsb_V"] for k in PAIRS}
    return dict(points=points, conversion=row["conversion"],
                deltas_lsb={f"{a}_to_{b}":delta(a,b) for a,b in INTERVALS})


def _attach(rows, values, wave, settings, allowed):
    """Capture only existing voltage channels. The caller validates the full saved grid."""
    times = values["time"]
    _need(len(times) >= 2 and all(len(values[n]) == len(times) for n in REQUIRED_NODES),
          "incomplete input trace")
    def saved(key, at):
        right = bisect_left(times, at)
        _need(times[0] <= at and right < len(times), "missing saved-grid coverage")
        left = right if times[right] == at else right-1
        return [times[left],times[right]], {n:[values[n][left], values[n][right]] for n in REQUIRED_NODES}
    for row in rows:
        _need("release_witness" not in row, "refuse to replace prior measurements")
        row["release_witness"] = _record(row, wave, settings, saved, allowed)


def _verify(rows, wave, settings, allowed):
    """Reconstruct each requested slot independently, including single-row replays."""
    for row in rows:
        try:
            witness = row["release_witness"]
            def saved(key, at):
                entry = witness["points"][key]
                return entry["trace_bracket_s"], entry["bracket_voltage"]
            _need(witness == _record(row, wave, settings, saved, allowed), "changed measurement or delta")
        except (KeyError, IndexError, TypeError, OverflowError) as exc:
            raise ValueError("Malformed release witness") from exc


DT = 2.5e-13
NOMINAL = 4725*DT
KEYS = ("38.25","38.5")
CANDIDATES = (2,4,5)


def audit(wave, settings, design, index, sample):
    """Bind every observed time and voltage, not just the exceptional float."""
    from hashlib import sha256
    from struct import pack
    _need(index in CANDIDATES and settings["study_mode"] == "PONLY"
          and settings["case"] == design.case_spec(index)
          and wave["strobe_s"] == DT and len(settings["freeze_slots"]) == 12
          and settings["freeze_slots"][2]["target_code"] == 127, "wrong R2 case")
    shared, found, pairs, offsets = {}, [], {}, []
    h = sha256()
    for i, slot in enumerate(settings["freeze_slots"]):
        _need(slot["conversion"] == i, "wrong slot order")
        for key, at in _times(slot,wave,settings).items():
            bracket, volts = sample(i,key,at)
            l,r = bracket
            _need(0 <= l <= at <= r <= wave["stop_s"] and
                  (l == at == r or .99*DT <= r-l <= 1.01*DT)
                  and set(volts) == set(REQUIRED_NODES), "bad raw bracket")
            if i == 2 and key in KEYS:
                pairs[key] = list(bracket)
            for j,t in enumerate(bracket):
                v = tuple(volts[n][j] for n in REQUIRED_NODES)
                _need(all(isfinite(x) for x in v) and shared.setdefault(t,v) == v,
                      "different values for a shared sample")
                level = min(1.,max(0.,38.5-(t-i*wave["period_s"])/PS))
                _need(_close(volts[PHI][j],wave["vdd_V"]*level,1.e-6), "unexpected master phase")
                for src,dst in zip(PAIRS["hold"],PAIRS["cml_input"]):
                    _need(_close(volts[src][j],volts[dst][j],1.e-6), "changed gate voltage")
                h.update(pack(">id"+"d"*(1+len(v)),i,float(key),t,*v))
                if abs(t-round(t/DT)*DT) >= 1.e-18:
                    found.append((i,key,j))
                    offsets.append((i,key,j,t,t-round(t/DT)*DT))
    t = pairs["38.25"][1]
    _need(found == [(2,"38.25",1),(2,"38.5",0)] and t == pairs["38.5"][0]
          and 1.e-18 <= t-NOMINAL <= 6.8e-18
          and abs(pairs["38.25"][0]-4724*DT) < 1.e-18
          and abs(pairs["38.5"][1]-4726*DT) < 1.e-18,
          f"not the single shared conversion-2 timestamp; preserve and report {len(found)} incidences, "
          f"first 6 (slot, ps, side, t_s, offset_s) {offsets[:6]}, conversion-2 brackets {pairs}")
    return dict(index=index, conversion=2, target=127, original_sample_s=t, nominal_s=NOMINAL,
                offset_s=t-NOMINAL, trace_brackets_s=pairs, observed_points=108, affected_brackets=2,
                off_grid_samples=1, points_sha256=h.hexdigest(), interpolation="actual recorded endpoints")


def scan(values, wave, settings, design, index):
    times = values["time"]
    _need(len(times) >= 2 and all(len(values[n]) == len(times) for n in REQUIRED_NODES)
          and all(isfinite(t) and (j == 0 or times[j-1] < t) for j,t in enumerate(times)),
          "invalid trace axis")
    def sample(i,key,at):
        r = bisect_left(times,at)
        _need(times[0] <= at and r < len(times), "missing coverage")
        l = r if times[r] == at else r-1
        return [times[l],times[r]], {n:[values[n][l],values[n][r]] for n in REQUIRED_NODES}
    return audit(wave,settings,design,index,sample)


def saved_audit(rows, wave, settings, design, index):
    _need([row["conversion"] for row in rows] == list(range(12)), "need 12 rows")
    def sample(i,key,at):
        pt = rows[i]["release_witness"]["points"][key]
        return pt["trace_bracket_s"],pt["bracket_voltage"]
    return audit(wave,settings,design,index,sample)


class Dispatch:
    REQUIRED_NODES = REQUIRED_NODES

    def __init__(self, original, r1, design, approvals):
        _need(set(approvals) <= set(CANDIDATES), "index out of scope")
        self.original, self.r1, self.design, self.approvals = original, r1, design, approvals

    def route(self, settings):
        spec = settings["case"]
        i = spec["index"]
        if settings["study_mode"] != "PONLY":
            return None
        _need(type(i) is int and spec == self.design.case_spec(i), "changed native case")
        return i

    def attach(self, rows, values, wave, settings):
        i = self.route(settings)
        _need(i in self.approvals, "only approved R2 cases may be analyzed")
        observed = scan(values,wave,settings,self.design,i)
        _need(observed == self.approvals[i], "preflight readings changed")
        _attach(rows,values,wave,settings,observed["trace_brackets_s"])
        self.verify(rows,wave,settings)

    def verify(self, rows, wave, settings):
        i = self.route(settings)
        if i == 1:
            return self.r1.verify(rows,wave,settings)
        if i not in self.approvals:
            return self.original.verify(rows,wave,settings)
        observed = saved_audit(rows,wave,settings,self.design,i)
        _need(observed == self.approvals[i], "archived readings differ from preflight")
        _verify(rows,wave,settings,observed["trace_brackets_s"])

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


# Only the right endpoint of LIMIT 856177_3 at 41 ps. The following sample
# is outside this observation. Bind it separately in the raw axis inventory.
DT = .25*PS
MIN_AS, MAX_AS = 4.864, 4.866
NOMINAL = 20736*DT
TARGETS = (64,0,127,31,96,63,65,85,42,1,126,64)


def eligible(t):
    return isfinite(t) and MIN_AS*1e-18 <= t-NOMINAL <= MAX_AS*1e-18


def _grid_exception(row, wave, settings, readings):
    found = [(key,j) for key,(pair,_) in readings.items() for j,t in enumerate(pair)
             if abs(t-round(t/DT)*DT) >= 1.e-18]
    if row["conversion"] != 9:
        _need(not found, "another off-grid endpoint")
        return None
    left,t = readings["41"][0]
    _need(found == [("41",1)] and row["target_code"] == 1
          and row["target_diff_V"] == -62.5*wave["lsb_V"]
          and eligible(t) and abs(left-20735*DT) < 1.e-18, "wrong case-3 bracket")
    return dict(study_mode="LIMIT", case_index=3, conversion=9, target=1, grid_index=20736,
                original_sample_s=t, nominal_s=NOMINAL, offset_s=t-NOMINAL,
                trace_bracket_s=[left,t], affected_brackets=["41"], endpoint="right",
                off_grid_samples=1, interpolation="actual recorded endpoints")


def _point(key, at, bracket, volts, row, wave, exception=None):
    left, right = bracket
    dt = wave["strobe_s"]
    _need(0 <= left <= at <= right <= wave["stop_s"] and
          (left == at == right or .99*dt <= right-left <= 1.01*dt)
          and all(abs(t-round(t/dt)*dt) < 1.e-18 or
                  (exception is not None and (key,j) == ("41",1)
                   and t == exception["original_sample_s"]) for j,t in enumerate(bracket))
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
        if key == "41" and exception is not None:
            _need(saved["trace_bracket_s"]==bracket, "independent 41 ps bracket mismatch")
            for role in ("hold","cml_input","cml_output"):
                p,n=PAIRS[role]
                _need(saved["nodes"][role]["bracket_voltage"]==
                      dict(positive_V=volts[p],negative_V=volts[n]),"independent 41 ps rail mismatch")
        if key == "38":
            for role in ("source","bus","hold"):
                native = row[("primary_hold" if role == "hold" else role)+"_at_master"]
                _need(all(_close(nodes[role][k],native[k]) for k in ("diff_V","cm_V")),
                      "master readback mismatch for "+role)
    return dict(time_s=at, trace_bracket_s=bracket, bracket_voltage=volts, nodes=nodes,
                phi_V=readings[PHI], clock_low_both_endpoints=off)


def _record(row, wave, settings, samples):
    points, shared = {}, {}
    targets = _times(row, wave, settings)
    readings = {k:samples(k,at) for k,at in targets.items()}
    exception = _grid_exception(row,wave,settings,readings)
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


def _attach(rows, values, wave, settings):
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
    records = [_record(row,wave,settings,saved) for row in rows]
    for record in records:
        if "grid_exception" in record:
            exc = record["grid_exception"]
            _need([r["conversion"] for r in rows] == list(range(12)) and len(times) == 27404
                  and list(times[20735:20737]) == exc["trace_bracket_s"] and abs(times[20737]-20737*DT)<1e-18
                  and abs(times[0]) < 1.e-18 and abs(times[-1]-wave["stop_s"]) < 1.e-18
                  and all(.99*DT <= b-a <= 1.01*DT for a,b in zip(times,times[1:])),
                  "unexpected saved axis or conversion coverage")
    for row,record in zip(rows,records,strict=True):
        row["release_witness"] = record


def _verify(rows, wave, settings):
    """Reconstruct each requested slot independently, including single-row replays."""
    exceptions = 0
    for row in rows:
        try:
            witness = row["release_witness"]
            def saved(key, at):
                entry = witness["points"][key]
                return entry["trace_bracket_s"], entry["bracket_voltage"]
            _need(witness == _record(row, wave, settings, saved), "changed measurement or delta")
            exceptions += int("grid_exception" in witness)
            _need(exceptions <= 1, "duplicate exception")
        except (KeyError, IndexError, TypeError, OverflowError) as exc:
            raise ValueError("Malformed release witness") from exc

def scope(wave,settings,design,index):
    spec=settings["case"]
    _need(type(index) is int and index==3 and type(spec["index"]) is int and spec["index"]==3
          and settings["study_mode"]==spec["study_mode"]=="LIMIT" and design.MODES==("LIMIT",)
          and settings["study_account"]==spec["study_account"]==design.ACCOUNT=="second"
          and design.STAGE==spec["study_stage"]=="A" and spec==design.case_spec(3)
          and spec["stimulus"]=="plateau" and spec["group_index"]==1 and spec["hold_fF"]==5.0 and spec["fir_base_array"]=="855931"
          and spec["drive_limit_mV"]==50.0 and spec["coarse_base_array"]=="856102"
          and spec["center_base_array"]=="856046" and spec["input_unilateral"] is True
          and spec["unilateral_bank"]==0 and spec["unilateral_gain"]==1.
          and spec["decision_base_array"]=="855954" and spec["trim_bits"]==[5,2,1,0]
          and spec["trim_pq_aF"]=={"b5":[1,9],"b2":[6,4],"b1":[4,6],"b0":[8.3,1.7]}
          and wave["strobe_s"]==DT and wave["period_s"]==1./1.75e9 and wave["stop_s"]==6.85075e-9
          and len(settings["freeze_slots"])==12
          and tuple(c["expected_code"] for c in wave["conversions"])==TARGETS,
          "not the measured LIMIT case 3")


def audit(wave, settings, design, index, sample):
    """Bind 12 x 9 actual brackets with both endpoints and all measured channels."""
    from hashlib import sha256
    from struct import pack
    scope(wave,settings,design,index)
    shared, found, pairs = {}, [], {}
    h = sha256()
    for i, slot in enumerate(settings["freeze_slots"]):
        _need(slot["conversion"] == i, "wrong slot order")
        for key, at in _times(slot,wave,settings).items():
            bracket, volts = sample(i,key,at)
            l,r = bracket
            _need(0 <= l <= at <= r <= wave["stop_s"] and
                  (l == at == r or .99*DT <= r-l <= 1.01*DT)
                  and set(volts) == set(REQUIRED_NODES), "bad raw bracket")
            if i == 9 and key == "41":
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
    left,t = pairs["41"]
    _need(found == [(9,"41",1)] and eligible(t)
          and abs(left-20735*DT) < 1.e-18, "unexpected saved endpoint")
    return dict(index=index, conversion=9, target=1, original_sample_s=t, nominal_s=NOMINAL,
                offset_s=t-NOMINAL, trace_brackets_s=pairs, observed_points=108, affected_brackets=1,
                grid_index=20736, endpoint="right", off_grid_samples=1, points_sha256=h.hexdigest(),
                interpolation="actual recorded endpoints")


def inventory(times):
    from hashlib import sha256
    from struct import pack
    _need(len(times)==27404 and abs(times[0])<1e-18 and abs(times[-1]-6.85075e-9)<1e-18
          and all(.99*DT <= b-a <= 1.01*DT for a,b in zip(times,times[1:])),
          "unexpected saved axis")
    off = [dict(index=j, actual_s=t, offset_s=t-j*DT) for j,t in enumerate(times)
           if abs(t-j*DT)>=1e-18]
    return dict(samples=len(times),off_grid=off,adjacent_s=list(times[20735:20738:2]),time_sha256=sha256(pack(">27404d",*times)).hexdigest())


def survey(times,wave,settings,design,index):
    """Locate off-grid endpoints for diagnostics only. Does not authorize an exception."""
    scope(wave,settings,design,index)
    info=inventory(times)
    hits=[]
    for slot in settings["freeze_slots"]:
        for key,at in _times(slot,wave,settings).items():
            j=bisect_left(times,at)
            _need(0<j<len(times),"coverage")
            for side,k in (("left",j if times[j]==at else j-1),("right",j)):
                if abs(times[k]-round(times[k]/DT)*DT)>=1e-18:
                    hits.append(dict(conversion=slot["conversion"],target=slot["target_code"],key=key,
                        endpoint=side,grid_index=k,actual_s=times[k],offset_s=times[k]-k*DT,
                        neighbors_s=list(times[k-1:k+2:2])))
    return dict(axis=info,observed_points=108,affected_endpoints=hits)


def axis(times):
    info=inventory(times)
    _need(eligible(times[20736]) and all(abs(times[j]-j*DT)<1e-18 for j in (20735,20737))
          and all(abs(item["offset_s"])<.01*DT for item in info["off_grid"]),
          "wrong 20736 endpoint, neighbor or saved-time excursion")
    return info


def validate_evidence(info,event):
    from re import fullmatch
    idx=[x["index"] for x in info["off_grid"]]
    _need(info["samples"]==27404 and idx==sorted(set(idx)) and 20736 in idx and
          not set(idx).intersection((20735,20737,4725,2445)) and
          all(0<=x["index"]<27404 and x["actual_s"]-x["index"]*DT==x["offset_s"]
              and 1.e-18<=abs(x["offset_s"])<.01*DT for x in info["off_grid"]),
          "invalid saved point inventory")
    t=info["off_grid"][idx.index(20736)]["actual_s"]
    _need(eligible(t) and event["original_sample_s"]==t and event["offset_s"]==t-NOMINAL and
          event["grid_index"]==20736 and event["endpoint"]=="right" and event["nominal_s"]==NOMINAL and
          event["conversion"]==9 and event["target"]==1 and event["index"]==3 and
          event["observed_points"]==108 and event["off_grid_samples"]==event["affected_brackets"]==1
          and len(info["adjacent_s"])==2 and event["trace_brackets_s"]=={"41":[info["adjacent_s"][0],t]}
          and all(abs(u-k*DT)<1e-18 for u,k in zip(info["adjacent_s"],(20735,20737)))
          and all(fullmatch("[a-f0-9]{64}",s) for s in (info["time_sha256"],event["points_sha256"])),
          "time inventory and approved observations disagree")


def scan(values, wave, settings, design, index):
    times = values["time"]
    axis(times)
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

    def __init__(self,original,design,approved):
        _need(approved["exception"]["index"]==3 and approved["job_id"]=="856177"
              and approved["approved"] is True and approved["allow_solver"] is False
              and approved["analysis_only"] is True and approved["index"]==3, "unapproved analysis")
        validate_evidence(approved["axis"], approved["exception"])
        self.original, self.design, self.approved=original,design,approved

    def attach(self,rows,values,wave,settings):
        _need(axis(values["time"])==self.approved["axis"] and
              scan(values,wave,settings,self.design,3)==self.approved["exception"],
              "changed saved waveform")
        _attach(rows,values,wave,settings)
        self.verify(rows,wave,settings)

    def verify(self,rows,wave,settings):
        spec=settings["case"]
        if settings["study_mode"]!="LIMIT" or spec["index"]!=3:
            return self.original.verify(rows,wave,settings)
        _need(saved_audit(rows,wave,settings,self.design,3)==self.approved["exception"],
              "saved values differ from approved evidence")
        _verify(rows,wave,settings)

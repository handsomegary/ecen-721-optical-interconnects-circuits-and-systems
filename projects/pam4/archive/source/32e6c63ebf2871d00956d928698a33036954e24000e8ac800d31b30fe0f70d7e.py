"""Summarize the physical 2 x 2 study using original measured low/main apertures."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path

from study_design import MODES, STIMULI


NATIVE, R_ONLY, BIAS_ONLY, BOTH = "native", "RD80", "BIAS520", "RD80_BIAS520"
ARMS = (NATIVE, R_ONLY, BIAS_ONLY, BOTH)
EDGES = ("low", "main")
METRICS = ("target_error_lsb", "cm_error_mV")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))


def peak(records):
    available = [(slot, value) for slot, value in records if value is not None]
    result = dict(expected=len(records), measured=len(available), signed_value=None, max_abs=None, slot=None)
    if available:
        slot, value = max(available, key=lambda item: abs(item[1]))
        result.update(slot=slot, signed_value=value, max_abs=abs(value))
    return result


def observe(edge, side):
    at = edge["trial_time_s" if side == "trial" else "control_time_s"]
    nodes = edge["nodes"]
    hold, drain = nodes["hold"][side], nodes["handoff"][side]
    # The physical driver drain and handoff are the same network for every arm.
    def value(node, field):
        return None if node is None else node[field]
    return dict(time_s=at, hold_diff_V=value(hold, "diff_V"), drain_diff_V=value(drain, "diff_V"),
                target_error_lsb=value(drain, "target_error_lsb"), cm_error_mV=value(drain, "cm_error_mV"))


def contrasts(values):
    base, resistance, bias, combined = [values[arm] for arm in ARMS]
    def change(x, y):
        return None if x is None or y is None else x - y
    return dict(RD_only_minus_native=change(resistance, base), bias_only_minus_native=change(bias, base),
                both_minus_native=change(combined, base),
                interaction=None if None in values.values() else (combined-resistance)-(bias-base))


def plateau_analysis(slots, arm, edge):
    series = {history: [] for history in STIMULI}
    for s in slots:
        if s["edge"] == edge:
            sample = s["arms"][arm]
            series[s["history"]].append((s["conversion"], s["target_code"], sample["hold_diff_V"], sample["drain_diff_V"]))
    plateau = series["plateau"]
    endpoints = {k:(code,x,y) for k,code,x,y in plateau if k in (1,2)}
    require(endpoints[1][0] == 0 and endpoints[2][0] == 127, "Wrong plateau endpoint codes")
    _,x0,y0 = endpoints[1]
    _,x1,y1 = endpoints[2]
    span = None
    if None not in (x0,y0,x1,y1) and abs(x1-x0)>1e-12:
        span = (y1-y0)/(x1-x0)
    xy = [(x,y) for _,_,x,y in plateau if x is not None and y is not None]
    slope = intercept = None
    if len(xy)==12:
        xbar = sum(x for x,y in xy)/12
        ybar = sum(y for x,y in xy)/12
        xx = sum((x-xbar)**2 for x,y in xy)
        if xx>1e-24:
            slope = sum((x-xbar)*(y-ybar) for x,y in xy)/xx
            intercept = ybar - slope*xbar
    residuals = {}
    for history, points in series.items():
        errors = [(dict(history=history, conversion=k, target_code=code, edge=edge),
                   None if slope is None or x is None or y is None else 1000*(y-intercept-slope*x))
                  for k,code,x,y in points]
        stats = peak(errors)
        # A partial or degenerate fit cannot establish a history-wide RMS.
        stats["rms_mV"] = math.sqrt(sum(v*v for _,v in errors)/12) if stats["measured"]==12 else None
        residuals[history] = stats
    return dict(endpoint_codes=[0,127], endpoint_conversions=[1,2], endpoint_hold_diff_V=[x0,x1],
                endpoint_drain_diff_V=[y0,y1], endpoint_span_gain_V_per_V=span,
                plateau_fit_n=len(xy), plateau_fit_slope_V_per_V=slope, plateau_fit_intercept_V=intercept,
                drain_minus_plateau_fit_mV=residuals)


def family_summary(name, cases, controls):
    observations = {}
    gates = {arm:{} for arm in ARMS}
    for case in cases:
        mode,history = case["mode"],case["history"]
        require(mode in MODES and history in STIMULI and history not in gates[mode], "Repeated or unknown arm/history")
        native = controls[case["control"]]
        require(native["design"]["hardware_group"]==name and native["design"]["stimulus"]==history,
                "Native family/history mismatch")
        gates[mode][history] = dict(case=case["case"], checks=case["checks"], stage_case_pass=case["stage_case_pass"])
        gates[NATIVE][history] = dict(case=case["control"], checks=native["checks"], stage_case_pass=native["stage_case_pass"])
        for slot in case["slots"]:
            for edge in EDGES:
                k=slot["conversion"]
                s=observations.setdefault((history,k,edge), dict(history=history, conversion=k, edge=edge,
                                                                target_code=slot["target_code"], arms={}))
                require(s["target_code"]==slot["target_code"] and mode not in s["arms"], "Inconsistent matched slot")
                native_sample=observe(slot["edges"][edge], "control")
                require(s["arms"].setdefault(NATIVE,native_sample)==native_sample, "Native readings differ between arms")
                s["arms"][mode]=observe(slot["edges"][edge], "trial")
    expected=[(history,k,e) for history in STIMULI for k in range(12) for e in EDGES]
    require(set(observations)==set(expected) and all(set(g)==set(STIMULI) for g in gates.values()),
            "Incomplete set of histories or apertures")
    slots=[observations[key] for key in expected]
    for s in slots:
        require(set(s["arms"])==set(ARMS), "Missing factorial arm")
        s["contrast"]={m:contrasts({arm:v[m] for arm,v in s["arms"].items()}) for m in METRICS}
    effect_peaks={}
    for m in METRICS:
        effect_peaks[m]={key:peak([(dict(history=s["history"],conversion=s["conversion"],edge=s["edge"],
                                          target_code=s["target_code"]), s["contrast"][m][key]) for s in slots])
                         for key in slots[0]["contrast"][m]}
    return dict(original_case_gates=gates, slots=slots, signed_contrast_peaks=effect_peaks,
                empirical_transfer={arm:{e:plateau_analysis(slots,arm,e) for e in EDGES} for arm in ARMS})


def summarize(paired, native):
    require(set(MODES)==set(ARMS[1:]), "Factorial modes differ from the design")
    require(paired["full_112gs_adc_pass"] is None and paired["trial_to_control_slots"]==864,
            "A completed physical comparison is required")
    families = {p["study_group"]:p["control_hardware_group"] for p in paired["comparisons"]}
    groups = {}
    for case in paired["cases"]:
        groups.setdefault(families[case["hardware_group"]], []).append(case)
    require(len(groups)==8 and len(families)==24, "Incomplete hardware families")
    controls = {c["case_index"]:c for c in native["cases"]}
    return dict(schema="ti112_gain_factorial_summary_v1", study_schema=paired["schema"], array_id=paired["array_id"],
                trial_report_sha256=paired["measured_trial_report_sha256"], native_report_sha256=paired["native_report_sha256"],
                unique_matched_apertures=576, interaction_order="RD80_BIAS520 - RD80 - BIAS520 + native",
                stage_frontend_pass=paired["stage_frontend_pass"], passing_hardware_groups=paired["passing_hardware_groups"],
                full_112gs_adc_pass=None, families={name:family_summary(name,cases,controls) for name,cases in groups.items()})


def verified_summary(paired_path, trial_path, controls_path, trial_sha256):
    import compare_study
    raw=paired_path.read_bytes()
    paired=json.loads(raw)
    replay=compare_study.compare(trial_path,controls_path,trial_sha256)
    require(canonical(replay)==canonical(paired), "Paired comparison differs from verified report replay")
    native=controls_path.read_bytes()
    require(sha256(native).hexdigest()==replay["native_report_sha256"], "Native report changed after replay")
    result=summarize(paired,json.loads(native))
    result["paired_comparison_sha256"]=sha256(raw).hexdigest()
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("paired","trial","controls"):
        parser.add_argument("--"+name,type=Path,required=True)
    parser.add_argument("--trial-sha256",required=True)
    args=parser.parse_args()
    print(json.dumps(verified_summary(args.paired,args.trial,args.controls,args.trial_sha256),allow_nan=False,separators=(",",":")))

"""Compare PADISO with TGONLY or PADWIRE with TGCROSS using the matching native control."""
import argparse
import math
import os
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from statistics import median

import study_design as design
import release_witness

HERE = Path(__file__).resolve().parent
PARENT = design.TG_NAME
CONTROL = design.CONTROL_REPORT
PAIR = design.PAIRED_SHA
JOB = design.CONTROL_ARRAY
OLD, NEW = ARMS = (design.PARENT_MODE, design.MODES[0])
ACCOUNT = design.ACCOUNT
CONTROL_IDS = tuple(range(6))
CONTRAST = NEW.lower()+"_minus_"+OLD.lower()
EDGES = ("low", "main")
LSB = .1/128
EARLY_READER = "32b1a7517769ea0d7fc823a34d3b7df97925e34d4523ddd50e1cb54ba56ae349"
HISTORIES = ("plateau", "alternate", "multilevel")
FRONT_GATES = {"edges_pass","source_target_pass","handoff_diff_pass","handoff_cm_pass",
               "primary_clock_train","original_slice_code_gates"}


def need(condition, message):
    if not condition:
        raise ValueError(message)


@lru_cache(maxsize=2)
def reader(name, env, pin):
    path = Path(os.environ.get(env, HERE.parent/name))/"compare_study.py"
    need(sha256(path.read_bytes()).hexdigest()==pin, "Unexpected measurement reader")
    spec = spec_from_file_location("_paired_"+name, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def early_reader():
    return reader("PAM4_TI112_SCALE_EARLY_OFF_ACCT1_TT_20261208", "PAM4_EARLY_PACKAGE", EARLY_READER)


def slot_key(s):
    return s["family"], s["history"], s["conversion"]


def code_profile(rows):
    """Disjoint bins, so a one-LSB error cannot be mistaken for a larger error or a missing code."""
    out = {}
    for key in ("registered_error","comparator_error"):
        errors = [row[key] for row in rows]
        bins = dict(exact=0, one_lsb=0, over_one=0, missing=0)
        for error in errors:
            if error is None:
                bins["missing"] += 1
                continue
            need(math.isfinite(error) and error==int(error), "Nonintegral code error")
            name = "exact" if error==0 else "one_lsb" if abs(error)==1 else "over_one"
            bins[name] += 1
        out[key] = dict(**bins,nonzero=bins["one_lsb"]+bins["over_one"])
    return out


def check_counts(c, obs):
    """Recount the phase-authority quantities on the actual trial and control observations."""
    rows = list(obs.values())
    comp = [r["comparator_error"] for r in rows if r["comparator_error"] is not None]
    counts = dict(conversions=len(rows),expected_raw_trials=7*len(rows),
                  resolved_raw_trials=sum(bit is not None for row in rows for bit in row["raw_bits_msb_to_lsb"]),
                  available_comparator_codes=len(comp),
                  available_registered_codes=sum(r["registered_error"] is not None for r in rows),
                  comparator_registered_agreements=sum(r["comparator_error"] is not None and
                                                       r["comparator_error"]==r["registered_error"] for r in rows),
                  wrong_comparator_codes=sum(err!=0 for err in comp),
                  maximum_abs_comparator_code_error=max(map(abs,comp),default=None),
                  valid_physical_read_windows=sum(r["read_window_valid"] is True for r in rows),
                  valid_common_mode_frames=sum(r["common_mode"]["valid"] is True for r in rows))
    need(all(c["slice_counts"][k]==v for k,v in counts.items()),"Original SAR counts differ from measured slots")
    need(set(c["checks"])==FRONT_GATES and all(type(v) is bool for v in c["checks"].values()) and
         c["stage_case_pass"] is all(c["checks"].values()),"Changed original case checks")


    expected = {
        "all_original_raw_bits_resolved": counts["resolved_raw_trials"] == 84,
        "all_comparator_registered_codes_agree": counts["comparator_registered_agreements"] == 12,
        "maximum_abs_code_error_at_most_1": len(comp) == 12 and max(map(abs, comp)) <= 1,
        "wrong_code_limit": len(comp) == 12 and counts["wrong_comparator_codes"] <= 6,
        "all_original_physical_read_windows_valid": counts["valid_physical_read_windows"] == 12,
        "all_active_and_readout_common_modes_within_10mV": counts["valid_common_mode_frames"] == 12,
    }
    need(len(rows) == 12 and c["slice_gate"]["checks"] == expected
         and c["checks"]["original_slice_code_gates"] is all(expected.values()), "Changed SAR gates")


def native_gate(case, family, history, arm):
    return dict(family=family,history=history,arm=arm,case_index=case["case_index"],passed=case["stage_case_pass"],
                original_gates=case["checks"],slice_gate=case["slice_gate"],slice_counts=case["slice_counts"],
                phase_sha256=case["phase_sha256"],measurements_sha256=case["measurements_sha256"],
                portable_sha256=case["portable_sha256"])


def delta(x,y):
    return None if x is None or y is None else x-y


def signed_stats(series):
    finite = [x for x in series if x is not None]
    need(all(math.isfinite(x) for x in finite), "Nonfinite metric")
    return dict(available=len(finite), missing=len(series)-len(finite),
                minimum=min(finite,default=None), maximum=max(finite,default=None),
                median=median(finite) if finite else None, worst_abs=max(map(abs,finite),default=None))


def node_error(node,target):
    if node is None:
        return None
    err = (node["diff_V"]-target)/LSB
    need(math.isfinite(err) and math.isclose(err,node["target_error_lsb"],abs_tol=1e-9,rel_tol=0),
         "Inconsistent signed transfer error")
    return node["target_error_lsb"]


def common_error(node):
    if node is None:
        return None
    value = node["cm_error_mV"]
    need(math.isfinite(value) and math.isclose(value, (node["cm_V"]-.756855)*1000., abs_tol=1e-8, rel_tol=0.),
         "Inconsistent common-mode observation")
    return value


PRIMARY = ("drain_65_minus_55_lsb", "handoff_65_minus_55_lsb", "drain_change_lsb","drain_38_lsb","drain_41_lsb","master_lsb", "master_cm_mV", "hold_41_lsb", "hold_41_cm_mV",
           "drift_38_to_41_lsb", "source_lsb", "bus_lsb", "hold_minus_bus_38_lsb",
           "drift_41_to_55_lsb", "bus_65_minus_55_lsb", "hold_65_minus_55_lsb",
           "drift_38_to_41_mV_cm", "drift_41_to_55_mV_cm", "drift_55_to_65_mV_cm",
           "master_edge_error_ps", "dac_67ps_lsb", "dac_67ps_cm_mV",
           "active_552_secondary_diff_V", "readout_565_secondary_diff_V",
           "active_cm_mV", "readout_cm_mV", "registered_error", "comparator_error")
APERTURE = ("drain_minus_hold_lsb", "handoff_minus_drain_lsb", "bus_lsb", "live_hold_lsb", "hold_cm_mV", "drift_from_master_lsb",
            "drift_from_41_lsb", "cml_input_lsb", "cml_output_lsb", "handoff_lsb", "handoff_cm_mV",
            "edge_error_ps", "secondary_main_lsb", "secondary_low_lsb", "handoff_minus_hold_lsb")
CONTRASTS = ((CONTRAST, NEW, OLD),)
RELEASE_PS = (37.5, 38, 38.25, 38.5, 38.75, 39, 39.5, 40, 41)
RELEASE_KEYS = tuple(map(str, RELEASE_PS))
RELEASE_FIELDS = ("bus_lsb", "hold_lsb", "hold_minus_bus_lsb", "source_lsb")
# The two diagnostic timestamps are 1.25 ps apart. For the actual 1.5 ps
# design delay, compare only sampled pairs. There is no 39.75 ps observation.
SHIFT_PAIRS = (("37.5", "39"), ("38", "39.5"), ("38.5", "40"), ("39.5", "41"))


def release_trace(row, obs):
    witness = row["release_witness"]
    points = witness["points"]
    need(witness["conversion"]==row["conversion"] and set(points)==set(RELEASE_KEYS)
         and row["target_diff_V"]==obs["target_diff_V"] and row["target_code"]==obs["target_code"],
         "Unmatched release witness")
    trace = {}
    for ps, key in zip(RELEASE_PS, RELEASE_KEYS, strict=True):
        p = points[key]
        need(abs(p["time_s"] - (obs["nominal_edges_s"][0]+(ps-38)*1e-12))<=1e-18,
             "Misaligned release witness")
        bus, hold, source = (node_error(p["nodes"][role],row["target_diff_V"])
                             for role in ("bus","hold","source"))
        need(None not in (bus,hold,source), "Incomplete release witness")
        trace[key] = dict(bus_lsb=bus,hold_lsb=hold,hold_minus_bus_lsb=hold-bus,source_lsb=source)
    return trace


def release_difference(left, right):
    return {k:left[k]-right[k] for k in RELEASE_FIELDS}


def release_contrast(paths):
    new, old = (paths[arm]["release"] for arm in (NEW, OLD))
    same = {key:release_difference(new[key],old[key]) for key in RELEASE_KEYS}
    aligned = {a+"_to_"+b:release_difference(new[b],old[a]) for a,b in SHIFT_PAIRS}
    return dict(release=same, shifted_release=aligned,
                change_38_25_to_39_5=release_difference(same["39.5"],same["38.25"]))


def release_summary(paths):
    return {key:{k:signed_stats([p[key][k] for p in paths]) for k in RELEASE_FIELDS}
            for key in paths[0]}


def transfer(row, obs, reference):
    target = row["target_diff_V"]
    master = row["primary_hold_at_master"]
    measured = node_error(master,target)
    bus = node_error(row["bus_at_master"],target)
    pre = row["track_witness"]["after_standard"]
    need(math.isclose(pre["time_s"],obs["nominal_edges_s"][0]+3e-12,abs_tol=1e-18,rel_tol=0),
         "Misaligned 41 ps witness")
    post = pre["nodes"]["hold"]
    p41 = node_error(post,target)
    result = dict(master_lsb=measured, master_delta_vs_control_lsb=delta(measured,(reference-target)/LSB),
                  master_diff_V=None if master is None else master["diff_V"],
                  master_time_s=row["measured_edges_s"][0], master_cm_mV=common_error(master),
                  hold_41_lsb=p41, hold_41_cm_mV=common_error(post), hold_41_time_s=pre["time_s"],
                  drift_38_to_41_lsb=delta(p41,measured), source_lsb=node_error(row["source_at_master"],target),
                  bus_lsb=bus, hold_minus_bus_38_lsb=delta(measured,bus))
    # The raw output polarity is the measured CML output pair, without a gain
    # correction or absolute value. Both controls and trials must follow hold.
    drain = []
    for suffix,path in (("38",row["sample_path"]["master"]),("41",pre)):
        circuit = path["nodes"] if path["time_s"] is not None else {}
        if circuit:
            for rail in ("positive_V","negative_V"):
                need(abs(circuit["hold"][rail]-circuit["cml_input"][rail])<=1e-6,
                     "CML gate differs from live hold")
        node=circuit.get("cml_output")
        volts=None if node is None else node["diff_V"]
        if node is not None:
            need(math.isfinite(volts) and abs(volts-(node["positive_V"]-node["negative_V"]))<=1e-12,
                 "Invalid drain differential")
        drain.append(volts)
        result["drain_"+suffix+"_lsb"]=None if volts is None else volts/LSB
    result["drain_change_lsb"]=None if None in drain else (drain[1]-drain[0])/LSB
    result["master_edge_error_ps"] = row["edge_error_ps"][0]
    result["nominal_edges_s"] = row["intended_edges_s"]
    result["measured_edges_s"] = row["measured_edges_s"]
    result["bus_38_diff_V"] = None if row["bus_at_master"] is None else row["bus_at_master"]["diff_V"]
    for key in ("dac_67ps_lsb","dac_67ps_cm_mV","active_cm_mV","readout_cm_mV"):
        result[key] = obs["metrics"][key]
    for key in ("registered_error","comparator_error"):
        result[key] = obs[key]
        result[key.replace("_error","_code")] = obs["edges"]["main"][key.replace("_error","_code")]
    # These secondary voltages are residuals during SAR operation. They are not
    # input errors or corrected codes, and never enter an acceptance criterion.
    for key,label in (("active_last_read","active_552"),("readout_original","readout_565")):
        point = row["assist_witness"][key]
        result[label+"_time_s"] = None if point is None else point["time_s"]
        result[label+"_secondary_diff_V"] = None if point is None else point["nodes"]["secondary_main"]["diff_V"]
    for pos,edge in enumerate(EDGES,1):
        path = row["sample_path"][edge]
        nodes = path["nodes"] if path.get("time_s") is not None else {}
        if nodes:
            need(all(abs(nodes["hold"][k]-nodes["cml_input"][k])<=1e-6 for k in ("positive_V","negative_V")),
                 "CML gate differs from live hold at handoff")
        hold = node_error(row["primary_hold_at_"+edge],target)
        err = node_error(row["handoff_at_"+edge],target)
        need(err==obs["edges"][edge]["signed_error_lsb"], "Handoff signed error mismatch")
        view = dict(live_hold_lsb=hold, handoff_minus_hold_lsb=delta(err,hold),
                    time_s=path["time_s"], edge_error_ps=row["edge_error_ps"][pos],
                    secondary_main_lsb=obs["metrics"][edge+"_secondary_main_lsb"],
                    secondary_low_lsb=obs["metrics"][edge+"_secondary_low_lsb"], drift_from_master_lsb=delta(hold,measured),
                    drift_from_41_lsb=delta(hold,p41), hold_cm_mV=common_error(row["primary_hold_at_"+edge]),
                    bus_lsb=node_error(row["bus_at_"+edge],target),
                    cml_input_lsb=node_error(nodes.get("cml_input"),target),
                    cml_output_lsb=node_error(nodes.get("cml_output"),target), handoff_lsb=err,
                    handoff_cm_mV=obs["edges"][edge]["cm_error_mV"],
                    complete=all(obs["metrics"][edge+"_"+n+"_lsb"] is not None
                                 for n in ("handoff","secondary_main","secondary_low")))
        view["drain_minus_hold_lsb"] = delta(view["cml_output_lsb"],hold)
        view["handoff_minus_drain_lsb"] = delta(err,view["cml_output_lsb"])
        result[edge] = view
    result["drift_41_to_55_lsb"] = result["low"]["drift_from_41_lsb"]
    result["drift_38_to_41_mV_cm"] = delta(result["hold_41_cm_mV"], result["master_cm_mV"])
    result["drift_41_to_55_mV_cm"] = delta(result["low"]["hold_cm_mV"], result["hold_41_cm_mV"])
    result["drift_55_to_65_mV_cm"] = delta(result["main"]["hold_cm_mV"], result["low"]["hold_cm_mV"])
    for name, key in (("bus","bus_lsb"),("hold","live_hold_lsb"),
                      ("drain","cml_output_lsb"),("handoff","handoff_lsb")):
        result[name+"_65_minus_55_lsb"] = delta(result["main"][key], result["low"][key])
    result["release"] = trace = release_trace(row,obs)
    result["change_38_25_to_39_5"] = release_difference(trace["39.5"],trace["38.25"])
    return result


B0_TARGETS = {31:3, 126:10, 42:8, 127:2, 96:4}
B0_FIELDS = ("sense_diff_V", "regen_diff_V", "q0p_V", "q0n_V", "q_diff_V",
             "qmid_diff_V", "qdecode_diff_V", "positive_margin_V", "negative_margin_V",
             "target_margin_V", "best_margin_V")


def b0_sample(point, target):
    """Signed headroom for both possible rail assignments, independent of the scored bit."""
    v = point["voltage_V"]
    p, n = v["q0p"], v["q0n"]
    positive = min(p-.72, .18-n)
    negative = min(n-.72, .18-p)
    def diff(stem):
        return delta(v.get(stem+"p"),v.get(stem+"n"))
    return dict(time_s=point["time_s"],trace_bracket_s=point["trace_bracket_s"],
                bracket_voltage_V={k:point["bracket_voltage_V"][k] for k in ("q0p","q0n")},
                q0p_V=p,q0n_V=n,q_diff_V=p-n,
                sense_diff_V=diff("sense"),regen_diff_V=point["x_minus_y_V"],
                qmid0p_V=v.get("qmid0p"),qmid0n_V=v.get("qmid0n"),qmid_diff_V=diff("qmid0"),
                qdecode0p_V=v.get("qdecode0p"),qdecode0n_V=v.get("qdecode0n"),
                qdecode_diff_V=diff("qdecode0"),positive_margin_V=positive,negative_margin_V=negative,
                target_margin_V=positive if target else negative,best_margin_V=max(positive,negative))


def b0_observation(row, obs):
    bits = obs["raw_bits_msb_to_lsb"]
    target = obs["target_code"] & 1
    prefix = bits[:-1]
    need(len(prefix)==6 and row["target_code"]==obs["target_code"], "Wrong b0 target or prefix")
    registered = obs["edges"]["main"]["registered_code"]
    register_bit = None if registered is None else registered & 1
    result = dict(prefix_b6_to_b1=prefix, target_bit=target, raw_bit=bits[-1], registered_bit=register_bit,
                  prefix_matches_target=None if None in prefix else
                     prefix==[(obs["target_code"]>>b)&1 for b in range(6,0,-1)],
                  raw_wrong=None if bits[-1] is None else bits[-1]!=target,
                  registered_wrong=None if register_bit is None else register_bit!=target,
                  raw_register_agree=None if None in (bits[-1],register_bit) else bits[-1]==register_bit)
    origin = obs["nominal_edges_s"][0]-38e-12
    for key, ps in (("compare",504),("plus5",509),("read",552)):
        point = row["decision_witness"]["b0"][key]
        need(abs(point["time_s"]-origin-ps*1e-12)<1e-18,"Changed b0 observation time")
        result[key] = b0_sample(point,target)
    return result


def b0_contrast(pair):
    a, b = pair[NEW], pair[OLD]
    left, right = a["prefix_b6_to_b1"], b["prefix_b6_to_b1"]
    # Two unresolved prefixes do not establish equality.
    same = None if None in left or None in right else left==right
    out = dict(prefix_equivalent=same,raw_bit_change=delta(a["raw_bit"],b["raw_bit"]),
               registered_bit_change=delta(a["registered_bit"],b["registered_bit"]))
    for key in ("compare","plus5","read"):
        out[key] = {field:delta(a[key][field],b[key][field]) for field in B0_FIELDS}
    return out


def b0_summary(slots):
    def metrics(rows):
        return {key:{field:signed_stats([r[key][field] for r in rows]) for field in B0_FIELDS}
                for key in ("compare","plus5","read")}
    arms = {}
    for arm in ARMS:
        rows = [s["b0"][arm] for s in slots]
        arms[arm] = dict(raw_unresolved=sum(r["raw_bit"] is None for r in rows),
                         raw_wrong=sum(r["raw_wrong"] is True for r in rows),
                         registered_missing=sum(r["registered_bit"] is None for r in rows),
                         registered_wrong=sum(r["registered_wrong"] is True for r in rows),
                         raw_register_disagree=sum(r["raw_register_agree"] is False for r in rows),
                         raw_register_unavailable=sum(r["raw_register_agree"] is None for r in rows),
                         code_profile=code_profile([s["arms"][arm] for s in slots]), **metrics(rows))
    changes = [s["b0_contrast"] for s in slots]
    matched = [c for c in changes if c["prefix_equivalent"] is True]
    return dict(conversions=len(slots),arms=arms, prefix_equal=len(matched),
                prefix_different=sum(c["prefix_equivalent"] is False for c in changes),
                prefix_unresolved=sum(c["prefix_equivalent"] is None for c in changes),
                contrast=CONTRAST,all_deltas=metrics(changes),equal_prefix_deltas=metrics(matched))


def b0_diagnostic(slots):
    focus = {}
    for code, n in B0_TARGETS.items():
        cohort = [s for s in slots if s["target_code"]==code]
        need([slot_key(s) for s in cohort]==[(f,h,n) for f in range(2) for h in HISTORIES],
             "Changed b0 target cohort")
        focus[str(code)] = dict(join_keys=[s["join_key"] for s in cohort],summary=b0_summary(cohort))
    return dict(applied_to_scores=False,reference_array=JOB,reference_mode=OLD,
                control_array=JOB,control_mode=OLD,
                reference_use="The reference and all numerical contrasts use this account's native control.",
                control_confounding=True,
                interpretation="Native comparisons include changes to direct or cross connections. "
                               "Use bridge_direct against RETX2. Compare b0 buffer and b0 fanout separately.",
                positive_margin_V="min(q0p - 0.72, 0.18 - q0n)",
                negative_margin_V="min(q0n - 0.72, 0.18 - q0p)",
                overall=b0_summary(slots),by_target=focus)


def make_slot(family,history,n,arms,paths,reference):
    need(set(arms)==set(paths)==set(ARMS), "Missing arm")
    a=arms[OLD]
    need(all(a[k]==v[k] for v in arms.values() for k in ("target_code","target_diff_V","nominal_edges_s")),
         "Unmatched conversion or aperture")
    need(paths[OLD]["master_diff_V"] == reference, "Retained master differs from control")
    contrasts = {}
    for label,lhs,rhs in CONTRASTS:
        contrasts[label] = {"primary": {k:delta(paths[lhs][k],paths[rhs][k]) for k in PRIMARY}}
        contrasts[label].update(release_contrast(paths))
        for edge in EDGES:
            left,right = (paths[arm][edge] for arm in (lhs,rhs))
            contrasts[label][edge] = {k:delta(left[k],right[k]) for k in APERTURE}
    bus = paths[OLD]["bus_65_minus_55_lsb"]
    i = 3*family + HISTORIES.index(history)
    return dict(family=family,history=history,conversion=n,target_code=a["target_code"],
                target_diff_V=a["target_diff_V"], control_case_index=CONTROL_IDS[i], trial_case_index=i,
                control_slot=[JOB,CONTROL_IDS[i],n], join_key=[family,history,n],
                reference_array=JOB,reference_mode=OLD,reference_portable_sha256=design.REFERENCE_PINS[str(i)],
                control_master_V=reference,arms=arms,transfer=paths,contrasts=contrasts,
                large_control_bus_step=None if bus is None else abs(bus)>=50.)


def large_bus(slots):
    # Define membership once from the retained control. Compare only the same
    # complete pairs, listing every missing trial and the original denominator.
    cohort = [s for s in slots if s["large_control_bus_step"] is True]
    missing = [[*slot_key(s),a] for s in cohort for a in ARMS
               if s["transfer"][a]["hold_65_minus_55_lsb"] is None]
    paired = [s for s in cohort if all(s["transfer"][a]["hold_65_minus_55_lsb"] is not None for a in ARMS)]
    metrics = {}
    for a in ARMS:
        vals = [s["transfer"][a]["hold_65_minus_55_lsb"] for s in paired]
        metrics[a] = dict(median_abs_hold_change_lsb=median(map(abs,vals)) if vals else None,
                          signed_hold_change_lsb=signed_stats(vals))
    return dict(control=JOB+" "+OLD, threshold_lsb=50, selected=len(cohort), paired=len(paired),
                missing_control_steps=sum(s["large_control_bus_step"] is None for s in slots),
                missing=missing, arms=metrics)


def fit(points):
    # Signed drift versus target voltage in LSB, through the origin.
    # The training set is fixed. Do not refit a subset of a missing cohort.
    valid = [(x,y) for x,y in points if x is not None and y is not None]
    out = dict(available=len(valid),missing=len(points)-len(valid),slope=None,
               through_origin=True,peak_abs_residual_lsb=None)
    xx = math.fsum(x*x for x,_ in valid)
    if len(points)!=len(valid) or xx==0:
        return out
    slope = math.fsum(x*y for x,y in valid)/xx
    return dict(out,slope=slope,
                peak_abs_residual_lsb=max(abs(y-slope*x) for x,y in valid))


def plateau_fits(slots):
    retained = [s for s in slots if s["history"]=="plateau"]
    if not retained:
        return None
    fits = {}
    for arm in (*ARMS, CONTRAST):
        def value(s,edge,k):
            if arm == CONTRAST:
                return s["contrasts"][arm][edge][k]
            p = s["transfer"][arm]
            return (p if edge=="primary" else p[edge])[k]
        fits[arm] = {
            edge:{k:fit([(s["target_diff_V"]/LSB,value(s,edge,k)) for s in retained]) for k in fields}
            for edge,fields in (("primary",("master_lsb","hold_41_lsb","drift_38_to_41_lsb",
                                            "drift_41_to_55_lsb","hold_65_minus_55_lsb","dac_67ps_lsb")),
                                ("low",("live_hold_lsb","handoff_lsb","handoff_minus_hold_lsb")),
                                ("main",("live_hold_lsb","handoff_lsb","handoff_minus_hold_lsb")))}
    return dict(available_slots=len(retained),x="target_diff_V / LSB",y="signed error or drift in LSB",
                applied_to_scores=False, fits=fits)


def history_residuals(slots):
    # One family at a time. Project the plateau amplitude term out of the
    # other histories for diagnosis only, preserving the scored values.
    estimates = plateau_fits(slots)["fits"]
    out = {}
    for arm in ARMS:
        model = estimates[arm]
        out[arm] = {}
        for hist in HISTORIES[1:]:
            retained = [s for s in slots if s["history"]==hist]
            out[arm][hist] = {}
            for name,edge,k in (("38","primary","master_lsb"),("41","primary","hold_41_lsb"),
                                ("55","low","live_hold_lsb"),("65","main","live_hold_lsb")):
                slope = model[edge][k]["slope"]
                values = []
                for s in retained:
                    p = s["transfer"][arm]
                    err = (p if edge=="primary" else p[edge])[k]
                    values.append(delta(err,None if slope is None else slope*s["target_diff_V"]/LSB))
                out[arm][hist][name] = dict(slope=slope, signed_residual_lsb=values,
                                           summary=signed_stats(values))
    return dict(applied_to_scores=False,training_history="plateau",order="conversion 0..11",arms=out)


def drain_fit(slots):
    """Estimate one signed slope on alternate, test it on all multilevel observations."""
    out = {}
    for arm in ARMS:
        def pairs(history):
            use=sorted((s for s in slots if s["history"]==history),key=lambda s:s["conversion"])
            need([s["conversion"] for s in use]==list(range(12)), "Incomplete history for drain fit")
            return [(p["drain_change_lsb"],p["drift_38_to_41_lsb"]) for s in use
                    for p in [s["transfer"][arm]]]
        train=pairs("alternate")
        held=pairs("multilevel")
        estimate=fit(train)
        k=estimate["slope"]
        correlation=None
        if k is not None:
            xx=math.fsum(x*x for x,y in train)
            yy=math.fsum(y*y for x,y in train)
            if yy>0:
                correlation=math.fsum(x*y for x,y in train)/math.sqrt(xx*yy)
        errors=[None if k is None or x is None or y is None else y-k*x for x,y in held]
        out[arm]=dict(training=estimate,uncentered_correlation=correlation,
                      held_out_raw_lsb=signed_stats([y for x,y in held]),
                      held_out_residual_lsb=signed_stats(errors),signed_residual_lsb=errors)
    return dict(training_history="alternate",held_out_history="multilevel",applied_to_scores=False,
                x="CML drain differential change 38 to 41 ps in LSB",
                y="hold differential change 38 to 41 ps in LSB",arms=out)


def late_feedthrough(slots):
    """Signed differential drift at the measured main edge minus the low edge."""
    arms = {}
    for arm in ARMS:
        paths = [s["transfer"][arm] for s in slots]
        x = [p["bus_65_minus_55_lsb"] for p in paths]
        y = [p["hold_65_minus_55_lsb"] for p in paths]
        arms[arm] = dict(n=len(paths), **fit(list(zip(x,y,strict=True))),
                         bus_change_lsb=signed_stats(x), hold_change_lsb=signed_stats(y))
    return dict(applied_to_scores=False, arms=arms, x="bus 65 minus 55 ps in LSB",
                y="hold 65 minus 55 ps in LSB", slope_units="V/V",
                interpretation="Signed association only. No fit for missing samples or zero bus energy.")


def raw_gain_fit(slots):
    """Fit signed differential signals through the origin without per-slot division."""
    fits = {}
    for arm in ARMS:
        fits[arm] = {}
        for edge in EDGES:
            points = []
            for slot in slots:
                view = slot["transfer"][arm][edge]
                def signal(key):
                    err = view[key]
                    return None if err is None else err + slot["target_diff_V"]/LSB
                points.append((signal("cml_input_lsb"),signal("cml_output_lsb"),signal("handoff_lsb")))
            fits[arm][edge] = dict(drain_vs_input=fit([(x,y) for x,y,z in points]),
                                   handoff_vs_drain=fit([(y,z) for x,y,z in points]),
                                   handoff_vs_input=fit([(x,z) for x,y,z in points]))
    return dict(applied_to_scores=False,arms=fits,units="Signed differential LSB, slope in V/V")


def summarize(slots):
    metrics={}
    for arm in ARMS:
        rows = [s["arms"][arm] for s in slots]
        paths = [s["transfer"][arm] for s in slots]
        result=dict(conversions=len(rows),code_profile=code_profile(rows),
                    unresolved_bits_msb_to_lsb=[sum(r["raw_bits_msb_to_lsb"][j] is None for r in rows)
                                               for j in range(7)],
                    invalid_read_windows=sum(r["read_window_valid"] is not True for r in rows),
                    invalid_common_modes=sum(r["common_mode"]["valid"] is not True for r in rows))
        for key in (*PRIMARY,"master_delta_vs_control_lsb"):
            result[key] = signed_stats([p[key] for p in paths])
        for edge in EDGES:
            view = {k:signed_stats([p[edge][k] for p in paths])
                    for k in APERTURE}
            errors = [p[edge]["handoff_lsb"] for p in paths]
            view["outside_one_lsb"] = sum(e is not None and abs(e)>1 for e in errors)
            view["within_one_lsb"] = sum(e is not None and abs(e)<=1 for e in errors)
            view["incomplete"] = sum(not p[edge]["complete"] for p in paths)
            result[edge] = view
        result["release"] = release_summary([p["release"] for p in paths])
        result["change_38_25_to_39_5"] = {k:signed_stats([p["change_38_25_to_39_5"][k] for p in paths])
                                        for k in RELEASE_FIELDS}
        metrics[arm]=result
    diffs = {label:{edge:{k:signed_stats([s["contrasts"][label][edge][k] for s in slots])
                                for k in (PRIMARY if edge=="primary" else APERTURE)}
                    for edge in ("primary",*EDGES)} for label,_,_ in CONTRASTS}
    changes = [s["contrasts"][CONTRAST] for s in slots]
    for name in ("release","shifted_release"):
        diffs[CONTRAST][name]=release_summary([p[name] for p in changes])
    diffs[CONTRAST]["change_38_25_to_39_5"] = {
        k:signed_stats([p["change_38_25_to_39_5"][k] for p in changes]) for k in RELEASE_FIELDS}
    return dict(arms=metrics, contrasts=diffs, large_bus_step=large_bus(slots),
                plateau_slopes=plateau_fits(slots),raw_gain_fit=raw_gain_fit(slots),
                late_feedthrough=late_feedthrough(slots))


def coverage(slots):
    missing=[]
    for s in slots:
        for edge in EDGES:
            failed = [arm for arm in ARMS if not s["transfer"][arm][edge]["complete"]]
            if failed:
                missing.append([*slot_key(s),edge,failed])
    return dict(matched_conversions=len(slots),matched_apertures=len(slots)*2,
                fully_comparable_apertures=2*len(slots)-len(missing),missing_apertures=missing)


def check_trial(trial,job):
    need(trial["status"]=="complete" and trial["completed_cases"]==trial["planned_cases"]==
         len(trial["cases"])==len({c["job_id"] for c in trial["cases"]})==6 and
         trial["accepted_arrays"]=={"A":job} and trial["execution_account"]==ACCOUNT and
         trial["diagnostic_only"] is True and trial["stage_frontend_pass"] is None and
         trial["full_112gs_adc_pass"] is None and trial["passing_hardware_groups"]==[],
         "Incomplete six-case diagnostic or invalid account")
    need(design.CONTROL_IDS==CONTROL_IDS and design.MODES==(NEW,) and
         (NEW,OLD,ACCOUNT,JOB,design.REPLICAS) in (("PADISO","TGONLY","first","852232",0),
                                                  ("PADWIRE","TGCROSS","second","852260",1)),
         "Wrong trial configuration")


def check_topology(base, spec):
    need(base["intervention_bank"]==spec["intervention_bank"]==0 and
         base["buffer_differential_gain"]==base["differential_scale"]==design.COARSE_GAIN and spec["buffer_differential_gain"]==design.GAIN and
         base["active_bank_clocked_tg_units"]==1 and base["active_bank_replica_units"]==design.REPLICAS and
         base["active_bank_parked_tg_units"]==spec["active_bank_parked_tg_units"]==0 and
         spec["active_bank_clocked_tg_units"]==spec["active_bank_replica_units"]==0 and
         spec["active_bank_clocked_pmos_units"]==2 and spec["active_bank_parked_nmos_units"]==0 and
         spec["hold_dummy_nmos_width_nm"]==1500 and spec["hold_dummy_nmos_units"]==2 and spec["hold_dummy_nmos_gate"]==design.HOLD_GATE and spec["fir_taps"]==list(design.FIR_TAPS) and spec["fir_ui_s"]==design.FIR_UI and spec["fir_base_array"]=="855931" and spec["decision_base_array"]=="855954" and spec["center_base_array"]=="856046" and spec["coarse_base_array"]=="856102" and spec["single_base_array"]==design.SINGLE_BASE_ARRAY
         and spec["retx2_base_array"]=="856592" and spec["bridge_connection"]==design.BRIDGE_CONNECTION
         and spec["bridge_fF"]==design.BRIDGE_FF
         and spec["extra_hold_fF"]==design.EXTRA_HOLD_FF and spec["fir_scale"]==design.FIR_SCALE
         and spec["differential_scale"]==design.GAIN and spec["output_isolated"] is (ACCOUNT=="first") and spec["shunt_ohm"]==6400. and spec["bitfork_base_array"]=="858007"
         and spec["drive_limit_mV"]==design.DRIVE_LIMIT_MV and spec["input_unilateral"] is design.UNILATERAL
         and spec["unilateral_bank"]==design.U_BANK and spec["unilateral_gain"]==design.U_GAIN and spec["trim_bits"]==design.precharge_spec()["trim_bits"] and spec["trim_pq_aF"]==design.precharge_spec()["trim_pq_aF"] and spec["active_bank_pmos_replica_units"]==2,
         "Unexpected native or hold dummy topology or gain")


def compare(report_path, trial_sha, control_path):
    import study_case
    early = early_reader()
    parent = early.reader()
    native = parent.native_reader()
    analyzer = native.native_analyzer()
    report_path, control_path = Path(report_path), Path(control_path)
    control = native.pinned(control_path,CONTROL)
    pair = native.pinned(Path(os.environ.get("PAM4_TG_COMPARISON",control_path.with_name("paired_comparison.json"))),PAIR)
    need(control["schema"]==PARENT.lower() and control["manifest_sha256"]==design.TG_MANIFEST and
         control["authorization_sha256"]==design.TG_AUTH and
         pair["trial_array"]==JOB and pair["trial_sha256"]==CONTROL and
         pair["control_array"]=={"TGONLY":"851236","TGCROSS":"851242"}[OLD] and
         pair["trial_mode"]==OLD and pair["execution_account"]==ACCOUNT and
         pair["control_mode"]=={"TGONLY":"RSHUNT","TGCROSS":"RTRACK"}[OLD] and
         pair["matched_conversions"]==72 and pair["matched_apertures"]==pair["fully_comparable_apertures"]==144,
         "Wrong retained switch comparison")
    retained = {slot_key(s):s for s in pair["slots"]}
    retained_gates = {(g["family"],g["history"]):g for g in pair["case_gates"] if g["arm"]==OLD}
    need(len(pair["slots"])==len(retained)==72 and len(retained_gates)==6, "Incomplete retained evidence")
    trial = native.pinned(report_path,trial_sha)
    job = trial["accepted_arrays"]["A"]
    need(type(job) is str and job.isdecimal() and int(job)>0 and job not in ("852232","852260","851236","851242","850851","850853","850584","850589","850353","850362","850216","850223","849453","848355","848362","834782","834550","848970","834305","839968","839982","834577","842600","844792","844814","845584","845591","842588","845982","846395","846398","845979","846936","846930","847367","847713","847724"),
         "Invalid trial job")
    check_trial(trial,job)
    check_trial(control,JOB)
    approval = native.pinned(report_path.parent/"approval.json",trial["approval_sha256"])
    submission = native.pinned(report_path.parent/"submission.json",trial["submission_sha256"])
    need(approval["approved"] is True and submission["job_id"] == job and submission["state"] == "accepted"
         and submission["approval_sha256"] == trial["approval_sha256"], "Unbound submission")
    auth = native.pinned(HERE/"AUTHORIZATION.json",trial["authorization_sha256"])
    manifest = HERE/"SHA256SUMS.txt"
    need(native.sha(manifest)==trial["manifest_sha256"] and
         manifest.read_text("ascii").splitlines().count(trial["authorization_sha256"]+"  AUTHORIZATION.json")==1 and
         trial["schema"]==auth["schema"]==HERE.name.lower() and auth["execution_account"]==ACCOUNT and
         trial["control_array"]==auth["control_array"]==JOB and
         trial["control_report_sha256"]==auth["control_report_sha256"]==CONTROL and
         trial["predecessor_comparison_sha256"]==auth["predecessor_comparison_sha256"]==PAIR,
         "Unbound package or direct control")
    slots,gates,families,clocks = [],[],{},[]
    evidence = design.evidence()
    for i,j in enumerate(CONTROL_IDS):
        old = control["cases"][j]
        family,h = divmod(i,3)
        history = HISTORIES[h]
        need(old["array_id"]==JOB and old["execution_account"]==ACCOUNT and old["stage"]==old["study_stage"]=="A"
             and old["case_index"]==old["local_index"]==old["design"]["index"]==j
             and old["design"]["stimulus"]==history and old["diagnostic_only"] is True and old["state"]=="measured",
             "Wrong retained case")
        need(old["design"]["study_mode"]==OLD and old["design"]["group_index"]==family
             and old["stage_case_pass"] is False, "Changed native switch case")
        before = parent.measured_slots(control_path,old,control,False,analyzer)
        check_counts(old,before)
        gates.append(native_gate(old,family,history,OLD))
        need(gates[-1]==retained_gates[family,history],"Changed switch gate evidence")
        original = native.pinned(control_path.parent/f"case-{j}"/"measurements.json", old["measurements_sha256"])
        old_facts = native.read(control_path.parent/f"case-{j}"/"case.json")
        old_phase = native.pinned(control_path.parent/f"case-{j}"/"phase_receipt.json", old["phase_sha256"])
        study_case.verify_gap(original["bank4_rise"],old_facts["wave"],old_facts["settings"])
        for row in original["rows"]:
            study_case.verify_decision_witness(row["decision_witness"],old_facts["wave"],row["conversion"])
        study_case.verify_raw_readback(original["rows"],old_phase["scoring"]["raw_decisions"],old_facts["wave"])
        release_witness.verify(original["rows"],old_facts["wave"],old_facts["settings"])
        entry = evidence[str(j)]
        need(all(entry[k]==old[k] for k in ("portable_sha256","phase_sha256","measurements_sha256",
                                            "retirement_sha256")), "Changed switch provenance")
        anchor = entry["master_diff_V"]
        need(len(anchor)==12 and all(math.isfinite(x) for x in anchor), "Incomplete switch master reference")
        rows={OLD:before}
        samples={OLD:native.indexed(original["rows"],12)}
        link=parent.control_link(old)
        c = trial["cases"][i]
        spec = design.case_spec(i)
        _,meta = design.build(i)
        need(c["design"]==spec and c["stage"]==c["study_stage"]=="A" and c["state"]=="measured" and
             c["case_index"]==c["local_index"]==spec["index"]==i and c["diagnostic_only"] is True and
             c["execution_account"]==ACCOUNT and c["array_id"]==job and
             spec["stimulus"]==history and spec["study_mode"]==NEW and spec["group_index"]==family,
             "Wrong array element, history or family")
        need(spec["control_case_index"]==spec["control_local_index"]==spec["control_global_index"]==j and
             c["control_global_index"]==c["control_local_index"]==j and link==auth["controls"][str(i)] and
             all(c[k]==v for k,v in link.items()) and
             auth["portable_sha256"][str(i)]==c["portable_sha256"]==meta["portable_sha256"]!=old["portable_sha256"],
             "Wrong control or portable input")
        check_topology(old["design"],spec)
        reference_pin = design.REFERENCE_PINS[str(i)]
        need(len(reference_pin)==64 and all(ch in "0123456789abcdef" for ch in reference_pin)
             and spec["reference_array"]==JOB and spec["reference_sha256"]==reference_pin==old["portable_sha256"]
             and reference_pin != c["portable_sha256"], "Unbound native control reference")
        families.setdefault(spec["hardware_group"],{})[history] = i
        rows[NEW] = parent.measured_slots(report_path,c,trial,True,analyzer)
        check_counts(c,rows[NEW])
        gates.append(native_gate(c,family,history,NEW))
        src = report_path.parent/f"case-{i}"
        facts = native.read(src/"case.json")
        need(facts["settings"]==meta["diagnostic"] and facts["wave"]==meta["wave"], "Unbound design")
        m = native.pinned(src/"measurements.json",c["measurements_sha256"])
        phase = native.pinned(src/"phase_receipt.json",c["phase_sha256"])
        study_case.verify_measurement_paths(m,facts,phase)
        study_case.verify_gap(m["bank4_rise"],facts["wave"],facts["settings"])
        release_witness.verify(m["rows"],facts["wave"],facts["settings"])
        study_case.verify_raw_readback(m["rows"],phase["scoring"]["raw_decisions"],facts["wave"])
        samples[NEW]=native.indexed(m["rows"],12)
        for a,record,measures in ((OLD,old,original),(NEW,c,m)):
            need(all(measures[k]==record[k] for k in ("clock_train","assist_clock_train"))
                 and measures["clock_train"]["actual_clock_train_pass"] is record["checks"]["primary_clock_train"],
                 "Wrong clock train")
            clocks.append(dict(arm=a,case_index=record["case_index"],control_case_index=j,family=family,
                               history=history,clock_train=record["clock_train"],
                               assist_clock_train=record["assist_clock_train"]))
        for n in range(12):
            obs = {arm:rows[arm][n] for arm in ARMS}
            need(obs[OLD]==retained[family,history,n]["arms"][OLD],"Changed retained control")
            slot = entry["slots"][n]
            need(slot["conversion"]==n and all(obs[OLD][k]==slot[k] for k in ("target_code","target_diff_V"))
                 and all(abs(slot[k]-t)<1e-18 for k,t in zip(("master_s","low_s","main_s"),
                         obs[OLD]["nominal_edges_s"],strict=True)), "Wrong control slot target or timing")
            paths = {arm:transfer(samples[arm][n],obs[arm],anchor[n]) for arm in ARMS}
            paired = make_slot(family,history,n,obs,paths,anchor[n])
            b0 = {arm:b0_observation(samples[arm][n],obs[arm]) for arm in ARMS}
            need(b0[OLD]==retained[family,history,n]["b0"][OLD],"Changed retained b0 observation")
            paired.update(b0=b0,b0_contrast=b0_contrast(b0))
            slots.append(paired)
    need(large_bus(slots)["selected"] == 36 and all(
         large_bus([s for s in slots if s["family"]==f])["selected"] == 18 for f in range(2)),
         "Changed retained bus-step cohort")
    published = {g["hardware_group"]:g for g in trial["hardware_groups"]}
    need(len(published)==len(trial["hardware_groups"])==2 and set(published)==set(families),
         "Incomplete hardware families")
    for label,indices in families.items():
        g = published[label]
        need(len(indices)==3 and g["histories"]==indices and g["complete"] is True and g["diagnostic_only"] is True and
             g["stage_group_pass"] is all(trial["cases"][v]["stage_case_pass"] for v in indices.values()),
             "Changed three-history gate")
    winners = sorted(k for k,v in published.items() if v["stage_group_pass"])
    need(winners==sorted(trial["diagnostic_groups_meeting_original_gates"]),"Different family pass list")
    need(len(gates)==12 and len(slots)==len(set(map(slot_key,slots)))==72, "Incomplete paired study")
    focus = {str(code):[s for s in slots if s["target_code"]==code] for code in (85,42)}
    for code,n in (("85",7),("42",8)):
        need([slot_key(s) for s in focus[code]]==[(f,h,n) for f in range(2) for h in HISTORIES],
             "Changed 85 or 42 cohort")
    return dict(schema=trial["schema"]+"_paired",diagnostic_only=True,stage_frontend_pass=None,full_112gs_adc_pass=None,
                control_array=JOB,control_sha256=CONTROL,source_comparison_sha256=PAIR,trial_array=job,
                trial_sha256=trial_sha,**coverage(slots),overall=summarize(slots),execution_account=ACCOUNT,
                trial_mode=NEW,control_case_indices=list(CONTROL_IDS),clock_evidence=clocks,
                control_mode=OLD,reference_array=JOB,reference_mode=OLD,
                reference_portable_sha256=design.REFERENCE_PINS,b0_diagnostic=b0_diagnostic(slots),
                release_diagnostic=dict(applied_to_scores=False,offsets_ps=list(RELEASE_PS),
                    shifted_release="Trial at second timestamp minus control at first, exactly 1.5 ps later",
                    change_38_25_to_39_5="Signed change from 38.25 to 39.5 ps (1.25 ps interval)",
                    by_target={k:dict(join_keys=[s["join_key"] for s in subset],summary=summarize(subset))
                               for k,subset in focus.items()}),
                by_history={h:summarize([s for s in slots if s["history"]==h]) for h in HISTORIES},
                by_family={str(f):summarize([s for s in slots if s["family"]==f]) for f in range(2)},
                by_family_history={str(f):{h:summarize([s for s in slots if s["family"]==f and s["history"]==h])
                                           for h in HISTORIES} for f in range(2)},
                drain_hold_fit={str(f):drain_fit([s for s in slots if s["family"]==f]) for f in range(2)},
                plateau_projection={str(f):history_residuals([s for s in slots if s["family"]==f]) for f in range(2)},
                case_gates=gates,diagnostic_groups_meeting_original_gates=winners,passing_hardware_groups=[],slots=slots)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for flag in ("control","report","output"):
        cli.add_argument("--"+flag,type=Path,required=True)
    cli.add_argument("--trial-sha256",required=True)
    args = cli.parse_args()
    result = compare(args.report,args.trial_sha256,args.control)
    early_reader().reader().native_reader().write_result(args.output,result)


if __name__=="__main__":
    main()

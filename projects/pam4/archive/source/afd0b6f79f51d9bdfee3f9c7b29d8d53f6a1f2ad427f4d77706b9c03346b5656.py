"""Pair 847713 with the matched b0 midpoint trial."""
import math
import argparse
from collections import Counter
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARENT = "PAM4_TI112_CML_RESTORE_ACCT1_TT_20261215"
CONTROL = "3de918aa5807340a2cd03454c49e8e4e39e377e178f71aad683ff54ff3d5ea18"
PAIR = "cde65d1cd23ca67872a9a8475ba0ce2456235751aa99937d3b428ed79ed37d6e"
EARLY_READER = "32b1a7517769ea0d7fc823a34d3b7df97925e34d4523ddd50e1cb54ba56ae349"
OLD, NEW = "RESTORE", "MIDPOINT"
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


def code_state(error):
    if error is None:
        return "unresolved"
    return "within_one" if abs(error)<=1 else "over_one"


def bit_state(bit, expected):
    if bit is None:
        return "unresolved"
    return "correct" if bit==expected else "wrong"


def bit_outcomes(row):
    target = row["target_code"]
    error = row["registered_error"]
    code = None if error is None else target+error
    return dict(register=code_state(error), comparator=code_state(row["comparator_error"]),
                prefix_b6_b2=bit_state(None if code is None else code>>2,target>>2),
                **{f"raw_b{n}": bit_state(row["raw_bits_msb_to_lsb"][6-n],(target>>n)&1)
                   for n in (2,3,4,5,6)},
                raw_b0=bit_state(row["raw_bits_msb_to_lsb"][6],target&1),
                reg_b1=bit_state(None if code is None else (code>>1)&1, (target>>1)&1),
                raw_b1=bit_state(row["raw_bits_msb_to_lsb"][5], (target>>1)&1),
                reg_b0=bit_state(None if code is None else code&1, target&1))


def classify_reference(v):
    high, low = .72, .18
    if v["c2z"]>=high and v["cb2z"]<=low and v["c2o"]<=low and v["cb2o"]>=high:
        return "Z"
    if v["c2o"]>=high and v["cb2o"]<=low and v["c2z"]<=low and v["cb2z"]>=high:
        return "O"
    return "indeterminate"


def probe(point, target):
    v = point["voltage_V"]
    gate = classify_reference(v)
    span = v["rhi"]-v["rlo"]
    need(span>0, "Inverted reference rails")
    plate = v["b2p"]-v["b2n"]
    sense = point["sensep_minus_sensen_V"]
    mp = point["mp_minus_mn_V"]
    need(math.isclose(v["sensep"]-v["sensen"],sense,abs_tol=1e-14) and
         math.isclose(v["mp"]-v["mn"],mp,abs_tol=1e-14), "Signed voltage evidence mismatch")
    ref = span if gate=="Z" else -span if gate=="O" else None
    t = (target>>1)&1
    def sign_state(x):
        return bit_state(None if x==0 else int(x>0),t)
    return dict(time_s=point["time_s"], gate=gate, c2z_V=v["c2z"], cb2z_V=v["cb2z"], c2o_V=v["c2o"],
                cb2o_V=v["cb2o"], b2p_V=v["b2p"], b2n_V=v["b2n"], rlo_V=v["rlo"], rhi_V=v["rhi"],
                b2_differential_mV=1000*plate, selected_reference_differential_mV=None if ref is None else 1000*ref,
                b2_minus_selected_reference_mV=None if ref is None else 1000*(plate-ref),
                b2p_minus_target_rail_mV=None if ref is None else 1000*(v["b2p"]-v["rhi" if gate=="Z" else "rlo"]),
                b2n_minus_target_rail_mV=None if ref is None else 1000*(v["b2n"]-v["rlo" if gate=="Z" else "rhi"]),
                plate_on_selected_side=None if ref is None else plate*ref>0,
                b1_sense_mV=1000*sense, b1_sense_target_side=sign_state(sense),
                mp_minus_mn_mV=1000*mp, mp_target_side=sign_state(mp),
                b1_regeneration_mV=1000*point["x_minus_y_V"],
                b1_raw_output_mV=1000*point["rawp_minus_rawn_V"])


LABELS = {
    "trial_launch":"launch", "pre_original_rise":"pre", "original_rise":"compare",
    "original_plus4":"delayed_compare", "original_plus5":"plus5", "original_plus9":"delayed_plus5",
    "boost":"plus10","plus16":"plus16","plus24":"plus24", "original_read":"read",
    "release":"release", "b0_compare":"next_compare"}


def analog(points, target):
    out={}
    for name,label in LABELS.items():
        p=points[label]
        v=p["voltage_V"]
        info=probe(p,target)
        b1=classify_reference({"c2z":v["c1z"],"cb2z":v["cb1z"],"c2o":v["c1o"],"cb2o":v["cb1o"]})
        diff=v["b1p"]-v["b1n"]
        span=v["rhi"]-v["rlo"]
        need(math.isclose(diff,p["bottomp_minus_bottomn_V"],abs_tol=1e-14),"Changed b1 bottom")
        info.update(b1_gate=b1, b1_O_side=diff<0, b1_differential_mV=1000*diff,
                    b1_minus_O_mV=1000*(diff+span), b1p_minus_lo_mV=1000*(v["b1p"]-v["rlo"]),
                    b1n_minus_hi_mV=1000*(v["b1n"]-v["rhi"]),
                    b2_O_side=info["b2_differential_mV"]<0, b2_Z_side=info["b2_differential_mV"]>0,
                    b1_controls_V={k:v[k] for k in ("trial1","c1z","cb1z","c1o","cb1o","bit1","bit1b","clk1","clk1_boost","clk0")},
                    b2_decode_V={k:v[k] for k in ("bit2","bit2b","qdecode2p","qdecode2n")},
                    b1_held_low_mV=1000*p["lp_minus_ln_V"])
        out[name]=info
    return out


def repair_keys(slots):
    return [list(slot_key(s)) for s in slots if
            s["change"]["transitions"]["prefix_b6_b2"]=="correct_to_correct" and
            s["change"]["transitions"]["register"]=="over_one_to_within_one" and
            s["change"]["registered_b1_wrong_to_correct"] and
            bit_outcomes(s["arms"][NEW])["raw_b1"]=="correct"]


def b0_keys(slots):
    return [list(slot_key(s)) for s in slots if s["change"]["tolerance_repair"]=="b0_only_tolerance_repair"]


def changes(s):
    a, b = (s["arms"][arm] for arm in (OLD,NEW))
    before, after = bit_outcomes(a), bit_outcomes(b)
    t = s["target_code"]
    x, y = a["registered_error"], b["registered_error"]
    b1_corrected = (before["reg_b1"],after["reg_b1"])==("wrong","correct")
    if before["register"]=="over_one" and after["register"]=="within_one":
        if ((t+x)^(t+y))==1:
            reason = "b0_only_tolerance_repair"
        elif b1_corrected and after["raw_b1"]=="correct":
            reason = "b1_corrected_raw_and_registered"
        elif b1_corrected:
            reason = "registered_b1_corrected_without_raw_confirmation"
        else:
            reason = "other_register_change"
    else:
        reason = None
    return dict(transitions={key:before[key]+"_to_"+after[key] for key in before},
                registered_b1_wrong_to_correct=b1_corrected,
                raw_and_registered_b1_both_wrong_to_correct=b1_corrected and
                    (before["raw_b1"],after["raw_b1"])==("wrong","correct"),
                tolerance_repair=reason)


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


def precharge_readout(row, outcome, vdd, arm=NEW):
    """Evidence at fixed instants. Sign does not fill a missing decision."""
    import study_design as design
    need(arm in (OLD,NEW), "Unknown study arm")
    hi,lo = (design.CONTROL_HI,design.CONTROL_LO) if arm==OLD else (design.REF_HI,design.REF_LO)
    need(row["target_code"]==outcome["target_code"] and vdd==.9, "Unexpected precharge fixture")
    reg = None if outcome["registered_error"] is None else outcome["registered_error"]+row["target_code"]
    result = {}
    for bit in design.PRECHARGE_BITS:
        obs = row["decision_witness"][f"b{bit}"]
        record = {}
        for label in ("pre","compare","plus5","read"):
            point = obs[label]
            v = point["voltage_V"]
            x,y = v[f"XCMP{bit}.x"],v[f"XCMP{bit}.y"]
            p,n = v[f"q{bit}p"],v[f"q{bit}n"]
            need(all(math.isfinite(k) for k in (x,y,p,n)) and
                 math.isclose(x-y,point["x_minus_y_V"],rel_tol=0.,abs_tol=1e-12) and
                 math.isclose(p-n,point["rawp_minus_rawn_V"],rel_tol=0.,abs_tol=1e-12) and
                 abs(v["rhi"]-hi)<=1e-6 and abs(v["rlo"]-lo)<=1e-6,
                 "Unbound regeneration or reference evidence")
            record[label]=dict(time_s=point["time_s"],x_V=x,y_V=y,x_minus_y_mV=1000*(x-y),
                               common_V=.5*(x+y),raw_p_V=p,raw_n_V=n,sense_mV=1000*point["sensep_minus_sensen_V"])
        sign = None if p==n else int(p>n)
        low,high=.2*vdd,.8*vdd
        margin = min(max(p,n)-high, low-min(p,n))
        raw = outcome["raw_bits_msb_to_lsb"][6-bit]
        need((sign if margin>=0 else None)==raw,"Raw voltage and scored bit differ")
        registered = None if reg is None else (reg>>bit)&1
        record.update(raw_bit=raw,registered_bit=registered,raw_sign_bit=sign,
                      sign_matches_register=None if None in (sign,registered) else sign==registered,
                      high_margin_mV=1000*(max(p,n)-high),low_margin_mV=1000*(low-min(p,n)),
                      raw_margin_mV=1000*margin,precharge_min_V=min(record["pre"]["x_V"],record["pre"]["y_V"]))
        result[f"b{bit}"]=record
    return result


def precharge_summary(slots):
    from statistics import median
    def stats(xs):
        return dict(minimum=min(xs),median=median(xs),maximum=max(xs)) if xs else None
    metrics = {}
    for bit in ("b5","b1","b0"):
        arms = {}
        for arm in (OLD,NEW):
            obs = [s["precharge"][arm][bit] for s in slots]
            arms[arm]=dict(records=len(obs),
                precharge_min_V=stats([r["precharge_min_V"] for r in obs]),
                abs_xy_mV={label:stats([abs(r[label]["x_minus_y_mV"]) for r in obs])
                           for label in ("pre","compare","plus5","read")},
                raw_margin_mV=stats([r["raw_margin_mV"] for r in obs]),
                unresolved=sum(r["raw_bit"] is None for r in obs),
                sign_register_mismatch=sum(r["sign_matches_register"] is False for r in obs),
                sign_register_missing=sum(r["sign_matches_register"] is None for r in obs))
        pairs = [(s["precharge"][OLD][bit], s["precharge"][NEW][bit], list(slot_key(s))) for s in slots]
        flips = [k for a,b,k in pairs if a["raw_sign_bit"]!=b["raw_sign_bit"] and
                 None not in (a["raw_sign_bit"],b["raw_sign_bit"])]
        moved = [k for a,b,k in pairs if a["registered_bit"]!=b["registered_bit"] and
                 None not in (a["registered_bit"],b["registered_bit"])]
        metrics[bit] = dict(arms=arms, raw_sign_flips=flips,registered_bit_flips=moved,
                            rail_delta_mV=stats([b["raw_margin_mV"]-a["raw_margin_mV"] for a,b,k in pairs]))
    return metrics


def summarize(slots):
    limits = early_reader().reader().limits
    counts = {}
    for arm in (OLD,NEW):
        rows = [s["arms"][arm] for s in slots]
        fields = ("registered_error","comparator_error")
        stats = {k:limits([r[k] for r in rows]) for k in fields}
        for m in (rows[0]["metrics"] if rows else ()):
            stats[m] = limits([r["metrics"][m] for r in rows],10 if m.endswith("_mV") else 1)
        stats["unresolved_bits_msb_to_lsb"] = [sum(r["raw_bits_msb_to_lsb"][i] is None for r in rows)
                                               for i in range(7)]
        stats["invalid_read_windows"] = sum(r["read_window_valid"] is False for r in rows)
        stats["invalid_common_mode_frames"] = sum(r["common_mode"]["valid"] is False for r in rows)
        stats["code_profile"] = code_profile(rows)
        counts[arm] = stats
    keys = ("register","comparator","reg_b1","reg_b0","prefix_b6_b2",*(f"raw_b{n}" for n in range(7)))
    losses, fixes = {}, {}
    for n in range(7):
        key = f"raw_b{n}"
        def omitted(s,arm):
            return s["arms"][arm]["raw_bits_msb_to_lsb"][6-n] is None
        losses[key] = [list(slot_key(s)) for s in slots if not omitted(s,OLD) and omitted(s,NEW)]
        fixes[key] = [list(slot_key(s)) for s in slots if omitted(s,OLD) and not omitted(s,NEW)]
    return dict(conversions=len(slots), arms=counts, precharge=precharge_summary(slots), newly_unresolved=losses, newly_resolved=fixes, joint_repair_slots=repair_keys(slots),
                b0_only_return_slots=b0_keys(slots),
                transitions={k:dict(Counter(s["change"]["transitions"][k] for s in slots)) for k in keys},
                tolerance_repairs=dict(Counter(s["change"]["tolerance_repair"] for s in slots
                                               if s["change"]["tolerance_repair"] is not None)),
                registered_b1_wrong_to_correct=sum(s["change"]["registered_b1_wrong_to_correct"] for s in slots),
                raw_and_registered_b1_both_wrong_to_correct=sum(
                    s["change"]["raw_and_registered_b1_both_wrong_to_correct"] for s in slots))


def cohorts(pair, slots):
    definitions = {name:{tuple(k) for k in record["members"]} for name,record in pair["fixed_control_cohorts"].items()}
    for target,n,count in ((127,0,4),(31,0,10),(96,0,7)):
        members = {slot_key(x) for x in pair["slots"] if x["target_code"]==target
                   and x["arms"][OLD]["raw_bits_msb_to_lsb"][6-n] is None}
        need(len(members)==count, "Unexpected unresolved cohort")
        definitions[f"restore_{target}_b{n}"] = members
    for code in (31,42,64,65,85,96,126,127):
        guard = {slot_key(x) for x in pair["slots"] if x["target_code"]==code}
        need(len(guard)==(48 if code==64 else 24), "Wrong trim cohort")
        definitions[f"restore_guard_{code}"] = guard
    need(len(definitions["zero_guard_85"])==24, "Wrong code-85 cohort")
    out = {}
    for name,members in definitions.items():
        matched = [s for s in slots if slot_key(s) in members]
        need(len(matched)==len(members),"Incomplete paired cohort")
        points = {}
        for time in LABELS:
            observations = [s["trial_original_b1_clock"][time] for s in matched]
            def limits(field):
                values=[p[field] for p in observations]
                return dict(minimum=min(values), maximum=max(values), mean=math.fsum(values)/len(values))
            points[time] = dict(b1_commands=dict(Counter(p["b1_gate"] for p in observations)),
                                b1_O_side=sum(p["b1_O_side"] for p in observations),
                                b1_minus_O_mV=limits("b1_minus_O_mV"), b1_plate_mV=limits("b1_differential_mV"),
                                b2_plate_mV=limits("b2_differential_mV"), b1_sense_mV=limits("b1_sense_mV"),
                                b2_Z_side=sum(p["b2_Z_side"] for p in observations),
                                commands=dict(Counter(p["gate"] for p in observations)),
                                sense_vs_target=dict(Counter(p["b1_sense_target_side"] for p in observations)),
                                plate_minus_selected_reference_mV=early_reader().reader().native_reader().stats(
                                    [p["b2_minus_selected_reference_mV"] for p in observations]))
        out[name] = dict(members=sorted(members),paired=summarize(matched),trial_b1_analog=points,
                         joint_repair_slots=repair_keys(matched),b0_only_return_slots=b0_keys(matched))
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


def native_gate(case, family, history, arm):
    return dict(family=family,history=history,arm=arm,case_index=case["case_index"],passed=case["stage_case_pass"],
                original_gates=case["checks"],slice_gate=case["slice_gate"],slice_counts=case["slice_counts"],
                phase_sha256=case["phase_sha256"],measurements_sha256=case["measurements_sha256"],
                portable_sha256=case["portable_sha256"])


def plate_path(row, wave):
    """Simultaneous nominal-time samples include the retained 38 and 40 ps control rails."""
    result = {}
    for ps, name in ((38,"zero_38"), (40,"zero_40"), (55,"zero_55"), (65,"zero_65"), (67,"dac_67")):
        witness = row["assist_witness"][name]
        need(abs(witness["time_s"] - row["conversion"]*wave["period_s"]-ps*1e-12)<1e-19,
             "Unmatched split-bank measurement time")
        for bank in ("main","low"):
            point = witness["nodes"]["secondary_"+bank]
            diff, cm = point["diff_V"], point["cm_V"]
            need(math.isfinite(diff) and math.isfinite(cm), "Nonfinite plate reading")
            result[bank+"_"+str(ps)] = dict(time_s=witness["time_s"], diff_V=diff, cm_V=cm,
                  target_error_lsb=(diff-row["target_diff_V"])/wave["lsb_V"], cm_error_mV=1000*(cm-wave["input_cm_V"]))
    return result


def history_sample(row, path):
    """Signed error on the actual measured edges and the native 67 ps sample."""
    points = {name: row["sample_path"][edge]["nodes"][node] for name,edge,node in (
        ("main_38","master","secondary_main"), ("low_55","low","secondary_low"),
        ("main_65","main","secondary_main"))}
    points["dac_67"] = row["sampled_dac"]
    for key in ("low_38","main_40","low_40"):
        points[key] = path[key]
    return {key+suffix: None if point is None else point[field]
            for key,point in points.items()
            for suffix,field in (("_lsb","target_error_lsb"),("_cm_mV","cm_error_mV"))}


def history_spread(slots):
    """Each range covers three histories at fixed family AND conversion (two code-64 slots)."""
    from statistics import median
    by_key = {slot_key(s):s for s in slots}
    need(len(slots)==len(by_key)==288 and set(by_key)=={
        (f,h,n) for f in range(8) for h in HISTORIES for n in range(12)}, "Incomplete history inventory")
    groups = []
    fields = [p+unit for p in ("main_38","low_38","main_40","low_40","low_55","main_65","dac_67") for unit in ("_lsb","_cm_mV")]
    for f in range(8):
        for n in range(12):
            cohort = [by_key[f,h,n] for h in HISTORIES]
            need(len({s["target_code"] for s in cohort})==1 and
                 len({s["arms"][arm]["target_diff_V"] for s in cohort for arm in (OLD,NEW)})==1,
                 "Target differs across matched histories")
            group = dict(family=f, conversion=n, target_code=cohort[0]["target_code"], metrics={})
            for field in fields:
                record = {}
                for arm in (OLD,NEW):
                    seq = [s["history_sample"][arm][field] for s in cohort]
                    need(all(v is None or math.isfinite(v) for v in seq), "Nonfinite signed error")
                    record[arm] = dict(values=dict(zip(HISTORIES,seq,strict=True)),
                                       span=None if None in seq else max(seq)-min(seq))
                group["metrics"][field] = record
            groups.append(group)
    def summarize_groups(rows):
        result = {}
        for field in fields:
            ok = [g for g in rows if all(g["metrics"][field][a]["span"] is not None for a in (OLD,NEW))]
            missing = [[g["family"],g["conversion"]] for g in rows if g not in ok]
            arms = {}
            for arm in (OLD,NEW):
                records = [g["metrics"][field][arm] for g in ok]
                vals = [v for r in records for v in r["values"].values()]
                arms[arm] = dict(median_span=median(r["span"] for r in records) if records else None,
                                 median_signed=median(vals) if vals else None,
                                 median_abs=median(map(abs,vals)) if vals else None,
                                 worst_abs=max(map(abs,vals),default=None))
            def delta(g):
                m = g["metrics"][field]
                return m[NEW]["span"]-m[OLD]["span"]
            worse_abs = [[g["family"],h,g["conversion"]] for g in ok for h in HISTORIES
                         if abs(g["metrics"][field][NEW]["values"][h]) > abs(g["metrics"][field][OLD]["values"][h])]
            result[field] = dict(paired=len(ok),missing=missing,arms=arms,absolute_regressions=worse_abs,
                                 median_paired_delta=median(map(delta,ok)) if ok else None,
                                 narrower=sum(delta(g)<0 for g in ok), wider=sum(delta(g)>0 for g in ok),
                                 unchanged=sum(delta(g)==0 for g in ok))
        return result
    return dict(overall=summarize_groups(groups),groups=groups,
        families_4_7=summarize_groups([g for g in groups if g["family"]>=4]),
        families_0_3=summarize_groups([g for g in groups if g["family"]<4]),by_code={
        str(k):summarize_groups([g for g in groups if g["target_code"]==k]) for k in (31,96,42,64,65,85,126,127)})


def trim_contrast(slots):
    """Read-only polarity diagnostics. Never infer a bit from late readback."""
    focus={}
    for code,bit,want,role in ((96,5,0,"retain_95"),(42,1,1,"retain_42"),(126,0,0,"guard"),
                               (42,5,1,"guard"),(64,1,0,"guard"),(65,1,0,"guard"),(31,0,1,"guard"),(96,0,1,"guard"),(127,0,1,"guard"),(85,0,1,"guard")):
        selected=[s for s in slots if s["target_code"]==code]
        need(len(selected)==(48 if code==64 else 24), "Missing fixed trim stimulus")
        label="b"+str(bit)
        arms={}
        for arm in (OLD,NEW):
            obs=[s["precharge"][arm][label] for s in selected]
            hist=Counter(s["arms"][arm]["registered_error"] for s in selected)
            arms[arm]=dict(raw_match=sum(v["raw_bit"]==want for v in obs),
                unresolved=sum(v["raw_bit"] is None for v in obs),
                raw_other=sum(v["raw_bit"]==1-want for v in obs),
                sign_match=sum(v["raw_sign_bit"]==want for v in obs),
                registered_match=sum(v["registered_bit"]==want for v in obs),
                registered_missing=hist[None],
                registered_error_histogram={str(k):n for k,n in hist.items() if k is not None})
        focus[f"{code}_{label}"]=dict(role=role,expected_bit=want,arms=arms,
            guard_losses=[list(slot_key(s)) for s in selected if s["precharge"][OLD][label]["raw_bit"]==want
                          and s["precharge"][NEW][label]["raw_bit"]!=want] if role=="guard" else [])
    return focus


def transfer_path(row):
    w = row["decision_witness"]
    def read(bit, phase, p, n, key):
        point = w[bit][phase]
        v = point["voltage_V"]
        need(math.isfinite(point[key]) and math.isclose(v[p]-v[n],point[key],rel_tol=0.,abs_tol=1e-12),
             "Unbound DAC differential")
        return 1000*point[key]
    def main(bit, phase):
        return read(bit, phase, "mp", "mn", "mp_minus_mn_V")
    u,v=main("b6","pre"), main("b5","pre")
    q=w["b0"]["read"]["voltage_V"]
    p,n=q["q0p"],q["q0n"]
    low,high=.2*.9,.8*.9
    need(math.isfinite(p) and math.isfinite(n), "Nonfinite b0 raw pair")
    return dict(dac_67_mV=1000*row["sampled_dac"]["diff_V"],main_b6_pre_mV=u,main_b5_pre_mV=v,
                sense_b0_plus5_mV=read("b0","plus5","sensep","sensen","sensep_minus_sensen_V"),
                main_b0_plus5_mV=main("b0","plus5"),
                read_b0_p_mV=p*1000,read_b0_n_mV=n*1000,
                read_b0_p_minus_n_mV=read("b0","read","q0p","q0n","rawp_minus_rawn_V"),
                read_b0_toward_0_mV=min(low-p,n-high)*1000,read_b0_toward_1_mV=min(p-high,low-n)*1000,
                main_step_mV=v-u, main_b0_compare_mV=main("b0","compare"),
                sense_b0_compare_mV=read("b0","compare","sensep","sensen","sensep_minus_sensen_V"))


def transfer_by_code(slots):
    from statistics import median
    result={}
    for index in range(12):
        rows=[s for s in slots if s["conversion"]==index]
        need(len(rows)==24 and len({s["target_code"] for s in rows})==1,"Incomplete transition cohort")
        stats={}
        for metric in rows[0]["decision_path"][OLD]:
            pairs=[(r["decision_path"][OLD][metric],r["decision_path"][NEW][metric]) for r in rows]
            need(all(math.isfinite(x) for pair in pairs for x in pair),"Nonfinite transition evidence")
            stats[metric]={OLD:median(a for a,b in pairs), NEW:median(b for a,b in pairs),
                           "median_delta":median(b-a for a,b in pairs)}
        valid=[]
        for row in rows:
            a,b=(row["arms"][arm]["raw_bits_msb_to_lsb"] for arm in (OLD,NEW))
            if None not in a[:6] and a[:6]==b[:6]:
                valid.append(row)
        result[str(index)]=dict(target_code=rows[0]["target_code"],pairs=len(rows),medians=stats,
            matching_resolved_b6_b1=len(valid),
            same_prefix=paired_margins(valid),
            b0_sense_delta_same_prefix_mV=median(
                x["decision_path"][NEW]["sense_b0_compare_mV"]-x["decision_path"][OLD]["sense_b0_compare_mV"]
                for x in valid) if valid else None,
            exact_registers={arm:sum(s["arms"][arm]["registered_error"]==0 for s in rows) for arm in (OLD,NEW)})
    return result


def paired_margins(rows):
    from statistics import median
    out={}
    for name in ("sense_b0_compare_mV","sense_b0_plus5_mV","read_b0_p_minus_n_mV",
                 "read_b0_toward_0_mV","read_b0_toward_1_mV"):
        a,b=([s["decision_path"][arm][name] for s in rows] for arm in (OLD,NEW))
        delta=[y-x for x,y in zip(a,b,strict=True)]
        def values(z):
            return dict(minimum=min(z),median=median(z),maximum=max(z)) if z else None
        out[name]={OLD:values(a),NEW:values(b),"delta":values(delta)}
    return out


def b0_directional(slots):
    """Condition polarity on a known, common upper prefix. Always retain original scoring."""
    out={}
    for index,target,base,want in ((10,126,126,0),(2,127,126,1),(3,31,30,1),(4,96,94,1)):
        all_rows=[s for s in slots if s["conversion"]==index]
        need(len(all_rows)==24 and all(s["target_code"]==target for s in all_rows),"Unexpected b0 cohort")
        group={}
        for name,families in (("all",range(8)),("0_2",(0,2)),("5_7",(5,7)),*((str(k),(k,)) for k in range(8))):
            selected=[s for s in all_rows if s["family"] in families]
            need(len(selected)==3*len(families),"Incomplete b0 histories")
            valid=[s for s in selected if all(s["arms"][arm]["raw_bits_msb_to_lsb"][:6]==
                   [(base>>j)&1 for j in range(6,0,-1)] for arm in (OLD,NEW))]
            def counts(arm):
                margin="read_b0_toward_%d_mV"%want
                for s in valid:
                    raw=s["precharge"][arm]["b0"]["raw_bit"]
                    need((s["decision_path"][arm][margin]>=0)==(raw==want),"Inconsistent signed read margin")
                return dict(raw_match=sum(s["precharge"][arm]["b0"]["raw_bit"]==want for s in valid),
                            raw_missing=sum(s["precharge"][arm]["b0"]["raw_bit"] is None for s in valid),
                            register_565_expected=sum(s["arms"][arm]["registered_error"]==base+want-target for s in valid),
                            register_565_missing=sum(s["arms"][arm]["registered_error"] is None for s in valid),
                            original_exact_565_all=sum(s["arms"][arm]["registered_error"]==0 for s in selected))
            group[name]=dict(total=len(selected),eligible=len(valid),excluded=[list(slot_key(s)) for s in selected if s not in valid],
                             arms={arm:counts(arm) for arm in (OLD,NEW)},same_prefix=paired_margins(valid))
        out[str(target)]=dict(conversion=index,expected_upper_code=base,directional_bit=want,groups=group)
    return out


def transfer_summary(gates, slots, pair):
    """Stratify by predeclared masked TRIM success without treating TRIM as the direct control."""
    passes = [tuple(k) for group in pair["transfer_summary"].values() for k in group["masked_passes"]]
    masked = {(f,h):(f,h) in passes for f in range(8) for h in HISTORIES}
    need(len(passes)==len(set(passes))==20, "Wrong historical pass count")
    need(len(masked)==24 and all(masked[f,h] is (f>=4 or h!="alternate") for f in range(8) for h in HISTORIES),
         "Unexpected masked TRIM case gates")
    by_key = {(g["family"],g["history"],g["arm"]):g["passed"] for g in gates}
    need(len(gates)==len(by_key)==48, "Unmatched original case gates")
    result={}
    for label,families in (("trim_complete",range(4,8)),("trim_partial",range(4))):
        arms={}
        for arm in (OLD,NEW):
            passed=[[f,h] for f in families for h in HISTORIES if by_key[f,h,arm]]
            groups=[f for f in families if all(by_key[f,h,arm] for h in HISTORIES)]
            arms[arm]=dict(passing_cases=passed,complete_families=groups)
        need(arms[OLD]["passing_cases"]==[[f,h] for f in families for h in HISTORIES
                                          if 3*f+HISTORIES.index(h) in (4,9,10,13,16,19,22)],
             "Unexpected 847713 passing families")
        result[label]=dict(arms=arms,
            masked_passes=[[f,h] for f in families for h in HISTORIES if masked[f,h]],
            recovered_masked_cases=[k for k in arms[NEW]["passing_cases"] if masked[tuple(k)]],
            lost_cases=[k for k in arms[OLD]["passing_cases"] if k not in arms[NEW]["passing_cases"]],
            gained_cases=[k for k in arms[NEW]["passing_cases"] if k not in arms[OLD]["passing_cases"]],
            paired=summarize([s for s in slots if s["family"] in families]))
    return result


def compare(report_path, trial_sha, control_path):
    import study_design as design
    import study_case
    early = early_reader()
    parent = early.reader()
    native = parent.native_reader()
    analyzer = native.native_analyzer()
    report_path, control_path = Path(report_path), Path(control_path)
    control = native.pinned(control_path,CONTROL)
    pair = native.pinned(Path(os.environ.get("PAM4_RESTORE_COMPARISON",control_path.with_name("paired_comparison.json"))),PAIR)
    need(pair["trial_array"]=="847713" and pair["trial_sha256"]==CONTROL and pair["control_array"]=="847361" and
         pair["fully_comparable_apertures"]==576, "Wrong retained RESTORE comparison")
    retained = {slot_key(s):s for s in pair["slots"]}
    retained_gates = {(g["family"],g["history"]):g for g in pair["case_gates"] if g["arm"]==OLD}
    need(len(pair["slots"])==len(retained)==288 and len(retained_gates)==24, "Incomplete retained evidence")
    trial = native.pinned(report_path,trial_sha)
    job = trial["accepted_arrays"]["A"]
    need(type(job) is str and job.isdecimal() and int(job)>0 and job not in ("834782","834550","847713","834305","839968","839982","834577","842600","844792","844814","845584","845591","842588","845982","846395","846398","845979","846936","846930","847367","847361","847724"),
         "Invalid trial job")
    early.check_report(trial,job)
    early.check_report(control,"847713")
    approval = native.pinned(report_path.parent/"approval.json",trial["approval_sha256"])
    submission = native.pinned(report_path.parent/"submission.json",trial["submission_sha256"])
    need(approval["approved"] is True and submission["job_id"] == job and submission["state"] == "accepted"
         and submission["approval_sha256"] == trial["approval_sha256"], "Unbound submission")
    auth = native.pinned(HERE/"AUTHORIZATION.json",trial["authorization_sha256"])
    manifest = HERE/"SHA256SUMS.txt"
    need(native.sha(manifest)==trial["manifest_sha256"] and
         manifest.read_text("ascii").splitlines().count(trial["authorization_sha256"]+"  AUTHORIZATION.json")==1 and
         trial["schema"]==auth["schema"]==HERE.name.lower() and auth["execution_account"]=="first" and
         trial["control_array"]==auth["control_array"]=="847713" and
         trial["control_report_sha256"]==auth["control_report_sha256"]==CONTROL and
         trial["predecessor_comparison_sha256"]==auth["predecessor_comparison_sha256"]==PAIR,
         "Unbound package or direct control")
    slots,gates,families = [],[],{}
    for i,(c,old) in enumerate(zip(trial["cases"],control["cases"],strict=True)):
        family,h = divmod(i,3)
        history = HISTORIES[h]
        spec = design.case_spec(i)
        _,meta = design.build(i)
        early.check_case(c,spec,i,job)
        early.check_case(old,old["design"],i,"847713")
        link = parent.control_link(old)
        need(spec["study_mode"]==NEW and old["design"]["study_mode"]==OLD and spec["control_case_index"]==i and
             link==auth["controls"][str(i)] and all(c[k]==v for k,v in link.items()) and
             auth["portable_sha256"][str(i)]==c["portable_sha256"]==meta["portable_sha256"]!=old["portable_sha256"],
             "Wrong control or portable input")
        families.setdefault(spec["hardware_group"],{})[history] = i
        before = parent.measured_slots(control_path,old,control,False,analyzer)
        after = parent.measured_slots(report_path,c,trial,True,analyzer)
        for arm,case,rows in ((OLD,old,before),(NEW,c,after)):
            check_counts(case,rows)
            gates.append(native_gate(case,family,history,arm))
        need(gates[-2]==retained_gates[family,history],"Different original gate evidence")
        src = report_path.parent/f"case-{i}"
        facts = native.read(src/"case.json")
        need(facts["settings"]==meta["diagnostic"] and facts["wave"]==meta["wave"],"Unbound electrical measurements")
        m = native.pinned(src/"measurements.json",c["measurements_sha256"])
        phase = native.pinned(src/"phase_receipt.json",c["phase_sha256"])
        need(m["assist_clock_train"]==c["assist_clock_train"],"Wrong assist clock train")
        study_case.verify_measurement_paths(m,facts,phase)
        study_case.verify_raw_readback(m["rows"],phase["scoring"]["raw_decisions"],facts["wave"])
        measured = native.indexed(m["rows"],12)
        baseline = native.indexed(native.pinned(control_path.parent/f"case-{i}"/"measurements.json",
                                               old["measurements_sha256"])["rows"],12)
        for n in range(12):
            pre = retained[family,history,n]
            a,b = before[n],after[n]
            need(pre["arms"][OLD]==a and all(a[k]==b[k] for k in ("target_code","target_diff_V","nominal_edges_s")),
                 "Unmatched conversion or control measurements")
            observations = analog(measured[n]["decision_witness"]["b1"],b["target_code"])
            timeline, steps = early.witness(measured[n])
            path = {OLD:plate_path(baseline[n],meta["wave"]),NEW:plate_path(measured[n],meta["wave"])}
            slot = dict(family=family,history=history,conversion=n,target_code=a["target_code"],arms={OLD:a,NEW:b},
                        plate_path=path, masked_history_sample=pre["masked_history_sample"],
                        history_sample={OLD:history_sample(baseline[n],path[OLD]), NEW:history_sample(measured[n],path[NEW])},
                        control_original_b1_clock=pre["trial_original_b1_clock"],trial_original_b1_clock=observations,
                        assist_witness={OLD:pre["assist_witness"][OLD],NEW:timeline},
                        closing_steps_V={OLD:pre["closing_steps_V"][OLD],NEW:steps})
            slot["precharge"]={OLD:precharge_readout(baseline[n],a,meta["wave"]["vdd_V"],OLD),
                               NEW:precharge_readout(measured[n],b,meta["wave"]["vdd_V"])}
            need(slot["precharge"][OLD]==pre["precharge"][OLD], "Different retained comparator readings")
            for label in ("b5","b1","b0"):
                for stamp in ("pre","compare","plus5","read"):
                    need(slot["precharge"][OLD][label][stamp]["time_s"]==slot["precharge"][NEW][label][stamp]["time_s"],
                         "Precharge comparison time mismatch")
            slot["decision_path"] = {OLD:transfer_path(baseline[n]),NEW:transfer_path(measured[n])}
            for key,val in pre["decision_path"][OLD].items():
                need(slot["decision_path"][OLD][key]==val, "Changed retained decision evidence")
            slot["change"] = changes(slot)
            slots.append(slot)
    published = {g["hardware_group"]:g for g in trial["hardware_groups"]}
    need(len(published)==len(trial["hardware_groups"])==8 and set(published)==set(families),
         "Incomplete hardware families")
    for label,indices in families.items():
        g = published[label]
        need(len(indices)==3 and g["histories"]==indices and g["complete"] is True and g["diagnostic_only"] is True and
             g["stage_group_pass"] is all(trial["cases"][v]["stage_case_pass"] for v in indices.values()),
             "Changed three-history gate")
    winners = sorted(k for k,v in published.items() if v["stage_group_pass"])
    need(winners==sorted(trial["diagnostic_groups_meeting_original_gates"]),"Different family pass list")
    full = sum(all(s["arms"][arm]["metrics"][edge+"_"+node+"_lsb"] is not None for arm in (OLD,NEW)
                   for node in ("handoff","secondary_main","secondary_low")) for s in slots for edge in parent.EDGES)
    new = [list(slot_key(s)) for s in slots if s["change"]["transitions"]["register"]=="within_one_to_over_one"]
    lost = [list(slot_key(s)) for s in slots if s["change"]["transitions"]["register"] in
            ("within_one_to_unresolved","over_one_to_unresolved")]
    need(len(slots)==288 and full==576,"Missing a matched aperture")
    return dict(schema=trial["schema"]+"_paired",diagnostic_only=True,stage_frontend_pass=None,full_112gs_adc_pass=None,
                b0_directional=b0_directional(slots),
                control_array="847713",control_sha256=CONTROL,source_comparison_sha256=PAIR,trial_array=job,
                trial_sha256=trial_sha,matched_conversions=len(slots),matched_apertures=2*len(slots),
                fully_comparable_apertures=full,control_original_b1_analog_available=True,
                reference_span_scale=design.SPAN_SCALE, reference_hi_V=design.REF_HI, reference_lo_V=design.REF_LO,
                actual_reference_span_V=design.REF_HI-design.REF_LO, reference_common_V=design.REF_CM,
                masked_reference=pair["masked_reference"], decision_transfer=transfer_by_code(slots),
                transfer_summary=transfer_summary(gates,slots,pair), history_spread=history_spread(slots), trim_contrast=trim_contrast(slots), **design.precharge_spec(),
                by_code={str(k):summarize([s for s in slots if s["target_code"]==k]) for k in (31,96,42,64,65,85,126,127)},
                overall=summarize(slots),joint_repair_slots=repair_keys(slots),b0_only_return_slots=b0_keys(slots),by_history={h:summarize([s for s in slots if s["history"]==h]) for h in HISTORIES},
                by_family={str(f):summarize([s for s in slots if s["family"]==f]) for f in range(8)},
                fixed_control_cohorts=cohorts(pair,slots),new_wrong_from_within_one=new,newly_unresolved_registers=lost,
                case_code_profiles={str(i):{arm:code_profile([s["arms"][arm] for s in slots
                                    if (s["family"],s["history"])==(i//3,HISTORIES[i%3])]) for arm in (OLD,NEW)}
                                    for i in range(24)},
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


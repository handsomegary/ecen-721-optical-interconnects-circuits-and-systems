"""Pair the b0 trim diagnostic with the measured RESTORE control."""
import argparse
from collections import Counter
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import math
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARENT = "PAM4_TI112_IDEAL_RESTORE_ACCT2_TT_20261215"
B1_PACKAGE = "PAM4_TI112_B1_SETUP_ACCT2_TT_20261208"
B1_READER = "edca38225e2f9f9edee41dceaea816d9ab02fa80afc5897087bd2575bde57adf"
CONTROL = "22a191338f12349cae42b678ae2511bcf19082e2e141934f84c76b80addb8047"
CONTROL_PAIR = "73e5ab0bf817102d2b6f206bb32f137172ff10e30511b08a97bf1cbeedaad00f"
OLD, NEW = "RESTORE", "MIDPOINT"
ARMS = (OLD, NEW)
HISTORIES = ("plateau", "alternate", "multilevel")
SITES = {"main38":("master","secondary_main"), "low38":("master","secondary_low"), "low55":("low","secondary_low"),
         "main65":("main","secondary_main"), "dac67":None}
METRICS = ("target_error_lsb","cm_error_mV")


def need(condition, message):
    if not condition:
        raise ValueError(message)


@lru_cache(maxsize=1)
def predecessor():
    package = Path(os.environ.get("PAM4_B1_PACKAGE", Path(__file__).resolve().parent.parent/B1_PACKAGE))
    path = package/"compare_study.py"
    need(sha256(path.read_bytes()).hexdigest()==B1_READER, "Wrong pinned b1 measurement reader")
    spec = spec_from_file_location("_b1_discovery_reader",path)
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.native_reader().SIZES.update({OLD:(4,1),NEW:(4,1)})
    return mod


def native_reader():
    return predecessor().native_reader()


def key(row):
    return row["family"], row["history"], row["conversion"]


def bit_state(bit, expected):
    if bit is None:
        return "unresolved"
    return "correct" if bit==expected else "wrong"


def reg_code(arm, target):
    e = arm["registered_error"]
    return None if e is None else target+e


def outcomes(slot, arm):
    row = slot["arms"][arm]
    target=slot["target_code"]
    code=reg_code(row,target)
    return dict(register=predecessor().error_class(row["registered_error"]),
                comparator=predecessor().error_class(row["comparator_error"]),
                prefix_b6_b2=bit_state(None if code is None else code>>2,target>>2),
                raw_b5=bit_state(row["raw_bits_msb_to_lsb"][1],(target>>5)&1),
                reg_b5=bit_state(None if code is None else (code>>5)&1,(target>>5)&1),
                raw_b0=bit_state(row["raw_bits_msb_to_lsb"][6],target&1),
                raw_b3=bit_state(row["raw_bits_msb_to_lsb"][3],(target>>3)&1),
                raw_b2=bit_state(row["raw_bits_msb_to_lsb"][4],(target>>2)&1),
                reg_b3=bit_state(None if code is None else (code>>3)&1,(target>>3)&1),
                reg_b2=bit_state(None if code is None else (code>>2)&1,(target>>2)&1),
                reg_b1=bit_state(None if code is None else (code>>1)&1,(target>>1)&1),
                raw_b1=bit_state(row["raw_bits_msb_to_lsb"][5],(target>>1)&1),
                reg_b0=bit_state(None if code is None else code&1,target&1))


def bit_transitions(slots):
    """Track errors at the original deadline even if the full register remains close."""
    results = {}
    for bit in range(7):
        transitions = Counter()
        new, lost, recovered, joint = [], [], [], []
        for s in slots:
            before,after = [s["arms"][arm]["raw_bits_msb_to_lsb"][6-bit] for arm in ARMS]
            expect = (s["target_code"]>>bit)&1
            a,b = bit_state(before,expect), bit_state(after,expect)
            transitions[a+"_to_"+b] += 1
            slot = list(key(s))
            if before is not None and after is None:
                new.append(slot)
            if before == expect and after != expect:
                lost.append(slot)
            if before is None and after is not None:
                recovered.append(slot)
                trial = s["arms"][NEW]
                if (trial["registered_error"] is not None and abs(trial["registered_error"])<=1
                    and trial["comparator_error"]==trial["registered_error"]
                    and None not in trial["raw_bits_msb_to_lsb"]):
                    joint.append(slot)
        results["b"+str(bit)] = dict(transitions=dict(transitions),new_unresolved=new,
            lost_correct=lost,resolved_from_missing=recovered,resolved_and_joint_within_one=joint)
    return results


def summary(slots):
    reader = native_reader()
    arm_stats={arm:reader.arm_summary([slot["arms"][arm] for slot in slots]) for arm in ARMS}
    states = {label:Counter() for label in ("register","comparator","raw_b5","reg_b5","raw_b1","raw_b0","reg_b1","reg_b0","raw_b3","raw_b2","reg_b3","reg_b2","prefix_b6_b2")}
    causes=Counter()
    for slot in slots:
        a,b=(outcomes(slot,arm) for arm in ARMS)
        for m in states:
            states[m][a[m]+"_to_"+b[m]]+=1
        if a["register"]=="over_one" and b["register"]=="within_one":
            k=slot["target_code"]
            old,new=(reg_code(slot["arms"][arm],k) for arm in ARMS)
            if (old^new)==1:
                causes["b0_only_change"]+=1
            elif a["reg_b1"]=="wrong" and b["reg_b1"]=="correct":
                causes["registered_b1_corrected"]+=1
            else:
                causes["other_register_change"]+=1
    return dict(conversions=len(slots),arms=arm_stats,transitions={m:dict(v) for m,v in states.items()},
                repairs_by_register_bit_change=dict(causes),raw_bit_transitions=bit_transitions(slots))


def snapshot(p, bit, target, supply):
    from study_case import parent
    v = p["voltage_V"]
    def logic(pos,neg):
        return parent.stack()[3].score.classify(v[pos], v[neg], supply)
    raw = logic(f"q{bit}p",f"q{bit}n")
    decoded = logic(f"qdecode{bit}p",f"qdecode{bit}n")
    bit_command = logic(f"bit{bit}",f"bit{bit}b")
    expected = (target>>bit)&1
    x,y=v[f"XCMP{bit}.x"],v[f"XCMP{bit}.y"]
    qp,qn=v[f"q{bit}p"],v[f"q{bit}n"]
    margin=min(max(qp,qn)-.8*supply,.2*supply-min(qp,qn))
    sign=None if qp==qn else int(qp>qn)
    need((margin>=0)==(raw is not None) and (raw is None or raw==sign), "Raw classification contradicts read margin")
    return dict(time_s=p["time_s"], raw=raw, decoded=decoded,
                x_V=x, y_V=y, precharge_min_V=min(x,y), raw_p_V=qp, raw_n_V=qn,
                raw_sign_bit=sign, raw_margin_mV=1000*margin,
                reference_span_V=v["rhi"]-v["rlo"], reference_common_V=.5*(v["rhi"]+v["rlo"]),
                raw_state=bit_state(raw,expected), decoded_state=bit_state(decoded,expected),
                bit_command=bit_command, bit_command_state=bit_state(bit_command,expected),
                sense_mV=1000*p["sensep_minus_sensen_V"], raw_diff_mV=1000*p["rawp_minus_rawn_V"],
                regen_mV=1000*p["x_minus_y_V"], bottom_mV=1000*p["bottomp_minus_bottomn_V"],
                trial_V=v[f"trial{bit}"], held_mV=1000*p["mp_minus_mn_V"],
                command_V={n:v[n] for n in (f"bit{bit}",f"bit{bit}b",f"c{bit}z",f"cb{bit}z",f"c{bit}o",f"cb{bit}o")})


def timeline(row,target,supply):
    return {f"b{bit}":{k:snapshot(p,bit,target,supply) for k,p in row["decision_witness"][f"b{bit}"].items()
                       if k!="clock_crossings"} for bit in (6,5,4,3,2,1,0)}


def readings(row):
    result={}
    for name,src in SITES.items():
        obs = row["sampled_dac"] if src is None else row["sample_path"][src[0]]["nodes"][src[1]]
        result[name]={metric:native_reader().number(obs[metric]) if obs is not None else None for metric in (*METRICS,"diff_V","cm_V")}
    return result


def history_trace(slots,field="clear_trace"):
    """Measure history ranges at fixed times in either arm."""
    from study_case import CLEAR_PS
    result={}
    for ps in CLEAR_PS:
        by_plate={}
        for label in ("secondary_main","secondary_low","handoff"):
            observations={}
            for m in ("diff_V","cm_V"):
                triples={}
                for slot in slots:
                    f,h,t=key(slot)
                    triples.setdefault((f,t),{})[h]=slot[field][str(ps)][label][m]
                need(all(set(v)==set(HISTORIES) for v in triples.values()), "Incomplete clear trace history")
                observations[m]=dict(span=native_reader().stats([span(list(v.values())) for v in triples.values()]),
                    by_history={h:native_reader().stats([v[h] for v in triples.values()]) for h in HISTORIES})
            by_plate[label]=observations
        result[str(ps)]=by_plate
    return result


def change(before,after):
    need(len(before)==len(after),"Unpaired statistics")
    valid=[(a,b) for a,b in zip(before,after,strict=True) if a is not None and b is not None]
    stats=native_reader().stats
    return dict(N=len(before), paired=len(valid), missing_pair=len(before)-len(valid),
                control=stats(before), trial=stats(after),
                matched_control=stats([a for a,b in valid]), matched_trial=stats([b for a,b in valid]),
                paired_delta=stats([b-a for a,b in valid]),
                reduced=sum(b<a for a,b in valid), increased=sum(b>a for a,b in valid),
                unchanged=sum(b==a for a,b in valid))


def span(values):
    return None if None in values else max(values)-min(values)


def history_comparison(slots):
    # Same family, conversion and target across all three histories. No imputation.
    grouped={}
    for s in slots:
        f,h,t=key(s)
        triple=grouped.setdefault((f,t),{})
        need(h not in triple and h in HISTORIES,"Duplicate or unknown stimulus")
        triple[h]=s
    detail=[]
    for (f,t),triple in sorted(grouped.items()):
        need(set(triple)==set(HISTORIES) and len({(s["target_code"],s["target_diff_V"]) for s in triple.values()})==1,
             "History comparison lacks three matched equal-target observations")
        by_arm={arm:{site:{metric:span([triple[h]["readings"][arm][site][metric] for h in HISTORIES])
                           for metric in METRICS} for site in SITES} for arm in ARMS}
        detail.append(dict(family=f,conversion=t,target_code=triple[HISTORIES[0]]["target_code"],span=by_arm))
    result={}
    for site in SITES:
        result[site]={}
        for metric in METRICS:
            spans=[[k["span"][arm][site][metric] for k in detail] for arm in ARMS]
            absolute=[[None if (x:=s["readings"][arm][site][metric]) is None else abs(x) for s in slots] for arm in ARMS]
            measurement=dict(span=change(*spans),absolute_error=change(*absolute))
            if metric=="target_error_lsb":
                measurement["outside_one"]={a:sum(x is not None and x>1 for x in v) for a,v in zip(ARMS,absolute,strict=True)}
                measurement["new_outside_one"]=[list(key(s)) for s,a,b in zip(slots,*absolute,strict=True)
                                                if a is not None and a<=1 and b is not None and b>1]
                measurement["new_missing"]=[list(key(s)) for s,a,b in zip(slots,*absolute,strict=True)
                                            if a is not None and b is None]
            result[site][metric]=measurement
    return dict(triples=len(detail),conversions=len(slots),measurements=result,triples_by_key=detail)


def focus_cohort(slots):
    changes={"corrected":[], "b0_only_return":[], "new_outside_one":[], "new_unresolved":[]}
    for s in slots:
        a,b=(outcomes(s,arm)["register"] for arm in ARMS)
        if a=="over_one" and b=="within_one":
            changes["corrected"].append(list(key(s)))
            before,after=(reg_code(s["arms"][arm],s["target_code"]) for arm in ARMS)
            if (before^after)==1:
                changes["b0_only_return"].append(list(key(s)))
        if a=="within_one" and b=="over_one":
            changes["new_outside_one"].append(list(key(s)))
        if a!="unresolved" and b=="unresolved":
            changes["new_unresolved"].append(list(key(s)))
    return dict(changes=changes,paired=summary(slots),history_comparison=history_comparison(slots),
                by_history={h:summary([s for s in slots if s["history"]==h]) for h in HISTORIES})


def trim_comparison(slots):
    """Fixed clocks and scoring. Report the sign of a weak pair separately from its valid bit."""
    by_bit={}
    for bit in (5,1,0):
        label=f"b{bit}"
        records=[]
        for slot in slots:
            old,new=[slot[k][label] for k in ("control_decision","decision")]
            for stage in ("pre","compare","plus5","read"):
                need(old[stage]["time_s"]==new[stage]["time_s"], "Shifted precharge witness")
            pair={}
            for arm,w in zip(ARMS,(old,new),strict=True):
                r=w["read"]
                code=reg_code(slot["arms"][arm],slot["target_code"])
                reg=None if code is None else (code>>bit)&1
                sign=r["raw_sign_bit"]
                need(r["raw"]==slot["arms"][arm]["raw_bits_msb_to_lsb"][6-bit],
                     "Read witness disagrees with original bit decision")
                pair[arm]=dict(pre_min_V=w["pre"]["precharge_min_V"],
                    pre_abs_diff_mV=abs(w["pre"]["regen_mV"]),
                    compare_min_V=w["compare"]["precharge_min_V"],
                    compare_abs_diff_mV=abs(w["compare"]["regen_mV"]),
                    plus5_abs_diff_mV=abs(w["plus5"]["regen_mV"]),
                    read_abs_diff_mV=abs(r["regen_mV"]),raw_margin_mV=r["raw_margin_mV"],
                    raw=r["raw"],raw_sign_bit=sign,registered_bit=reg,
                    sign_agrees_565=None if sign is None or reg is None else sign==reg)
            records.append(dict(slot=list(key(slot)),target_code=slot["target_code"],arms=pair))
        def groups(rows):
            def differences(k):
                return change(*[[r["arms"][a][k] for r in rows] for a in ARMS])
            measures={k:differences(k) for k in ("pre_min_V","pre_abs_diff_mV","compare_min_V",
                "compare_abs_diff_mV","plus5_abs_diff_mV","read_abs_diff_mV","raw_margin_mV")}
            signs={}
            for a in ARMS:
                sig=[r["arms"][a]["sign_agrees_565"] for r in rows]
                signs[a]=dict(agree=sig.count(True),disagree=sig.count(False),missing=sig.count(None))
            changes=Counter()
            for r in rows:
                a,b=(r["arms"][arm] for arm in ARMS)
                if None in (a["raw_sign_bit"],b["raw_sign_bit"]):
                    changes["missing_sign"]+=1
                elif a["raw_sign_bit"]!=b["raw_sign_bit"]:
                    changes["changed_sign"]+=1
                else:
                    changes["same_sign"]+=1
                if a["raw"] is None and b["raw"] is not None:
                    changes["newly_resolved"]+=1
                if a["raw"] is not None and b["raw"] is None:
                    changes["newly_unresolved"]+=1
            return dict(n=len(rows),measures=measures,sign_vs_register_565=signs,changes=dict(changes))
        by_bit[label]=dict(overall=groups(records),records=records,
            by_code={str(k):groups([r for r in records if r["target_code"]==k])
                     for k in sorted({r["target_code"] for r in records})})
    return by_bit


def polarity_comparison(slots, by_bit):
    """Signed margins at the original read. Diagnostic directions never supply missing decisions."""
    result={}
    for bit, requested, desired, guard in ((5,96,0,42),(1,42,1,64),(0,126,0,31)):
        rows=by_bit[f"b{bit}"]["records"]
        def at_code(code, direction):
            pairs=[(slot,r) for slot,r in zip(slots,rows,strict=True) if slot["target_code"]==code]
            need(len(pairs)==(48 if code==64 else 24), "Wrong fixed target coverage")
            dest={}
            for arm in ARMS:
                points=[s["arms"][arm] for _,s in pairs]
                regs=[reg_code(slot["arms"][arm],code) for slot,_ in pairs]
                dest[arm]=dict(raw_at_expected=sum(v["raw"]==direction for v in points),
                               weak=sum(v["raw"] is None for v in points),
                               sign_at_expected=sum(v["raw_sign_bit"]==direction for v in points),
                               reg_at_expected=sum(v["registered_bit"]==direction for v in points),
                               register_missing=regs.count(None),
                               register_histogram=dict(Counter(str(k) for k in regs)),
                               min_raw_margin_mV=min(v["raw_margin_mV"] for v in points))
            return dict(target_code=code,n=len(pairs),desired_sign=direction,arms=dest)
        result[f"b{bit}"]=dict(focus=at_code(requested,desired),opposite=at_code(guard,1-desired))
        if bit==1:
            result["b1"]["also_65"]=at_code(65,0)
        if bit==0:
            result["b0"]["also_96"]=at_code(96,1)
            result["b0"]["also_127"]=at_code(127,1)
    return result


def reference_transfer(slots):
    """Compare signed voltage changes, with resolved upper bits tracked separately."""
    import study_design
    native=study_design._parent()[0]
    for slot in slots:
        before,after=slot["control_decision"],slot["decision"]
        for bit in range(7):
            for stage in ("pre","compare","plus5","read"):
                x,y=before[f"b{bit}"][stage],after[f"b{bit}"][stage]
                need(x["time_s"]==y["time_s"],"Shifted reference witness")
                for rec,design in ((x,native),(y,study_design)):
                    span_v,cm=rec["reference_span_V"],rec["reference_common_V"]
                    need(abs(cm+.5*span_v-design.REF_HI)<=1e-6 and
                         abs(cm-.5*span_v-design.REF_LO)<=1e-6,"Wrong paired reference endpoint")
        def metrics(obs):
            return dict(pre_b5_minus_b6_main_mV=obs["b5"]["pre"]["held_mV"]-obs["b6"]["pre"]["held_mV"],
                        b0_compare_main_mV=obs["b0"]["compare"]["held_mV"],
                        b0_plus5_sense_mV=obs["b0"]["plus5"]["sense_mV"],
                        b0_read_p_minus_n_mV=obs["b0"]["read"]["raw_diff_mV"],
                        b0_read_margin_mV=obs["b0"]["read"]["raw_margin_mV"],
                        **{f"b{b}_compare_sense_mV":obs[f"b{b}"]["compare"]["sense_mV"] for b in (5,1,0)})
        values={OLD:metrics(before),NEW:metrics(after)}
        prefixes={}
        for b in (5,1,0):
            u,v=(slot["arms"][a]["raw_bits_msb_to_lsb"][:6-b] for a in ARMS)
            prefixes[f"b{b}"]=u==v and None not in u
        values["matched_upper_bits"]=prefixes
        slot["reference_transfer"]=values
    def stats(rows):
        n=len(rows)
        need(n>0,"Empty control comparison")
        def paired(group,m):
            return change(*[[s["reference_transfer"][a][m] for s in group] for a in ARMS])
        all_rows={m:paired(rows,m) for m in rows[0]["reference_transfer"][OLD]}
        matched={}
        for bit in ("b5","b1","b0"):
            group=[s for s in rows if s["reference_transfer"]["matched_upper_bits"][bit]]
            matched[bit]=dict(n=len(group),sense_mV=paired(group,bit+"_compare_sense_mV") if group else None)
            if bit=="b0":
                for name in ("plus5_sense_mV","read_p_minus_n_mV","read_margin_mV"):
                    matched[bit][name]=paired(group,"b0_"+name) if group else None
        return dict(n=n,all_rows=all_rows,matched_upper_bits=matched)
    return {str(code):stats([s for s in slots if s["target_code"]==code])
            for code in sorted({s["target_code"] for s in slots})}


def compare(report_path, trial_sha, control_path):
    import study_case
    import study_design
    control_path,report_path=Path(control_path),Path(report_path)
    reader=native_reader()
    control, olds=reader.load_report(control_path,CONTROL,PARENT.lower(),"847724",24)
    job=reader.read_pinned(report_path,trial_sha)["accepted_arrays"]["A"]
    need(type(job) is str and job.isdecimal() and int(job)>0 and job not in ("847724","847713","847367","847361","846936","833681","817838","834550","834782","834577","838897","839982","834006","842588","844792","844814","845584","845591","842600","845979","845982","846395","846398","846930"),
         "Wrong new array")
    trial,cases=reader.load_report(report_path,trial_sha,HERE.name.lower(),job,24)
    manifest=HERE/"SHA256SUMS.txt"
    auth=reader.read_pinned(HERE/"AUTHORIZATION.json",trial["authorization_sha256"])
    need(trial["schema"]==auth["schema"] and auth["execution_account"]=="second" and auth["stage"]=="A"
         and auth["corner"]=="tt" and auth["diagnostic_only"] is True and auth["mode"]==NEW and
         trial["control_array"]==auth["control_array"]=="847724" and
         trial["control_report_sha256"]==auth["control_report_sha256"]==CONTROL and
         control["manifest_sha256"]==auth["parent_restore_manifest_sha256"]==study_design.RESTORE_MANIFEST and
         control["authorization_sha256"]==auth["parent_restore_authorization_sha256"]==study_design.RESTORE_AUTH and
         trial["predecessor_comparison_sha256"]==auth["predecessor_comparison_sha256"]==CONTROL_PAIR and
         sha256(manifest.read_bytes()).hexdigest()==trial["manifest_sha256"] and
         manifest.read_text("ascii").splitlines().count(trial["authorization_sha256"]+"  AUTHORIZATION.json")==1,
         "Unbound trial authorization, manifest or native control")
    slots,gates,families=[],[],{}
    for i,c in sorted(cases.items()):
        f,h=divmod(i,3)
        j=i
        history=HISTORIES[h]
        old=olds[j]
        spec=study_design.case_spec(i)
        _,meta=study_design.build(i)
        link=reader.control_pin(old)
        need(c["design"]==spec and spec["control_case_index"]==j and auth["controls"][str(i)]==link and
             all(c[k]==v for k,v in link.items()) and
             auth["portable_sha256"][str(i)]==meta["portable_sha256"]==c["portable_sha256"]!=old["portable_sha256"],
             "Wrong native control or new electrical input")
        families.setdefault(spec["hardware_group"],{})[history]=i
        obs={}
        for arm,path,report,case,idx,metadata in ((OLD,control_path,control,old,j,study_design._control(j)[1]),
                                                (NEW,report_path,trial,c,i,meta)):
            facts=predecessor().case_evidence(path.parent,report,case,metadata)
            obs[arm]=reader.certified_case(path.parent,report,case,idx,arm,history)
            if arm==NEW:
                measures=reader.read_pinned(path.parent/f"case-{idx}"/"measurements.json",case["measurements_sha256"])
                need(case["assist_clock_train"]==measures["assist_clock_train"],"Changed RESTORE clock evidence")
                study_case.verify_measurement_paths(measures,facts)
                study_case.verify_raw_readback(measures["rows"],case["raw_decisions"],facts["wave"])
            code_counts={}
            for name in ("registered","comparator"):
                errors=[obs[arm][n][1][name+"_error"] for n in range(12)]
                valid=[e for e in errors if e is not None]
                code_counts[name]=dict(missing=12-len(valid),exact=valid.count(0),
                                       nonzero=sum(e!=0 for e in valid),
                                       abs_one=sum(abs(e)==1 for e in valid),
                                       outside_one=sum(abs(e)>1 for e in valid))
            gates.append(dict(code_counts=code_counts,family=f,history=history,arm=arm,case_index=idx,passed=case["stage_case_pass"],
                              original_gates=case["checks"],slice_gate=case["slice_gate"],counts=case["slice_counts"],
                              phase_sha256=case["phase_sha256"],measurements_sha256=case["measurements_sha256"],
                              portable_sha256=case["portable_sha256"]))
        oldrows=reader.by_index(old["rows"],"conversion",12)
        newrows=reader.by_index(measures["rows"],"conversion",12)
        for t in range(12):
            target,ctl=obs[OLD][t]
            target2,new=obs[NEW][t]
            need(target==target2,"Unmatched targets or retained slots")
            slots.append(dict(family=f,history=history,conversion=t,target_code=target[0],target_diff_V=target[1],
                              arms={OLD:ctl,NEW:new},
                              control_clear_trace={str(ps):oldrows[t]["assist_witness"]["clear_"+str(ps)]["nodes"]
                                                   for ps in study_case.CLEAR_PS},
                              clear_trace={str(ps):newrows[t]["assist_witness"]["clear_"+str(ps)]["nodes"]
                                           for ps in study_case.CLEAR_PS},
                              readings={OLD:readings(oldrows[t]),NEW:readings(newrows[t])},
                              decision=timeline(newrows[t],target[0],meta["wave"]["vdd_V"]),
                              control_decision=timeline(oldrows[t],target[0],meta["wave"]["vdd_V"])))
    need(all((s["target_code"]==64)==(s["conversion"] in (0,11)) for s in slots),"Wrong repeated code slots")
    transfer=reference_transfer(slots)
    trim=trim_comparison(slots)
    memory=history_comparison(slots)
    need(memory["triples"]==96 and memory["conversions"]==288, "Incomplete history comparison")
    new_wrong=[]
    newly_unresolved=[]
    for slot in slots:
        before,after=(outcomes(slot,arm) for arm in ARMS)
        if before["register"]=="within_one" and after["register"]=="over_one":
            new_wrong.append(list(key(slot)))
        if before["register"]!="unresolved" and after["register"]=="unresolved":
            newly_unresolved.append(list(key(slot)))
    by_history_gates={}
    for h in HISTORIES:
        arms={}
        for arm in ARMS:
            gs=[g for g in gates if g["arm"]==arm and g["history"]==h]
            need(len(gs)==8, "Incomplete history gates")
            arms[arm]=[g["family"] for g in gs if g["passed"]]
        by_history_gates[h]=arms
    winners=predecessor().check_families(trial,families)
    complete=sum(all(s["arms"][arm][e+"_"+m+"_lsb"] is not None for arm in ARMS for m in ("plate","handoff"))
                 for s in slots for e in ("low","main"))
    return dict(schema=trial["schema"]+"_paired",diagnostic_only=True,stage_frontend_pass=None,full_112gs_adc_pass=None,
                trial_array=job,trial_sha256=trial_sha,control_array="847724",control_sha256=CONTROL,
                matched_conversions=len(slots),planned_apertures=2*len(slots),fully_comparable_apertures=complete,
                passing_by_history=by_history_gates,overall=summary(slots),by_history={h:summary([s for s in slots if s["history"]==h]) for h in HISTORIES},
                by_family={str(f):summary([s for s in slots if s["family"]==f]) for f in range(8)},
                history_comparison=memory,clear_trace_summary=history_trace(slots),
                control_clear_trace_summary=history_trace(slots,"control_clear_trace"),reference_transfer=transfer,
                by_64_slot={str(t):focus_cohort([s for s in slots if s["target_code"]==64 and s["conversion"]==t])
                            for t in (0,11)}, trim_comparison=trim, polarity=polarity_comparison(slots,trim),
                focus_codes={str(code):focus_cohort([s for s in slots if s["target_code"]==code])
                             for code in (31,96,42,64,65,85,126,127)},
                new_wrong_from_in_tolerance=new_wrong,newly_unresolved_registers=newly_unresolved,
                diagnostic_groups_meeting_original_gates=winners,
                passing_hardware_groups=[],case_gates=gates,slots=slots)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    for flag in ("report","control","output"):
        cli.add_argument("--"+flag,type=Path,required=True)
    cli.add_argument("--trial-sha256",required=True)
    args=cli.parse_args()
    native_reader().save_result(args.output,compare(args.report,args.trial_sha256,args.control))


if __name__=="__main__":
    main()

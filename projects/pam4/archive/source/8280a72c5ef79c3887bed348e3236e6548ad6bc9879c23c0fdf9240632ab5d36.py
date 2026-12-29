"""Pair the bit-1 trial command assist with the original-clock EARLY_OFF control."""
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
PARENT = "PAM4_TI112_MAIN_ASSIST_ACCT2_TT_20261208"
B1_PACKAGE = "PAM4_TI112_B1_SETUP_ACCT2_TT_20261208"
B1_READER = "edca38225e2f9f9edee41dceaea816d9ab02fa80afc5897087bd2575bde57adf"
B1_REPORT = "9cf4c5144553a7fd60d7a280a2708c1fa508178bd8e168c78d738d6b4c9f7f5f"
B1_PAIR = "215e4f64ac524423ab72f141a601bdc1be7aa6917dcb350a7340adc69180c1cb"
CONTROL = "becae312d1acd52eaad6d6b5271c7e96c9cab39a9ad309deb165e70a0b7188e7"
CONTROL_PAIR = "b223a2ffee2d5001921e214cd7b145d3d62612e2729a7e9efa1af4380cf78e68"
OLD, NEW, DISC = "EARLY_OFF", "B1_TRIAL_ASSIST", "B1_SETUP4"
ARMS = (OLD, NEW)
HISTORIES = ("plateau", "alternate", "multilevel")
COHORT_SIZES = {"fixed32":32, "persistent_42":16, "persistent_96":8, "persistent_42_96":24,
                "plateau_85_b0_tolerance_repair":8, "multilevel_96_b0_tolerance_loss":8,
                "discovery_z_flip":168, "discovery_z_flip_register_within_one":143}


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
    mod.native_reader().SIZES[NEW] = (4,1)
    return mod


def native_reader():
    return predecessor().native_reader()


def key(row):
    return row["family"], row["history"], row["conversion"]


def read_discovery():
    default = Path(__file__).resolve().parent.parent / (B1_PACKAGE+"_RESULTS")/"collect_834550"/"study_report.json"
    path = Path(os.environ.get("PAM4_B1_REPORT",default))
    paired = Path(os.environ.get("PAM4_B1_COMPARISON",path.with_name("paired_comparison.json")))
    reader = native_reader()
    report, cases = reader.load_report(path,B1_REPORT,B1_PACKAGE.lower(),"834550",24)
    joined = reader.read_pinned(paired,B1_PAIR)
    need(report["control_array"]==joined["control_array"]=="834006" and
         report["control_report_sha256"]==joined["control_report_sha256"]==CONTROL and
         joined["trial_report_sha256"]==B1_REPORT and joined["trial_array"]=="834550" and
         joined["fully_comparable_apertures"]==576, "Wrong b1 discovery evidence")
    slots = {key(s):s for s in joined["slots"]}
    need(len(joined["slots"])==len(slots)==288, "Incomplete discovery slot inventory")
    fixed = {tuple(k) for k in joined["fixed_control_cohorts"]["dac_good_b1_only_register_error"]["members"]}
    return path, cases, slots, fixed


def bit_state(bit, expected):
    if bit is None:
        return "unresolved"
    return "correct" if bit==expected else "wrong"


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


def analog(points, target, delayed):
    source = {"pre_original_rise":"native_pre" if delayed else "pre",
              "original_rise":"native_compare" if delayed else "compare",
              "original_plus4":"compare" if delayed else "delayed_compare",
              "original_plus9":"plus5" if delayed else "delayed_plus5","original_read":"read"}
    return {name:probe(points[label],target) for name,label in source.items()}


def reg_code(arm, target):
    e = arm["registered_error"]
    return None if e is None else target+e


def outcomes(slot, arm):
    row = slot["discovery_outcome"] if arm==DISC else slot["arms"][arm]
    target=slot["target_code"]
    code=reg_code(row,target)
    return dict(register=predecessor().error_class(row["registered_error"]),
                comparator=predecessor().error_class(row["comparator_error"]),
                prefix_b6_b2=bit_state(None if code is None else code>>2,target>>2),
                raw_b0=bit_state(row["raw_bits_msb_to_lsb"][6],target&1),
                raw_b3=bit_state(row["raw_bits_msb_to_lsb"][3],(target>>3)&1),
                raw_b2=bit_state(row["raw_bits_msb_to_lsb"][4],(target>>2)&1),
                reg_b3=bit_state(None if code is None else (code>>3)&1,(target>>3)&1),
                reg_b2=bit_state(None if code is None else (code>>2)&1,(target>>2)&1),
                reg_b1=bit_state(None if code is None else (code>>1)&1,(target>>1)&1),
                raw_b1=bit_state(row["raw_bits_msb_to_lsb"][5],(target>>1)&1),
                reg_b0=bit_state(None if code is None else code&1,target&1))


def summary(slots):
    reader = native_reader()
    arm_stats={arm:reader.arm_summary([slot["arms"][arm] for slot in slots]) for arm in ARMS}
    states = {label:Counter() for label in ("register","comparator","raw_b1","raw_b0","reg_b1","reg_b0","raw_b3","raw_b2","reg_b3","reg_b2","prefix_b6_b2")}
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
                repairs_by_register_bit_change=dict(causes))


def cohort_report(slots):
    groups={name:[] for name in COHORT_SIZES}
    for s in slots:
        target=s["target_code"]
        discovered=outcomes(s,DISC)
        marks=[]
        if s["in_original_fixed32"]:
            marks.append("fixed32")
            if discovered["register"]=="over_one":
                need(target in (42,96),"Unexpected persistent b1 cohort")
                marks+=["persistent_42_96","persistent_"+str(target)]
            else:
                need(target==85 and s["history"]=="plateau" and
                     [reg_code(x,target) for x in (s["arms"][OLD],s["discovery_outcome"])]==[87,86],
                     "Wrong b0-only repair cohort")
                marks.append("plateau_85_b0_tolerance_repair")
        if s["history"]=="multilevel" and s["conversion"]==4:
            need(target==96 and [reg_code(x,target) for x in (s["arms"][OLD],s["discovery_outcome"])]==[95,94],
                 "Wrong b0-only regression cohort")
            marks.append("multilevel_96_b0_tolerance_loss")
        d=s["discovery_different_b1_clock"]
        if d["original_plus4"]["gate"]=="Z":
            need(all(d[k]["gate"]=="Z" for k in d) and all(not d[k]["plate_on_selected_side"]
                 for k in ("pre_original_rise","original_rise","original_plus4")) and
                 all(d[k]["plate_on_selected_side"] for k in ("original_plus9","original_read")),
                 "Inconsistent discovery switch polarity cohort")
            marks.append("discovery_z_flip")
            if discovered["register"]=="within_one":
                marks.append("discovery_z_flip_register_within_one")
        for label in marks:
            groups[label].append(s)
    need({k:len(g) for k,g in groups.items()}==COHORT_SIZES, "Incomplete fixed discovery cohorts")
    out={}
    for label, rows in groups.items():
        details={}
        for k in ("pre_original_rise","original_rise","original_plus4","original_plus9","original_read"):
            pts=[s["trial_original_b1_clock"][k] for s in rows]
            details[k]=dict(gate_counts=dict(Counter(p["gate"] for p in pts)),
                            plate_on_selected_side=sum(p["plate_on_selected_side"] is True for p in pts),
                            selected_gate_known=sum(p["plate_on_selected_side"] is not None for p in pts),
                            plate_minus_rail_mV=native_reader().stats([p["b2_minus_selected_reference_mV"] for p in pts]),
                            b1_sense_vs_target=dict(Counter(p["b1_sense_target_side"] for p in pts)))
        out[label]=dict(members=[list(key(s)) for s in rows],paired_same_clock=summary(rows),
                        different_clock_discovery_registered=dict(Counter(outcomes(s,DISC)["register"] for s in rows)),
                        trial_measurements=details)
    return out


def snapshot(p, bit, target, supply):
    from study_case import parent
    v = p["voltage_V"]
    def logic(pos,neg):
        return parent.stack()[3].score.classify(v[pos], v[neg], supply)
    raw = logic(f"q{bit}p",f"q{bit}n")
    decoded = logic(f"qdecode{bit}p",f"qdecode{bit}n")
    bit_command = logic(f"bit{bit}",f"bit{bit}b")
    expected = (target>>bit)&1
    return dict(time_s=p["time_s"], raw=raw, decoded=decoded,
                raw_state=bit_state(raw,expected), decoded_state=bit_state(decoded,expected),
                bit_command=bit_command, bit_command_state=bit_state(bit_command,expected),
                sense_mV=1000*p["sensep_minus_sensen_V"], raw_diff_mV=1000*p["rawp_minus_rawn_V"],
                regen_mV=1000*p["x_minus_y_V"], bottom_mV=1000*p["bottomp_minus_bottomn_V"],
                trial_V=v[f"trial{bit}"], held_mV=1000*p["mp_minus_mn_V"],
                command_V={n:v[n] for n in (f"bit{bit}",f"bit{bit}b",f"c{bit}z",f"cb{bit}z",f"c{bit}o",f"cb{bit}o")})


def timeline(row,target,supply):
    return {f"b{bit}":{k:snapshot(p,bit,target,supply) for k,p in row["decision_witness"][f"b{bit}"].items()
                       if k!="clock_crossings"} for bit in (3,2,1)}


TRIAL_TIMES = ("launch","compare","delayed_compare","plus5","delayed_plus5","read","release","next_compare")


def trial_probe(record, supply):
    v=record["voltage_V"]
    threshold=.8*supply
    def gate(bit):
        return classify_reference({"c2z":v[f"c{bit}z"],"c2o":v[f"c{bit}o"],
                                   "cb2z":v[f"cb{bit}z"],"cb2o":v[f"cb{bit}o"]})
    need(math.isclose(supply,.9) and v["rhi"]>v["rlo"],"Unexpected supply/reference ordering")
    on=v["trial1"]>=threshold
    span=1000*(v["rhi"]-v["rlo"])
    out=dict(time_s=record["time_s"], trial1_V=v["trial1"], trial_high=on,
             sense_mV=1000*(v["sensep"]-v["sensen"]), reference_span_mV=span,
             low_diff_mV=1000*(v["lp"]-v["ln"]), main_diff_mV=1000*(v["mp"]-v["mn"]),
             b0_bottom_mV=1000*(v["b0p"]-v["b0n"]), trial0_V=v["trial0"])
    for bit in (1,2):
        g=gate(bit)
        delta=1000*(v[f"b{bit}p"]-v[f"b{bit}n"])
        goal={"Z":span, "O":-span}.get(g)
        out[f"b{bit}"]=dict(command=g, bottom_mV=delta, negative=delta<0,
                         residual_to_selected_mV=None if goal is None else delta-goal,
                         on_selected_side=None if goal is None else delta*goal>0,
                         commands_V={n:v[n] for n in (f"c{bit}z",f"cb{bit}z",f"c{bit}o",f"cb{bit}o")})
    out["b1"]["residual_to_trial_O_mV"]=out["b1"]["bottom_mV"]+span if on else None
    return out


def trial_points(slots):
    out={}
    for t in TRIAL_TIMES:
        points=[s["b1_trial"][t] for s in slots]
        out[t]=dict(n=len(points),trial_high=sum(p["trial_high"] for p in points),
                    commands_b1=dict(Counter(p["b1"]["command"] for p in points)),
                    commands_b2=dict(Counter(p["b2"]["command"] for p in points)),
                    negative_b1=sum(p["b1"]["negative"] for p in points),
                    driven_O_and_negative=sum(p["trial_high"] and p["b1"]["command"]=="O"
                                              and p["b1"]["negative"] for p in points),
                    negative_b2=sum(p["b2"]["negative"] for p in points),
                    sense_negative=sum(p["sense_mV"]<0 for p in points))
    return out


def trial_groups(slots):
    out={}
    for name,code,conversion,histories,old_codes in (
        ("persistent42",42,8,HISTORIES[:2],(40,40)),
        ("guard85",85,7,HISTORIES[:2],(87,86)),
        ("plateau96",96,4,HISTORIES[:1],(98,))):
        group=[s for s in slots if s["history"] in histories and s["conversion"]==conversion]
        need(len(group)==8*len(histories) and {key(s) for s in group}=={
             (f,h,conversion) for f in range(8) for h in histories}, "Incomplete trial cohort")
        joint,regressions,b0_only=[],[],[]
        for slot in group:
            a,b=(outcomes(slot,arm) for arm in ARMS)
            old,new=(reg_code(slot["arms"][arm],code) for arm in ARMS)
            need(slot["target_code"]==code and old==old_codes[histories.index(slot["history"])]
                 and a["raw_b2" if code==96 else "raw_b3"]=="unresolved", "Wrong fixed cohort baseline")
            if a["register"]=="over_one" and b["register"]=="within_one":
                if (old^new)==1:
                    b0_only.append(list(key(slot)))
                if (a["reg_b1"]=="wrong" and a["prefix_b6_b2"]==b["prefix_b6_b2"]=="correct"
                        and b["raw_b1"]==b["reg_b1"]=="correct"):
                    joint.append(list(key(slot)))
            if a["register"]=="within_one" and b["register"]!="within_one":
                regressions.append(list(key(slot)))
        out[name]=dict(members=[list(key(s)) for s in group], paired=summary(group),
                       by_history={h:summary([s for s in group if s["history"]==h]) for h in histories},
                       command_and_plate=trial_points(group),joint_repair_slots=joint,
                       b0_only_return_slots=b0_only, lost_or_missing_in_tolerance=regressions)
    return out


def compare(report_path, trial_sha, control_path):
    import study_case
    import study_design
    control_path,report_path=Path(control_path),Path(report_path)
    reader=native_reader()
    control, olds=reader.load_report(control_path,CONTROL,PARENT.lower(),"834006",48)
    job=reader.read_pinned(report_path,trial_sha)["accepted_arrays"]["A"]
    need(type(job) is str and job.isdecimal() and int(job)>0 and job not in ("834006","833681","817838","834550","834782","834577"),
         "Wrong new array")
    trial,cases=reader.load_report(report_path,trial_sha,HERE.name.lower(),job,24)
    manifest=HERE/"SHA256SUMS.txt"
    auth=reader.read_pinned(HERE/"AUTHORIZATION.json",trial["authorization_sha256"])
    need(trial["schema"]==auth["schema"] and auth["execution_account"]=="second" and auth["stage"]=="A"
         and auth["corner"]=="tt" and auth["diagnostic_only"] is True and auth["mode"]==NEW and
         trial["control_array"]==auth["control_array"]=="834006" and
         trial["control_report_sha256"]==auth["control_report_sha256"]==CONTROL and
         trial["analog_reference_report_sha256"]==auth["analog_reference_report_sha256"]==B1_REPORT and
         trial["analog_reference_comparison_sha256"]==auth["analog_reference_comparison_sha256"]==B1_PAIR and
         control["manifest_sha256"]==auth["parent_assist_manifest_sha256"]==study_design.ASSIST_MANIFEST and
         trial["predecessor_comparison_sha256"]==auth["predecessor_comparison_sha256"]==CONTROL_PAIR and
         sha256(manifest.read_bytes()).hexdigest()==trial["manifest_sha256"] and
         manifest.read_text("ascii").splitlines().count(trial["authorization_sha256"]+"  AUTHORIZATION.json")==1,
         "Unbound trial authorization, manifest or native control")
    dp, discovery_cases, byslot, fixed32=read_discovery()
    slots,gates,families=[],[],{}
    for i,c in sorted(cases.items()):
        f,h=divmod(i,3)
        j=6*f+3+h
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
                study_case.verify_measurement_paths(measures,facts)
                study_case.verify_raw_readback(measures["rows"],case["raw_decisions"],facts["wave"])
            gates.append(dict(family=f,history=history,arm=arm,case_index=idx,passed=case["stage_case_pass"],
                              original_gates=case["checks"],slice_gate=case["slice_gate"],counts=case["slice_counts"],
                              phase_sha256=case["phase_sha256"],measurements_sha256=case["measurements_sha256"],
                              portable_sha256=case["portable_sha256"]))
        dc=discovery_cases[i]
        dm=reader.read_pinned(dp.parent/f"case-{i}"/"measurements.json",dc["measurements_sha256"])
        need(dc["design"]["control_case_index"]==j and dc["design"]["study_mode"]==DISC and
             all(dc[k]==v for k,v in link.items()) and dm["case"]==dc["design"], "Wrong discovery/control mapping")
        discrows=reader.by_index(dm["rows"],"conversion",12)
        newrows=reader.by_index(measures["rows"],"conversion",12)
        for t in range(12):
            target,ctl=obs[OLD][t]
            target2,new=obs[NEW][t]
            ds=byslot[(f,history,t)]
            need(target==target2 and ds["target_code"]==target[0] and ctl==ds["arms"][OLD],"Unmatched targets or retained slots")
            d=analog(discrows[t]["decision_witness"]["b1"],target[0],delayed=True)
            v=analog(newrows[t]["decision_witness"]["b1"],target[0],delayed=False)
            for k in d:
                need(abs(d[k]["time_s"]-v[k]["time_s"])<1e-18,"Mismatched physical sample times")
            slots.append(dict(family=f,history=history,conversion=t,target_code=target[0],target_diff_V=target[1],
                              arms={OLD:ctl,NEW:new},discovery_outcome=ds["arms"][DISC],
                              in_original_fixed32=(f,history,t) in fixed32,
                              trial_original_b1_clock=v,discovery_different_b1_clock=d,
                              decision=timeline(newrows[t],target[0],meta["wave"]["vdd_V"]),
                              b1_trial={k:trial_probe(newrows[t]["decision_witness"]["b1"][k],meta["wave"]["vdd_V"])
                                        for k in TRIAL_TIMES}))
    new_wrong=[]
    newly_unresolved=[]
    for slot in slots:
        before,after=(outcomes(slot,arm) for arm in ARMS)
        if before["register"]=="within_one" and after["register"]=="over_one":
            new_wrong.append(list(key(slot)))
        if before["register"]!="unresolved" and after["register"]=="unresolved":
            newly_unresolved.append(list(key(slot)))
    winners=predecessor().check_families(trial,families)
    complete=sum(all(s["arms"][arm][e+"_"+m+"_lsb"] is not None for arm in ARMS for m in ("plate","handoff"))
                 for s in slots for e in ("low","main"))
    return dict(schema=trial["schema"]+"_paired",diagnostic_only=True,stage_frontend_pass=None,full_112gs_adc_pass=None,
                trial_array=job,trial_sha256=trial_sha,control_array="834006",control_sha256=CONTROL,
                discovery_array="834550",discovery_report_sha256=B1_REPORT,discovery_pair_sha256=B1_PAIR,
                analog_evidence_scope=dict(same_clock_control_bit2_analog_available=False,
                    shared_pre_rise_observation="pre_original_rise",trial_original_b1_rise_ps=453.5,
                    discovery_b1_rise_ps=457.5,after_original_rise_comparisons_are_causal=False),
                matched_conversions=len(slots),planned_apertures=2*len(slots),fully_comparable_apertures=complete,
                overall=summary(slots),by_history={h:summary([s for s in slots if s["history"]==h]) for h in HISTORIES},
                by_family={str(f):summary([s for s in slots if s["family"]==f]) for f in range(8)},
                fixed_control_cohorts=cohort_report(slots),trial_cohorts=trial_groups(slots), trial_points=trial_points(slots),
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

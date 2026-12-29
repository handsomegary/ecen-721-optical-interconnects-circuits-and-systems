"""Native pin, aperture, boundary and replay tests for the ideal-restore study."""
from copy import deepcopy
import json
import os
from pathlib import Path
from contextlib import contextmanager
import shutil
from tempfile import gettempdir
from uuid import uuid4
from unittest import TestCase
from unittest.mock import patch

import study_run as run
from study_run import case, design, queue


@contextmanager
def fixture_dir():
    directory = Path(gettempdir()).resolve() / ("ideal-restore-run-" + uuid4().hex)
    directory.mkdir()
    try:
        yield directory
    finally:
        shutil.rmtree(directory)


def synthetic_decisions(wave, conversion, bits=None):
    """Generate saved waveforms for a real slot indexed on the simulator strobe grid."""
    bits = [1,0,1,None,0,1,0] if bits is None else bits
    origin = conversion * wave["period_s"]
    dt, scale = wave["strobe_s"], wave["vdd_V"]
    lo = max(0, int(origin/dt))
    hi = min(int(wave["stop_s"]/dt), int((origin+570e-12)/dt)+2)
    times = [i*dt for i in range(lo,hi+1)]
    values = dict.fromkeys(case.DECISION_NODES,[.42]*len(times))
    # A finite reference span and fully asserted Z path give a defined synthetic residual.
    constants = {"rlo":design.REF_LO,"rhi":design.REF_HI,"c2z":scale,"cb2z":0.,"c2o":0.,"cb2o":scale,
                 "b2p":.47,"b2n":.43}
    values.update({node:[value]*len(times) for node,value in constants.items()})
    for bit,logic in zip(range(6,-1,-1),bits,strict=True):
        p,n = (.45,.45) if logic is None else (scale,0.) if logic else (0.,scale)
        values[f"q{bit}p"] = [p]*len(times)
        values[f"q{bit}n"] = [n]*len(times)
    for node,rise in (("clk1",453.5),("clk1_boost",463.5),("clk3",324.5),("clk0",504.)):
        values[node] = [scale * max(0.,min(1.,.5+(t-origin)/1e-12-rise,.5+568.-(t-origin)/1e-12))
                        for t in times]
    values["trial1"] = [scale*max(0.,min(1.,.5+(t-origin)/1e-12-440.5,.5+499.5-(t-origin)/1e-12))
                        for t in times]
    return case.capture_decisions(times,values,wave,conversion)


def synthetic_zero(row,meta):
    """Exercise parsing and endpoint verification, without claiming circuit results."""
    wave,settings=meta["wave"],meta["diagnostic"]
    conv=row["conversion"]
    points=design.command_points(settings["target_slots"],settings["study_mode"])
    dt=wave["strobe_s"]
    origin=conv*wave["period_s"]
    times=[k*dt for k in range(max(0,int(origin/dt)-2),int((origin+68e-12)/dt)+2)]
    values={k:[] for k in case.ZERO_PROBES}
    for t in times:
        mask=.9*design.zero_factor(t,wave["period_s"])
        alpha,cmd=[case.point_value(p,t) for p in points]
        dp,dn=.78,.74
        hp=dp+alpha*.5*(cmd-(dp-dn))
        hn=dn-alpha*.5*(cmd-(dp-dn))
        ip=hp+.5*mask/.9*(hn-hp)
        inn=hn+.5*mask/.9*(hp-hn)
        for k,v in zip(case.ZERO_PROBES,(alpha,cmd,mask,hp,hn,dp,dn,ip,inn,design.REF_HI,design.REF_LO),strict=True):
            values[k].append(v)
    row["zero_witness"]=case.capture_zero(times,values,wave,settings,conv)
    for edge,path in row["sample_path"].items():
        controls=path["fixture_bracket"]
        samples={k:deepcopy(v["bracket_voltage"]) for k,v in path["nodes"].items()}
        controls["ti_zero"]=[0.,0.]
        samples["handoff"]={"positive_V":list(controls["ti_history_p"]),"negative_V":list(controls["ti_history_n"])}
        row["sample_path"][edge]=case.sample_record(path["time_s"],path["trace_bracket_s"],samples,wave,
                                                 settings,row["target_diff_V"],controls,conv,edge)


def synthetic_witness(row,meta):
    wave=meta["wave"]
    conv=row["conversion"]
    dt=wave["strobe_s"]
    origin=conv*wave["period_s"]
    times=[k*dt for k in range(max(0,int((origin-5e-12)/dt)),int((origin+68e-12)/dt)+2)]
    voltages={k:[.45]*len(times) for k in case.WITNESS_NODES}
    for name,levels in zip(case.CLOCK_NODES,zip(*(case.expected_clocks(t,wave,"RESTORE") for t in times)),strict=True):
        voltages[name]=list(levels)
    row["assist_witness"]=case.capture_witness(times,voltages,wave,conv,"RESTORE")


def synthetic_train(wave):
    dt=wave["strobe_s"]
    times=[k*dt for k in range(int(wave["stop_s"]/dt)+1)]
    levels=dict(zip(case.CLOCK_NODES,zip(*(case.expected_clocks(t,wave,"RESTORE") for t in times)),strict=True))
    return times,{k:list(v) for k,v in levels.items()}


class RestoreExecution(TestCase):
    def test_pair_map_and_bound_times(self):
        self.assertEqual(tuple(design.case_ids()), tuple(range(24)))
        for i in design.case_ids():
            case.check_index(i)
            spec = design.case_spec(i)
            j = i
            self.assertEqual(spec["control_case_index"], j)
            self.assertEqual(case.control_pin(spec), design.evidence()[str(j)]["portable_sha256"])
        for bad in (True,-1,24,47):
            with self.assertRaises(ValueError):
                case.check_index(bad)

    def test_full_trace_and_both_sides(self):
        values={"time":[0.,1.,2.],"ti_zero":[0.]*3,"ti_history_p":[.5,.54,.51],"ti_history_n":[.45,.43,.40]}
        values.update(inp=values["ti_history_p"].copy(),inn=values["ti_history_n"].copy())
        case.verify_unmask_trace(values)
        for node in ("inp","inn","ti_zero","ti_history_p","ti_history_n"):
            for error in (.001,float("nan")):
                bad=deepcopy(values)
                bad[node][1]+=error
                with self.assertRaises(ValueError):
                    case.verify_unmask_trace(bad)

    def test_full_clear_train_and_nonoverlap(self):
        _,meta=design.build(0)
        wave=meta["wave"]
        times,values=synthetic_train(wave)
        train=case.clock_train(times,values,wave,"RESTORE")
        self.assertEqual(set(train["rails"]),set(case.CLOCK_NODES))
        self.assertEqual(train["nonoverlap_samples"],len(times))
        self.assertEqual(len(train["rails"]),12)
        for n in design.CLEAR_NODES:
            with self.subTest(n=n), self.assertRaises(ValueError):
                case.clock_train(times,dict(values,**{n:values[n][:-1]}),wave,"RESTORE")
            before=values[n][80]
            values[n][80]=wave["vdd_V"]-before
            with self.subTest(n=n), self.assertRaisesRegex(ValueError,"Overlapping|Clock train"):
                case.clock_train(times,values,wave,"RESTORE")
            values[n][80]=before
        values["ti_eq"][200]=float("nan")
        with self.assertRaises(ValueError):
            case.clock_train(times,values,wave,"RESTORE")
        with self.assertRaises(ValueError):
            case.verify_clock_train(dict(train,nonoverlap_samples=0),wave,"RESTORE")
        del train["rails"]["ti_eq_b"]
        with self.assertRaises(ValueError):
            case.verify_clock_train(train,wave,"RESTORE")

    def test_native_control_has_original_span_and_same_clear_commands(self):
        _,meta=design.build(0)
        row=case.read(run.control_report_path().parent/"case-0"/"measurements.json")["rows"][4]
        with self.assertRaises(ValueError):
            case.verify_zero(row,meta["wave"],meta["diagnostic"])
        case.verify_witness(row,meta["wave"],"RESTORE")
        synthetic_witness(row,meta)
        case.verify_witness(row,meta["wave"],"RESTORE")
        for name in ("clear_1","clear_2.5","clear_38","clear_39.5","clear_41","clear_55","clear_65","clear_67"):
            for node in ("ti_eq","ti_acq_low_b","lp","mn"):
                bad=deepcopy(row["assist_witness"])
                bad[name]["bracket_voltage"][node][0]+=.1
                with self.subTest(name=name,node=node), self.assertRaises(ValueError):
                    case.verify_witness(dict(row,assist_witness=bad),meta["wave"],"RESTORE")

    def test_reference_and_both_endpoints(self):
        _,meta=design.build(0)
        row=case.read(run.control_report_path().parent/"case-0"/"measurements.json")["rows"][4]
        synthetic_zero(row,meta)
        case.verify_zero(row,meta["wave"],meta["diagnostic"])
        for ps in ("1","1.5","2","37","38","38.5","39","44","44.5","45","49","52","52.5","53"):
            rec=row["zero_witness"][ps]
            self.assertAlmostEqual(rec["cm_change_mV"],0)
            self.assertEqual(rec["interpolated_mask_V"],0.)
            self.assertAlmostEqual(rec["handoff_diff_V"],rec["unmasked_diff_V"])
            self.assertAlmostEqual(rec["reference_common_V"],.45)
            self.assertAlmostEqual(rec["reference_span_V"],1.02*.06374163008917902)
            if ps=="49":
                self.assertNotEqual(rec["unmasked_diff_V"],0)
                self.assertAlmostEqual(rec["handoff_diff_V"],rec["unmasked_diff_V"])
            for node in case.ZERO_PROBES:
                for side in (0,1):
                    with self.subTest(ps=ps,node=node,side=side),self.assertRaises(ValueError):
                        bad=deepcopy(row["zero_witness"])
                        bad[ps]["bracket_voltage_V"][node][side]+=.001
                        case.verify_zero(dict(row,zero_witness=bad),meta["wave"],meta["diagnostic"])
        del row["zero_witness"]["49"]
        with self.assertRaises(ValueError):
            case.verify_zero(row,meta["wave"],meta["diagnostic"])

    def test_saved_reference_rail_changes_rejected(self):
        _,meta=design.build(0)
        wave=meta["wave"]
        w=synthetic_decisions(wave,0)
        for b in range(7):
            rec=w[f"b{b}"]["read"]
            for high,low in ((design.REF_LO,design.REF_HI),(.45,.45),
                             (design.REF_HI+.001,design.REF_LO+.001),
                             (design.REF_HI,design.REF_LO-.001),
                             (design.REF_HI+.001,design.REF_LO)):
                bad=dict(rec["bracket_voltage_V"],rhi=[high]*2,rlo=[low]*2)
                with self.subTest(b=b,high=high,low=low),self.assertRaises(ValueError):
                    case.decision_record(b,rec["time_s"],rec["trace_bracket_s"],bad,wave)

    def test_signed_samples_native_scorer_clock_and_tamper(self):
        _,native = design.build(0)
        _,facts = case.bound_input(0, native["portable_sha256"])
        wave = facts["wave"]
        rows = []
        bits = [0,1,None,0,1,0,1]
        for i in range(12):
            w = synthetic_decisions(wave,i,bits)
            case.verify_decision_witness(w,wave,i)
            rows.append(dict(conversion=i,decision_witness=w))
            self.assertAlmostEqual((w["b1"]["read"]["time_s"]-i*wave["period_s"])*1e12,497.5)
            self.assertAlmostEqual((w["b1"]["compare"]["time_s"]-i*wave["period_s"])*1e12,453.5)
            self.assertAlmostEqual((w["b1"]["delayed_compare"]["time_s"]-i*wave["period_s"])*1e12,457.5)
            self.assertAlmostEqual((w["b1"]["delayed_plus5"]["time_s"]-i*wave["period_s"])*1e12,462.5)
            self.assertAlmostEqual((w["b1"]["clock_crossings"]["compare_rise"]["time_s"]-i*wave["period_s"])*1e12,453.5)
            self.assertAlmostEqual((w["b1"]["clock_crossings"]["boost_rise"]["time_s"]-i*wave["period_s"])*1e12,463.5)
            self.assertEqual("compare_fall" in w["b1"]["clock_crossings"], i<11)
            for label,ps in (("compare",324.5),("plus5",329.5),("plus10",334.5),("read",364.5),("release",366.5),("next_compare",396.)):
                self.assertAlmostEqual((w["b3"][label]["time_s"]-i*wave["period_s"])*1e12, ps)
            for point,label,ps in (("launch","trial_rise",440.5),("release","trial_fall",499.5),("next_compare","b0_rise",504.)):
                self.assertAlmostEqual((w["b1"][point]["time_s"]-i*wave["period_s"])*1e12,ps)
                self.assertAlmostEqual((w["b1"]["clock_crossings"][label]["time_s"]-i*wave["period_s"])*1e12,ps)
        decisions = [dict(conversion=i,bits_msb_to_lsb=bits.copy()) for i in range(12)]
        case.verify_raw_readback(rows, decisions, wave)
        decisions[0]["bits_msb_to_lsb"][4] = None
        with self.assertRaises(ValueError):
            case.verify_raw_readback(rows,decisions,wave)
        for label in ("b2_bottom","b1_regen","b3_sense","b1_boost","b1_pre","b2_z_ref","late_plate","trial_edge","b3_release","b3_next","missing"):
            changed = deepcopy(rows[7]["decision_witness"])
            if label == "b2_bottom":
                changed["b2"]["plus5"]["bracket_voltage_V"]["b2n"][0] -= .1
            elif label == "trial_edge":
                changed["b1"]["clock_crossings"]["trial_rise"]["time_s"] += 1e-12
            elif label == "b3_release":
                changed["b3"]["release"]["voltage_V"]["bit3"] -= .01
            elif label == "b3_next":
                del changed["b3"]["next_compare"]
            elif label == "b2_z_ref":
                changed["b1"]["compare"]["b2_reference"]["z_pos_error_V"] += .01
            elif label == "late_plate":
                changed["b1"]["delayed_plus5"]["voltage_V"]["b2n"] += .02
            elif label == "b1_regen":
                changed["b1"]["compare"]["x_minus_y_V"] += .1
            elif label == "b3_sense":
                del changed["b3"]["read"]["voltage_V"]["sensen"]
            elif label == "b1_boost":
                changed["b1"]["clock_crossings"]["boost_rise"]["time_s"] += 4e-12
            elif label == "b1_pre":
                changed["b1"]["pre"]["time_s"] -= 4e-12
            else:
                del changed["b0"]["pre"]
            with self.subTest(label=label), self.assertRaises(ValueError):
                case.verify_decision_witness(changed,wave,7)

    def test_b2_branch_polarity_partial_commands_and_original_clock(self):
        base = dict(b2p=.44,b2n=.45,rhi=.48,rlo=.42,c2z=.9,cb2z=0.,c2o=0.,cb2o=.9)
        obs = case.b2_reference_observation(base,.9)
        self.assertEqual(obs["selected_full_rail"],"Z")
        self.assertAlmostEqual(obs["z_pos_error_V"],-.04)
        self.assertAlmostEqual(obs["z_neg_error_V"],.03)
        obs = case.b2_reference_observation(dict(base,c2z=0.,cb2z=.9,c2o=.9,cb2o=0.),.9)
        self.assertEqual(obs["selected_full_rail"],"O")
        self.assertAlmostEqual(obs["o_pos_error_V"],.02)
        self.assertAlmostEqual(obs["o_neg_error_V"],-.03)
        for extra in (dict(c2o=.9,cb2o=0.),dict(c2z=.60),dict(c2z=0.,cb2z=.9)):
            self.assertIsNone(case.b2_reference_observation(dict(base,**extra),.9)["selected_full_rail"])

    def test_replay_native_assist_and_apertures(self):
        j = design.case_spec(0)["control_case_index"]
        _,meta = design.build(0)
        facts = dict(settings=meta["diagnostic"],wave=meta["wave"])
        native = run.control_report_path().parent/f"case-{j}"/"measurements.json"
        self.assertEqual(case.digest(native),design.evidence()[str(j)]["measurements_sha256"])
        measures = case.read(native)
        times,levels=synthetic_train(meta["wave"])
        measures["assist_clock_train"]=case.clock_train(times,levels,meta["wave"],"RESTORE")
        for i,row in enumerate(measures["rows"]):
            synthetic_witness(row,meta)
            synthetic_zero(row,meta)
            row["decision_witness"] = synthetic_decisions(facts["wave"],i)
        case.verify_measurement_paths(measures,facts)
        for ps,node in (("1.5","ti_zero"),("37","inp"),("38","inn"),("38.5","ti_history_n"),("39","ti_history_p"),
                        ("40","ti_target_blend"),("65","ti_xfer_p0")):
            with self.subTest(ps=ps,node=node),self.assertRaises(ValueError):
                row=deepcopy(measures["rows"][4])
                row["zero_witness"][ps]["bracket_voltage_V"][node][0]+=.01
                case.verify_zero(row,facts["wave"],facts["settings"])
        self.assertTrue(measures["rows"][3]["sample_path"]["master"]["unity_readback"])
        measures["rows"][3]["assist_witness"]["early_post"]["nodes"]["secondary_main"]["cm_V"] += .1
        with self.assertRaises(ValueError):
            case.verify_measurement_paths(measures,facts)

    def test_last_case_invokes_native_runner_once_with_9000_seconds(self):
        with fixture_dir() as root:
            (root / "approval.json").write_text("{}", encoding="ascii")
            (root / "submission.json").write_text("{}", encoding="ascii")
            source = case.parent.stack()[3]
            kit = source.base.run.__globals__["original"].model_preflight
            env = {"PAM4_PDK_ROOT": str(root)}
            approval = case.read(case.AUTH)
            # Directory fsync in the native writer is Linux-specific.
            writer = queue.io.atomic if os.name == "nt" else case.save
            with (patch.object(case, "MANIFEST", root / "approval.json"),
                  patch.object(case, "save", writer),
                  patch.dict(os.environ, env),
                  patch.object(kit, "verify_private_kit", return_value={"model_root": "/fixture/models"}),
                  patch.object(source.common, "environment", return_value=("fixture-solver", {})),
                  patch.object(source.common, "run_classic") as solver):
                case.execute(root, 23, "907700", {"job_id": "907001"}, approval)
                solver.assert_called_once()
                args, kwargs = solver.call_args
                self.assertEqual(args[3:5], (9000, "fixture-solver"))
                self.assertEqual(kwargs["max_solver_file_bytes"], case.parent.MAX_FILE)
                facts = case.read(root / "case-23" / "case.json")
                self.assertEqual((facts["case_index"], facts["array_task_id"]), (23, 23))
                self.assertEqual(facts["portable_sha256"], approval["portable_sha256"]["23"])
                self.assertEqual(facts["settings"]["case"]["study_mode"], "RESTORE")
                with self.assertRaises(FileExistsError):
                    case.execute(root, 23, "907701", {"job_id": "907001"}, approval)
                solver.assert_called_once()

    def test_reserved_case_cannot_collide_or_execute_on_recovery(self):
        with fixture_dir() as tmp:
            root = Path(tmp).resolve()
            with run.case_lock(root, 23):
                with self.assertRaises(FileExistsError):
                    with run.case_lock(root, 23):
                        self.fail("duplicate owner")
                with run.case_lock(root, 0):
                    self.assertTrue((root / "ideal-restore-analyzing-23").is_dir())
            approval = root / "approval.json"
            approval.write_text("{}", encoding="ascii")
            ticket = {"approval_sha256": case.digest(approval)}
            with patch.object(run, "verify_approval", return_value={}), patch.object(queue, "checked_receipt", return_value=ticket), patch.object(case, "execute") as execute:
                with self.assertRaisesRegex(ValueError, "No existing"):
                    run.run(root, 23, recover=True)
                with self.assertRaisesRegex(ValueError, "Unknown"):
                    run.run(root, 24, recover=True)
                execute.assert_not_called()

    def test_root_and_unchanged_approved_template(self):
        with fixture_dir() as tmp:
            home = Path(tmp).resolve()
            root = home / "ecen720_28nm" / "runs" / queue.ROOT_NAME
            root.mkdir(parents=True)
            self.assertEqual(queue.validate_root(root, home), root)
            alt = root.with_name(queue.ROOT_NAME + ".other")
            alt.mkdir()
            with self.assertRaises(ValueError):
                queue.validate_root(alt, home)
            path = root / "approval.json"
            expected = {"approved": False, "root": str(root), "cases": 24}
            approved = dict(expected, approved=True)
            path.write_text(json.dumps(approved), encoding="ascii")
            original = path.read_bytes()
            with patch.object(run, "approval_record", return_value=expected):
                self.assertEqual(run.approval_template(root), approved)
                self.assertEqual(path.read_bytes(), original)
                path.write_text(json.dumps(dict(approved, cases=72)), encoding="ascii")
                with self.assertRaises(ValueError):
                    run.approval_template(root)

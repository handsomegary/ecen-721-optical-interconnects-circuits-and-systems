"""Check intervention fidelity using original control times and synthetic voltages."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import study_case as case


def synthetic_assist(wave, conversion, sample, cm_record, gain):
    """Create independently referenced synthetic analog samples for evidence replay tests."""
    result = {}
    for name, at in case.witness_schedule(wave, conversion).items():
        if at < 0:
            result[name] = None
            continue
        size = wave["strobe_s"]/4
        bracket = [max(0,at-size), min(wave["stop_s"],at+size)]
        diff = sample["diff_V"]
        cm = sample["cm_V"]
        if name == "active_last_read":
            cm += cm_record["active_last_read_change_mV"] / 1000
        if name == "readout_original":
            cm += cm_record["readout_565_change_mV"] / 1000
        nodes = {}
        for t in bracket:
            point = dict(zip(case.CLOCK_NODES,case.expected_clocks(t,wave,case.design.MODES[0]),strict=True))
            for plate,(p,n) in case.PLATE_PAIRS.items():
                offset = (0 if plate=="secondary_main" else .01)
                span = .022 if plate=="cml_output" else .022*gain if plate=="history" else (
                    .022*gain*(1-point["ti_zero"]/.9) if plate=="handoff" else diff)
                point[p],point[n] = cm+offset+span/2, cm+offset-span/2
            for node,v in point.items():
                nodes.setdefault(node,[]).append(v)
        result[name] = case.witness_record(at,bracket,nodes,wave,conversion,case.design.MODES[0])
    return result


def synthetic_clock_train(wave):
    from math import ceil
    n = ceil(wave["stop_s"]/wave["strobe_s"])
    times = [min(i*wave["strobe_s"],wave["stop_s"]) for i in range(n+1)]
    columns = zip(*(case.expected_clocks(t,wave,case.design.MODES[0]) for t in times))
    return case.clock_train(times, dict(zip(case.CLOCK_NODES,columns,strict=True)), wave, case.design.MODES[0])


def synthetic_zero(row,meta):
    # Synthetic replay only. Keep control hold and downstream samples but
    # reconstruct the acquisition gate pair from the two saved endpoints.
    settings = meta["diagnostic"]
    blend, command = case.design.command_points(settings["freeze_slots"], settings["study_mode"])
    for table in (row["sample_path"],row["track_witness"]):
        for edge,path in list(table.items()):
            if path["time_s"] is None:
                continue
            f=deepcopy(path["fixture_bracket"])
            f["ti_zero"]=[0.,0.]
            samples={k:deepcopy(path["nodes"][k]["bracket_voltage"]) for k in case.PATH_PAIRS}
            samples["handoff"]={"positive_V":list(f["ti_history_p"]), "negative_V":list(f["ti_history_n"])}
            a, c = case.design.CONTROL_NODES
            for side, t in enumerate(path["trace_bracket_s"]):
                f[a][side] = case.point_value(blend, t)
                f[c][side] = case.point_value(command, t)
                hp, hn = [samples["hold"][k][side] for k in ("positive_V","negative_V")]
                correction = f[a][side] * (f[c][side] - (hp-hn)) / 2
                samples["cml_input"]["positive_V"][side] = hp + correction
                samples["cml_input"]["negative_V"][side] = hn - correction
            table[edge]=case.sample_record(path["time_s"],path["trace_bracket_s"],samples,meta["wave"],
                   meta["diagnostic"],row["target_diff_V"],f,row["conversion"],edge)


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
    constants = {"rlo":case.REF_LO,"rhi":case.REF_HI,"c2z":scale,"cb2z":0.,"c2o":0.,"cb2o":scale,
                 "b2p":.47,"b2n":.43}
    values.update({node:[value]*len(times) for node,value in constants.items()})
    for bit,logic in zip(range(6,-1,-1),bits,strict=True):
        p,n = (.45,.45) if logic is None else (scale,0.) if logic else (0.,scale)
        values[f"q{bit}p"] = [p]*len(times)
        values[f"q{bit}n"] = [n]*len(times)
    for node,rise in (("clk1",453.5),("clk1_boost",463.5),("clk3",324.5),("clk0",504.),("clk2",396.)):
        values[node] = [scale * max(0.,min(1.,.5+(t-origin)/1e-12-rise,.5+568.-(t-origin)/1e-12))
                        for t in times]
    values["trial1"] = [scale*max(0.,min(1.,(t-origin)/1e-12-440.,500.-(t-origin)/1e-12)) for t in times]
    return case.capture_decisions(times,values,wave,conversion)


class DifferentialTransferTest(unittest.TestCase):
    def fixture(self, mode):
        index = next(i for i in range(6) if case.design.case_spec(i)["study_mode"] == mode)
        _, meta = case.design.build(index)
        settings, wave = meta["diagnostic"], meta["wave"]
        slot = settings["freeze_slots"][0]
        points = case.design.command_points(settings["freeze_slots"], mode)
        target = slot["target_diff_V"]
        witnesses = case.witness_times(settings, 0)
        times = sorted({t+offset*1e-12 for t in [*witnesses.values(), *case.witness_schedule(wave,0).values(), slot["master_s"], slot["low_s"], slot["main_s"]] if t >= 0
                        for offset in (-0.10, 0, 0.10) if t + offset*1e-12 >= 0})
        values = {"time": times}
        pairs = case.node_pairs(settings)
        for t in times:
            alpha, command = [case.point_value(p, t) for p in points]
            hp, hn = 0.57, 0.44
            correction = alpha * (command-(hp-hn)) / 2
            values_by_node = dict(zip(case.design.CONTROL_NODES, (alpha, command)))
            values_by_node.update(zip(case.CLOCK_NODES,case.expected_clocks(t,wave,mode),strict=True))
            gain = settings["case"]["buffer_differential_gain"]
            values_by_node.update(ti_history_p=.47+gain*.05, ti_history_n=.47-gain*.05)
            hp_out = 0.47 + gain*0.05*(1-values_by_node["ti_zero"]/.9)
            hn_out = 0.47 - gain*0.05*(1-values_by_node["ti_zero"]/.9)
            by_pair = dict(hold=(hp,hn), cml_input=(hp+correction,hn-correction),
                           cml_output=(0.52,0.42), handoff=(hp_out,hn_out),
                           secondary_low=(0.51,0.43), secondary_main=(0.50,0.46))
            for role, pair in pairs.items():
                values_by_node.update(zip(pair, by_pair[role]))
            for key, value in values_by_node.items():
                values.setdefault(key, []).append(value)
        row = dict(conversion=0, target_diff_V=target, measured_edges_s=[slot[k] for k in ("master_s", "low_s", "main_s")])
        return settings, wave, values, row

    def test_full_bracket_timing_polarity_and_output_readback(self):
        for mode in case.design.MODES:
            with self.subTest(mode=mode):
                settings,wave,values,row = self.fixture(mode)
                scorer = SimpleNamespace(validate_trace_arrays=lambda *args: values["time"])
                # This fixture samples only the CML path. SAR clocks and signed b2 readback
                # use their native strobe grid in the dedicated decision-witness exercise.
                w = synthetic_decisions(wave,0)
                with patch.object(case,"capture_decisions",return_value=w):
                    case.capture_sample_path([row], values, wave, settings, scorer)
                for edge in case.EDGES:
                    path = row["sample_path"][edge]
                    row["primary_hold_at_"+edge] = path["nodes"]["hold"]
                    if edge != "master":
                        row["handoff_at_"+edge] = path["nodes"]["handoff"]
                facts = dict(settings=settings, wave=wave)
                case.verify_sample_path([row], facts)
                self.assertEqual(set(row["sample_path"]), set(case.EDGES))
                self.assertEqual(set(row["track_witness"]), set(case.WITNESS_PS))
                mid = row["track_witness"]["between_starts"]
                self.assertEqual(mid["fixture_bracket"][case.design.CONTROL_NODES[0]], [0]*2)
                self.assertIs(mid["buffer_transfer_readback"], True)
                for corrupt in ("physical_drain", "common_mode", "output_cm", "output_diff", "blend", "time", "omitted"):
                    with self.subTest(corrupt=corrupt):
                        bad = deepcopy(row)
                        m = bad["track_witness"]["between_starts"]
                        if corrupt == "physical_drain":
                            m["nodes"]["cml_output"]["bracket_voltage"]["positive_V"][1] += 0.01
                        elif corrupt in ("output_diff", "output_cm"):
                            for side, sign in (("positive_V", 1), ("negative_V", -1)):
                                delta = sign if corrupt == "output_diff" else 1
                                m["nodes"]["handoff"]["bracket_voltage"][side][0] += delta*0.01
                        elif corrupt == "common_mode":
                            for side in ("positive_V", "negative_V"):
                                m["nodes"]["cml_input"]["bracket_voltage"][side][0] += 0.01
                        elif corrupt == "blend":
                            m["fixture_bracket"][case.design.CONTROL_NODES[0]][0] = 0.5
                        elif corrupt == "time":
                            m["time_s"] += 1e-12
                        else:
                            del bad["track_witness"]["before_early"]
                        with self.assertRaises(ValueError):
                            case.verify_sample_path([bad], facts)

    def test_no_target_or_stale_capture_substitution(self):
        # Corrupt the gate rails and the reconstructed control together. The
        # independent zero-command check must reject these internally consistent data.
        for i in (1,4):
            _, meta = case.design.build(i)
            settings, wave = meta["diagnostic"], meta["wave"]
            slots = settings["freeze_slots"]
            entry = case.design.evidence()[str(i)]
            n = max(range(12),key=lambda k:abs(entry["master_diff_V"][k]-slots[k]["capture_diff_V"]))
            slot = slots[n]
            t = slot["low_s"]
            gain = settings["case"]["buffer_differential_gain"]
            for wrong in (slot["target_diff_V"], slot["capture_diff_V"],entry["master_diff_V"][n]):
                rails = dict(zip(case.design.CONTROL_NODES, ([1.,1.],[wrong,wrong]), strict=True))
                rails.update(ti_zero=[0.,0.],ti_history_p=[.47+.05*gain]*2,ti_history_n=[.47-.05*gain]*2)
                def volts(p,n):
                    return dict(positive_V=[p,p],negative_V=[n,n])
                samples = dict(hold=volts(.5,.44),cml_input=volts(.47+wrong/2,.47-wrong/2),
                               cml_output=volts(.52,.42),handoff=volts(.47+.05*gain,.47-.05*gain))
                with patch.object(case.design,"command_points",return_value=([(0.,1.)],[(0.,wrong)])):
                    with self.assertRaisesRegex(ValueError,"must track both live hold rails"):
                        case.verify_fixture(t,[t,t],samples,rails,settings,n,"low",wave)

    def test_nominal_scoring_target_cannot_be_replaced_by_capture(self):
        _, meta = case.design.build(1)
        settings = meta["diagnostic"]
        capture = case.design.evidence()["1"]["master_diff_V"][2]
        with self.assertRaisesRegex(ValueError,"nominal scoring"):
            case.sample_record(None,None,None,meta["wave"],settings,capture,None,2,"main")

    def test_nonisolated_pair_cannot_substitute_for_isolated_drain(self):
        settings, _, _, _ = self.fixture(case.design.MODES[0])
        with self.assertRaises(ValueError):
            case.node_pairs(dict(settings,cml_output_pair=["inp","inn"]))


    def test_switch_apertures_and_witnesses_on_measured_hold(self):
        # Row provenance is checked against the original native phase and measurement files.
        default = (case.HERE.parent / (case.design.REAL_NAME + "_RESULTS")
                   / "collect_851236" / "study_report.json")
        report = Path(os.environ.get("PAM4_CONTROL_REPORT", default))
        self.assertEqual(case.digest(report), case.design.CONTROL_REPORT)
        entries = case.read(report)["cases"]
        for i in range(6):
            j = i
            directory = report.parent / f"case-{j}"
            phase = directory/"phase_receipt.json"
            measurements = directory/"measurements.json"
            self.assertEqual(case.digest(phase), entries[j]["phase_sha256"])
            self.assertEqual(case.digest(measurements), entries[j]["measurements_sha256"])
            self.assertEqual(case.read(phase)["measurements_sha256"],case.digest(measurements))
            _, meta = case.design.build(i)
            facts = dict(settings=meta["diagnostic"], wave=meta["wave"])
            rows = case.read(measurements)["rows"]
            self.assertEqual(len(rows), 12)
            # The prior unity endpoints must fail attenuated replay before the synthetic conversion.
            with self.assertRaises(ValueError):
                case.verify_sample_path(rows,facts)
            from test_compare_study import synthesize_unity_buffer
            synthesize_unity_buffer(rows, facts, 1./.7893458881845794)
            # This is
            # a reader replay, not new simulation evidence or a score transfer.
            case.verify_sample_path(rows, facts)
            for n,row in enumerate(rows):
                paths = (row["sample_path"]["master"], row["track_witness"]["after_standard"],
                         row["sample_path"]["low"], row["sample_path"]["main"])
                for path,ps in zip(paths,(38,41,55,65),strict=True):
                    self.assertAlmostEqual((path["time_s"]-n*meta["wave"]["period_s"])*1e12,ps,places=6)
                    gate = path["nodes"]["cml_input"]
                    hold = path["nodes"]["hold"]
                    self.assertAlmostEqual(gate["diff_V"],hold["diff_V"],places=6)
                    self.assertAlmostEqual(gate["cm_V"],hold["cm_V"],places=6)
                after = paths[1]
                with patch.dict(after,time_s=after["time_s"]+.125e-12):
                    with self.assertRaises(ValueError):
                        case.verify_sample_path([row], facts)
            with patch.dict(rows[0]["track_witness"]["after_standard"],time_s=0.):
                with self.assertRaises(ValueError):
                    case.verify_sample_path(rows, facts)

    def test_rejects_changed_track_assist_or_replica(self):
        for i in (0,1,4,5):
            spec = case.design.case_spec(i)
            case.verify_intervention(spec)
            for change in (dict(track_assist_ohm=9.),dict(cross_replica_units=0),
                           dict(study_mode="FOLLOW"),dict(primary_tg_parallel=2)):
                with self.assertRaises(ValueError):
                    case.verify_intervention(dict(spec,**change))

    def test_assist_clock_readout_and_scorer_agreement(self):
        _, meta = case.design.build(0)
        wave = meta["wave"]
        spec = meta["diagnostic"]["case"]
        host = case.HERE.parent / (case.design.REAL_NAME + "_RESULTS") / "collect_851236"
        cdir = Path(os.environ.get("PAM4_CONTROL_REPORT", host/"study_report.json")).parent/"case-0"
        measures = case.read(cdir/"measurements.json")
        phase = case.read(cdir/"phase_receipt.json")
        measures["assist_clock_train"] = synthetic_clock_train(wave)
        from test_compare_study import synthesize_unity_buffer
        synthesize_unity_buffer(measures["rows"], dict(settings=meta["diagnostic"], wave=wave), 1./.7893458881845794)
        for i, row in enumerate(measures["rows"]):
            synthetic_zero(row,meta)
            row["decision_witness"] = synthetic_decisions(wave,i,phase["scoring"]["raw_decisions"][i]["bits_msb_to_lsb"])
            row["assist_witness"] = synthetic_assist(wave, i, row["sampled_dac"],
                    phase["scoring"]["common_mode_records"][i], spec["buffer_differential_gain"])
        facts = dict(wave=wave, settings=meta["diagnostic"])
        case.verify_measurement_paths(measures, facts, phase)
        case.verify_raw_readback(measures["rows"],phase["scoring"]["raw_decisions"],wave)
        for key,ps in (("launch",440.5),("compare",453.5),("delayed_compare",457.5),("plus5",458.5),("delayed_plus5",462.5),("plus10",463.5),("read",497.5),("release",499.5),("next_compare",504.)):
            item = measures["rows"][0]["decision_witness"]["b1"][key]
            self.assertAlmostEqual(item["time_s"]*1e12,ps)
            with patch.dict(item["bracket_voltage_V"],trial1=[.4,.4]):
                with self.assertRaises(ValueError):
                    case.verify_measurement_paths(measures,facts,phase)
        clocks = measures["rows"][0]["decision_witness"]["b1"]["clock_crossings"]
        for key,ps in (("clk3_rise",324.5),("trial1_rise",440.5),("clk2_rise",396.),("clk3_fall",568.),("trial1_fall",499.5),("clk0_rise",504.)):
            self.assertAlmostEqual(clocks[key]["time_s"]*1e12,ps)
            with patch.dict(clocks[key],time_s=(ps+.25)*1e-12):
                with self.assertRaises(ValueError):
                    case.verify_measurement_paths(measures,facts,phase)
        badrow = measures["rows"][0]["assist_witness"]["early_mid"]
        self.assertIsNone(measures["rows"][0]["assist_witness"]["opens_mid"])
        with patch.dict(badrow["clock_V"], ti_assist=0):
            with self.assertRaises(ValueError):
                case.verify_measurement_paths(measures, facts, phase)
        rec = phase["scoring"]["common_mode_records"][0]
        with patch.dict(rec, readout_565_change_mV=rec["readout_565_change_mV"]+1.0):
            with self.assertRaises(ValueError):
                case.verify_measurement_paths(measures, facts, phase)
        peak = measures["assist_clock_train"]["rails"]["ti_assistb"]
        with patch.dict(peak, max_error_V=.1):
            with self.assertRaises(ValueError):
                case.verify_measurement_paths(measures, facts, phase)

    def test_zero_wrapper_replay_and_rejection(self):
        _, meta = case.design.build(0)
        wave = meta["wave"]
        gain = meta["diagnostic"]["case"]["buffer_differential_gain"]
        for i in (0,5,11):
            observed = synthetic_assist(wave,i,dict(diff_V=.02,cm_V=.5),
                         dict(active_last_read_change_mV=0, readout_565_change_mV=0),gain)
            for tag in ("slot_start","zero_2","zero_37","zero_38","zero_39","zero_40","zero_55","zero_65"):
                entry=observed[tag]
                x=entry["bracket_voltage"]
                for side,t in enumerate(entry["trace_bracket_s"]):
                    drain=[x[k][side] for k in case.PLATE_PAIRS["cml_output"]]
                    handoff=[x[k][side] for k in case.PLATE_PAIRS["handoff"]]
                    case.check_zero(drain,handoff,x,side,t,wave,gain)
                    for node in case.ZERO_NODES:
                        bad=deepcopy(x)
                        bad[node][side]+=.01
                        with self.assertRaises(ValueError):
                            case.check_zero(drain,handoff,bad,side,t,wave,gain)
                    with self.assertRaises(ValueError):
                        case.check_zero(drain,[v+.01 for v in handoff],x,side,t,wave,gain)

    def test_mask_and_unity_path_at_both_bracket_ends(self):
        _,meta=case.design.build(0)
        wave=meta["wave"]
        gain=meta["diagnostic"]["case"]["buffer_differential_gain"]
        p,n=.45+.05*gain,.45-.05*gain
        for side in (0,1):
            rails={"ti_zero":[0.,0.],"ti_history_p":[p,p],"ti_history_n":[n,n]}
            case.check_zero([.5,.4],[p,n],rails,side,38e-12,wave,gain)
            with self.assertRaises(ValueError):
                case.check_zero([.5,.4],[.45,.45],rails,side,38e-12,wave,gain)
            rails["ti_zero"][side]=.9
            with self.assertRaises(ValueError):
                case.check_zero([.5,.4],[.45,.45],rails,side,38e-12,wave,gain)
        train=synthetic_clock_train(wave)
        with patch.dict(train["rails"]["ti_zero"],measured_V=2e-6,max_error_V=2e-6):
            with self.assertRaises(ValueError):
                case.verify_clock_train(train,wave,case.design.MODES[0])

    def test_full_trace_clear_clock_damage(self):
        _,meta=case.design.build(0)
        wave=meta["wave"]
        train=synthetic_clock_train(wave)
        for node in case.CLEAR_NODES:
            peak=train["rails"][node]
            with patch.dict(peak,max_error_V=.05):
                with self.assertRaises(ValueError):
                    case.verify_clock_train(train,wave,case.design.MODES[0])
        samples={k:[v] for k,v in zip(case.CLEAR_NODES,case.clear_levels(5e-12,wave),strict=True)}
        case.check_overlap(samples,0,.9)
        for a,b in zip(case.CLEAR_NODES[:6:2],case.CLEAR_NODES[1:6:2],strict=True):
            with patch.dict(samples,{a:[.9],b:[0.]}):
                with self.assertRaisesRegex(ValueError,"overlap"):
                    case.check_overlap(samples,0,.9)

    def test_reference_rails(self):
        _,meta=case.design.build(0)
        wave=meta["wave"]
        rec=synthetic_clock_train(wave)
        for rail in ("rhi","rlo"):
            p=rec["rails"][rail]
            with patch.dict(p,measured_V=p["expected_V"]+1.e-4,max_error_V=abs(p["expected_V"]+1.e-4-p["expected_V"])):
                with self.assertRaises(ValueError):
                    case.verify_clock_train(rec,wave,case.design.MODES[0])
        data=synthetic_decisions(wave,0)
        for bit in range(7):
            row=data[f"b{bit}"]["read"]
            for rail in ("rhi","rlo"):
                for side in range(2):
                    bad=deepcopy(row["bracket_voltage_V"])
                    bad[rail][side]+=.0001
                    with self.assertRaises(ValueError):
                        case.decision_record(bit,row["time_s"],row["trace_bracket_s"],bad,wave)

    def test_gain_is_bound_to_the_intervention(self):
        for mode in case.design.MODES:
            settings, _, _, _ = self.fixture(mode)
            gain = settings["case"]["buffer_differential_gain"]
            self.assertEqual(gain,.7893458881845794)
            self.assertIsNone(settings["case"]["shunt_ohm"])
            self.assertEqual(settings["case"]["differential_scale"],.7893458881845794)
            self.assertTrue(case.buffer_matches((0.6, 0.4), (0.5 + gain*0.1, 0.5 - gain*0.1), gain))
            self.assertFalse(case.buffer_matches((0.6, 0.4), (0.6, 0.4),
                                                settings["case"]["differential_scale"]))

    def test_array_indices_and_native_control_boundaries(self):
        for idx in range(6):
            case.check_index(idx)
            spec = case.design.case_spec(idx)
            self.assertEqual(spec["control_case_index"], idx)
            self.assertEqual(spec["study_mode"], case.design.MODES[0])
            self.assertEqual(case.control_pin(spec),case.design.evidence()[str(idx)]["portable_sha256"])
            with self.assertRaises(ValueError):
                case.control_pin(dict(spec,control_case_index=idx+1))
        for idx in (-1,6,47,True):
            with self.assertRaises(ValueError):
                case.check_index(idx)


class RecoveryTests(unittest.TestCase):
    def test_recovery_requires_completed_solver_output_and_never_submits_or_starts_solver(self):
        import study_run
        root = Path(tempfile.gettempdir()).resolve() / ("cml-switch-recovery-" + uuid4().hex)
        root.mkdir()
        self.addCleanup(shutil.rmtree, root)
        approval = root/"approval.json"
        approval.write_bytes(b"{}")
        ticket = dict(approval_sha256=case.digest(approval))
        with (patch.object(study_run,"verify_approval",return_value={}),
              patch.object(study_run.queue,"checked_receipt",return_value=ticket),
              patch.object(case,"execute") as spawn):
            with self.assertRaisesRegex(ValueError,"No existing solver results"):
                study_run.run(root,5,recover=True)
            spawn.assert_not_called()
        self.assertFalse((root/"case-5").exists())


class SolverBudgetTest(unittest.TestCase):
    def test_native_execute_passes_9000_seconds_to_solver(self):
        root = Path(tempfile.gettempdir()).resolve() / ("cml-switch-solver-" + uuid4().hex)
        root.mkdir()
        self.addCleanup(shutil.rmtree, root)
        for name in ("approval.json", "submission.json", "manifest.txt"):
            (root/name).write_bytes(b"{}")
        source = case.parent.stack()[3]
        original = source.base.run.__globals__["original"]
        token = source.base.review.gm_center64.BASE.MODEL_TOKEN.encode("ascii")
        meta = dict(portable_sha256="0"*64, diagnostic={}, wave={})
        resource = SimpleNamespace(RUSAGE_CHILDREN=1, getrusage=lambda key:SimpleNamespace(ru_maxrss=1))
        solver = Mock(side_effect=subprocess.TimeoutExpired(["offline"],9000))

        def write_new(path, obj):
            with path.open("xb") as buffer:
                buffer.write(json.dumps(obj, allow_nan=False).encode())

        with (patch.object(case, "MANIFEST", root/"manifest.txt"),
              patch.object(case, "save", side_effect=write_new),
              patch.dict(source.common.run_classic.__globals__, {"write_new":write_new}),
              patch.object(case, "bound_input", return_value=(b"fixture:"+token,meta)),
              patch.object(original.model_preflight,"verify_private_kit",return_value={"model_root":"fixture-dir"}),
              patch.object(source.common, "environment", return_value=("offline",{})),
              patch.dict(sys.modules, {"resource":resource}),
              patch.dict(os.environ, {"SLURM_JOB_ID":"1000","PAM4_PDK_ROOT":str(root)}),
              patch.object(subprocess, "run", solver)):
            with self.assertRaisesRegex(ValueError, "Solver failed"):
                case.execute(root,5,"1000",{"job_id":"999"},{"portable_sha256":{"5":"0"*64}})
        self.assertEqual(solver.call_count, 1)
        self.assertEqual(solver.call_args.kwargs["timeout"], 9000)
        status = case.read(root/"case-5"/"run_status.json")
        self.assertTrue(status["timeout"])
        self.assertEqual(status["exit_code"],124)
        self.assertEqual(status["input_deck_sha256_before"], status["input_deck_sha256_after"])

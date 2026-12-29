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
            point = dict(zip(case.CLOCK_NODES,case.expected_clocks(t,wave,"SCALE_EARLY_OFF"),strict=True))
            for plate,(p,n) in case.PLATE_PAIRS.items():
                offset = (0 if plate=="secondary_main" else .01)
                span = .022 if plate=="cml_output" else .022*gain if plate=="handoff" else diff
                point[p],point[n] = cm+offset+span/2, cm+offset-span/2
            for node,v in point.items():
                nodes.setdefault(node,[]).append(v)
        result[name] = case.witness_record(at,bracket,nodes,wave,conversion,"SCALE_EARLY_OFF")
    return result


def synthetic_clock_train(wave):
    from math import ceil
    n = ceil(wave["stop_s"]/wave["strobe_s"])
    times = [min(i*wave["strobe_s"],wave["stop_s"]) for i in range(n+1)]
    columns = zip(*(case.expected_clocks(t,wave,"SCALE_EARLY_OFF") for t in times))
    return case.clock_train(times, dict(zip(case.CLOCK_NODES,columns,strict=True)), wave, "SCALE_EARLY_OFF")


class DifferentialTransferTest(unittest.TestCase):
    def fixture(self, mode):
        index = next(i for i in range(24) if case.design.case_spec(i)["study_mode"] == mode)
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
            hp_out = 0.47 + gain*0.05
            hn_out = 0.47 - gain*0.05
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
        for mode in ("SCALE_EARLY_OFF",):
            with self.subTest(mode=mode):
                settings,wave,values,row = self.fixture(mode)
                scorer = SimpleNamespace(validate_trace_arrays=lambda *args: values["time"])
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

    def test_nonisolated_pair_cannot_substitute_for_isolated_drain(self):
        settings, _, _, _ = self.fixture("SCALE_EARLY_OFF")
        with self.assertRaises(ValueError):
            case.node_pairs(dict(settings,cml_output_pair=["inp","inn"]))


    def test_measured_scale_apertures_and_witnesses_replay_unchanged(self):
        # Row provenance is checked against the original native phase and measurement files.
        default = (case.HERE.parent / (case.design.MAIN_NAME + "_RESULTS")
                   / "collect_834305" / "study_report.json")
        report = Path(os.environ.get("PAM4_CONTROL_REPORT", default))
        self.assertEqual(case.digest(report), case.design.CONTROL_REPORT)
        entries = case.read(report)["cases"]
        for i in (0,1,2,21,22,23):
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
            case.verify_sample_path(rows, facts)

    def test_assist_clock_readout_and_scorer_agreement(self):
        _, meta = case.design.build(0)
        wave = meta["wave"]
        spec = meta["diagnostic"]["case"]
        host = case.HERE.parent / (case.design.MAIN_NAME + "_RESULTS") / "collect_834305"
        cdir = Path(os.environ.get("PAM4_CONTROL_REPORT", host/"study_report.json")).parent/"case-0"
        measures = case.read(cdir/"measurements.json")
        phase = case.read(cdir/"phase_receipt.json")
        measures["assist_clock_train"] = synthetic_clock_train(wave)
        for i, row in enumerate(measures["rows"]):
            row["assist_witness"] = synthetic_assist(wave, i, row["sampled_dac"],
                    phase["scoring"]["common_mode_records"][i], spec["buffer_differential_gain"])
        facts = dict(wave=wave, settings=meta["diagnostic"])
        case.verify_measurement_paths(measures, facts, phase)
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

    def test_gain_is_bound_to_the_intervention(self):
        for mode in ("SCALE_EARLY_OFF",):
            settings, _, _, _ = self.fixture(mode)
            gain = settings["case"]["buffer_differential_gain"]
            self.assertEqual(gain, settings["case"]["differential_scale"])
            self.assertTrue(case.buffer_matches((0.6, 0.4), (0.5 + gain*0.1, 0.5 - gain*0.1), gain))
            self.assertFalse(case.buffer_matches((0.6, 0.4), (0.6, 0.4),
                                                settings["case"]["differential_scale"]))

    def test_array_indices_and_native_control_boundaries(self):
        for idx in (0,1,2,21,22,23):
            case.check_index(idx)
            spec = case.design.case_spec(idx)
            self.assertEqual(spec["control_case_index"], idx)
        for idx in (-1,24,47,True):
            with self.assertRaises(ValueError):
                case.check_index(idx)


class RecoveryTests(unittest.TestCase):
    def test_recovery_requires_completed_solver_output_and_never_submits_or_starts_solver(self):
        import study_run
        root = Path(tempfile.gettempdir()).resolve() / ("scale-early-off-recovery-" + uuid4().hex)
        root.mkdir()
        self.addCleanup(shutil.rmtree, root)
        approval = root/"approval.json"
        approval.write_bytes(b"{}")
        ticket = dict(approval_sha256=case.digest(approval))
        with (patch.object(study_run,"verify_approval",return_value={}),
              patch.object(study_run.queue,"checked_receipt",return_value=ticket),
              patch.object(case,"execute") as spawn):
            with self.assertRaisesRegex(ValueError,"No existing solver results"):
                study_run.run(root,23,recover=True)
            spawn.assert_not_called()
        self.assertFalse((root/"case-23").exists())


class SolverBudgetTest(unittest.TestCase):
    def test_native_execute_passes_9000_seconds_to_solver(self):
        root = Path(tempfile.gettempdir()).resolve() / ("scale-early-off-solver-" + uuid4().hex)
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
                case.execute(root,23,"1000",{"job_id":"999"},{"portable_sha256":{"23":"0"*64}})
        self.assertEqual(solver.call_count, 1)
        self.assertEqual(solver.call_args.kwargs["timeout"], 9000)
        status = case.read(root/"case-23"/"run_status.json")
        self.assertTrue(status["timeout"])
        self.assertEqual(status["exit_code"],124)
        self.assertEqual(status["input_deck_sha256_before"], status["input_deck_sha256_after"])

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


class TrackWitnessTest(unittest.TestCase):
    def fixture(self, mode):
        index = next(i for i in range(72) if case.design.case_spec(i)["study_mode"] == mode)
        _, meta = case.design.build(index)
        settings, wave = meta["diagnostic"], meta["wave"]
        slot = settings["freeze_slots"][0]
        points = case.design.command_points(settings["freeze_slots"], mode)
        target = slot["target_diff_V"]
        witnesses = case.witness_times(settings, 0)
        times = sorted({t+offset*1e-12 for t in [*witnesses.values(), slot["master_s"], slot["low_s"], slot["main_s"]]
                        for offset in (-0.10, 0.10)})
        values = {"time": times}
        pairs = case.node_pairs(settings)
        for t in times:
            alpha, command = [case.point_value(p, t) for p in points]
            hp, hn = 0.57, 0.44
            correction = alpha * (command-(hp-hn)) / 2
            values_by_node = dict(zip(case.design.CONTROL_NODES, (alpha, command)))
            by_pair = dict(hold=(hp,hn), cml_input=(hp+correction,hn-correction),
                           cml_output=(0.52,0.42), handoff=(0.52,0.42),
                           secondary_low=(0.51,0.43), secondary_main=(0.50,0.46))
            for role, pair in pairs.items():
                values_by_node.update(zip(pair, by_pair[role]))
            for key, value in values_by_node.items():
                values.setdefault(key, []).append(value)
        row = dict(conversion=0, target_diff_V=target, measured_edges_s=[slot[k] for k in ("master_s", "low_s", "main_s")])
        return settings, wave, values, row

    def test_full_bracket_timing_polarity_and_output_readback(self):
        for mode in ("EARLY", "ISO", "EARLY_ISO"):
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
                self.assertEqual(mid["fixture_bracket"][case.design.CONTROL_NODES[0]], [int(mode != "ISO")]*2)
                self.assertIs(mid["unity_readback"], True)
                for corrupt in ("physical_drain", "common_mode", "blend", "time", "omitted"):
                    with self.subTest(corrupt=corrupt):
                        bad = deepcopy(row)
                        m = bad["track_witness"]["between_starts"]
                        if corrupt == "physical_drain":
                            m["nodes"]["cml_output"]["bracket_voltage"]["positive_V"][1] += 0.01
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
        settings, _, _, _ = self.fixture("ISO")
        with self.assertRaises(ValueError):
            case.node_pairs(dict(settings,cml_output_pair=["inp","inn"]))


class SolverBudgetTest(unittest.TestCase):
    def test_native_execute_passes_9000_seconds_to_solver(self):
        root = Path(tempfile.gettempdir()).resolve() / ("track-solver-" + uuid4().hex)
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
                case.execute(root,0,"1000",{"job_id":"999"},{"portable_sha256":{"0":"0"*64}})
        self.assertEqual(solver.call_count, 1)
        self.assertEqual(solver.call_args.kwargs["timeout"], 9000)
        status = case.read(root/"case-0"/"run_status.json")
        self.assertTrue(status["timeout"])
        self.assertEqual(status["exit_code"],124)
        self.assertEqual(status["input_deck_sha256_before"], status["input_deck_sha256_after"])

"""Validate comparisons using measured 793925 controls and synthetic trial readbacks."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import acquisition_design as design
import compare_acquisition as compare


def controls_path():
    name = "primary_report.json"
    paths = [compare.HERE.parent/"PAM4_TI112_PRIMARY_TRACK_TT_20261128_RESULTS"/name,
             Path.home()/"ecen720_28nm"/"runs"/"pam4_ti112_primary_track_tt_20261128.HvAN2S"/name]
    if os.environ.get("PAM4_PRIMARY_CONTROL_REPORT"):
        return Path(os.environ["PAM4_PRIMARY_CONTROL_REPORT"])
    return next((p for p in paths if p.is_file()), paths[-1])


def synthetic_command(row, shift, slew):
    nominal = row["intended_edges_s"][0]
    cmd = nominal + shift*1e-12
    mid = row["measured_edges_s"][0] + shift*1e-12
    high, low = mid - .4*slew*1e-12, mid + .4*slew*1e-12
    width = (low-high)*1e12
    row["primary_command"] = dict(
        nominal_master_s=nominal, commanded_master_s=cmd, measured_master_s=mid, expected_90_10_ps=.8*slew,
        measured_minus_command_ps=(mid-cmd)*1e12, measured_minus_nominal_ps=(mid-nominal)*1e12,
        measured_90_10_ps=width, measured_minus_expected_90_10_ps=width - .8*slew,
        strobe_s=row["primary_track_window"]["strobe_s"],
        falling_crossings={k: dict(time_s=t, trace_bracket_s=[t-.125e-12,t+.125e-12])
                           for k,t in zip(("90pct","50pct","10pct"),(high,mid,low))})
    row["measured_edges_s"][0] = mid
    row["edge_error_ps"][0] = (mid-nominal)*1e12
    row["edges_pass"] = all(abs(t) <= .5 for t in row["edge_error_ps"])
    w = row["primary_track_window"]
    w["measured_edge_s"] = mid
    for sample in w["samples"]:
        t = mid+sample["offset_ps"]*1e-12
        sample.update(time_s=t, trace_bracket_s=[t-.125e-12,t+.125e-12])


class MeasuredControlComparisons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.control = controls_path()
        raw = cls.control.read_bytes()
        if sha256(raw).hexdigest() != compare.CONTROL:
            raise AssertionError("Physical 793925 control archive checksum differs")
        cls.original = json.loads(raw)["cases"]
        folder = Path(tempfile.gettempdir()).resolve()/("ti112-compare-"+uuid4().hex)
        folder.mkdir()
        cls.addClassCleanup(shutil.rmtree, folder)
        cls.report_path = folder/"trial.json"
        stage = "A" if design.TIMINGS[0][0] else "B"
        cls.stage = stage
        auth = dict(stage=stage, schema="test_acquisition_"+stage, controls={}, portable_sha256={},
                    control_array="793925", control_report_sha256=compare.CONTROL)
        cases, groups = [], {}
        for i in design.case_ids():
            spec = design.case_spec(i)
            j = spec["control_case_index"]
            ref = cls.original[j]
            shift, slew = spec["primary_phase_shift_ps"], spec["primary_turnoff_slew_ps"]
            diagnostic = spec["timing_sensitivity_only"]
            pin = {k:spec[k] for k in ("control_case_index","control_local_index","control_global_index",
                   "control_hardware_group","control_stage","stimulus","primary_phase_shift_ps",
                   "primary_turnoff_slew_ps","timing_sensitivity_only")}
            pin.update(control_sha256=ref["portable_sha256"], control_phase_sha256=ref["phase_sha256"],
                       control_measurements_sha256=ref["measurements_sha256"])
            auth["controls"][str(i)] = pin
            auth["portable_sha256"][str(i)] = sha256(f"synthetic-{stage}-{i}".encode()).hexdigest()
            c = deepcopy(ref)
            c.update(design=spec, experiment_stage=stage, case_index=i, local_index=i, control_stage="A",
                     control_local_index=j, control_global_index=j, control_sha256=ref["portable_sha256"],
                     array_id="888888", portable_sha256=auth["portable_sha256"][str(i)],
                     timing_sensitivity_only=diagnostic, timing_eligible=not diagnostic)
            for row in c["rows"]:
                synthetic_command(row, shift, slew)
            c["command_clock_train"] = deepcopy(ref["clock_train"])
            if shift:
                c["clock_train"].update(peak_edge_error_ps=abs(shift), actual_clock_train_pass=not diagnostic)
            c["checks"]["edges_pass"] = all(row["edges_pass"] for row in c["rows"])
            c["checks"]["primary_clock_train"] = c["clock_train"]["actual_clock_train_pass"]
            c["stage_case_pass"] = all(c["checks"].values())
            cases.append(c)
            group = groups.setdefault(spec["hardware_group"], dict(
                hardware_group=spec["hardware_group"], stage="A", histories={}, complete=True, stage_group_pass=True,
                timing_eligible=not diagnostic, timing_sensitivity_only=diagnostic))
            group["histories"][spec["stimulus"]] = i
            group["stage_group_pass"] &= c["stage_case_pass"]
        sealed_auth = compare.HERE/"AUTHORIZATION.json"
        if sealed_auth.is_file():
            actual = json.loads(sealed_auth.read_bytes())
            if actual["controls"] != auth["controls"] or actual["stage"] != stage:
                raise AssertionError("Sealed acquisition controls differ from native 793925 history and hardware")
            auth = actual
            for c in cases:
                c["portable_sha256"] = auth["portable_sha256"][str(c["case_index"])]
        auth_raw = json.dumps(auth).encode()
        (folder/"AUTHORIZATION.json").write_bytes(auth_raw)
        manifest = (sha256(auth_raw).hexdigest()+"  AUTHORIZATION.json\n").encode()
        (folder/"SHA256SUMS.txt").write_bytes(manifest)
        winners = [k for k,g in groups.items() if g["timing_eligible"] and g["stage_group_pass"]]
        cls.report = dict(schema=auth["schema"], stage="A", experiment_stage=stage, status="complete",
                          planned_cases=72, completed_cases=72, accepted_arrays={"A":"888888"}, cases=cases,
                          hardware_groups=list(groups.values()), passing_hardware_groups=winners,
                          stage_frontend_pass=bool(winners), full_112gs_adc_pass=None,
                          authorization_sha256=sha256(auth_raw).hexdigest(), manifest_sha256=sha256(manifest).hexdigest())
        cls.report_path.write_text(json.dumps(cls.report), encoding="utf-8")
        cls.package = folder

    def test_compare_all_physical_control_slots_with_synthetic_trials(self):
        with patch.object(compare, "HERE", self.package):
            result = compare.run(self.report_path, self.control)
        self.assertEqual((result["paired_cases"],result["paired_slots"],result["distinct_controls"]), (72,864,24))
        self.assertEqual(len(result["groups"]),24)
        self.assertEqual(sum(g["timing_eligible"] for g in result["groups"]), 8 if self.stage=="A" else 24)
        self.assertIs(result["stage_frontend_pass"],False)
        self.assertIsNone(result["full_112gs_adc_pass"])
        slot = result["cases"][0]["slots"][0]
        samples = slot["measured_edge_window"]
        self.assertEqual(tuple(x["offset_ps"] for x in samples),compare.OFFSETS)
        self.assertEqual(samples[0]["hold_target_lsb"]["change"],0)
        self.assertEqual(slot["readings"]["handoff_at_low"]["cm_error_mV"]["change"],0)
        if self.stage=="A":
            self.assertFalse(result["cases"][0]["clock_train"]["actual_clock_train_pass"])
            self.assertTrue(result["cases"][0]["command_clock_train"]["actual_clock_train_pass"])

    def test_signed_deltas_and_unknown_formal_edge(self):
        trial = deepcopy(self.report["cases"][0])
        control = self.original[trial["design"]["control_case_index"]]
        row = trial["rows"][0]
        row["handoff_at_low"]["target_error_lsb"] -= 1.25
        shift = trial["design"]["primary_phase_shift_ps"]
        slew = trial["design"]["primary_turnoff_slew_ps"]
        if shift:
            row["measured_edges_s"][0] = None
            row["primary_track_window"]["measured_edge_s"] = None
            for sample in row["primary_track_window"]["samples"]:
                sample.update(dict.fromkeys((*compare.WINDOW_FIELDS, "time_s", "trace_bracket_s")))
        out = compare.slots(trial, control, shift, slew)
        self.assertAlmostEqual(out[0]["readings"]["handoff_at_low"]["target_error_lsb"]["change"],-1.25)
        if shift:
            self.assertIsNone(out[0]["measured_edge_window"][0]["hold_target_lsb"]["change"])
            self.assertIsNotNone(out[0]["primary_command"]["measured_master_s"])

    def test_clock_window_offset_bracket_residual_and_command_mismatch_fail(self):
        trial = self.report["cases"][0]
        control = self.original[trial["design"]["control_case_index"]]
        shift, slew = trial["design"]["primary_phase_shift_ps"], trial["design"]["primary_turnoff_slew_ps"]
        for issue in ("offset", "bracket", "residual", "nominal", "command", "slew", "conversion", "target"):
            altered = deepcopy(trial)
            row = altered["rows"][0]
            sample = row["primary_track_window"]["samples"][0]
            if issue == "offset": sample["offset_ps"] = 1
            elif issue == "bracket": sample["trace_bracket_s"] = [0,0]
            elif issue == "residual": sample["hold_minus_bus_lsb"] += 1
            elif issue == "nominal": row["intended_edges_s"][0] += 1e-12
            elif issue == "command": row["primary_command"]["measured_minus_command_ps"] += 1
            elif issue == "slew": row["primary_command"]["measured_90_10_ps"] += .1
            elif issue == "conversion": row["conversion"] = 1
            else: row["target_code"] += 1
            with self.subTest(issue=issue), self.assertRaises(ValueError):
                compare.slots(altered, control, shift, slew)

    def test_reject_gate_and_pair_errors(self):
        c = self.report["cases"][0]
        for key,value in (("stage_case_pass",not c["stage_case_pass"]),
                          ("checks",dict(c["checks"],primary_clock_train=not c["checks"]["primary_clock_train"]))):
            with self.subTest(key=key), self.assertRaises(ValueError):
                compare.original_gate(dict(c,**{key:value}))
        wrong = dict(self.report, cases=[dict(c,control_global_index=71), *self.report["cases"][1:]])
        override = json.dumps(wrong).encode()
        original = Path.read_bytes
        def read_bytes(path):
            return override if path == self.report_path else original(path)
        with patch.object(compare,"HERE",self.package), patch.object(Path,"read_bytes",read_bytes), self.assertRaises(ValueError):
            compare.run(self.report_path,self.control)


if __name__ == "__main__":
    unittest.main()

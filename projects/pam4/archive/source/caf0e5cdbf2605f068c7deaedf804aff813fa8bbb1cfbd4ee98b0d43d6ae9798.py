"""Whole-array regressions for ideal interventions, signed comparisons and admission checks."""
from copy import deepcopy
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import compare_iso as cmp


CM = 0.756855
HISTORIES = ("plateau", "alternate", "multilevel")


def pin(text):
    return sha256(text.encode()).hexdigest()


def dump(files, path, obj):
    data = json.dumps(obj, allow_nan=False).encode()
    files[path] = data
    return sha256(data).hexdigest()


def reading(target, err, cm):
    return dict(diff_V=target + err * cmp.VLSB, target_error_lsb=err,
                cm_V=cm, cm_error_mV=(cm - CM) * 1000)


def native_fixture():
    cases = []
    for group, (res, cells, cap, tau) in enumerate(product((125, 250), (4, 6), (2.5, 5), (4, 8, 16))):
        for history in HISTORIES:
            index = len(cases)
            spec = dict(index=index, stage="A", group_index=group, parent_case_index=index,
                        x4_control_case_index=index, diagnostic_only=False, stimulus=history, source_ohm=1,
                        hold_fF=cap, load_per_cell_ohm=1100, degeneration_ohm=res, parallel_cells=cells,
                        primary_tg_parallel=3, bypass_tau_ps=tau, bypass_fF=1000 * tau / res,
                        hardware_group=f"D{res}-X{cells}-C{cap}-T{tau}")
            rows, codes = [], []
            for i in range(12):
                target_code = 1 if i == 9 else 9 + i
                target = (target_code - 63.5) * cmp.VLSB
                edges = [(i * 20 + t) * 1e-12 for t in (3, 5, 7)]
                row = dict(conversion=i, target_code=target_code, target_diff_V=target,
                           intended_edges_s=edges, measured_edges_s=edges[:],
                           source_at_master=reading(target, 0, CM))
                for edge in ("master", *cmp.EDGES):
                    row["primary_hold_at_" + edge] = reading(target, 2, 0.800)
                for edge in cmp.EDGES:
                    error = -5 if history == "alternate" and i == 9 else -3
                    row["handoff_at_" + edge] = reading(target, error, CM + 0.002)
                rows.append(row)
                codes.append(dict(conversion=i, expected_code=target_code, comparator_code=None,
                                  registered_565_code=target_code, comparator_registered_agreement=False))
            case = dict(case_index=index, local_index=index, stage="A", array_id="794080",
                        job_id=str(810000 + index), state="measured", design=spec, rows=rows, codes=codes,
                        checks={k: k not in ("handoff_diff_pass", "original_slice_code_gates") for k in cmp.GATES},
                        stage_case_pass=False, slice_gate={"passed": False}, slice_counts={"conversions": 12})
            case.update({k: pin(f"{index}-{k}") for k in cmp.SHA_FIELDS})
            cases.append(case)
    return dict(status="complete", accepted_arrays={"A": "794080"}, cases=cases)


def make_trial(control, i, mode, input_hash, spec=None):
    c = deepcopy(control)
    ci, old = c["case_index"], c["design"]
    setpoint = {"follow": None, "nominal": CM, "high": 0.815}[mode]
    if spec is None:
        spec = dict(old, index=i, hardware_group=old["hardware_group"] + "-" + mode,
                    control_case_index=ci, control_global_index=ci, control_local_index=ci, control_stage="A",
                    control_hardware_group=old["hardware_group"], diagnostic_only=True, isolation_mode=mode,
                    cml_input_cm_V=setpoint)
    c.update(design=spec, local_index=i, case_index=i, job_id=str(820001 + i),
             array_id="820000", control_stage="A", control_local_index=ci, control_global_index=ci,
             portable_sha256=input_hash, control_sha256=control["portable_sha256"])
    for row in c["rows"]:
        target = row["target_diff_V"]
        row["cml_input_law_at_edge"] = {}
        for edge in ("master", *cmp.EDGES):
            hold = row["primary_hold_at_" + edge]
            if hold is None:
                row["cml_input_at_" + edge] = row["cml_input_law_at_edge"][edge] = None
            else:
                gate_cm = hold["cm_V"] if mode == "follow" else setpoint
                row["cml_input_at_" + edge] = reading(target, hold["target_error_lsb"], gate_cm)
                row["cml_input_law_at_edge"][edge] = True
        for edge in cmp.EDGES:
            error = {"follow": -2, "nominal": 0.5, "high": 1.75}[mode]
            row["handoff_at_" + edge] = reading(target, error, CM + 0.001)
    return c


def hardware_groups(cases):
    groups = {}
    for c in cases:
        d = c["design"]
        h = groups.setdefault(d["hardware_group"], dict(stage="A", hardware_group=d["hardware_group"],
                              complete=True, stage_group_pass=True, histories={}))
        h["stage_group_pass"] &= c["stage_case_pass"]
        h["histories"][d["stimulus"]] = c["case_index"]
    return list(groups.values())


def test_report(cases, schema, auth_sha, manifest_sha):
    groups = hardware_groups(cases)
    return dict(schema=schema, stage="A", status="complete", accepted_arrays={"A": "820000"},
                completed_cases=72, planned_cases=72, hardware_groups=groups, passing_hardware_groups=[],
                diagnostic_groups_meeting_original_gates=[g["hardware_group"] for g in groups if g["stage_group_pass"]],
                stage_frontend_pass=None, full_112gs_adc_pass=None, cases=cases, approval_sha256=pin("approval"),
                authorization_sha256=auth_sha, manifest_sha256=manifest_sha)


class ComparisonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path("_synthetic_isolation_fixture")
        cls.files = {}
        native = native_fixture()
        cls.ctrl = cls.root / "rc.json"
        cls.control_sha = dump(cls.files, cls.ctrl, native)
        cls.report_path = cls.root / "iso.json"
        manifest = cls.root / "SHA256SUMS.txt"
        cls.files[manifest] = b"synthetic-seal"
        auth = dict(schema="synthetic", control_report_sha256=cls.control_sha, control_array="794080",
                    full_secondary_loading=True, portable_sha256={}, controls={})
        cases = []
        for c in native["cases"]:
            if c["design"]["bypass_tau_ps"] != 4:
                continue
            for mode in cmp.MODES:
                i = len(cases)
                input_hash = pin(f"trial-{i}")
                auth["controls"][str(i)] = dict(control_case_index=c["case_index"],
                                                control_sha256=c["portable_sha256"], isolation_mode=mode)
                auth["portable_sha256"][str(i)] = input_hash
                trial = make_trial(c, i, mode, input_hash)
                if mode == "nominal":
                    trial["checks"] = dict.fromkeys(cmp.GATES, True)
                    trial["stage_case_pass"] = trial["slice_gate"]["passed"] = True
                    for code in trial["codes"]:
                        code["comparator_code"] = code["expected_code"]
                        code["comparator_registered_agreement"] = True
                cases.append(trial)
        auth_sha = dump(cls.files, cls.root / "AUTHORIZATION.json", auth)
        cls.template = test_report(cases, auth["schema"], auth_sha, sha256(cls.files[manifest]).hexdigest())

    def analyze(self, report):
        dump(self.files, self.report_path, report)
        with patch.object(cmp, "HERE", self.root), patch.object(cmp, "CONTROL_SHA", self.control_sha), \
                patch.object(Path, "read_bytes", lambda path: self.files[path]):
            return cmp.run(self.report_path, self.ctrl)

    def test_all_seventy_two_trials_and_dependency_contrasts(self):
        result = self.analyze(self.template)
        self.assertEqual((result["matched_sets"], result["distinct_controls"], result["four_arm_slots"],
                          result["trial_to_native_slot_comparisons"]), (24, 24, 288, 864))
        self.assertEqual((result["tested_hardware_families"], result["tested_ideal_configurations"]), (8, 24))
        self.assertEqual(result["ideal_law_observations_by_mode"], dict.fromkeys(cmp.MODES, 864))
        self.assertTrue(result["complete_ideal_law_coverage"])
        low = result["cases"][0]["slots"][9]["apertures"]["low"]
        self.assertEqual(low["handoff_error_lsb"]["follow_minus_native"], 1)
        self.assertEqual(low["handoff_abs_error_lsb"]["nominal_minus_follow"], -1.5)
        self.assertEqual(low["handoff_minus_hold_lsb"]["high"], -0.25)
        self.assertEqual(low["handoff_error_lsb"]["high_minus_nominal"], 1.25)
        self.assertAlmostEqual(low["cml_input_cm_V"]["high_minus_nominal"], 0.815 - CM)
        group = result["groups"][0]
        self.assertEqual(group["plateau_c9_minus_alternate_c9"]["low"]["handoff_error_lsb"]["native"], 2)
        worst = group["worst"]["handoff_error_lsb"]["peaks"]["native"]
        self.assertEqual((worst["signed"], worst["history"], worst["conversion"]), (-5, "alternate", 9))
        self.assertTrue(group["observed_original_group_gates"]["nominal"])
        self.assertIsNone(result["stage_frontend_pass"])
        self.assertIsNone(result["full_112gs_adc_pass"])

    def test_missing_observations_preserve_other_arms_and_unknown_comparator_codes(self):
        report = deepcopy(self.template)
        row = report["cases"][0]["rows"][0]
        row["handoff_at_main"] = None
        row["cml_input_at_main"] = row["cml_input_law_at_edge"]["main"] = None
        result = self.analyze(report)
        slot = result["cases"][0]["slots"][0]
        peak = result["groups"][0]["worst"]["handoff_error_lsb"]["peaks"]
        self.assertIsNone(peak["follow"])
        self.assertIsNotNone(peak["native"])
        metric = slot["apertures"]["main"]["handoff_error_lsb"]
        self.assertIsNone(metric["nominal_minus_follow"])
        self.assertEqual(metric["high_minus_nominal"], 1.25)
        self.assertIsNone(slot["codes"]["native"]["comparator_code"])
        self.assertIsNone(slot["apertures"]["main"]["cml_input_law_observed"]["follow"])
        self.assertEqual(result["ideal_law_observations_by_mode"]["follow"], 863)
        self.assertFalse(result["complete_ideal_law_coverage"])

    def test_rejects_unbound_receipts_design_gates_targets_and_ideal_sources(self):
        def bad_gate(c):
            gate = c["rows"][0]["cml_input_at_low"]
            gate["cm_V"] += 1.1e-6
            gate["cm_error_mV"] += 0.0011

        def bad_diff(c):
            gate = c["rows"][0]["cml_input_at_low"]
            gate["diff_V"] -= 1.1e-6
            gate["target_error_lsb"] -= 1.1e-6 / cmp.VLSB

        cases = [
            lambda r: r.update(authorization_sha256=pin("stale")),
            lambda r: r.update(manifest_sha256=pin("wrong")),
            lambda r: r.update(stage_frontend_pass=True),
            lambda r: r.update(full_112gs_adc_pass=False),
            lambda r: r["cases"][0].update(array_id="794080"),
            lambda r: r["cases"][0].update(portable_sha256=pin("another deck")),
            lambda r: r["cases"][0].update(control_sha256=pin("another control")),
            lambda r: r["cases"][0]["design"].update(control_local_index=40),
            lambda r: r["cases"][0]["design"].update(degeneration_ohm=140),
            lambda r: r["cases"][0]["design"].update(stimulus="borrowed"),
            lambda r: r["cases"][0]["design"].update(isolation_mode="high"),
            lambda r: r["cases"][1]["design"].update(cml_input_cm_V=0.8),
            lambda r: r["cases"][0]["rows"][0].update(target_code=99),
            lambda r: r["cases"][0]["rows"][0].update(intended_edges_s=[1, 2, 3]),
            lambda r: r["cases"][0].update(stage_case_pass=True),
            lambda r: r["cases"][0]["rows"][0]["cml_input_law_at_edge"].update(low=None),
            lambda r: bad_gate(r["cases"][1]), lambda r: bad_diff(r["cases"][0]),
            lambda r: r["hardware_groups"][0]["histories"].update(plateau=66),
            lambda r: r["cases"].pop(), lambda r: r["cases"][0].update(case_index=1),
        ]
        for i, mutate in enumerate(cases):
            with self.subTest(i=i):
                report = deepcopy(self.template)
                mutate(report)
                with self.assertRaises(ValueError):
                    self.analyze(report)

    def test_actual_native_report_and_sealed_trial_specs_when_available(self):
        old_path = cmp.HERE.parent / "PAM4_TI112_RC_DEGEN_TT_20261128_RESULTS" / "rc_report.json"
        auth_path, manifest = cmp.HERE / "AUTHORIZATION.json", cmp.HERE / "SHA256SUMS.txt"
        if not all(p.is_file() for p in (old_path, auth_path, manifest)):
            self.skipTest("Installed physical report and sealed isolation package required")
        from iso_design import case_spec

        auth = json.loads(auth_path.read_bytes())
        old = {c["case_index"]: c for c in json.loads(old_path.read_bytes())["cases"]}
        cases = []
        for i in range(72):
            spec = case_spec(i)
            base = old[spec["control_case_index"]]
            cases.append(make_trial(base, i, spec["isolation_mode"], auth["portable_sha256"][str(i)], spec))
        report = test_report(cases, auth["schema"], sha256(auth_path.read_bytes()).hexdigest(),
                             sha256(manifest.read_bytes()).hexdigest())
        data = json.dumps(report, allow_nan=False).encode()
        read = Path.read_bytes
        with patch.object(Path, "read_bytes", lambda path: data if path == self.report_path else read(path)):
            result = cmp.run(self.report_path, old_path)
        self.assertEqual(result["distinct_controls"], 24)
        self.assertTrue(result["complete_ideal_law_coverage"])
        self.assertIsNone(result["stage_frontend_pass"])


if __name__ == "__main__":
    unittest.main()

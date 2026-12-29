"""Exercise native report joins and missing apertures without running a solver."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import tempfile
from uuid import uuid4
import unittest
from unittest.mock import patch

import compare_study as compare
import study_design as design


# The aperture voltages and slot-zero times below are from 794080, case 0, conversion 0.
HOLD = ((0.0003938742403120088, 0.7545651600650939), (0.0004306854729769771, 0.8211581647442365),
        (0.00043513055721144944, 0.8224894797044556))
HANDOFF = ((0.0006403408142438005, 0.7537831479368355), (0.0006066720806957582, 0.7545171189073576))
TARGETS = (64, 0, 127, 31, 96, 63, 65, 85, 42, 1, 126, 64)
LSB = 0.00078125
VCM = 0.756855


def pin(name):
    return compare.digest(str(name).encode())


def encoded(value):
    return json.dumps(value, separators=(",", ":"), allow_nan=False).encode()


def gated(report, action, reason):
    gate = dict(schema="pam4_ti112_dec2_gate_v1",stage=report["study_stage"],array_id=report["accepted_arrays"]["A"],
                approval_sha256=report["approval_sha256"],submission_sha256=report["submission_sha256"],
                parent_array_id=report["parent_array_id"],parent_manifest_sha256=report["parent_manifest_sha256"],
                native_report_sha256={"A":pin("transfer-report"),"B":pin("aperture-report")},
                control_report_sha256=report["control_report_sha256"],action=action,reason=reason)
    def encode(record):
        return json.dumps(record,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
    gate["content_sha256"] = compare.digest(encode(gate))
    report["gate_receipt_sha256"] = compare.digest(encode(gate)+b"\n")
    report["predecessor_gate"] = gate
    return report


def volts(diff, cm, target):
    return dict(diff_V=diff, cm_V=cm, target_error_lsb=(diff-target)/LSB, cm_error_mV=1000*(cm-VCM))


def native_row(k):
    target = (TARGETS[k]-63.5)*LSB
    times = [t + k*1e-9 for t in (38e-12, 55e-12, 65e-12)]
    row = dict(conversion=k, target_code=TARGETS[k], target_diff_V=target,
               intended_edges_s=times, measured_edges_s=times)
    row["rc_transient"] = {name: dict(start_s=t0,end_s=t1,sample_count=3,handoff_min_lsb=-1,
                                       handoff_min_time_s=t0,handoff_max_lsb=2,handoff_max_time_s=t1,
                                       handoff_peak_to_peak_lsb=3)
                           for name,t0,t1 in zip(("master_to_low","low_to_main"),times,times[1:])}
    for edge, value in zip(compare.EDGES, HOLD):
        row["primary_hold_at_"+edge] = volts(*value,target)
    for edge, value in zip(("low","main"), HANDOFF):
        row["handoff_at_"+edge] = volts(*value,target)
    return row


def trial_row(native, mode):
    row = dict(native, edges_pass=True, source_target_pass=True, handoff_cm_pass=True, handoff_diff_pass=False)
    target = row["target_diff_V"]
    paths = {}
    for i, edge in enumerate(compare.EDGES):
        hold = row["primary_hold_at_"+edge]
        initial = row["handoff_at_"+edge] if i else hold
        # Synthetic mode-dependent perturbation of the measured control.
        shift = 1 + design.MODES.index(mode)
        final = volts(initial["diff_V"] + shift*LSB, initial["cm_V"], target)
        if i:
            row["handoff_at_"+edge] = final
        nodes = {name: dict(final) for name in compare.NODES}
        nodes["hold"] = dict(hold)
        for node in nodes.values():
            node["positive_V"] = node["cm_V"]+node["diff_V"]/2
            node["negative_V"] = node["cm_V"]-node["diff_V"]/2
        at = row["measured_edges_s"][i]
        paths[edge] = dict(time_s=at, strobe_s=2.5e-13, trace_bracket_s=[at,at], nodes=nodes,
                           residual_lsb={name:nodes[a]["target_error_lsb"]-nodes[b]["target_error_lsb"]
                                         for name,(a,b) in compare.RESIDUALS.items()},
                           residual_cm_mV={name:1000*(nodes[a]["cm_V"]-nodes[b]["cm_V"])
                                           for name,(a,b) in compare.RESIDUALS.items()},
                           unity_readback=True)
    at=row["intended_edges_s"][0]-10e-12
    opening=dict(command_s=at,measured_s=at,error_ps=0,threshold_V=0.45,
                 bracket_time_voltage=[at-1e-13,at+1e-13,0.4,0.5])
    return dict(row,sample_path=paths,rc_transient=dict(native["rc_transient"]),
                secondary_openings={e:dict(opening,node=e) for e in ("low","main")})


def remove_aperture(row, edge):
    i = compare.EDGES.index(edge)
    row["measured_edges_s"] = list(row["measured_edges_s"])
    row["measured_edges_s"][i] = None
    row["primary_hold_at_"+edge] = None
    if edge != "master":
        row["handoff_at_"+edge] = None
    row["edges_pass"] = False
    for i,name in enumerate(("master_to_low","low_to_main")):
        if None in row["measured_edges_s"][i:i+2]:
            row["rc_transient"][name] = None
    row["sample_path"][edge] = dict(time_s=None, trace_bracket_s=None, strobe_s=2.5e-13,
                                    nodes=dict.fromkeys(compare.NODES), residual_lsb=dict.fromkeys(compare.RESIDUALS),
                                    residual_cm_mV=dict.fromkeys(compare.RESIDUALS), unity_readback=None)


def reports():
    stage, acct = design.STAGE, design.ACCOUNT
    control_array = "794080"
    rowset = [native_row(k) for k in range(12)]
    codes = [dict(conversion=k,expected_code=target) for k,target in enumerate(TARGETS)]
    native_cases = []
    controls = {}
    for i in range(72):
        spec = design.case_spec(i)
        controls[spec["control_case_index"]] = dict(hardware_group=spec["control_hardware_group"],stimulus=spec["stimulus"])
    for i in range(72):
        native_cases.append(dict(case_index=i,state="measured",rows=rowset,codes=codes,design=controls.get(i, {}),
                                 portable_sha256=pin(("p",i)),phase_sha256=pin(("f",i)),measurements_sha256=pin(("m",i))))
    native = dict(status="complete", accepted_arrays={"A":control_array}, cases=native_cases)
    study_job = "442000"
    auth = dict(controls={}, portable_sha256={}, stage=stage, execution_account=acct, schema=design.HERE.name.lower(),
                predecessor_manifest_sha256=pin("predecessor"), control_array=control_array, control_report_sha256=compare.digest(encoded(native)))
    groups, cases = {}, []
    for i in range(72):
        spec = design.case_spec(i)
        index = spec["control_case_index"]
        source = native_cases[index]
        bind = dict(control_case_index=index, control_sha256=source["portable_sha256"],
                    control_phase_sha256=source["phase_sha256"], control_measurements_sha256=source["measurements_sha256"])
        auth["controls"][str(i)] = bind
        auth["portable_sha256"][str(i)] = pin(("trial",i))
        checks = dict.fromkeys(compare.CHECKS, True)
        checks["handoff_diff_pass"] = False
        rows = [trial_row(row,spec["study_mode"]) for row in rowset]
        if i == 0:
            remove_aperture(rows[0], "low")
            checks["edges_pass"] = False
        cases.append(dict(stage="A", case_index=i, local_index=i, study_stage=stage, execution_account=acct,
                          diagnostic_only=stage=="A", design=spec, state="measured", array_id=study_job,
                          job_id=str(442001+i), portable_sha256=auth["portable_sha256"][str(i)],
                          control_local_index=index, control_global_index=index, control_stage="A",
                          rows=rows, codes=codes, checks=checks, stage_case_pass=False,
                          phase_sha256=pin(("phase",i)), measurements_sha256=pin(("measurement",i)),
                          retirement_sha256=pin(("retirement",i)), **bind))
        group = groups.setdefault(spec["hardware_group"], dict(hardware_group=spec["hardware_group"], histories={}, complete=True,
                                  stage_group_pass=False, stage="A", study_stage=stage, diagnostic_only=stage=="A"))
        group["histories"][spec["stimulus"]] = i
    auth_sha = compare.digest(encoded(auth))
    manifest = (auth_sha+"  AUTHORIZATION.json\n").encode()
    report = dict(schema=auth["schema"], stage="A", study_stage=stage, execution_account=acct,
                  diagnostic_only=stage=="A", status="complete", completed_cases=72, planned_cases=72,
                  accepted_arrays={"A":study_job}, parent_array_id="441000" if stage=="B" else "805030",
                  dependency="afterok:441000" if stage=="B" else "afterok:805030", parent_manifest_sha256=pin("predecessor"),
                  completed_predecessor=False, terminal_command_sha256=None, gate_receipt_sha256=pin("gate"), predecessor_gate=dict(action="run",stage=stage,reason="fixture"),skipped_cases=0,
                  stage_frontend_pass=None if stage=="A" else False, full_112gs_adc_pass=None,
                  approval_sha256=pin("approval"), submission_sha256=pin("submission"), authorization_sha256=auth_sha,
                  control_array=control_array, control_report_sha256=auth["control_report_sha256"], manifest_sha256=compare.digest(manifest),
                  passing_hardware_groups=[], diagnostic_groups_meeting_original_gates=[], cases=cases, hardware_groups=list(groups.values()))
    return auth, manifest, gated(report,"run","measured_stage_signature"), native


class ReportComparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.auth, cls.manifest, cls.report, cls.native = reports()
        scope = Path(tempfile.gettempdir()).resolve()/('ti112-compare-'+uuid4().hex)
        scope.mkdir()
        cls.addClassCleanup(shutil.rmtree, scope)
        cls.package = scope/design.HERE.name
        cls.package.mkdir()
        (cls.package/"AUTHORIZATION.json").write_bytes(encoded(cls.auth))
        (cls.package/"SHA256SUMS.txt").write_bytes(cls.manifest)
        cls.trial = cls.package/"study_report.json"
        cls.control = cls.package/"rc_report.json"
        cls.trial.write_bytes(encoded(cls.report))
        cls.control.write_bytes(encoded(cls.native))
        cls.trial_pin = compare.digest(cls.trial.read_bytes())
        cls.native_pin = compare.digest(cls.control.read_bytes())

    def run_comparison(self, trial=None, expected=None):
        supplied = self.trial
        if trial is not None:
            supplied = self.package/"changed.json"
            supplied.write_bytes(encoded(trial))
        pin_value = expected or compare.digest(supplied.read_bytes())
        with patch.object(compare,"HERE",self.package), patch.object(compare,"CONTROL_REPORT_SHA",self.native_pin):
            return compare.compare(supplied,self.control,pin_value)

    def test_full_join_and_group_contrasts_keep_missing_edge_visible(self):
        result = self.run_comparison()
        self.assertEqual((len(result["groups"]),len(result["cases"]),result["trial_to_control_slots"]), (24,72,864))
        group = self.report["cases"][0]["design"]["hardware_group"]
        self.assertEqual(result["groups"][group]["trial_handoff_target_error_lsb"]["measured"], 71)
        self.assertIsNone(result["cases"][0]["slots"][0]["edges"]["low"]["nodes"]["handoff"]["trial"])
        self.assertIsNotNone(result["cases"][0]["slots"][0]["edges"]["low"]["nodes"]["handoff"]["control"])
        self.assertEqual(len(result["comparisons"]),24)
        first = result["comparisons"][0]
        expected = "measured_794080_native"
        self.assertEqual(first["reference_kind"],expected)
        self.assertIsNone(first["peaks"]["handoff_target_error_lsb"]["difference_of_max_abs"])
        complete = result["comparisons"][-1]["peaks"]["handoff_target_error_lsb"]
        self.assertAlmostEqual(complete["difference_of_max_abs"],
                               complete["study_peak"]["max_abs"]-complete["reference_peak"]["max_abs"])
        top_plate = result["cases"][0]["slots"][1]["edges"]["low"]["nodes"]["secondary_low"]["trial"]
        self.assertEqual(set(top_plate), {"diff_V","cm_V"})

    def test_skipped_array_cannot_claim_measurements(self):
        skipped = dict(self.report, status="skipped", completed_cases=0, skipped_cases=72, stage_frontend_pass=None,
                       predecessor_gate=dict(stage=design.STAGE,action="skip",reason="no mechanism support"),
                       cases=[dict(case_index=i, state="skipped", job_id=str(520001+i),array_id=self.report["accepted_arrays"]["A"],
                                   skip_receipt_sha256=pin(("skipped",i)), gate_receipt_sha256=self.report["gate_receipt_sha256"])
                              for i in range(72)])
        gated(skipped,"skip","no_measured_stage_signature")
        for row in skipped["cases"]:
            row["gate_receipt_sha256"] = skipped["gate_receipt_sha256"]
        self.assertEqual(self.run_comparison(skipped)["trial_to_control_slots"], 0)
        with self.assertRaisesRegex(ValueError, "skipped campaign"):
            self.run_comparison(dict(skipped, completed_cases=1))

    def test_relabelled_gate_is_rejected(self):
        gate = dict(self.report["predecessor_gate"],reason="805030_physical_frontend_pass")
        with self.assertRaisesRegex(ValueError, "decision receipt"):
            self.run_comparison(dict(self.report,predecessor_gate=gate))

    def test_parent_evidence_required(self):
        with self.assertRaisesRegex(ValueError, "predecessor"):
            self.run_comparison(dict(self.report, dependency=None))
        completed = dict(self.report, dependency=None, completed_predecessor=True, terminal_command_sha256=pin("terminal"))
        self.assertEqual(self.run_comparison(completed)["status"], "complete")

    def test_changed_export_and_incomplete_case_refused(self):
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            self.run_comparison(expected=pin("other-export"))
        bad = dict(self.report, cases=list(self.report["cases"][:-1]))
        with self.assertRaisesRegex(ValueError, "case_index"):
            self.run_comparison(bad)

    def test_duplicate_job_ids_and_forged_provenance_refused(self):
        c = self.report["cases"][0]
        for wrong in (dict(job_id=self.report["cases"][1]["job_id"]), dict(job_id="442000_0"),
                      dict(portable_sha256=pin("other")), dict(control_phase_sha256=pin("different"))):
            bad = dict(self.report, cases=[dict(c,**wrong),*self.report["cases"][1:]])
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                self.run_comparison(bad)

    def test_disagreeing_hold_or_false_missing_edge_is_rejected(self):
        case = self.report["cases"][0]
        row = deepcopy(case["rows"][0])
        row["sample_path"]["low"]["nodes"]["handoff"] = {}
        native = self.native["cases"][case["control_global_index"]]["rows"][0]
        with self.assertRaisesRegex(ValueError, "missing-edge"):
            compare.match_rows(row,native,case["design"])
        row = deepcopy(case["rows"][0])
        row["primary_hold_at_master"]["diff_V"] += 0.08
        with self.assertRaisesRegex(ValueError, "native trial"):
            compare.match_rows(row,native,case["design"])


if __name__ == "__main__":
    unittest.main()


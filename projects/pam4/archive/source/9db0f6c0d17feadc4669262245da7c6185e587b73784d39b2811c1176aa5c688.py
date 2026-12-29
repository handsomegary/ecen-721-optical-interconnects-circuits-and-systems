"""Run all 48 synthetic single-arm cases against separately pinned native-format controls."""
import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from contextlib import contextmanager
from unittest.mock import patch
from uuid import uuid4

import compare_study as cmp
import study_design


@contextmanager
def scratch():
    directory = Path(tempfile.gettempdir()).resolve()/("split-compare-"+uuid4().hex)
    directory.mkdir()
    try:
        yield directory
    finally:
        shutil.rmtree(directory)


def write(path, obj):
    data = json.dumps(obj, separators=(",",":")).encode("utf8")
    path.write_bytes(data)
    return cmp.digest(data)


class NativeFixture:
    def __init__(self, path):
        self.package = path/"package"
        self.package.mkdir()
        self.dirs = {a:path/a for a in ("817838","827610","1000001")}
        self.reports = {}
        self.specs = {}
        self.auth = {"schema":cmp.SCHEMA, "stage":"A", "corner":"tt", "execution_account":"second",
                     "diagnostic_only":True,"control_array":"817838","strong_control_array":"827610",
                     "portable_sha256":{}, "controls":{}, "strong_controls":{}}
        schemas = ["target_fixture", "acquisition_fixture", cmp.SCHEMA]
        for (array, directory), schema, count in zip(self.dirs.items(), schemas, (72,72,48)):
            directory.mkdir()
            self.reports[array] = dict(schema=schema, status="complete", diagnostic_only=True, stage="A",
                                       study_stage="A", execution_account="second", accepted_arrays={"A":array},
                                       planned_cases=count, completed_cases=count, stage_frontend_pass=None,
                                       full_112gs_adc_pass=None, passing_hardware_groups=[], approval_sha256="a"*64,
                                       submission_sha256="b"*64, cases=[{"case_index":j} for j in range(count)])
        base, strong, trial = self.reports.values()
        for family in range(8):
            for h, history in enumerate(cmp.HISTORIES):
                j, k = 9*family+6+h, 9*family+3+h
                bc = self.case("817838", j, "BOTH", family, history)
                basepin = cmp.control_pin(bc)
                sc = self.case("827610", k, "STRONG", family, history)
                sc.update(basepin)
                strongpin = cmp.control_pin(sc)
                for mode, arm in enumerate(("MAIN_ONLY","LOW_ONLY")):
                    i = 6*family+3*mode+h
                    c = self.case("1000001", i, arm, family, history)
                    c.update(basepin)
                    c["strong_control"] = strongpin
                    self.specs[i] = c["design"]
                    self.auth["controls"][str(i)] = basepin
                    self.auth["strong_controls"][str(i)] = strongpin
                    self.auth["portable_sha256"][str(i)] = c["portable_sha256"]
        self.base, self.strong, self.trial = [p/"study_report.json" for p in self.dirs.values()]
        base_sha = write(self.base,base)
        strong.update(control_report_sha256=base_sha,control_array="817838")
        strong_sha = write(self.strong,strong)
        self.auth.update(control_report_sha256=base_sha,strong_report_sha256=strong_sha)
        auth_sha = write(self.package/"AUTHORIZATION.json", self.auth)
        manifest_sha = write(self.package/"SHA256SUMS.txt", ["only_a_fixture"])
        trial.update(control_report_sha256=base_sha,control_array="817838",strong_report_sha256=strong_sha,
                     strong_control_array="827610",recovery_merge_sha256="f"*64,
                     authorization_sha256=auth_sha,manifest_sha256=manifest_sha)
        self.trial_sha = write(self.trial,trial)
        evidence = {"control":{"array":"817838","schema":base["schema"],"report_sha256":base_sha},
                    "strong":{"array":"827610","schema":strong["schema"],"report_sha256":strong_sha},
                    "prior_dummy_recovery":{"merge_sha256":"f"*64}}
        write(self.package/"evidence.json",evidence)

    def case(self, array, i, arm, family, history):
        directory = self.dirs[array]/("case-"+str(i))
        directory.mkdir()
        width = cmp.SIZES[arm]
        spec = dict(index=i, study_mode=arm, stimulus=history, secondary_main_parallel=width[0],
                    secondary_low_parallel=width[1], hardware_group="family"+str(family)+arm,
                    **dict.fromkeys(cmp.PHYSICAL,family))
        checks, sl = dict.fromkeys(cmp.GATES,True), dict.fromkeys(cmp.SLICE_GATES,True)
        gate = {"passed":True,"checks":sl}
        codes, rows, bits, cms, windows = [], [], [], [], []
        for t in range(12):
            codes.append(dict(conversion=t,expected_code=3,comparator_code=3,registered_565_code=3,
                              comparator_error=0,registered_error=0))
            bits.append(dict(conversion=t,bits_msb_to_lsb=[0,0,0,0,0,1,1]))
            cms.append(dict(conversion=t,active_last_read_change_mV=0,readout_565_change_mV=0,valid=True))
            windows.append(dict(conversion=t,valid=True))
            node = {"target_error_lsb":width[0]*width[1]/16,"cm_error_mV":width[1]/16}
            rows.append(dict(conversion=t,target_code=3,target_diff_V=0.25,intended_edges_s=[38e-12,55e-12,65e-12],
                             sampled_dac=node,handoff_at_low=node,handoff_at_main=node,
                             sample_path={e:{"nodes":{"secondary_"+e:node}} for e in ("low","main")}))
        counts = {"conversions":12}
        scoring = dict(gate=gate,counts=counts,codes=codes,raw_decisions=bits,common_mode_records=cms,physical_read_windows=windows)
        measurement = dict(case=spec,full_112gs_adc_pass=None,checks=checks,clock_train={},rows=rows,stage_case_pass=True)
        mp = write(directory/"measurements.json",measurement)
        job = str(10000000+i)
        port = cmp.digest((array+str(i)).encode())
        phase = dict(stage="A",case_index=i,array_task_id=i,array_id=array,job_id=job,
                     approval_sha256="a"*64,submission_sha256="b"*64,portable_sha256=port,
                     measurements_sha256=mp,full_112gs_adc_pass=None,scoring=scoring,stage_case_pass=True)
        pp = write(directory/"phase_receipt.json",phase)
        c = dict(case_index=i,local_index=i,design=spec,state="measured",diagnostic_only=True,
                 execution_account="second",study_stage="A",stage="A",array_id=array,job_id=job,
                 phase_sha256=pp,measurements_sha256=mp,portable_sha256=port,slice_gate=gate,
                 slice_counts=counts,codes=codes,checks=checks,clock_train={},rows=rows,stage_case_pass=True)
        self.reports[array]["cases"][i] = c
        return c

    def compare(self, **changes):
        args = dict(report=self.trial, trial_sha256=self.trial_sha, control=self.base, strong=self.strong)
        args.update(changes)
        with patch.object(cmp,"BASE",self.package), patch.object(study_design,"case_spec",side_effect=self.specs.__getitem__):
            return cmp.compare(**args)


class TestFactorial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = scratch()
        cls.fix = NativeFixture(cls.temp.__enter__())

    @classmethod
    def tearDownClass(cls):
        cls.temp.__exit__(None,None,None)

    def test_full_48_native_cases_288_matched_conversions(self):
        result = self.fix.compare()
        self.assertEqual(len(result["case_gates"]),96)
        self.assertEqual(result["matched_slots"],288)
        self.assertEqual(len({(s["family"],s["history"],s["conversion"]) for s in result["slots"]}),288)
        self.assertIsNone(result["stage_frontend_pass"])
        self.assertIsNone(result["full_112gs_adc_pass"])
        summary = result["summary"]["all"]
        self.assertEqual(summary["arms"]["MAIN_ONLY"]["plate_two_apertures"]["available"],576)
        self.assertEqual(summary["effects"]["low_plate_lsb"]["interaction"]["signed"]["mean"],0.125)
        self.assertEqual(len(result["diagnostic_families_meeting_original_gates"]["LOW_ONLY"]),8)
        self.assertEqual(result["summary"]["multilevel"]["arms"]["BOTH"]["conversions"],96)

    def test_swapped_historical_reports_rejected(self):
        with self.assertRaisesRegex(ValueError,"SHA-256"):
            self.fix.compare(control=self.fix.strong)

    def test_wrong_trial_hash_rejected(self):
        with self.assertRaisesRegex(ValueError,"SHA-256"):
            self.fix.compare(trial_sha256="0"*64)

    def test_rehashed_trial_with_wrong_physical_mapping_rejected(self):
        obj = copy.deepcopy(self.fix.reports["1000001"])
        obj["cases"][0]["strong_control"] = obj["cases"][1]["strong_control"]
        path = self.fix.trial.with_name("wrong_map.json")
        with self.assertRaisesRegex(ValueError,"control pins"):
            self.fix.compare(report=path,trial_sha256=write(path,obj))

    def test_same_index_wrong_phase_identity_rejected(self):
        fix = self.fix
        report = fix.reports["1000001"]
        original = report["cases"][0]
        with scratch() as directory:
            root = Path(directory)
            case_dir = root/"case-0"
            case_dir.mkdir()
            source = fix.trial.parent/"case-0"
            (case_dir/"measurements.json").write_bytes((source/"measurements.json").read_bytes())
            phase = json.loads((source/"phase_receipt.json").read_bytes())
            phase["array_id"] = "827610"
            fake = dict(original,phase_sha256=write(case_dir/"phase_receipt.json",phase))
            with self.assertRaisesRegex(ValueError,"native receipt identity"):
                cmp.certified_case(root,report,fake,0,"MAIN_ONLY","plateau")

    def test_missing_observations_preserved_for_paired_arithmetic(self):
        raw = self.fix.reports["1000001"]["cases"][0]
        src = self.fix.trial.parent/"case-0"/"phase_receipt.json"
        scoring = json.loads(src.read_bytes())["scoring"]
        row = copy.deepcopy(raw["rows"][0])
        row["sampled_dac"] = None
        row["sample_path"]["low"]["nodes"]["secondary_low"] = None
        code = dict(raw["codes"][0],registered_565_code=None,registered_error=None)
        bits = dict(scoring["raw_decisions"][0],bits_msb_to_lsb=[None, 0, 0, None, 0, 1, 1])
        _, obs = cmp.observe(row,code,bits,scoring["common_mode_records"][0],scoring["physical_read_windows"][0])
        summary = cmp.arm_summary([obs])
        self.assertEqual(summary["plate_two_apertures"],dict(expected=2,available=1,outside_one=0))
        self.assertEqual(summary["registered_error"]["absolute"]["missing"],1)
        self.assertEqual(summary["unresolved_by_bit"]["b6"],1)
        self.assertEqual(summary["unresolved_by_bit"]["b3"],1)
        effects = cmp.effects(dict.fromkeys(cmp.ARMS,obs))
        self.assertIsNone(effects["low_plate_lsb"]["interaction"]["signed"])
        self.assertEqual(effects["main_plate_lsb"]["interaction"]["signed"],0)

    def test_fixed_cohort_does_not_move_with_trial_dac(self):
        r = self.fix.reports["1000001"]["cases"][0]
        sc = json.loads((self.fix.trial.parent/"case-0"/"phase_receipt.json").read_bytes())["scoring"]
        _, obs = cmp.observe(r["rows"][0],r["codes"][0],sc["raw_decisions"][0],sc["common_mode_records"][0],sc["physical_read_windows"][0])
        other = dict(obs,sampled_dac_lsb=3,registered_error=0)
        strong = dict(obs,sampled_dac_lsb=-1,registered_error=-2,common_mode_valid=False)
        cohorts = cmp.fixed_cohorts([{"arms":dict(dict.fromkeys(cmp.ARMS,other),STRONG=strong)}])
        for c in cohorts.values():
            self.assertEqual(c["slots"],1)
            self.assertEqual(c["arms"]["MAIN_ONLY"]["dac_within_one"]["count"],0)
            self.assertEqual(c["arms"]["STRONG"]["registered_error"]["outside_one"],1)

    def test_atomic_export_refuses_overwrite_and_is_idempotent(self):
        with scratch() as directory:
            dest = Path(directory)/"comparison.json"
            cmp.save_result(dest,{"schema":"example"})
            stamp = dest.stat().st_mtime_ns
            cmp.save_result(dest,{"schema":"example"})
            self.assertEqual(stamp,dest.stat().st_mtime_ns)
            with self.assertRaisesRegex(ValueError,"already exists"):
                cmp.save_result(dest,{"schema":"different"})
            self.assertEqual(list(dest.parent.iterdir()),[dest])
            self.assertEqual(json.loads(dest.read_bytes()),{"schema":"example"})


if __name__ == "__main__":
    unittest.main()

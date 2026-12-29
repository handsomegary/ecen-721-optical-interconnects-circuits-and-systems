"""Run the complete pairing using immutable native controls and synthetic trial readbacks."""
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import tempfile
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import compare_study as cmp
import study_design as design
import study_case
import test_study_run as runner_tests


def write(path, obj):
    path.write_bytes(json.dumps(obj, allow_nan=False, separators=(",",":")).encode())
    return cmp.digest(path)


def read(path):
    return json.loads(path.read_bytes())


def originals(tag, name, job):
    default = cmp.HERE.parent / (name + "_RESULTS") / ("collect_" + job) / "study_report.json"
    return Path(os.environ.get(tag, default))


class TestNativeCompare(TestCase):
    @classmethod
    def setUpClass(cls):
        # Register cleanup before setup so a fixture construction failure leaves no scratch files.
        cls.tmp = Path(tempfile.gettempdir()).resolve() / ("main-assist-pair-" + uuid4().hex)
        cls.tmp.mkdir()
        cls.addClassCleanup(shutil.rmtree, cls.tmp)
        cls.package = cls.tmp / cmp.HERE.name
        cls.package.mkdir()
        cls.trial = cls.tmp / "study_report.json"
        cls.control = originals("PAM4_CONTROL_REPORT", cmp.PARENT, "833681")
        cls.baseline = originals("PAM4_BOTH_REPORT", cmp.BASELINE, "817838")
        native = cmp.reader()
        prior, measured = native.load_report(cls.control, cmp.CONTROL_REPORT, cmp.PARENT.lower(),"833681",48)
        _, base = native.load_report(cls.baseline, cmp.BASELINE_REPORT, cmp.BASELINE.lower(),"817838",72)
        job = "98765432"
        trial = dict(prior, accepted_arrays={"A":job}, cases=[], schema=cmp.HERE.name.lower(),
                     control_array="833681", control_report_sha256=cmp.CONTROL_REPORT,
                     both_control_array="817838", both_report_sha256=cmp.BASELINE_REPORT,
                     approval_sha256="a"*64, submission_sha256="b"*64)
        auth = {k:trial[k] for k in ("schema","stage","diagnostic_only","execution_account","control_array",
                                     "control_report_sha256","both_control_array","both_report_sha256")}
        auth.update(corner="tt", controls={}, both_controls={}, portable_sha256={})
        for i in range(48):
            j, k = 6*(i//6) + i%3, 9*(i//6) + 6 + i%3
            src = cls.control.parent / ("case-"+str(j))
            dst = cls.tmp / ("case-"+str(i))
            dst.mkdir()
            case = dict(measured[j], array_id=job, job_id=str(int(job)+i+1), case_index=i, local_index=i)
            _, meta = design.build(i)
            spec, wave = meta["diagnostic"]["case"], meta["wave"]
            case["design"], case["portable_sha256"] = spec, meta["portable_sha256"]
            case.update(native.control_pin(measured[j]), both_control=native.control_pin(base[k]))
            auth["controls"][str(i)] = native.control_pin(measured[j])
            auth["both_controls"][str(i)] = native.control_pin(base[k])
            auth["portable_sha256"][str(i)] = case["portable_sha256"]
            meas = read(src / "measurements.json")
            meas["case"] = spec
            nominal = study_case.expected_clocks(0.,wave,spec["study_mode"])
            peaks = {name:dict(time_s=0.,measured_V=value,expected_V=value,max_error_V=0.)
                     for name,value in zip(study_case.CLOCK_NODES,nominal)}
            meas["assist_clock_train"] = case["assist_clock_train"] = dict(
                samples=int(wave["stop_s"]/wave["strobe_s"])+1,first_s=0.,last_s=wave["stop_s"],
                max_gap_s=wave["strobe_s"], rails=peaks)
            for row in meas["rows"]:
                row["assist_witness"] = runner_tests.MainAssistExecution.synthetic_witness(wave, row["conversion"], spec["study_mode"])
            case["rows"] = meas["rows"]
            phase = read(src / "phase_receipt.json")
            case["measurements_sha256"] = write(dst / "measurements.json", meas)
            phase.update(array_id=job, case_index=i, array_task_id=i, job_id=case["job_id"])
            phase.update({k:case[k] for k in ("portable_sha256","measurements_sha256")})
            phase.update({k:trial[k] for k in ("approval_sha256","submission_sha256")})
            case["phase_sha256"] = write(dst / "phase_receipt.json", phase)
            trial["cases"].append(case)
        trial["authorization_sha256"] = write(cls.package / "AUTHORIZATION.json", auth)
        manifest = cls.package / "SHA256SUMS.txt"
        manifest.write_bytes((trial["authorization_sha256"] + "  AUTHORIZATION.json\n").encode("ascii"))
        trial["manifest_sha256"] = cmp.digest(manifest)
        cls.trial_sha = write(cls.trial, trial)

    def compare(self, **kwargs):
        args = dict(report_path=self.trial,trial_sha256=self.trial_sha,control_path=self.control,
                    baseline_path=self.baseline)
        args.update(kwargs)
        with patch.object(cmp, "HERE", self.package):
            return cmp.compare(**args)

    def test_measured_cohorts_and_paired_coverage(self):
        result = self.compare()
        self.assertEqual((result["matched_conversions"],result["fully_comparable_apertures"]),(288,576))
        self.assertEqual(len(result["case_gates"]),96)
        self.assertEqual(len({(r["family"],r["history"],r["conversion"]) for r in result["slots"]}),288)
        cohorts = result["fixed_main_only_cohorts"]
        self.assertEqual([len(cohort["slots"]) for cohort in cohorts.values()],[40,24,48,4])
        sets = [set(map(tuple,c["slots"])) for c in cohorts.values()]
        self.assertFalse(sets[0] & sets[2])
        self.assertTrue(sets[3] < sets[0])
        for key in ("stage_frontend_pass","full_112gs_adc_pass"):
            self.assertIsNone(result[key])
        self.assertEqual(result["summary"]["all"]["arms"]["MAIN_ONLY"]["registered_error"]["available_conversions"],288)
        self.assertEqual(result["summary"]["plateau"]["arms"]["MAIN_ONLY"]["registered_error"]["outside_one"],24)
        self.assertEqual(result["summary"]["multilevel"]["arms"]["MAIN_ONLY"]["registered_error"]["outside_one"],0)
        self.assertEqual(result["summary"]["all"]["signed_effects"]["early_off_minus_parked"]["registered_error"]["mean"],0)
        worst = result["family_worst_over_three_histories"]["0"]["MAIN_ONLY"]["registered_error"]
        self.assertEqual(worst["available"],36)
        self.assertGreater(worst["max_abs"],1)
        test_slot = result["slots"][0]
        self.assertIsNone(test_slot["assist_witness"]["PARKED"]["opens_mid"])
        self.assertAlmostEqual(test_slot["assist_witness"]["EARLY_OFF"]["early_mid"]["clock_V"]["ti_assist"],.45)
        self.assertEqual(test_slot["witness_changes"]["PARKED"]["main"]["handoff"]["cm_V"],0)
        self.assertEqual(result["diagnostic_families_meeting_original_gates"]["PARKED"],[])

    def test_incorrect_hash_and_swapped_controls_rejected(self):
        for kwargs in ({"trial_sha256":"f"*64},{"baseline_path":self.control}):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, "SHA-256"):
                self.compare(**kwargs)

    def test_rehashed_wrong_control_identity_rejected(self):
        trial = read(self.trial)
        trial["cases"][0]["both_control"] = deepcopy(trial["cases"][1]["both_control"])
        changed = self.trial.with_name("wrong-pair.json")
        with self.assertRaisesRegex(ValueError, "original control"):
            self.compare(report_path=changed, trial_sha256=write(changed,trial))

    def test_timing_records_are_bound_to_bracket_and_mode(self):
        _, meta = design.build(3)
        wave = meta["wave"]
        row = dict(conversion=0, assist_witness=runner_tests.MainAssistExecution.synthetic_witness(wave,0,"EARLY_OFF"))
        for key in ("voltage", "missing", "mode"):
            other = deepcopy(row)
            mode = "EARLY_OFF"
            if key == "voltage":
                other["assist_witness"]["early_post"]["nodes"]["handoff"]["cm_V"] = 7.
            elif key == "missing":
                del other["assist_witness"]["opens_pre"]
            else:
                mode = "PARKED"
            with self.subTest(key=key), self.assertRaises(ValueError):
                cmp.witness_data(other,wave,mode)

"""Exercise native control provenance and a fully synthetic 48-case report/receipt chain."""
import copy
import json
import os
from pathlib import Path
import tempfile
from contextlib import contextmanager
import shutil
from uuid import uuid4
import unittest
from unittest.mock import patch

import compare_study as cmp
import study_case
import study_design


@contextmanager
def scratch():
    directory = Path(tempfile.gettempdir()).resolve() / ("pam4-scale-compare-"+uuid4().hex)
    directory.mkdir()
    try:
        yield directory
    finally:
        shutil.rmtree(directory)


def dump(path,value):
    path.write_bytes((json.dumps(value,separators=(",",":"),allow_nan=False)+"\n").encode())
    return cmp.sha(path)


def synthetic_case(dst, source, old, i, spec, bind, portable):
    # Reuse saved control voltage brackets as synthetic input. SCALE changes differential only.
    # Keep the historical SAR outputs as test data. They are not predictions of either trial.
    job = str(981000+i)
    case_directory = dst/("case-"+str(i))
    case_directory.mkdir()
    ref = source/("case-"+str(old["case_index"]))
    facts = cmp.read(ref/"case.json")
    facts.update(case_index=i,array_task_id=i,array_id="980999",slurm_job_id=job,
                 portable_sha256=portable,approval_sha256="a"*64,submission_sha256="b"*64)
    facts["settings"].update(case=spec, study_mode=spec["study_mode"])
    fact_sha=dump(case_directory/"case.json",facts)
    status=cmp.read(ref/"run_status.json")
    status.update(slurm_job_id=job,case_sha256=fact_sha)
    status_sha=dump(case_directory/"run_status.json",status)
    measured=cmp.read(ref/"measurements.json")
    measured["case"]=spec
    for row in measured["rows"]:
        for key in ("sample_path","track_witness"):
            for edge,src in row[key].items():
                waves={n:copy.deepcopy(v["bracket_voltage"]) for n,v in src["nodes"].items()}
                for side in (0,1):
                    pos,neg=(waves["cml_output"][k][side] for k in ("positive_V","negative_V"))
                    half=spec["buffer_differential_gain"]*(pos-neg)/2
                    waves["handoff"]["positive_V"][side]=(pos+neg)/2+half
                    waves["handoff"]["negative_V"][side]=(pos+neg)/2-half
                sample=study_case.sample_record(src["time_s"],src["trace_bracket_s"],waves,facts["wave"],
                            facts["settings"],row["target_diff_V"],src["fixture_bracket"],row["conversion"],edge)
                row[key][edge]=sample
                if key=="sample_path" and edge in cmp.EDGES:
                    node=sample["nodes"]["handoff"]
                    row["handoff_at_"+edge]={k:node[k] for k in ("cm_V","diff_V","cm_error_mV","target_error_lsb")}
        row["handoff_diff_pass"]=all(abs(row["handoff_at_"+e]["target_error_lsb"])<=1 for e in cmp.EDGES)
    measured["checks"]["handoff_diff_pass"]=all(r["handoff_diff_pass"] for r in measured["rows"])
    measured["stage_case_pass"]=all(measured["checks"].values())
    measurement_sha=dump(case_directory/"measurements.json",measured)
    phase=cmp.read(ref/"phase_receipt.json")
    phase.update(case_index=i,array_task_id=i,array_id="980999",job_id=job,portable_sha256=portable,
                 approval_sha256="a"*64,submission_sha256="b"*64,measurements_sha256=measurement_sha,
                 stage_case_pass=measured["stage_case_pass"])
    phase_sha=dump(case_directory/"phase_receipt.json",phase)
    ret={"output_sha256":{"case.json":fact_sha,"run_status.json":status_sha,
           "phase_receipt.json":phase_sha,"measurements.json":measurement_sha}}
    retired_sha=dump(case_directory/"retirement_receipt.json",ret)
    dump(case_directory/"raw_cleanup_complete.json",{"retirement_sha256":retired_sha})
    return dict(old, **dict(bind,design=spec,case_index=i,local_index=i,array_id="980999",job_id=job,
                  portable_sha256=portable,stage_case_pass=measured["stage_case_pass"],
                  checks=measured["checks"],rows=measured["rows"],measurements_sha256=measurement_sha,
                  phase_sha256=phase_sha,retirement_sha256=retired_sha))


class NativeComparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        default=cmp.HERE.parent/(cmp.PARENT+"_RESULTS")/"collect_832632"/"study_report.json"
        cls.path=Path(os.environ.get("PAM4_CONTROL_REPORT",default))
        cls.analyzer=cmp.native_analyzer()
        cls.original,cls.sources=cmp.control_report(cls.path)
        cls.controls=cmp.load_controls(cls.path,cls.analyzer)

    def test_native_projection_separates_training_and_unseen_codes(self):
        fit=cmp.calibrate(self.controls)
        for key,expected in ((125,0.40524234),(250,0.49147750)):
            row=fit["fit_by_degeneration_ohm"][str(key)]
            self.assertEqual(row["training_apertures"],16)
            self.assertAlmostEqual(row["differential_scale"],cmp.SCALES[key],places=14)
            self.assertEqual(row["projected_residual_lsb"]["heldout_histories"]["within_one_lsb"],192)
            self.assertEqual(row["projected_residual_lsb"]["heldout_histories_and_codes"]["available"],160)
            self.assertAlmostEqual(row["projected_residual_lsb"]["heldout_histories"]["worst_abs"],expected,places=7)
        self.assertIsNone(fit["measured_sar_after_scaling"])

    def test_full_48_synthetic_native_cases_and_original_sar(self):
        with scratch() as temp:
            folder=Path(temp)
            pkg=folder/cmp.HERE.name
            pkg.mkdir()
            authfile=pkg/"AUTHORIZATION.json"
            authfile.write_bytes((cmp.HERE/authfile.name).read_bytes())
            auth=cmp.read(authfile)
            manifest=pkg/"SHA256SUMS.txt"
            manifest.write_text(cmp.sha(authfile)+"  AUTHORIZATION.json\n",encoding="ascii")
            groups={}
            records=[]
            for i in range(48):
                spec=study_design.case_spec(i)
                c=synthetic_case(folder,self.path.parent,self.sources[i//6,cmp.HISTORIES[i%3]],
                                 i,spec,auth["controls"][str(i)],auth["portable_sha256"][str(i)])
                records.append(c)
                groups.setdefault(spec["hardware_group"],{})[spec["stimulus"]]=i
            grouped=[dict(hardware_group=name,complete=True,diagnostic_only=True,histories=members,
                         stage_group_pass=all(records[i]["stage_case_pass"] for i in members.values()))
                     for name,members in groups.items()]
            winners=sorted(g["hardware_group"] for g in grouped if g["stage_group_pass"])
            report=dict(self.original,cases=records,completed_cases=48,planned_cases=48,
                        control_array="832632",control_report_sha256=cmp.CONTROL,accepted_arrays={"A":"980999"},
                        schema=cmp.HERE.name.lower(),manifest_sha256=cmp.sha(manifest),authorization_sha256=cmp.sha(authfile),
                        approval_sha256="a"*64,submission_sha256="b"*64,hardware_groups=grouped,
                        diagnostic_groups_meeting_original_gates=winners)
            path=folder/"study_report.json"
            pin=dump(path,report)
            with patch.object(cmp,"HERE",pkg), patch.object(cmp,"native_analyzer",return_value=self.analyzer):
                result=cmp.compare(path,pin,self.path)
                self.assertEqual((result["matched_conversions"],result["fully_comparable_apertures"]),(288,576))
                self.assertEqual(len(result["case_gates"]),72)
                self.assertGreater(result["sar_counts"]["SCALE"]["unresolved_bits"],0)
                self.assertIsNone(result["stage_frontend_pass"])
                # Keep a valid report hash; changing a native measurement must still fail.
                altered=folder/"case-47"/"phase_receipt.json"
                altered.write_bytes(altered.read_bytes()+b" ")
                with self.assertRaisesRegex(ValueError,"digest"):
                    cmp.compare(path,pin,self.path)

    def test_different_control_and_trial_hashes_rejected(self):
        with self.assertRaisesRegex(ValueError,"digest"):
            cmp.control_report(Path(__file__))
        with self.assertRaisesRegex(ValueError,"digest"):
            cmp.compare(self.path,"d"*64,self.path)

    def test_missing_and_existing_output(self):
        self.assertIsNone(cmp.delta(None,4))
        self.assertEqual(cmp.stats([None,2,-4])["missing"],1)
        self.assertEqual(cmp.score_name(None),"unresolved")
        with scratch() as temp:
            p=Path(temp)/"result.json"
            cmp.write_result(p,{"a":1})
            cmp.write_result(p,{"a":1})
            with self.assertRaisesRegex(ValueError,"Existing output differs"):
                cmp.write_result(p,{"a":2})


if __name__=="__main__":
    unittest.main()

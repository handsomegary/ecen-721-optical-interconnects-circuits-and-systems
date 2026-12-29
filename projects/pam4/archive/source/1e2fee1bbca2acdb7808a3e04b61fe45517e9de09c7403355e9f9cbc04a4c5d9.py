"""Tests for on-slot factorial arithmetic, source identity and original history gates."""
from hashlib import sha256
import json
import unittest
from unittest.mock import Mock, patch

import pair_summary as summary


def row(conversion, reading):
    sample = dict(target_error_lsb=reading, cm_error_mV=-reading)
    return dict(conversion=conversion, target_code=63, target_diff_V=0,
                measured_edges_s=[0.0, 10e-12, 20e-12], intended_edges_s=[0.0, 10e-12, 20e-12],
                edge_error_ps=[0,0,0], primary_hold_at_low=sample, primary_hold_at_main=sample,
                handoff_at_low=sample, handoff_at_main=sample)


def case(case_index, history, arm, reading, passed, mode, job):
    n = summary.HISTORIES.index(history)
    rec = dict(case_index=case_index, array_id=job, state="measured", portable_sha256=arm+"-deck-"+str(n),
               phase_sha256=arm+"-phase-"+str(n), measurements_sha256=arm+"-measurement-"+str(n),
               design=dict(stimulus=history, hardware_group="base" if arm=="native" else arm+"-group",
                           study_mode=mode, control_hardware_group="base"),
               checks={"handoff_diff_pass":passed}, stage_case_pass=passed,
               rows=[row(i,reading) for i in range(12)])
    if arm != "native":
        rec.update(control_case_index=n, control_sha256="native-deck-"+str(n), control_phase_sha256="native-phase-"+str(n),
                   control_measurements_sha256="native-measurement-"+str(n))
    return rec


def family():
    pairs, native, combined, variable, fixed = [], {}, {}, {}, {}
    for i,h in enumerate(summary.HISTORIES):
        n = case(i,h,"native",4,False,"control","10")
        v = case(2*i,h,"variable",2,False,"V","11")
        f = case(4*i,h,"fixed",3,False,"F","12")
        b = case(3*i,h,"both",0.5,i!=2,"V","13")
        native[i], combined[3*i], variable[(i,"V")], fixed[(i,"F")] = n,b,v,f
        pairs.append(dict(case=3*i, control=i, mode="V", history=h, hardware_group="both-group",
                          phase_sha256=b["phase_sha256"],measurements_sha256=b["measurements_sha256"]))
    return pairs,native,combined,variable,fixed,"F"


def blob(name,obj):
    path = Mock()
    path.name = name
    raw = json.dumps(obj).encode()
    path.read_bytes.return_value = raw
    return path,sha256(raw).hexdigest()


class TestInteractionSummary(unittest.TestCase):
    def test_signed_interaction_and_three_histories(self):
        args = family()
        info = summary.group_summary(*args)
        self.assertEqual(len(info["slots"]),72)
        self.assertFalse(info["all_three_histories_pass"]["both"])
        self.assertFalse(info["original_case_gates"]["multilevel"]["both"]["checks"]["handoff_diff_pass"])
        single = info["slots"][0]
        self.assertEqual(single["contrasts"]["handoff_error_lsb"]["signed_interaction"],-0.5)
        self.assertEqual(single["contrasts"]["handoff_cm_error_mV"]["signed_interaction"],0.5)
        self.assertEqual(single["contrasts"]["hold_error_lsb"]["abs_improvement_over_better_single"],1.5)
        self.assertIsNone(single["arms"]["native"]["opening_to_close_ps"])
        self.assertTrue(all(val is None for val in single["arms"]["native"]["internal_nodes"].values()))

    def test_distinguishes_worst_envelopes_from_matched_gains(self):
        args = family()
        b = args[2][0]["rows"][0]
        b["handoff_at_low"] = dict(target_error_lsb=6,cm_error_mV=0)
        args[1][1]["rows"][3]["handoff_at_main"] = dict(target_error_lsb=8,cm_error_mV=0)
        x = summary.group_summary(*args)["summaries"]["handoff_error_lsb"]
        self.assertEqual(x["difference_of_worst_magnitudes_native_minus_both"],2)
        self.assertEqual(x["arm_extrema"]["native"]["max_abs"]["conversion"],3)
        self.assertEqual(x["arm_extrema"]["both"]["max_abs"]["conversion"],0)
        self.assertEqual(x["same_slot"]["abs_improvement_over_native"]["minimum"]["value"],-2)
        self.assertEqual(x["same_slot"]["abs_improvement_over_native"]["maximum"]["value"],7.5)

    def test_unobserved_slot_stays_null_without_partial_envelope(self):
        args = family()
        r = args[4][(1,"F")]["rows"][4]
        r["measured_edges_s"][1] = r["edge_error_ps"][1] = None
        r["primary_hold_at_low"] = r["handoff_at_low"] = None
        x = summary.group_summary(*args)
        field = x["summaries"]["handoff_error_lsb"]
        self.assertEqual(field["same_slot"]["signed_interaction"]["measured"],71)
        self.assertIsNone(field["difference_of_worst_magnitudes_better_single_minus_both"])
        slot = next(s for s in x["slots"] if s["history"]=="alternate" and s["conversion"]==4 and s["edge"]=="low")
        self.assertIsNone(slot["contrasts"]["handoff_error_lsb"]["signed_interaction"])
        self.assertIsNone(slot["arms"]["fixed"]["measured_time_s"])
        self.assertEqual(slot["contrasts"]["handoff_error_lsb"]["both_minus_variable"],-1.5)

    def test_mismatched_native_pin_or_schedule_or_history_fails(self):
        changes = (("digest",),("schedule",),("history",))
        for tag, in changes:
            with self.subTest(tag=tag):
                args = family()
                f = args[4][(1,"F")]
                if tag == "digest":
                    f["control_phase_sha256"] = "different"
                elif tag == "history":
                    f["design"]["stimulus"] = "plateau"
                else:
                    f["rows"][0]["target_code"] = 127
                with self.assertRaises(ValueError):
                    summary.group_summary(*args)

    def test_actual_closing_and_opening_times(self):
        r = row(0,2)
        r["measured_edges_s"][1] += 1e-13
        r["edge_error_ps"][1] = 0.1
        r["secondary_openings"] = {"low":{"measured_s":2e-12}}
        r["sample_path"] = {"low":{"nodes":{"secondary_low":{"diff_V":0.02,"cm_V":0.8}}}}
        reading = summary.sample(r,"low")
        self.assertAlmostEqual(reading["opening_to_close_ps"],8.1)
        self.assertEqual(reading["internal_nodes"]["secondary_low"]["cm_V"],0.8)
        r["edge_error_ps"][1] = -0.1
        with self.assertRaises(ValueError):
            summary.sample(r,"low")

    def test_replay_and_factor_digest_are_required(self):
        variable, variable_pin = blob("variable",{"actual_v":2})
        fixed,fixed_pin = blob("fixed",{"actual_f":3})
        controls,control_pin = blob("controls",{"actual_n":4})
        trial,pin = blob("trial",dict(status="complete",predecessor_gate=dict(
            factor_reports_sha256=dict(variable=variable_pin,fixed=fixed_pin))))
        replay = dict(trial_to_control_slots=864,native_report_sha256=control_pin)
        paired,_ = blob("paired",replay)
        fake = Mock()
        fake.compare.return_value=replay
        with patch.dict("sys.modules",{"compare_study":fake}), patch.object(summary,"summarize",return_value={}):
            result = summary.verified_summary(paired,trial,controls,pin,variable,fixed)
            self.assertIn("paired_comparison_sha256",result)
            self.assertEqual(fake.compare.call_args.args,(trial,controls,pin))
            with self.assertRaisesRegex(ValueError,"Source digest mismatch"):
                summary.verified_summary(paired,trial,controls,pin,fixed,variable)
            modified,_ = blob("paired",dict(replay,stage_frontend_pass=True))
            with self.assertRaisesRegex(ValueError,"differs from native report replay"):
                summary.verified_summary(modified,trial,controls,pin,variable,fixed)

    def test_incomplete_reports_have_no_interaction(self):
        trial,pin = blob("trial",{"status":"skipped"})
        replay = {"trial_to_control_slots":0}
        paired,_ = blob("paired",replay)
        fake = Mock()
        fake.compare.return_value = replay
        with patch.dict("sys.modules",{"compare_study":fake}), self.assertRaisesRegex(ValueError,"Skipped"):
            summary.verified_summary(paired,trial,None,pin,None,None)


if __name__ == "__main__":
    unittest.main()

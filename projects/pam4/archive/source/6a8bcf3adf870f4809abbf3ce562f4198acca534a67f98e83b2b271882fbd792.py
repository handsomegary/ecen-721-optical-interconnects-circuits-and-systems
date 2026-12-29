"""Synthetic input/approval/mixed-mode tests; never calls a simulator."""
import datetime
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
import math

NATIVE = Path(__file__).resolve().parents[1] / 'native'
sys.path.insert(0, str(NATIVE))
import pn_stage as S
import run_case as R
import collect_tone as T
import summarize_study as Q


def fixture(noise=False):
    raw = b'''simulator lang=spectre
global 0
include "<PDK_ROOT>/models/spectre/pdk_toplevel.scs" section=tt
XCK0 (X_ck0 0) vsource type=pulse val0=0 val1=.9 delay=20p rise=1p fall=1p width=35p period=71.4285714285714p
PAM4Vp (PAM4_src_p X_cm) vsource type=pwl wave=[ \\
 0 -.1 \\
 209p -.1 \\
 210p .1 \\
 218p .1 \\
 219p -.03333333333333333 \\
 ]
PAM4Vm (PAM4_src_m X_cm) vsource type=pwl wave=[ \\
 0 .1 \\
 209p .1 \\
 210p -.1 \\
 218p -.1 \\
 219p .03333333333333333 \\
 ]
save X_o_p X_o_m X_ck0
tranResponse tran stop=31n maxstep=200f strobeperiod=1.11607142857143p strobeoutput=strobeonly'''
    if noise:
        raw += b' noisefmax=150G noisefmin=500M noiseseed=173'
    return raw + b'\n'


def admitted(raw, kind='noiseless'):
    return {'original_model_root': '<PDK_ROOT>', 'model_root': '/olympus/private/pdk',
            'source_decks': {kind: {'sha256': S.sha(raw), 'original_vm_sha256': S.sha(raw)}}}


def case(delta=0, kind='pam4_noiseless'):
    return {'case_id': 'synthetic_case', 'kind': kind, 'delta_ui': delta,
            'noise_seed': 1001 if kind == 'pam4_noise' else None}


class StageTests(unittest.TestCase):
    def test_zero_is_exact_path_rebase_only(self):
        raw = fixture(); out, meta = S.render_deck(raw, admitted(raw), case())
        self.assertEqual(out, raw.replace(b'<PDK_ROOT>', b'/olympus/private/pdk'))
        self.assertEqual(meta['mean_input_delay_s'], 0)
        self.assertEqual(meta['clock_shift_s'], 0)

    def test_signed_skew_fixed_mean_and_values(self):
        raw = fixture(); out, meta = S.render_deck(raw, admitted(raw), case(.5))
        oldp, oldn = S.pwl_block(raw, 'PAM4Vp'), S.pwl_block(raw, 'PAM4Vm')
        p, n = S.pwl_block(out, 'PAM4Vp'), S.pwl_block(out, 'PAM4Vm')
        self.assertEqual(p[5], oldp[5]); self.assertEqual(n[5], oldn[5])
        self.assertEqual(p[4][0], 0); self.assertEqual(n[4][0], 0)
        for k in range(1, len(p[4])):
            self.assertAlmostEqual((p[4][k]+n[4][k])/2, oldp[4][k], delta=1e-24)
            self.assertAlmostEqual(p[4][k]-n[4][k], .5*S.UI, delta=1e-24)
        self.assertIn(b'XCK0 (X_ck0 0) vsource type=pulse', out)
        self.assertIn(b'stop=31n maxstep=200f', out)

    def test_already_rebased_input_is_reversibly_admitted(self):
        raw = fixture(); a = admitted(raw); current = raw.replace(b'<PDK_ROOT>', b'/olympus/private/pdk')
        a['source_decks']['noiseless']['sha256'] = S.sha(current)
        out, meta = S.render_deck(current, a, case())
        self.assertEqual(out, current)

    def test_changed_input_rejected(self):
        raw = fixture()
        with self.assertRaises(ValueError):
            S.render_deck(raw+b'//changed', admitted(raw), case())

    def test_too_short_prehistory_is_rejected(self):
        raw = fixture().replace(b'209p', b'1p')
        with self.assertRaises(ValueError):
            S.render_deck(raw, admitted(raw), case(.5))

    def test_symbolic_PWL_time_is_rejected(self):
        raw = fixture().replace(b'209p', b'T0')
        with self.assertRaises(ValueError):
            S.render_deck(raw, admitted(raw), case(.1))

    def test_noise_changes_only_predeclared_seed_and_delay(self):
        raw = fixture(True); out, meta = S.render_deck(raw, admitted(raw, 'noise'), case(0, 'pam4_noise'))
        expected = raw.replace(b'<PDK_ROOT>', b'/olympus/private/pdk').replace(b'noiseseed=173', b'noiseseed=1001')
        self.assertEqual(out, expected)

    def test_non_model_include_is_rejected(self):
        raw = fixture()+b'include "/some/other/input.scs"\n'
        with self.assertRaises(ValueError):
            S.render_deck(raw, admitted(raw), case())

    def test_out_of_scope_skew_is_rejected(self):
        raw = fixture()
        with self.assertRaises(ValueError):
            S.render_deck(raw, admitted(raw), case(.51))

    def test_tone_contains_valid_dense_points_and_unchanged_STOP(self):
        raw = fixture(); c = case(.5, 'tone_dm')
        c.update(frequency_Hz=56e9, tone_peak_V=.001, measurement_window_s=[.8e-9,1.8e-9],pwl_samples_per_tone_cycle=128)
        out, meta = S.render_deck(raw, admitted(raw), c)
        p = S.pwl_block(out, 'PAM4Vp')
        self.assertGreater(len(p[4]), 1000)
        self.assertLessEqual(max(abs(x) for x in p[5]), .00050000000001)
        self.assertIn(b'stop=31n maxstep=200f', out)

    def test_tone_beyond_STOP_rejected(self):
        raw = fixture(); c = case(0, 'tone_cm')
        c.update(frequency_Hz=1e9,tone_peak_V=.001,measurement_window_s=[.8e-9,40e-9],pwl_samples_per_tone_cycle=128)
        with self.assertRaises(ValueError):
            S.render_deck(raw, admitted(raw), c)


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self.plan = self.root/'plan.json'; self.admission=self.root/'admission.json'; self.approval=self.root/'approval.json'
        self.plan.write_text(json.dumps({'cases':[case()], 'resources': {'cpus_per_case':1,'slurm_time_hours':4}}))
        self.admission.write_text('{}')
        self.valid={'approved':True,'platform':'Olympus','approved_plan_sha256':S.sha(self.plan.read_bytes()),
                    'approved_admission_sha256':S.sha(self.admission.read_bytes()),'allow_existing_VM_deletion':False,
                    'approved_case_ids':['synthetic_case'],'authorization_expiry_utc':'2027-01-01T06:00:00Z'}

    def tearDown(self):
        self.temp.cleanup()

    def call(self, value, now=datetime.datetime(2026,11,11)):
        self.approval.write_text(json.dumps(value))
        return R.approval_guard(self.approval,self.plan,self.admission,0,now)

    def test_default_false_is_fail_closed(self):
        d=dict(self.valid,approved=False)
        with self.assertRaises(ValueError):self.call(d)

    def test_exact_reviewed_scope_can_be_read_without_running(self):
        self.assertEqual(self.call(self.valid)[1]['case_id'],'synthetic_case')

    def test_wrong_plan_hash_rejected(self):
        with self.assertRaises(ValueError):self.call(dict(self.valid,approved_plan_sha256='0'*64))

    def test_unapproved_case_rejected(self):
        with self.assertRaises(ValueError):self.call(dict(self.valid,approved_case_ids=[]))

    def test_job_must_finish_within_user_authorization(self):
        with self.assertRaises(ValueError):self.call(self.valid,datetime.datetime(2027,1,1,5))


class ProbeAndCompletenessTests(unittest.TestCase):
    def test_weighted_phasor_has_correct_units_and_phase(self):
        f=1e9; t=[i*1.001e-12 for i in range(25000)]
        values=[.003*math.sin(2*math.pi*f*x-.31)+.45 for x in t]
        r=T.fit_tone(t,values,f)
        self.assertAlmostEqual(r['amplitude_peak_V'],.003,places=12)
        self.assertAlmostEqual(r['dc_V'],.45,places=12)
        self.assertLess(r['residual_rms_V'],1e-12)

    def test_missing_cases_are_not_passing(self):
        with tempfile.TemporaryDirectory() as tmp:
            r=Q.summarize({'cases':[case()]},Path(tmp))
            self.assertEqual(r['measurement_status'],'INCOMPLETE_NOT_A_PASS')
            self.assertIsNone(r['course_pass'])


if __name__ == '__main__':
    unittest.main()

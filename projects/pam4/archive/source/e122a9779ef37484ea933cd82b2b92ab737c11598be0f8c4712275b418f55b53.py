"""Synthetic positive/negative checks of the signed contrasts with the frozen BIT20 measurements."""
import unittest
from copy import deepcopy
import center_direct as q


def fixture(mode='CENTER'):
    account = q.MODES[mode]
    ctrl, pin = q.CONTROLS[account]
    cases = []
    for i in range(6):
        spec = dict(index=i, study_mode=mode, study_account=account, hold_fF=2.5 if i<3 else 5,
            stimulus=q.HISTORY[i%3], reference_array=ctrl, control_array=ctrl, source_ohm=1,
            intervention_bank=0, open_delay_ps=1.5, hold_dummy_nmos_gate='clock', hold_dummy_nmos_units=1,
            hold_dummy_nmos_width_nm=1500, reference_span_scale=1.02, differential_scale=.7893458881845794,
            fir_base_array='855931', fir_taps=list(q.TAPS), fir_ui_s=1/112e9,
            decision_base_array='855954', center_base_array='856046',
            trim_bits=[5,2,1,0], trim_pq_aF=q.trims(mode))
        rows, codes, raw = [], [], []
        for j, target in enumerate(q.TARGETS):
            start = j/1.75e9
            diff = (target-63.5)*q.LSB
            times = [start+t*1e-12 for t in (38,55,65)]
            node = dict(diff_V=diff, target_error_lsb=0, cm_V=.756855, cm_error_mV=0)
            bits = [int(x) for x in f'{target:07b}']
            witness = {}
            for k, bit in enumerate(bits):
                b = 6-k
                v = {f'q{b}p': .9*bit, f'q{b}n': .9*(1-bit)}
                w = dict(read=dict(time_s=start+q.READ_PS[k]*1e-12, voltage_V=v))
                tag = f'b{b}'
                if tag in q.COMPARE_PS:
                    for point, dt in (('compare',0),('plus5',5)):
                        w[point] = dict(time_s=start+(q.COMPARE_PS[tag]+dt)*1e-12,
                            voltage_V=dict(sensep=.6, sensen=.601), sensep_minus_sensen_V=-.001)
                witness[tag] = w
            rows.append(dict(conversion=j, target_code=target, target_diff_V=diff,
                intended_edges_s=times, measured_edges_s=times.copy(), handoff_at_low=node,
                handoff_at_main=node.copy(), decision_witness=witness, edges_pass=True,
                source_target_pass=True, handoff_diff_pass=True, handoff_cm_pass=True))
            raw.append(dict(conversion=j, bits_msb_to_lsb=bits))
            codes.append(dict(conversion=j, expected_code=target, comparator_code=target,
                registered_565_code=target, comparator_error=0, registered_error=0,
                comparator_registered_agreement=True))
        counts = dict(conversions=12, expected_raw_trials=84, resolved_raw_trials=84,
            available_comparator_codes=12, available_registered_codes=12, comparator_registered_agreements=12,
            wrong_comparator_codes=0, maximum_abs_comparator_code_error=0,
            valid_physical_read_windows=12, valid_common_mode_frames=12)
        checks = dict(all_original_raw_bits_resolved=True, all_comparator_registered_codes_agree=True,
            maximum_abs_code_error_at_most_1=True, wrong_code_limit=True,
            all_original_physical_read_windows_valid=True, all_active_and_readout_common_modes_within_10mV=True)
        front = dict(edges_pass=True, source_target_pass=True, handoff_diff_pass=True, handoff_cm_pass=True,
                     primary_clock_train=True, original_slice_code_gates=True)
        cases.append(dict(case_index=i, design=spec, state='measured', array_id='123456',
            execution_account=account, rows=rows, codes=codes, raw_decisions=raw,
            slice_counts=counts, slice_gate=dict(checks=checks), checks=front,
            clock_train=dict(actual_clock_train_pass=True), stage_case_pass=True))
    return dict(control_array=ctrl, control_report_sha256=pin, stage='A', study_stage='A',
        execution_account=account, status='complete', diagnostic_only=True, accepted_arrays={'A':'123456'},
        planned_cases=6, completed_cases=6, cases=cases, stage_frontend_pass=None, full_112gs_adc_pass=None)


class CenterDirectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base, _ = q.reference()

    def test_both_arms(self):
        for mode in q.MODES:
            original = fixture(mode)
            copy = deepcopy(original)
            out = q.compare(original, self.base)
            self.assertEqual(original, copy)
            self.assertEqual((out['mode'],out['matched_slots_per_reference']), (mode,72))
            self.assertIsNone(out['stage_frontend_pass'])
            self.assertIsNone(out['full_112gs_adc_pass'])
            self.assertEqual(out['original_case_pass'], [True]*6)

    def test_frozen_budget(self):
        c = q.compare(fixture(), self.base)['cases']
        self.assertEqual([a['bit20_budget']['resolved_raw_trials'] for a in c], [84,82,84,84,84,83])
        self.assertEqual([a['bit20_budget']['wrong_registered_codes'] for a in c], [5,7,5,5,5,6])
        self.assertEqual([a['bit20_budget']['comparator_budget_left'] for a in c], [1,None,1,1,1,None])
        self.assertEqual(c[1]['bit20_budget']['registered_budget_left'], -1)
        self.assertEqual(c[1]['trial_budget']['comparator_budget_left'], 6)

    def test_signed_polarity_and_prefix(self):
        s = q.compare(fixture(), self.base)['cases'][1]['slots'][8]
        self.assertEqual(s['same_resolved_prefix'], {'b5':True, 'b2':True, 'b0':True})
        self.assertAlmostEqual(s['trial']['values']['b2_margin0_mV'],180)
        self.assertAlmostEqual(s['trial']['values']['b2_margin1_mV'],-720)
        self.assertAlmostEqual(s['trial']['values']['b2_sense_plus5_mV'],-1)
        self.assertAlmostEqual(s['trial_minus_bit20']['b2_margin0_mV'],96.5202187428,places=6)
        self.assertAlmostEqual(s['trial_minus_bit20']['handoff65_lsb'],-s['bit20']['values']['handoff65_lsb'])
        self.assertIsNone(s['bit20']['comparator_code'])
        self.assertEqual(s['bit20']['registered_565_code'],43)

    def test_coarse_witness(self):
        r = fixture('COARSE')
        s = q.compare(r, self.base)['cases'][4]['slots'][4]
        self.assertEqual(s['same_resolved_prefix'], {'b5':True,'b2':False,'b0':False})
        self.assertEqual(s['trial']['prefix']['b5'], [1])
        self.assertEqual(s['bit20']['registered_565_code'],95)
        self.assertAlmostEqual(s['trial']['values']['b5_sense_plus5_mV'],-1)
        self.assertAlmostEqual(s['trial']['values']['b5_margin1_mV'],180)
        r['cases'][4]['rows'][4]['decision_witness']['b5']['plus5']['time_s'] += 1e-12
        with self.assertRaises(ValueError):
            q.compare(r, self.base)

    def test_interventions(self):
        self.assertEqual(q.trims('CENTER'),dict(b0=[8.3,1.7],b1=[4,6],b2=[6,4],b5=[6,4]))
        self.assertEqual(q.trims('COARSE'),dict(b0=[8.3,1.7],b1=[4,6],b2=[6,4],b5=[1,9]))
        for mode in q.MODES:
            r = fixture(mode)
            r['cases'][1]['design']['trim_pq_aF']['b0'] = [8,2]
            with self.assertRaises(ValueError):
                q.compare(r, self.base)
            r = fixture(mode)
            r['accepted_arrays']['A'] = '856046'
            for c in r['cases']:
                c['array_id'] = '856046'
            with self.assertRaises(ValueError):
                q.compare(r, self.base)

    def test_reference_guard(self):
        bad = deepcopy(self.base)
        bad['cases'][2]['slots'][0]['values']['b0_margin0_mV'] += 1
        with self.assertRaises(ValueError):
            q.compare(fixture(), bad)

    def test_design_guard(self):
        for k, v in (('trim_pq_aF',q.trims('COARSE')), ('fir_taps',q.TAPS[:-1]),
                     ('center_base_array','855954'), ('trim_bits',[5,1,0]),
                     ('decision_base_array','855931'), ('fir_base_array','855954'),
                     ('hold_dummy_nmos_gate','low'), ('study_mode','COARSE')):
            r = fixture()
            r['cases'][4]['design'][k] = v
            with self.assertRaises(ValueError):
                q.compare(r, self.base)

    def test_study_guard(self):
        for k, v in (('control_array','852260'), ('full_112gs_adc_pass',True),
                     ('execution_account','second'), ('completed_cases',5), ('status','partial')):
            with self.assertRaises(ValueError):
                q.compare(dict(fixture(), **{k:v}), self.base)

    def test_timing_and_observations(self):
        for k in ('timing','polarity','aperture','handoff','resolution','target'):
            r = fixture()
            slot = r['cases'][3]['rows'][9]
            w = slot['decision_witness']['b0']
            if k == 'timing': w['read']['time_s'] += 1e-12
            if k == 'polarity': w['compare']['sensep_minus_sensen_V'] *= -1
            if k == 'aperture': slot['measured_edges_s'][1] += 1e-12
            if k == 'handoff': slot['handoff_at_main']['target_error_lsb'] = 1
            if k == 'resolution': w['read']['voltage_V']['q0p'] = .6
            if k == 'target': slot['target_code'] = 4
            with self.assertRaises(ValueError):
                q.compare(r, self.base)

    def test_codes_and_counts(self):
        for k in ('bit','cmp','reg','count','gate'):
            r = fixture()
            c = r['cases'][0]
            if k == 'bit': c['raw_decisions'][4]['bits_msb_to_lsb'][2] = None
            if k == 'cmp': c['codes'][4]['comparator_code'] = 95
            if k == 'reg': c['codes'][4]['registered_565_code'] = 95
            if k == 'count': c['slice_counts']['wrong_comparator_codes'] = 1
            if k == 'gate': c['slice_gate']['checks']['wrong_code_limit'] = False
            with self.assertRaises(ValueError):
                q.compare(r, self.base)


if __name__ == '__main__':
    unittest.main()

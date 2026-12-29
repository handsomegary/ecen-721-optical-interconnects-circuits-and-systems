"""Synthetic positive/negative checks of the signed contrasts with the frozen RETX2 measurements."""
import unittest
from copy import deepcopy
import bridge_direct as q


def fixture(mode='PADISO'):
    account = q.MODES[mode]
    ctrl, pin = q.CONTROLS[account]
    scale = 6/7
    gain = 1.
    cases = []
    for i in range(6):
        spec = dict(index=i, study_mode=mode, study_account=account, hold_fF=2.5 if i<3 else 5,
            stimulus=q.HISTORY[i%3], reference_array=ctrl, control_array=ctrl, source_ohm=1,
            intervention_bank=0, open_delay_ps=1.5, hold_dummy_nmos_gate='clock', hold_dummy_nmos_units=2,
            active_bank_clocked_pmos_units=2, active_bank_pmos_replica_units=2,
            active_bank_parked_nmos_units=0, active_bank_replica_units=0,
            active_bank_clocked_tg_units=0, active_bank_parked_tg_units=0,
            delayed_bank=4, unchanged_banks=list(range(1,8)), primary_tg_parallel=3, cross_replica_units=3,
            track_assist_ohm=None, shunt_ohm=6400.,output_isolated=mode=='PADISO',bitfork_base_array='858007',shunt_location='bank0_differential_drains', control_reference_span_scale=1.02,
            hold_dummy_nmos_width_nm=1500, reference_span_scale=1.02, differential_scale=gain,
            buffer_differential_gain=gain, extra_hold_fF=0., fir_scale=scale,
            fir_base_array='855931', fir_taps=q.coeff(mode), fir_ui_s=1/112e9,
            decision_base_array='855954', center_base_array='856046',
            coarse_base_array='856102', drive_limit_mV=None,
            single_base_array='856171', retx2_base_array='856592',
            bridge_fF=4.4, bridge_connection='cross',b0_cross_p_units_per_side=1,b0_xy_equalizer_units=0,b0_nor_source='decode',localreset_base_array='857603',b0_buffer_p_nm=240,b0_buffer_n_nm=240,
            b4_nor_source='decode',tapshift_base_array='857240',
            input_unilateral=False, unilateral_bank=None,
            unilateral_gain=None, trim_bits=[5,2,1,0], trim_pq_aF=q.trims(mode))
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
            def path(ps):
                return dict(time_s=start+ps*1e-12, phi_V=.45 if ps==38 else 0.,
                            clock_low_both_endpoints=ps>=38.75, nodes={k:node.copy() for k in
                            ('cml_input','cml_output','hold','bus','handoff')})
            release = dict(points={str(ps):path(ps) for ps in (38,38.75,41)},
                           deltas_lsb={span:{k:0 for k in ('cml_input','cml_output','hold','bus')}
                                       for span in ('38.75_to_41','38_to_41')})
            nodes = {k+'_at_'+tag:node.copy() for k in ('source','bus','primary_hold')
                     for tag in ('master','low','main')}
            rows.append(dict(release_witness=release, **nodes,
                sample_path=dict(master=path(38),low=path(55),main=path(65)),
                track_witness=dict(after_standard=path(41)),conversion=j, target_code=target, target_diff_V=diff,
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


class BridgeDirectTests(unittest.TestCase):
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
            self.assertEqual(out['single_base_array'], '856171')
            self.assertEqual(out['retx2_base_array'], '856592')
            self.assertEqual(out['reference_pins'], {'RETX2':q.PIN})
            self.assertEqual(out['bridge_connection'], 'cross')
            self.assertEqual(out['bridge_fF'],4.4)
            self.assertIsNone(out['stage_frontend_pass'])
            self.assertIsNone(out['full_112gs_adc_pass'])
            self.assertEqual(out['original_case_pass'], [True]*6)

    def test_frozen_budget(self):
        c = q.compare(fixture(), self.base)['cases']
        self.assertEqual([a['retx2_budget']['resolved_raw_trials'] for a in c], [82,75,80,84,74,79])
        self.assertEqual([a['retx2_budget']['wrong_registered_codes'] for a in c], [5,11,8,5,11,7])
        self.assertEqual([a['retx2_budget']['comparator_budget_left'] for a in c], [None,None,None,1,None,None])
        self.assertEqual(c[1]['retx2_budget']['registered_budget_left'], -5)
        self.assertEqual(c[1]['trial_budget']['comparator_budget_left'], 6)

    def test_signed_polarity_and_prefix(self):
        s = q.compare(fixture(), self.base)['cases'][1]['slots'][8]
        self.assertEqual(s['same_resolved_prefix'], {'b5':True,'b4':True, 'b2':False, 'b0':False})
        self.assertAlmostEqual(s['trial']['values']['b2_margin0_mV'],180)
        self.assertAlmostEqual(s['trial']['values']['b2_margin1_mV'],-720)
        self.assertAlmostEqual(s['trial']['values']['b2_sense_plus5_mV'],-1)
        self.assertAlmostEqual(s['trial_minus_retx2']['b2_margin0_mV'],19.169778576659,places=6)
        self.assertAlmostEqual(s['trial_minus_retx2']['handoff65_lsb'],-s['retx2']['values']['handoff65_lsb'])
        self.assertIsNone(s['retx2']['comparator_code'])
        self.assertEqual(s['retx2']['registered_565_code'],40)

    def test_retx2_witness(self):
        r = fixture('PADWIRE')
        s = q.compare(r, self.base)['cases'][4]['slots'][4]
        self.assertEqual(s['same_resolved_prefix'], {'b5':True,'b4':False,'b2':False,'b0':False})
        self.assertEqual(s['trial']['prefix']['b5'], [1])
        self.assertEqual(s['retx2']['registered_565_code'],88)
        self.assertAlmostEqual(s['trial']['values']['b5_sense_plus5_mV'],-1)
        self.assertAlmostEqual(s['trial']['values']['b5_margin1_mV'],180)
        r['cases'][4]['rows'][4]['decision_witness']['b5']['plus5']['time_s'] += 1e-12
        with self.assertRaises(ValueError):
            q.compare(r, self.base)

    def test_interventions(self):
        self.assertEqual(q.trims('PADISO'),dict(b0=[8.3,1.7],b1=[4,6],b2=[6,4],b5=[1,9]))
        self.assertEqual(q.trims('PADWIRE'),dict(b0=[8.3,1.7],b1=[4,6],b2=[6,4],b5=[1,9]))
        for mode in q.MODES:
            r = fixture(mode)
            r['cases'][1]['design']['trim_pq_aF']['b0'] = [8,2]
            with self.assertRaises(ValueError):
                q.compare(r, self.base)
            r = fixture(mode)
            r['accepted_arrays']['A'] = '856102'
            for c in r['cases']:
                c['array_id'] = '856102'
            with self.assertRaises(ValueError):
                q.compare(r, self.base)

    def test_bridge_guard(self):
        for mode in q.MODES:
            alt = 'PADISO' if mode=='PADWIRE' else 'PADWIRE'
            for key, bad in (('bridge_connection','ground'),('fir_taps',q.coeff('RETX2')),('b0_cross_p_units_per_side',2),('b0_xy_equalizer_units',1),('b0_nor_source','raw'),('output_isolated',alt=='PADISO'),('bitfork_base_array','858001'),('shunt_ohm',None),('shunt_location','hold'),('b0_buffer_p_nm',500),('b0_buffer_n_nm',500),('localreset_base_array','857597'),('tapshift_base_array','857234'),('b4_nor_source','raw'),('bridge_fF',.2),
                             ('retx2_base_array','856586'),('single_base_array','856287'),
                             ('extra_hold_fF',7.7),('bridge_fF',True),('bridge_fF',1.2),('bridge_fF',4.41)):
                with self.subTest(mode=mode,field=key):
                    r = fixture(mode)
                    r['cases'][3]['design'][key] = bad
                    with self.assertRaises(ValueError):
                        q.compare(r,self.base)
            for job in ('858001','858007','857597','857603','857403','857409','857234','857240','857037','857044','856798','856804','856171','856177','856287','856293','856586','856592'):
                r = fixture(mode)
                r['accepted_arrays']['A'] = job
                for c in r['cases']:
                    c['array_id'] = job
                with self.assertRaises(ValueError):
                    q.compare(r,self.base)

    def test_complete_cell(self):
        for mode in q.MODES:
            for field,bad in (('active_bank_clocked_pmos_units',1),('active_bank_pmos_replica_units',1),
                              ('hold_dummy_nmos_units',1),('hold_dummy_nmos_width_nm',3000),
                              ('unchanged_banks',[1,2,3,4,5,6]),('active_bank_parked_nmos_units',1),
                              ('buffer_differential_gain',.7893458881845794),('differential_scale',.7893458881845794),
                              ('fir_scale',1.),('fir_taps',q.TAPS)):
                with self.subTest(mode=mode,field=field):
                    r = fixture(mode)
                    r['cases'][2]['design'][field] = bad
                    with self.assertRaises(ValueError):
                        q.compare(r,self.base)

    def test_reference_guard(self):
        bad = deepcopy(self.base)
        bad['cases'][2]['slots'][0]['values']['b0_margin0_mV'] += 1
        with self.assertRaises(ValueError):
            q.compare(fixture(), bad)

    def test_design_guard(self):
        for k, v in (('trim_pq_aF',{}), ('fir_taps',q.TAPS[:-1]),
                     ('center_base_array','855954'), ('trim_bits',[5,1,0]),
                     ('decision_base_array','855931'), ('fir_base_array','855954'),
                     ('hold_dummy_nmos_gate','low'), ('study_mode','PADWIRE')):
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

    def test_drive_guard(self):
        for mode in q.MODES:
            for k,v in (('coarse_base_array','856094'),('input_unilateral',True),
                        ('drive_limit_mV',50.),
                        ('unilateral_bank',1),('unilateral_gain',.8)):
                r = fixture(mode)
                r['cases'][2]['design'][k] = v
                with self.assertRaises(ValueError):
                    q.compare(r,self.base)

    def test_release_and_path_guard(self):
        for key in ('clock','off','path','acquisition','timestamp','gate'):
            r = fixture()
            row = r['cases'][0]['rows'][1]
            w = row['release_witness']
            if key=='clock': w['points']['38.75']['clock_low_both_endpoints'] = False
            if key=='off': w['deltas_lsb']['38.75_to_41']['hold'] += .01
            if key=='path': row['sample_path']['main']['nodes']['handoff']['diff_V'] += .01
            if key=='acquisition': row['primary_hold_at_master']['diff_V'] += .01
            if key=='timestamp': row['track_witness']['after_standard']['time_s'] += 1.e-12
            if key=='gate': row['sample_path']['low']['nodes']['cml_input']['cm_V'] += .01
            with self.assertRaises(ValueError):
                q.compare(r,self.base)

    def test_path_contrast(self):
        r = fixture()
        row = r['cases'][1]['rows'][8]
        w = row['release_witness']
        for role in ('cml_input','hold'):
            rec = w['points']['38.75']['nodes'][role]
            rec['diff_V'] += 2*q.LSB
            rec['target_error_lsb'] = 2
            w['deltas_lsb']['38.75_to_41'][role] = -2.
        out = q.compare(r,self.base)
        self.assertEqual(out['matched_apertures'],144)
        s = out['cases'][1]['slots'][8]
        self.assertAlmostEqual(s['trial']['values']['hold_release_lsb'],2.)
        self.assertAlmostEqual(s['trial']['values']['hold_off_lsb'],-2.)
        v = s['retx2']['values']
        self.assertAlmostEqual(v['hold_off_lsb'],v['hold41_lsb']-v['hold38p75_lsb'])
        self.assertAlmostEqual(s['trial_minus_retx2']['hold_off_lsb'],-2.-v['hold_off_lsb'])

    def test_unreadable_code_preserved(self):
        r = fixture('PADWIRE')
        c = r['cases'][0]
        c['rows'][4]['decision_witness']['b5']['read']['voltage_V']['q5p'] = .5
        c['raw_decisions'][4]['bits_msb_to_lsb'][1] = None
        c['codes'][4].update(comparator_code=None,comparator_error=None,comparator_registered_agreement=False)
        c['slice_counts'].update(resolved_raw_trials=83,available_comparator_codes=11,
                                 comparator_registered_agreements=11)
        c['slice_gate']['checks'].update(all_original_raw_bits_resolved=False,
            all_comparator_registered_codes_agree=False,maximum_abs_code_error_at_most_1=False,
            wrong_code_limit=False)
        c['checks']['original_slice_code_gates'] = c['stage_case_pass'] = False
        result = q.compare(r,self.base)['cases'][0]
        self.assertIsNone(result['trial_budget']['comparator_budget_left'])
        self.assertEqual(result['trial_budget']['registered_budget_left'],6)
        self.assertFalse(result['slots'][4]['same_resolved_prefix']['b0'])
        self.assertIsNone(result['slots'][4]['trial']['comparator_code'])


if __name__ == '__main__':
    unittest.main()

"""NQ direct tests, synthetic reports only."""
import unittest
from copy import deepcopy
import nq_direct as q


def synthetic(mode):
    account,ctrl,a,b=q.MODES[mode]
    control,digest=q.PINS[ctrl]
    cases=[]
    for i in range(6):
        spec=dict(index=i,study_account=account,study_mode=mode,hold_fF=2.5 if i<3 else 5,
            stimulus=q.HIST[i%3],intervention_bank=0,source_ohm=1,open_delay_ps=1.5,
            track_assist_ohm=None,differential_scale=.7893458881845794,control_array=control,
            reference_array=control,active_bank_clocked_tg_units=0,active_bank_clocked_pmos_units=1,
            active_bank_parked_nmos_units=1,active_bank_pmos_replica_units=int(mode=='NQPC'),
            active_bank_replica_units=0,active_bank_parked_tg_units=0)
        rows=[]
        for j,code in enumerate(q.TARGETS):
            start=j/1.75e9
            ts=[start+t*q.PS for t in (38,55,65)]
            v=(code-63.5)*q.LSB
            def node(err):
                return dict(diff_V=v+err*q.LSB,cm_V=.756855,target_error_lsb=err)
            pts={k:dict(time_s=start+float(k)*q.PS,nodes=dict(hold=node(0),bus=node(0))) for k in ('37.5','38','41')}
            rows.append(dict(conversion=j,target_code=code,target_diff_V=v,
                intended_edges_s=ts,measured_edges_s=ts,release_witness=dict(points=pts),
                primary_hold_at_low=node(0),primary_hold_at_main=node(0),bus_at_low=node(0),
                bus_at_main=node(0),handoff_at_low=node(.5),handoff_at_main=node(.25),
                source_target_pass=True,edges_pass=True,handoff_diff_pass=True,handoff_cm_pass=True))
        gates=dict(all_original_raw_bits_resolved=True,all_comparator_registered_codes_agree=True,
            maximum_abs_code_error_at_most_1=True,wrong_code_limit=True,
            all_original_physical_read_windows_valid=True,all_active_and_readout_common_modes_within_10mV=True)
        front=dict(edges_pass=True,source_target_pass=True,handoff_diff_pass=True,handoff_cm_pass=True,
                   primary_clock_train=True,original_slice_code_gates=True)
        counts=dict(resolved_raw_trials=84,comparator_registered_agreements=12,wrong_comparator_codes=0,
            valid_physical_read_windows=12,valid_common_mode_frames=12,conversions=12,expected_raw_trials=84)
        cases.append(dict(case_index=i,design=spec,state='measured',array_id='123456',execution_account=account,
            rows=rows,codes=[dict(comparator_error=0)]*12,checks=front,slice_counts=counts,
            clock_train=dict(actual_clock_train_pass=True),stage_case_pass=True,slice_gate=dict(checks=gates)))
    return dict(control_array=control,control_report_sha256=digest,stage='A',study_stage='A',
        execution_account=account,status='complete',diagnostic_only=True,accepted_arrays={'A':'123456'},
        planned_cases=6,completed_cases=6,cases=cases,stage_frontend_pass=None,full_112gs_adc_pass=None)


class DirectTest(unittest.TestCase):
    def setUp(self):
        self.base,_=q.reference()
        self.report=synthetic(self.base['mode'])

    def test_direct_sign_and_order(self):
        before=deepcopy(self.report)
        out=q.compare(self.report,self.base)
        self.assertEqual(before,self.report)
        self.assertEqual(out['matched_slots_per_reference'],72)
        self.assertIsNone(out['stage_frontend_pass'])
        for g in out['groups']:
            a=g['levels'][self.base['mode']]['alternate']
            self.assertEqual(a['same_sign_handoff'],12)
            self.assertAlmostEqual(a['target96_minus_85']['handoff55'],11.)
            self.assertEqual(set(g['trial_minus']),set(self.base['rows']))
            for k,d in g['trial_minus'].items():
                self.assertAlmostEqual(d['metrics']['handoff55']['median'],.5-g['levels'][k]['metrics']['handoff55']['median'])

    def test_direct_study_guards(self):
        for k,value in (('execution_account','wrong'),('completed_cases',5),('control_array','wrong'),
                        ('full_112gs_adc_pass',True),('status','partial')):
            with self.assertRaises(ValueError):
                q.compare(dict(self.report,**{k:value}),self.base)

    def test_direct_slot_guards(self):
        for field in ('mode','timing','target','gate','missing','topology'):
            r=deepcopy(self.report)
            c=r['cases'][2]
            x=c['rows'][2]
            if field=='mode': c['design']['study_mode']='omitted'
            if field=='timing': x['measured_edges_s'][0]+=1e-12
            if field=='target': x['target_code']=0
            if field=='gate': c['stage_case_pass']=False
            if field=='missing': c['rows'].pop()
            if field=='topology': c['design']['active_bank_parked_nmos_units']=0
            with self.assertRaises(ValueError):
                q.compare(r,self.base)

    def test_direct_both_reference_branches(self):
        for mode in q.MODES:
            self.assertEqual(len(q.extract(synthetic(mode),mode)),72)

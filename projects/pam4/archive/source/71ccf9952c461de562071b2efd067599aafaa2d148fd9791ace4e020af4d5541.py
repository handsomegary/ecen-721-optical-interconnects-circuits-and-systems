from bisect import bisect_right
from hashlib import sha256
import json
import tempfile
from uuid import uuid4
import shutil
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import ti_run as runner


class SyntheticScorer:
    @staticmethod
    def validate_trace_arrays(values, nodes, stop_s, strobe_s):
        assert nodes <= set(values)
        assert abs(values['time'][-1]-stop_s) < strobe_s
        return values['time']

    @staticmethod
    def interpolate(grid, values, t):
        i = min(len(grid)-2, max(0,bisect_right(grid,t)-1))
        return values[i] + (values[i+1]-values[i])*(t-grid[i])/(grid[i+1]-grid[i])


def fixture():
    # A 1/4-slot grid with ramps straddling specified crossings. All analog traces use zero differential.
    ui=1/112e9
    dt=ui/4
    frame,phase=64*ui,4*ui
    grid=[j*dt for j in range(12*64*4+1)]
    names=[f'c{b}' for b in range(8)]
    d=dict(case={},slot_s=ui,bank_period_s=8*ui,master_clock_nodes=names,master_clock_node=names[0],
           track_clock_node='main',low_track_clock_node='low',source_pair=['p','n'],bus_pair=['bp','bn'],
           primary_hold_pair=['hp','hn'],handoff_pair=['op','on'],aperture_s=[],track_close_s=[],
           low_track_close_s=[],source_targets_V=[0.]*12)
    w=dict(lsb_V=.1/128,vdd_V=.9,input_cm_V=.7,period_s=frame,strobe_s=dt,stop_s=grid[-1],
           dac_pair=['mp','mn'],conversions=[])
    values={'time':grid}
    for name in ['p','n','bp','bn','hp','hn','op','on','mp','mn']:
        values[name]=[.7]*len(grid)
    def square(period,first):
        return [min(.9,max(0.,.45-.9*((t-first+period/2)%period-period/2)/(2*dt))) for t in grid]
    for bank,name in enumerate(names):
        values[name]=square(8*ui,phase+bank*ui)
    values['main']=square(frame,phase+3*ui)
    values['low']=square(frame,phase+2*ui)
    for i,target in enumerate(runner.TARGETS):
        aperture=frame*i+phase
        d['aperture_s'].append(aperture)
        d['low_track_close_s'].append(aperture+2*ui)
        d['track_close_s'].append(aperture+3*ui)
        w['conversions'].append(dict(index=i,expected_code=target,sample_s=aperture+4*ui,source_diff_V=0.))
    return values,w,d


class MeasuredApertures(unittest.TestCase):
    def test_timing_and_analog_pass_do_not_assert_112_system_pass(self):
        values,w,d=fixture()
        result=runner.observe(values,w,d,SyntheticScorer,True)
        self.assertTrue(result['stage_case_pass'])
        self.assertIsNone(result['full_112gs_adc_pass'])
        self.assertEqual(len(result['rows']),12)
        self.assertGreater(result['clock_train']['measured_count'],700)

    def test_missing_bank_clock_or_bad_primary_phase_blocks_stage(self):
        values,w,d=fixture()
        values['c7']=[0.]*len(values['time'])
        result=runner.observe(values,w,d,SyntheticScorer,True)
        self.assertFalse(result['checks']['primary_clock_train'])
        values['c0']=[.9]*len(values['time'])
        result=runner.observe(values,w,d,SyntheticScorer,True)
        self.assertIsNone(result['rows'][0]['source_at_master'])
        self.assertFalse(result['checks']['edges_pass'])

    def test_closed_sample_source_and_both_handoffs_must_match(self):
        values,w,d=fixture()
        values['p']=[v + .07*w['lsb_V'] for v in values['p']]
        values['op']=[v+.014 for v in values['op']]
        values['on']=[v+.012 for v in values['on']]
        result=runner.observe(values,w,d,SyntheticScorer,True)
        self.assertTrue(result['checks']['edges_pass'])
        for key in ('source_target_pass','handoff_diff_pass','handoff_cm_pass'):
            self.assertFalse(result['checks'][key])
        self.assertFalse(result['stage_case_pass'])

    def test_unresolved_original_slice_fails_even_if_analog_passes(self):
        values,w,d=fixture()
        result=runner.observe(values,w,d,SyntheticScorer,False)
        self.assertFalse(result['stage_case_pass'])
        self.assertFalse(result['checks']['original_slice_code_gates'])

    def test_unqualified_duplicate_or_missing_threshold_crossing(self):
        t=[i*1e-12 for i in range(6)]
        self.assertIsNone(runner.falling_edge(t,[1,0,0,1,0,0],2.5e-12,1.))
        self.assertIsNone(runner.falling_edge(t,[1]*6,2.5e-12,1.))


class StageCoverage(unittest.TestCase):
    def groups(self):
        return {i:runner.ti_design.case_spec(i) for i in runner.CASE_IDS}

    def test_passing_cases_from_different_hardware_cannot_be_combined(self):
        p=self.groups()
        cases={i:{'stage_case_pass': i//3%3 != i%3} for i in p}
        groups=runner.hardware_groups(cases,p)
        self.assertFalse(any(x['stage_group_pass'] for x in groups))
        cases[0]['stage_case_pass']=True
        groups=runner.hardware_groups(cases,p)
        self.assertTrue(groups[0]['stage_group_pass'])

    def test_missing_or_duplicate_history(self):
        p=self.groups()
        self.assertTrue(all(x['stage_group_pass'] is None for x in runner.hardware_groups({},p)))
        p[1]['stimulus']=p[0]['stimulus']
        with self.assertRaisesRegex(ValueError,'Duplicate'):
            runner.hardware_groups({},p)

    @patch.dict(os.environ, {'SLURM_JOB_ID':'151','SLURM_ARRAY_JOB_ID':'150','SLURM_CPUS_PER_TASK':'1',
                             'SLURM_ARRAY_TASK_ID':'5'})
    @patch('ti_run.Path.is_file',return_value=True)
    @patch('ti_run.digest',return_value='abc')
    @patch('ti_run.read',return_value=dict(approval_sha256='abc',state='accepted',job_id='150'))
    def test_only_one_case_per_admitted_array_element(self,*unused):
        self.assertEqual(runner.lane_job(Path('run'),5),('151','150'))
        with self.assertRaisesRegex(ValueError,'element'):
            runner.lane_job(Path('run'),6)

    @patch('ti_run.digest',return_value='wrong')
    def test_wrong_winner_is_rejected_without_solver(self,unused):
        with self.assertRaisesRegex(ValueError,'original TT'):
            runner.historical_winner(Path('wrong'))


class FirstAccountBinding(unittest.TestCase):
    def test_original_receipt_binds_effective_owner_and_home(self):
        tmp = Path(tempfile.gettempdir()).resolve()/('ti112-first-' + uuid4().hex)
        tmp.mkdir()
        self.addCleanup(shutil.rmtree,tmp)
        source = tmp/'ecen720_28nm'/'runs'/runner.FIRST_ROOT
        source.mkdir(parents=True)
        proof = source/'campaign_submission.json'
        proof.write_text(json.dumps({'packet':{'binding':{'owner':'tester','root':str(source)}}}))
        with patch.object(runner,'FIRST_ADMISSION',runner.digest(proof)):
            self.assertEqual(runner.first_account('tester',tmp),sha256(str(tmp).encode()).hexdigest())
            with self.assertRaisesRegex(ValueError,'Effective account'):
                runner.first_account('other',tmp)
            proof.write_text('{}')
            with self.assertRaisesRegex(ValueError,'changed'):
                runner.first_account('tester',tmp)


if __name__=='__main__':
    unittest.main()

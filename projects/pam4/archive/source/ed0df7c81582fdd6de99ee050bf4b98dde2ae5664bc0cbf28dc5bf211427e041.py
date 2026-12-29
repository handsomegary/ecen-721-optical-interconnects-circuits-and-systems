from contextlib import ExitStack, nullcontext
from copy import deepcopy
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import drive_run as run


def put(path,data):
    path.write_text(json.dumps(data),encoding='ascii')


def original_case(i):
    rows = []
    for idx, code in enumerate(run.parent.TARGETS):
        row = dict(conversion=idx,target_code=code,target_diff_V=(code-64)/128.)
        for name in run.case.POINTS:
            row[name] = dict(target_error_lsb=9. if 'handoff' in name else 1.,cm_error_mV=1.)
        rows.append(row)
    checks = dict(edges_pass=True,source_target_pass=True,primary_clock_train=True,handoff_diff_pass=False,
                  handoff_cm_pass=True,original_slice_code_gates=False)
    return dict(case=run.parent.ti_design.case_spec(i),checks=checks,rows=rows,stage_case_pass=False)


def fixture(group=4):
    originals = [original_case(group*3+i) for i in range(3)]
    reduced = deepcopy(originals)
    for index,m in enumerate(reduced):
        m['case']=run.load.load_design.case_spec(group,index)
        for row in m['rows']:
            for aperture in ('low','main'):
                row['handoff_at_'+aperture]['target_error_lsb'] = -6.
    return originals,reduced


def pair(originals,reduced):
    return [run.load.case.paired_measurements(a,b,'pin') for a,b in zip(originals,reduced,strict=True)]


class TriggerTests(unittest.TestCase):
    def test_all_six_aperture_histories_must_improve(self):
        base,new = fixture()
        gate = run.gate(base,new,pair(base,new))
        self.assertEqual(gate['action'],'simulate')
        self.assertEqual(len(gate['apertures']),6)
        new[2]['rows'][9]['handoff_at_main']['target_error_lsb'] = -8.
        evidence = run.gate(base,new,pair(base,new))
        self.assertEqual(evidence['action'],'skip')
        self.assertEqual(evidence['apertures'][5]['peak_improvement_lsb'],1.)

    def test_upstream_pointwise_limits_allow_equality(self):
        base,new = fixture()
        point = new[0]['rows'][3]['primary_hold_at_low']
        point.update(target_error_lsb=2.,cm_error_mV=11.)
        self.assertEqual(run.gate(base,new,pair(base,new))['action'],'simulate')
        for field,val in [('target_error_lsb',2.00001),('cm_error_mV',11.0001)]:
            old=point[field]
            point[field]=val
            self.assertEqual(run.gate(base,new,pair(base,new))['action'],'skip')
            point[field]=old

    def test_control_or_diagnostic_source_and_clocks_must_be_valid(self):
        for key in run.CHECKS:
            for which in range(2):
                data=fixture()
                data[which][1]['checks'][key]=False
                self.assertEqual(run.gate(*data,pair(*data))['reason'],'invalid_source_or_clock')

    def test_missing_or_mismatched_sample_is_not_evidence(self):
        base,new = fixture()
        new[0]['rows'][5]['handoff_at_low']=None
        with self.assertRaises(ValueError):
            run.gate(base,new,pair(base,new))
        new[0]['rows'][5]['target_code']=17
        with self.assertRaises(ValueError):
            pair(base,new)

    def test_full_load_comparison_reports_master_and_unavailable_edges(self):
        base=original_case(12)
        new=deepcopy(base)
        new['case']=run.drive_design.case_spec(0)
        new['rows'][5]['primary_hold_at_master']['target_error_lsb']=-2.1
        new['rows'][0]['handoff_at_main']=None
        pairs=run.case.matched_x2(0,base,new,'expected')
        self.assertAlmostEqual(pairs['comparisons'][5]['primary_hold_at_master']['target_error_lsb']['change'],-3.1)
        self.assertIsNone(pairs['comparisons'][0]['handoff_at_main']['cm_error_mV']['change'])
        with self.assertRaises(ValueError):
            run.case.matched_x2(2,base,new,'wrong case')


class ParentProofTests(unittest.TestCase):
    def setUp(self):
        self.folder=Path(tempfile.gettempdir())/('pam4_drive_test_'+uuid4().hex)
        self.folder.mkdir()
        self.addCleanup(shutil.rmtree,self.folder)
        self.controls=[original_case(i) for i in range(18)]
        self.upstream=dict(cml_receipt_pins=[dict(measurements='pin') for i in range(18)],hold_stage_frontend_pass=None)
        self.approval_file=dict(approved=True,root=str(self.folder),cml_root='source',parent_submission_sha256='hold_ticket')
        put(self.folder/'approval.json',self.approval_file)
        ap=run.digest(self.folder/'approval.json')
        put(self.folder/'submission.json',dict(state='accepted',job_id=run.ARRAY,dependency=run.load.DEPENDENCY,approval_sha256=ap))
        self.app=dict(parent_root=str(self.folder),cml_root='source',parent_approval_sha256=ap,
                      parent_submission_sha256=run.digest(self.folder/'submission.json'))
        self.patches=ExitStack()
        self.addCleanup(self.patches.close)
        self.patches.enter_context(patch.object(run.load,'verified_predecessors',return_value=(self.controls,self.upstream)))

    def choose(self,group):
        choice=dict(action='simulate' if group is not None else 'skip',reason='under-test',cml_group_index=group,candidates=[])
        self.patches.enter_context(patch.object(run.load,'choose',return_value=choice))
        rec=dict(schema=run.load.case.SCHEMA,diagnostic_only=True,parent_array_id=run.load.HOLD_ID,
                 cml_array_id=run.load.CML_ID,parent_submission_sha256='hold_ticket',
                 approval_sha256=self.app['parent_approval_sha256'],**self.upstream,**choice)
        put(self.folder/'selection.json',rec)
        return rec

    def prepare_measured(self,group):
        self.choose(group)
        originals,reduced=fixture(group)
        def check(root,i,g,a):
            self.assertEqual(g,group)
            return dict(array_id=run.ARRAY,case_index=i), reduced[i]
        self.patches.enter_context(patch.object(run.load.case,'checked',side_effect=check))
        for i,paired in enumerate(pair(originals,reduced)):
            d=self.folder/f'case-{i}'
            d.mkdir()
            for name in ('phase_receipt','measurements','retirement_receipt','raw_cleanup_complete'):
                put(d/(name+'.json'),dict(index=i))
            put(d/'paired_to_loaded.json',paired)

    def test_correct_replay_then_reject_changed_pair_or_selection(self):
        self.prepare_measured(4)
        result=run.verified_load(self.app)
        self.assertEqual(result['action'],'simulate')
        self.assertEqual(len(result['parent_terminal_receipts']),3)
        path=self.folder/'case-1'/'paired_to_loaded.json'
        old=path.read_bytes()
        put(path,{})
        with self.assertRaises(ValueError):
            run.verified_load(self.app)
        path.write_bytes(old)
        put(self.folder/'selection.json',{})
        with self.assertRaises(ValueError):
            run.verified_load(self.app)

    def test_other_hardware_group_must_still_have_three_terminal_receipts(self):
        self.prepare_measured(3)
        self.assertEqual(run.verified_load(self.app)['action'],'skip')
        (self.folder/'case-2'/'raw_cleanup_complete.json').unlink()
        with self.assertRaises(FileNotFoundError):
            run.verified_load(self.app)

    def test_upstream_skip_requires_three_valid_receipts(self):
        selected=self.choose(None)
        for i in run.CASES:
            put(self.folder/f'skipped-{i}.json',run.load.skip_record(self.folder,i,str(100+i),run.ARRAY,selected))
        self.assertEqual(run.verified_load(self.app)['action'],'skip')
        receipt=self.folder/'skipped-1.json'
        r=run.read(receipt)
        r['array_id']='999999'
        put(receipt,r)
        with self.assertRaises(ValueError):
            run.verified_load(self.app)


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(tempfile.gettempdir())/('pam4_runtime_test_'+uuid4().hex)
        self.root.mkdir()
        self.addCleanup(shutil.rmtree,self.root)
        put(self.root/'approval.json',{})
        put(self.root/'selection.json',dict(action='skip',reason='measured_gate_false'))
        put(self.root/'submission.json',dict(state='accepted',job_id='700000',parent_array_id=run.ARRAY,
            dependency=run.DEPENDENCY,approval_sha256=run.digest(self.root/'approval.json')))
        self.ctx=ExitStack()
        self.addCleanup(self.ctx.close)
        self.ctx.enter_context(patch.object(run,'verify_approval',return_value={}))
        self.ctx.enter_context(patch.object(run,'selection',side_effect=lambda root,a:run.read(root/'selection.json')))
        self.ctx.enter_context(patch.object(run.parent,'case_lock',side_effect=lambda root,i:nullcontext()))
        self.ctx.enter_context(patch.object(run.parent,'lane_job',side_effect=lambda root,i:(str(700001+i),'700000')))
        self.ctx.enter_context(patch.object(run,'save',side_effect=put))

    def test_skips_are_idempotent_and_never_promote_stage(self):
        with patch.object(run.case,'execute',side_effect=AssertionError('solver launched')):
            for i in run.CASES:
                answer=run.run(self.root,i)
                self.assertEqual(answer,run.run(self.root,i,recover=True))
                self.assertEqual(answer['solver_runs'],0)
        report=run.report(self.root)
        self.assertEqual((report['status'],report['skipped_cases']),('skipped',3))
        self.assertIsNone(report['stage_frontend_pass'])
        self.assertIsNone(report['full_112gs_adc_pass'])

    def test_production_gate_requires_three_measured_histories(self):
        put(self.root/'selection.json',dict(action='simulate'))
        flags=[True,True,False]
        def checked(root,i,approval):
            phase=dict(job_id=str(i+100),array_id='700000',stage_case_pass=flags[i],scoring={},
                       measurements_sha256='measured',matched_x2_sha256='paired')
            return phase,dict(case=run.drive_design.case_spec(i),checks={},clock_train={},rows=[])
        with patch.object(run.case,'checked',side_effect=checked):
            for i in run.CASES:
                self.assertIsNone(run.report(self.root)['stage_frontend_pass'])
                directory=self.root/f'case-{i}'
                directory.mkdir()
                for name in ('phase_receipt','retirement_receipt','matched_x2','raw_cleanup_complete'):
                    put(directory/(name+'.json'),{})
            self.assertIs(run.report(self.root)['stage_frontend_pass'],False)
            flags[2]=True
            out=run.report(self.root)
            self.assertIs(out['stage_frontend_pass'],True)
            self.assertIsNone(out['full_112gs_adc_pass'])


if __name__=='__main__':
    unittest.main()

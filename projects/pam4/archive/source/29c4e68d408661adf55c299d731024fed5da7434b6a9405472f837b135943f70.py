from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
import json
import shutil
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import load_run as run


def fixture(path, record):
    path.write_text(json.dumps(record), encoding='ascii')


def sample(diff=0., cm=0.):
    return dict(target_error_lsb=diff, cm_error_mV=cm)


def controls():
    result = []
    for i in range(18):
        rows = []
        for slot, code in enumerate(run.parent.TARGETS):
            row = dict(conversion=slot, target_code=code, target_diff_V=(code-64)/128.)
            for key in ('primary_hold_at_low','primary_hold_at_main','handoff_at_low',
                        'handoff_at_main','bus_at_master','primary_hold_at_master'):
                row[key] = sample()
            rows.append(row)
        checks = dict(edges_pass=True, source_target_pass=True, primary_clock_train=True,
                      handoff_diff_pass=True, handoff_cm_pass=True, original_slice_code_gates=False)
        result.append(dict(case=run.parent.ti_design.case_spec(i), checks=checks, rows=rows, stage_case_pass=False))
    return result


def observe(data, history, slot, aperture, hold=0., delivered=0., hold_cm=0., delivered_cm=0.):
    row = data[history]['rows'][slot]
    row['primary_hold_at_'+aperture] = sample(hold,hold_cm)
    row['handoff_at_'+aperture] = sample(delivered,delivered_cm)
    data[history]['checks']['handoff_diff_pass'] &= abs(delivered) <= 1.
    data[history]['checks']['handoff_cm_pass'] &= abs(delivered_cm) <= 10.


class LoadSelectionTests(unittest.TestCase):
    def test_upstream_error_and_one_conversion_are_insufficient(self):
        m = controls()
        for slot in range(12):
            observe(m, 1, slot, 'main', hold=5., delivered=-5., hold_cm=15., delivered_cm=15.)
        self.assertEqual(run.choose(m,None)['action'], 'skip')
        for port in ('low','main'):
            observe(m, 0, 4, port, delivered=2., delivered_cm=15.)
        self.assertEqual(run.choose(m,None)['action'], 'skip')
        observe(m, 0, 5, 'low', delivered=1., delivered_cm=10.)
        self.assertEqual(run.choose(m,None)['action'], 'skip')
        observe(m, 0, 5, 'low', hold_cm=1., delivered_cm=-13.)
        chosen = run.choose(m,None)
        self.assertEqual(chosen['cml_group_index'], 0)
        self.assertEqual(chosen['candidates'][0]['witness_slots'], 2)
        self.assertEqual(chosen['candidates'][0]['witnesses'][-1]['field'], 'cm_error_mV')

    def test_any_unhealthy_history_excludes_group(self):
        for check in ('edges_pass','source_target_pass','primary_clock_train'):
            m = controls()
            for slot in (1,2):
                observe(m, 1, slot, 'low', delivered=-3.)
            m[2]['checks'][check] = False
            self.assertEqual(run.choose(m,False)['action'], 'skip')

    def test_deterministic_rank_and_production_success(self):
        m = controls()
        for group, peak, slots in ((0,4.,4),(1,2.,2),(2,2.,3),(3,2.,3)):
            for slot in range(slots):
                observe(m,3*group+2,slot,'main',delivered=peak)
        chosen = run.choose(m,None)
        self.assertEqual([x['group_index'] for x in chosen['candidates']], [2,3,1,0])
        self.assertEqual(chosen['cml_group_index'],2)
        self.assertEqual(run.choose(m,True)['reason'], 'production_frontend_already_passed')
        for x in m[15:]:
            x['checks']['original_slice_code_gates'] = x['stage_case_pass'] = True
        self.assertEqual(run.choose(m,None)['reason'], 'production_frontend_already_passed')

    def test_incomplete_mismatched_or_nonfinite_observations_fail(self):
        for change in ('missing_case', 'scrambled_slot', 'nan', 'missing_aperture'):
            m = controls()
            if change=='missing_case':
                m.pop()
            elif change=='scrambled_slot':
                m[17]['rows'][0]['conversion'] = 1
            elif change=='nan':
                observe(m,3,1,'low',hold=float('nan'))
            else:
                m[0]['rows'][0]['primary_hold_at_main'] = None
            with self.subTest(change=change), self.assertRaises(ValueError):
                run.choose(m,None)

    def test_paired_signed_errors_both_apertures_and_missing_edges(self):
        m = controls()
        observe(m,7,4,'low',hold=-1.,delivered=-5.,hold_cm=8.,delivered_cm=20.)
        loaded = m[7]
        reduced = deepcopy(loaded)
        reduced['case'] = run.load_design.case_spec(2,1)
        row = reduced['rows'][4]
        row['primary_hold_at_low'] = sample(-1.,3.)
        row['handoff_at_low'] = sample(-2.,-25.)
        reduced['rows'][2]['handoff_at_main'] = None
        pair = run.case.paired_measurements(loaded,reduced,'abc')
        self.assertEqual(len(pair['comparisons']),24)
        self.assertEqual(pair['comparisons'][8]['target_error_lsb']['absolute_gap_improvement'],3.)
        self.assertEqual(pair['comparisons'][8]['cm_error_mV']['absolute_error_improvement'],-5.)
        self.assertIsNone(pair['comparisons'][5]['target_error_lsb']['absolute_error_improvement'])
        peaks = pair['peaks']['target_error_lsb']
        self.assertEqual(peaks['valid_pairs'],23)
        self.assertEqual(peaks['largest_improvement'],dict(value=3.,conversion=4,aperture='low'))
        reduced['case']['parent_case_index'] = 6
        with self.assertRaises(ValueError):
            run.case.paired_measurements(loaded,reduced,'abc')


class ParentReplayTests(unittest.TestCase):
    def setUp(self):
        self.tree = Path(tempfile.gettempdir()) / ('pam4_load_test_' + uuid4().hex)
        self.tree.mkdir()
        self.addCleanup(shutil.rmtree,self.tree)
        self.cml = self.tree/'cml'
        self.hold = self.tree/'hold'
        self.cml.mkdir()
        self.hold.mkdir()
        self.metrics = controls()
        self.hold_approval = dict(parent_root=str(self.cml),parent_submission_sha256='cml_ticket',parent_array_id=run.CML_ID)
        fixture(self.hold/'approval.json',self.hold_approval)
        self.approval = dict(cml_root=str(self.cml),parent_root=str(self.hold),
                             parent_approval_sha256=run.digest(self.hold/'approval.json'))
        fixture(self.hold/'submission.json',dict(state='accepted',dependency='afterok:'+run.CML_ID,
                 approval_sha256=self.approval['parent_approval_sha256'],job_id=run.HOLD_ID))
        self.approval['parent_submission_sha256'] = run.digest(self.hold/'submission.json')
        self.mock = ExitStack()
        self.addCleanup(self.mock.close)
        self.mock.enter_context(patch.object(run.hold,'verify_approval',return_value=self.hold_approval))
        self.mock.enter_context(patch.object(run.parent,'verify_approval',return_value={}))
        self.mock.enter_context(patch.object(run.parent,'checked',side_effect=lambda r,i,a:
            (run.read(r/f'case-{i}'/'phase_receipt.json'),self.metrics[i])))

    def prepare_parent_selection(self):
        proofs = []
        for i,m in enumerate(self.metrics):
            d = self.cml/f'case-{i}'
            d.mkdir()
            fixture(d/'measurements.json',m)
            fixture(d/'phase_receipt.json',dict(array_id=run.CML_ID,case_index=i,
                     approval_sha256=run.hold.PARENT_APPROVAL,measurements_sha256=run.digest(d/'measurements.json'),
                     stage_case_pass=m['stage_case_pass']))
            for name in ('retirement_receipt','raw_cleanup_complete'):
                fixture(d/(name+'.json'),dict(case_index=i))
            proofs.append({name:run.digest(d/(name+'.json')) for name in
                           ('phase_receipt','measurements','retirement_receipt','raw_cleanup_complete')})
        chosen = dict(schema=run.hold.case.SCHEMA,parent_array_id=run.CML_ID,
                      parent_approval_sha256=run.hold.PARENT_APPROVAL,parent_submission_sha256='cml_ticket',
                      approval_sha256=self.approval['parent_approval_sha256'],parent_receipt_pins=proofs,
                      **run.hold.choose(self.metrics))
        fixture(self.hold/'selection.json',chosen)
        return chosen

    def test_all_six_parent_skips_and_exact_selection_replay(self):
        chosen = self.prepare_parent_selection()
        self.assertEqual(chosen['action'],'skip')
        for i in range(6):
            fixture(self.hold/f'skipped-{i}.json',run.hold.skip_receipt(self.hold,i,str(123+i),run.HOLD_ID,chosen))
        _,proof = run.verified_predecessors(self.approval)
        self.assertIsNone(proof['hold_stage_frontend_pass'])
        self.assertEqual(proof['hold_skipped_cases'],6)
        self.assertEqual(len(proof['cml_receipt_pins']),18)
        path = self.hold/'selection.json'
        original = path.read_bytes()
        path.write_bytes(original.replace(chosen['reason'].encode(),b'forged_reason'))
        with self.assertRaises(ValueError):
            run.verified_predecessors(self.approval)
        path.write_bytes(original)
        (self.hold/'skipped-5.json').unlink()
        with self.assertRaises(FileNotFoundError):
            run.verified_predecessors(self.approval)

    def test_six_measured_cases_are_grouped_by_three(self):
        observe(self.metrics,1,2,'low',delivered=3.)
        self.metrics[1]['rows'][2]['primary_hold_at_master'] = sample(2.)
        chosen = self.prepare_parent_selection()
        self.assertEqual((chosen['action'],chosen['cml_group_index']),('simulate',0))
        def checked(root,i,group,approval):
            receipt = run.read(root/f'case-{i}'/'phase_receipt.json')
            return receipt,dict(stage_case_pass=receipt['stage_case_pass'])
        self.mock.enter_context(patch.object(run.hold.case,'checked',side_effect=checked))
        for i in range(6):
            d = self.hold/f'case-{i}'
            d.mkdir()
            fixture(d/'phase_receipt.json',dict(case_index=i,array_id=run.HOLD_ID,stage_case_pass=(i<3)))
            for name in ('retirement_receipt','raw_cleanup_complete','measurements'):
                fixture(d/(name+'.json'),dict(case_index=i))
        _,proof = run.verified_predecessors(self.approval)
        self.assertIs(proof['hold_stage_frontend_pass'],True)
        self.assertEqual((proof['hold_completed_cases'],proof['hold_skipped_cases']),(6,0))
        (self.hold/'case-5'/'retirement_receipt.json').unlink()
        with self.assertRaises(FileNotFoundError):
            run.verified_predecessors(self.approval)


if __name__=='__main__':
    unittest.main()

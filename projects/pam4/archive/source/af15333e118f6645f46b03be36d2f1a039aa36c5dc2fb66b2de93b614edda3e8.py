"""Exercise the receipt-dependent CML selection and zero-solver branches."""
from contextlib import nullcontext
from pathlib import Path
from tempfile import gettempdir
from types import SimpleNamespace
from uuid import uuid4
import json
import shutil
import unittest
from unittest.mock import Mock, patch

import hold_run as h


def metrics():
    result=[]
    for idx in range(18):
        checks=dict(edges_pass=True,primary_clock_train=True,source_target_pass=True,
                    handoff_diff_pass=False,handoff_cm_pass=False,original_slice_code_gates=False)
        rows=[]
        for i in range(12):
            row=dict(conversion=i,target_code=h.parent.TARGETS[i])
            row.update({k:{'target_error_lsb':0.} for k in ('primary_hold_at_master','bus_at_master',*h.PORTS)})
            rows.append(row)
        result.append(dict(case=h.parent.ti_design.case_spec(idx), rows=rows, checks=checks,stage_case_pass=False))
    return result


def qualify(data,group,worst):
    p, alt, multi=data[3*group:3*group+3]
    p['checks']['handoff_diff_pass']=True
    for m in (p,alt,multi):
        m['checks']['handoff_cm_pass']=True
    row=alt['rows'][3]
    row['primary_hold_at_master']['target_error_lsb']=3.
    row['handoff_at_low']['target_error_lsb']=worst
    return row


class SelectionTests(unittest.TestCase):
    def test_complete_parent_group_stops_afterok_solver(self):
        data=metrics()
        qualify(data,0,4.)
        for m in data[3:6]:
            m['checks']={key:True for key in m['checks']}
            m['stage_case_pass']=True
        self.assertEqual(h.choose(data)['reason'],'parent_frontend_already_passed')

    def test_no_measured_driver_solution_skips(self):
        data=metrics()
        self.assertEqual(h.choose(data)['reason'],'parent_has_no_qualified_hold_limited_group')
        qualify(data,1,4.)
        data[5]['checks']['handoff_cm_pass']=False
        self.assertEqual(h.choose(data)['action'],'skip')

    def test_sign_bus_and_history_must_support_hold_hypothesis(self):
        for node,value in (('bus_at_master',1.1),('primary_hold_at_master',-3.),('handoff_at_low',0.8)):
            with self.subTest(node=node):
                data=metrics()
                r=qualify(data,0,4.)
                r[node]['target_error_lsb']=value
                self.assertEqual(h.choose(data)['action'],'skip')
        data=metrics();qualify(data,0,4.)
        data[0]['rows'][3]['primary_hold_at_master']['target_error_lsb']=2.5
        self.assertEqual(h.choose(data)['action'],'skip')

    def test_rank_minimizes_worst_dynamic_error_then_plateau_then_index(self):
        data=metrics()
        qualify(data,2,5.);qualify(data,4,3.);qualify(data,0,3.)
        self.assertEqual(h.choose(data)['cml_group_index'],0)
        data[0]['rows'][0]['handoff_at_main']['target_error_lsb']=.5
        selection=h.choose(data)
        self.assertEqual(selection['cml_group_index'],4)
        self.assertEqual(selection['candidates'][0]['witnesses'][0]['conversion'],3)

    def test_missing_parent_case_is_error(self):
        with self.assertRaises(ValueError):
            h.choose(metrics()[:-1])

    def test_selection_lock_waits_for_concurrent_array_elements(self):
        root=Path(gettempdir())/('hold-lock-'+uuid4().hex)
        root.mkdir();self.addCleanup(shutil.rmtree,root)
        lock=SimpleNamespace(LOCK_EX=2, LOCK_NB=4, LOCK_UN=8, flock=Mock())
        with patch.dict('sys.modules', {'fcntl':lock}):
            with h.selection_lock(root):
                self.assertEqual(lock.flock.call_args.args[1],lock.LOCK_EX)
            self.assertEqual(lock.flock.call_args.args[1],lock.LOCK_UN)

    def test_cached_selection_is_tied_to_the_checked_parent_measurements(self):
        root=Path(gettempdir())/('hold-select-'+uuid4().hex)
        root.mkdir();self.addCleanup(shutil.rmtree,root)
        src=root/'parent'
        src.mkdir()
        (root/'approval.json').write_text('{}')
        data=metrics()
        qualify(data,2,4.)
        for idx,m in enumerate(data):
            folder=src/f'case-{idx}';folder.mkdir()
            (folder/'measurements.json').write_text(json.dumps(m))
            (folder/'phase_receipt.json').write_text(json.dumps(dict(array_id=h.PARENT_ID, case_index=idx,
                approval_sha256=h.PARENT_APPROVAL, stage_case_pass=m['stage_case_pass'],
                measurements_sha256=h.digest(folder/'measurements.json'))))
            for leaf in ('retirement_receipt','raw_cleanup_complete'):
                (folder/(leaf+'.json')).write_text('{}')
        def source_checked(where,i,approval):
            d=where/f'case-{i}'
            return h.read(d/'phase_receipt.json'), h.read(d/'measurements.json')
        def save_once(path,value):
            if not path.exists():
                path.write_text(json.dumps(value))
            h.need(h.read(path)==value,'Changed proof')
        approval=dict(parent_root=str(src),parent_submission_sha256='a'*64)
        with patch.object(h,'selection_lock',return_value=nullcontext()), \
             patch.object(h.parent,'verify_approval',return_value={}), \
             patch.object(h.parent,'checked',side_effect=source_checked) as checked, \
             patch.object(h.parent,'save',side_effect=save_once):
            self.assertEqual(h.selection(root,approval)['cml_group_index'],2)
            self.assertEqual(checked.call_count,18)
            self.assertEqual(h.selection(root,approval)['cml_group_index'],2)
            self.assertEqual(checked.call_count,18)
            (src/'case-2'/'measurements.json').write_text('{}')
            with self.assertRaisesRegex(ValueError,'receipt mismatch'):
                h.selection(root,approval)

    def test_physical_evidence_must_bind_the_selected_branch(self):
        # Check physically constructed input, rather than emulating a new solver.
        for group in [1,4]:
            data,meta=h.hold_design.build(group,2)
            self.assertEqual(meta['diagnostic']['case'],h.hold_design.case_spec(group,2))
        self.assertNotEqual(h.hold_design.build(1,2)[0],h.hold_design.build(4,2)[0])

    def test_skip_receipt_is_bound_to_accepted_array_and_original_approval(self):
        root=Path(gettempdir())/('hold-skip-'+uuid4().hex)
        root.mkdir();self.addCleanup(shutil.rmtree,root)
        (root/'selection.json').write_text('{}')
        (root/'approval.json').write_text('{}')
        chosen={'action':'skip','reason':'parent_frontend_already_passed','cml_group_index':None}
        with patch.object(h,'verify_approval',return_value={}), patch.object(h,'selection',return_value=chosen), \
             patch.object(h.parent,'lane_job',return_value=('107','100')), \
             patch.object(h.parent,'case_lock',return_value=nullcontext()), \
             patch.object(h.parent,'save',side_effect=lambda p,v:p.write_text(json.dumps(v))), \
             patch.object(h.case,'execute') as sim:
            result=h.run(root,4)
            sim.assert_not_called()
        self.assertEqual(result['solver_runs'],0)
        ticket={'state':'accepted','dependency':'afterok:788760','approval_sha256':h.digest(root/'approval.json'),
                'job_id':'100'}
        (root/'submission.json').write_text(json.dumps(ticket))
        self.assertEqual(h.checked_skip(root,4,chosen),result)
        ticket['job_id']='200';(root/'submission.json').write_text(json.dumps(ticket))
        with self.assertRaises(ValueError):
            h.checked_skip(root,4,chosen)


if __name__=='__main__':
    unittest.main()

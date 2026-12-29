"""Local file/mock tests for the reference interlock, retirement and winner.

These tests neither load private models nor invoke a scheduler/solver.
"""

import copy
import importlib.util
import json
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace
import unittest
import uuid
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
try:
    spec = importlib.util.spec_from_file_location('tested_near_campaign', HERE/'near_campaign.py')
    near = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(near)
finally:
    sys.path.pop(0)


def store(path, value):
    path.write_text(json.dumps(value, sort_keys=True)+'\n', encoding='utf-8')


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = HERE/('test_near_runner_'+uuid.uuid4().hex)
        self.temp.mkdir()
        self.addCleanup(shutil.rmtree, self.temp)
        self.root = self.temp/'run'; self.root.mkdir()
        self.manifest = self.temp/'manifest.txt'; self.manifest.write_text('frozen\n')
        self.addCleanup(patch.stopall)
        patch.object(near, 'MANIFEST', self.manifest).start()
        (self.root/'selection').mkdir()
        for index in (0, 4): store(self.root/'selection'/f'candidate-{index:05d}.json', {'candidate':index})
        self.approval = {'approved':True, 'selected_ids':[0,4], 'selection_manifest_sha256':'a'*64}
        store(self.root/'approval.json', self.approval)
        self.batch = {'receipts':{0:{'candidate_id':0},4:{'candidate_id':4}}}
        self.portable = b'portable fixture\n'
        self.build = (self.portable, {'wave':{}})
        self.campaign = SimpleNamespace(variants=SimpleNamespace(
            build=Mock(return_value=self.build), variant_spec=Mock(return_value={'fixture':True})),
            write_record=lambda p,v:store(p,v), atomic_new=self.atomic_new)
        self.baseline = {'local':('local fixture',), 'full':('full fixture',)}

    def atomic_new(self, path, value):
        if path.exists(): return False
        store(path,value)
        return True

    def phase(self, phase, index, *, passed=False):
        directory = near.phase_dir(self.root,phase,index)
        directory.mkdir(parents=True)
        (directory/'bench.scs').write_text('local fake bench\n')
        for name in ('execution_intent.json','spectre.log','runner_stdout.log'):
            (directory/name).write_text('fixture evidence\n')
        portable = 'b'*64
        checks={name:passed for name in ('all_original_raw_bits_resolved',
            'all_comparator_registered_codes_agree','maximum_abs_code_error_at_most_1','wrong_code_limit',
            'all_original_physical_read_windows_valid','all_active_and_readout_common_modes_within_10mV')}
        total=12 if phase=='full' else 10
        measured=dict(mode=phase,formal_full_tt_screen_applicable=phase=='full',
            counts=dict(conversions=total,expected_raw_trials=total*7,resolved_raw_trials=total*7,
                available_comparator_codes=total,available_registered_codes=total,
                comparator_registered_agreements=total,valid_physical_read_windows=total,
                valid_common_mode_frames=total,maximum_abs_comparator_code_error=0,wrong_comparator_codes=0),
            codes=[{'conversion':i}for i in range(total)],
            gate=dict(full_tt_pass=passed,passed=passed,checks=checks,
                      failed_checks=[] if passed else list(checks)))
        receipt = dict(candidate_id=index,portable_deck_sha256=portable,phase=phase,
            build_manifest_sha256=near.digest(self.manifest),tran_sha256='c'*64,
            scoring=measured)
        store(directory/near.RECEIPT,receipt)
        case = dict(candidate_id=index,phase=phase,portable_deck_sha256=portable,
                    approval_sha256=near.digest(self.root/'approval.json'),
                    source_local_receipt_sha256=near.digest(self.root/'selection'/f'candidate-{index:05d}.json'),
                    slurm_job_id='100')
        store(directory/'case.json',case)
        inventory = [dict(path='raw/tranResponse.tran',bytes=10,sha256='c'*64)]
        status = dict(status='spectre_completed',exit_code=0,slurm_job_id='100',
                      case_sha256=near.digest(directory/'case.json'),design_source_sha256=near.digest(self.manifest),
                      input_deck_sha256_before=near.digest(directory/'bench.scs'),
                      input_deck_sha256_after=near.digest(directory/'bench.scs'),raw_inventory=inventory)
        store(directory/'run_status.json',status)
        store(directory/'retirement_receipt.json',dict(
            output_sha256={name:near.digest(directory/name)for name in near.EVIDENCE},retired_raw_inventory=inventory))
        store(directory/'raw_cleanup_complete.json',dict(
            retirement_receipt_sha256=near.digest(directory/'retirement_receipt.json'),retired_bytes=10))
        return receipt

    def reference_marker(self):
        expected=dict(matched=True,approval_sha256=near.digest(self.root/'approval.json'),
            selection_manifest_sha256=self.approval['selection_manifest_sha256'],
            original_sha256=near.digest(self.root/'selection'/'candidate-00000.json'),
            replay_sha256=near.digest(near.phase_dir(self.root,'local',0)/near.RECEIPT),differences=[])
        store(self.root/'REFERENCE.json',expected)
        return expected

    def success_marker(self,index):
        value=dict(candidate_id=index,
            full_receipt_sha256=near.digest(near.phase_dir(self.root,'full',index)/near.RECEIPT),
            reference_sha256=near.digest(self.root/'REFERENCE.json'),
            approval_sha256=near.digest(self.root/'approval.json'))
        store(self.root/'SUCCESS.json',value)
        return value

    def run_patches(self):
        patch.object(near,'verify_approval',return_value=self.approval).start()
        patch.object(near.selection_io,'load_selection',return_value=self.batch).start()
        patch.object(near,'execution_job',return_value='100').start()
        patch.object(near,'dependencies',return_value=(self.campaign,SimpleNamespace(),self.baseline)).start()
        patch.object(near.selection_io,'verify_candidate_input',return_value=True).start()
        patch.object(near.scoring,'eligible',return_value=True).start()

    def test_checked_phase_demands_complete_hashes_and_finished_raw_retirement(self):
        receipt=self.phase('full',4,passed=True)
        self.assertEqual(near.checked_phase(self.root,'full',4),receipt)
        directory=near.phase_dir(self.root,'full',4)
        (directory/'raw').mkdir()
        with self.assertRaisesRegex(ValueError,'RAW retirement'):near.checked_phase(self.root,'full',4)
        (directory/'raw').rmdir()
        (directory/'spectre.log').write_text('changed after retirement\n')
        with self.assertRaisesRegex(ValueError,'phase provenance'):near.checked_phase(self.root,'full',4)

    def test_reference_proof_rejects_numerical_mismatch_even_with_matched_marker(self):
        self.phase('local',0)
        expected=self.reference_marker()
        with patch.object(near.scoring,'reference_matches',return_value=True):
            self.assertEqual(near.reference_proof(self.root,self.approval,self.batch),expected)
        with patch.object(near.scoring,'reference_matches',return_value=False):
            with self.assertRaisesRegex(ValueError,'exact verified match'):
                near.reference_proof(self.root,self.approval,self.batch)
        changed=dict(expected,differences=[{'field':'codes'}]);store(self.root/'REFERENCE.json',changed)
        with patch.object(near.scoring,'reference_matches',return_value=True):
            with self.assertRaises(ValueError):near.reference_proof(self.root,self.approval,self.batch)

    def test_reference_run_mismatch_records_differences_and_does_not_retire_or_admit_full(self):
        self.run_patches()
        replay=self.phase('local',0)
        with patch.object(near,'collect',return_value=replay) as collect, \
             patch.object(near,'differences',return_value=[{'field':'codes','source':1,'replay':2}]), \
             patch.object(near.scoring,'reference_matches',return_value=False), \
             patch.object(near,'retire') as retire:
            with self.assertRaisesRegex(ValueError,'Reference differs'):near.run(self.root,'reference')
        self.assertEqual(collect.call_args.args[2],'local')
        retire.assert_not_called()
        self.assertFalse(near.read(self.root/'REFERENCE.json')['matched'])
        self.assertFalse((self.root/'SUCCESS.json').exists())

    def test_full_reference_failure_prevents_dependencies_build_and_solver(self):
        self.run_patches()
        with patch.object(near,'reference_proof',side_effect=ValueError('bad replay')), \
             patch.object(near,'dependencies') as deps,patch.object(near,'collect') as collect:
            with self.assertRaisesRegex(ValueError,'bad replay'):near.run(self.root,'full',0)
        deps.assert_not_called();collect.assert_not_called()

    def test_only_validated_winner_can_skip_a_new_full_phase(self):
        self.phase('local',0);self.reference_marker()
        receipt=self.phase('full',4,passed=True)
        marker=self.success_marker(4)
        self.assertEqual(near.winner(self.root,self.approval),marker)
        self.run_patches()
        with patch.object(near,'reference_proof',return_value={}),patch.object(near,'collect') as collect:
            self.assertEqual(near.run(self.root,'full',0),{'skipped_after_tt_pass':0})
        collect.assert_not_called()
        # A marker with the right shape cannot turn failed original gates into a win.
        receipt['scoring']['gate']['checks']['all_original_raw_bits_resolved']=False
        with patch.object(near,'checked_phase',return_value=receipt):
            with self.assertRaisesRegex(ValueError,'formal measurements'):near.winner(self.root,self.approval)

    def test_failed_full_is_retired_and_reported_without_a_success_marker(self):
        self.run_patches()
        receipt=self.phase('full',0,passed=False)
        events=[]
        with patch.object(near,'reference_proof',return_value={}),patch.object(near,'winner',return_value=None), \
             patch.object(near,'collect',side_effect=lambda *args:(events.append('collect')or receipt)), \
             patch.object(near,'retire',side_effect=lambda *args:events.append('retire')), \
             patch.object(near,'checked_phase',side_effect=lambda *args:(events.append('check')or receipt)):
            result=near.run(self.root,'full',0)
        self.assertEqual(events,['collect','retire','check'])
        self.assertFalse(result['gate']['full_tt_pass'])
        self.assertFalse((self.root/'SUCCESS.json').exists())

    def test_full_success_is_published_after_retirement_and_then_validated(self):
        self.run_patches()
        receipt=self.phase('full',0,passed=True)
        store(self.root/'REFERENCE.json',{'matched':True})
        events=[]
        def publish(path,value):
            events.append('publish');store(path,value);return True
        self.campaign.atomic_new=publish
        def winner(*args):
            events.append('winner')
            return {'validated':True} if (self.root/'SUCCESS.json').exists()else None
        with patch.object(near,'reference_proof',return_value={}),patch.object(near,'winner',side_effect=winner), \
             patch.object(near,'collect',return_value=receipt), \
             patch.object(near,'retire',side_effect=lambda *args:events.append('retire')), \
             patch.object(near,'checked_phase',side_effect=lambda *args:(events.append('check')or receipt)):
            near.run(self.root,'full',0)
        self.assertEqual(events,['winner','retire','check','publish','winner'])
        self.assertTrue((self.root/'SUCCESS.json').exists())

    def test_report_after_expiry_uses_readonly_authority_and_validated_reference(self):
        self.phase('local',0);marker=self.reference_marker()
        self.phase('full',0,passed=False)
        with patch.object(near,'verify_approval',return_value=self.approval) as verify, \
             patch.object(near.selection_io,'load_selection',return_value=self.batch), \
             patch.object(near.scoring,'reference_matches',return_value=True):
            report=near.report(self.root)
        verify.assert_called_once_with(self.root,for_execution=False)
        self.assertTrue(report['reference_verified'])
        self.assertEqual([r['state']for r in report['results']],['scored','not_run'])
        self.assertIsNone(report['winner'])

    def test_retire_writes_verified_evidence_before_deleting_only_mock_phase_raw(self):
        self.phase('full',4,passed=False)
        directory=near.phase_dir(self.root,'full',4)
        # Exercise the wrapper ordering with a mock retirement implementation.
        # The real dependency's file-identity checks are covered in its own tests.
        (directory/'retirement_receipt.json').unlink()
        (directory/'raw_cleanup_complete.json').unlink()
        raw=directory/'raw';raw.mkdir()
        transient=raw/'tranResponse.tran';transient.write_text('mock trace')
        calls=[]
        def cleanup(common,path,inventory,receipt_path):
            calls.append('cleanup')
            record=near.read(receipt_path)
            self.assertEqual(record['retired_raw_inventory'],inventory)
            self.assertEqual(record['output_sha256'],{name:near.digest(directory/name)for name in near.EVIDENCE})
            self.assertFalse((directory/'raw_cleanup_complete.json').exists())
            transient.unlink();raw.rmdir()
        campaign=SimpleNamespace(write_record=lambda p,v:store(p,v),retire_raw=cleanup)
        near.retire(directory,campaign,SimpleNamespace(common=object()))
        self.assertEqual(calls,['cleanup'])
        self.assertFalse(raw.exists())
        self.assertEqual(near.read(directory/'raw_cleanup_complete.json')['retired_bytes'],10)
        self.assertFalse(near.checked_phase(self.root,'full',4)['scoring']['gate']['full_tt_pass'])

    def test_full_pass_flag_cannot_hide_unresolved_bits_or_wrong_count(self):
        measured=self.phase('full',4,passed=True)['scoring']
        self.assertTrue(near.full_pass(measured))
        for key,value in (('resolved_raw_trials',83),('wrong_comparator_codes',7),
                          ('comparator_registered_agreements',11),('maximum_abs_comparator_code_error',2)):
            with self.subTest(key=key):
                changed=copy.deepcopy(measured);changed['counts'][key]=value
                with self.assertRaisesRegex(ValueError,'formal measurements'):near.full_pass(changed)
        changed=copy.deepcopy(measured);changed['gate']['full_tt_pass']='true'
        with self.assertRaises(ValueError):near.full_pass(changed)


if __name__=='__main__':unittest.main()

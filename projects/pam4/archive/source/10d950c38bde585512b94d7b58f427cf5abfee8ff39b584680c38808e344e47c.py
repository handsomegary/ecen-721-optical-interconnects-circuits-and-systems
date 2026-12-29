"""Focused source-pin, finite-cutoff, diversity and transfer-consumer tests."""

import copy
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
from types import SimpleNamespace
import unittest
import uuid
from unittest.mock import patch

import near_selection as selection


@contextmanager
def temporary_workspace():
    parent=Path(__file__).resolve().parent
    folder=parent/('.selection-test-'+uuid.uuid4().hex)
    folder.mkdir()
    try:yield folder
    finally:
        assert folder.resolve().parent==parent and folder.name.startswith('.selection-test-')
        shutil.rmtree(folder)


def phase(index,portable_sha):
    checks={key:True for key in ('all_original_raw_bits_resolved','all_comparator_registered_codes_agree',
        'maximum_abs_code_error_at_most_1','all_original_physical_read_windows_valid',
        'all_active_and_readout_common_modes_within_10mV','all_local_bit1_raw_resets_valid')}
    checks['wrong_code_limit']=False
    checks['conversion8_exact42_with_unmodified_ideal_prefix']=False
    ordered=('all_original_raw_bits_resolved','all_comparator_registered_codes_agree',
        'maximum_abs_code_error_at_most_1','wrong_code_limit','all_original_physical_read_windows_valid',
        'all_active_and_readout_common_modes_within_10mV','conversion8_exact42_with_unmodified_ideal_prefix',
        'all_local_bit1_raw_resets_valid')
    checks={key:checks[key]for key in ordered}
    codes=[];raw=[]
    for j,(expected,error) in enumerate(zip(selection.EXPECTED_CODES,selection.ERROR_VECTOR)):
        word=expected+error
        codes.append(dict(conversion=j,expected_code=expected,comparator_code=word,registered_565_code=word,
            comparator_error=error,registered_error=error,comparator_registered_agreement=True))
        raw.append(dict(conversion=j,bits_msb_to_lsb=[(word>>bit)&1 for bit in range(6,-1,-1)]))
    counts=dict(conversions=10,expected_raw_trials=70,resolved_raw_trials=70,available_comparator_codes=10,
        available_registered_codes=10,comparator_registered_agreements=10,wrong_comparator_codes=6,
        maximum_abs_comparator_code_error=1,valid_physical_read_windows=10,valid_common_mode_frames=10,valid_local_raw_resets=10)
    score=dict(schema='pam4_sar7_campaign_scoring_v1',mode='local',counts=counts,codes=codes,raw_decisions=raw,
        decision_rail_levels_V=[.18,.72],formal_full_tt_screen_applicable=False,local_interlock_verified=False,
        gate=dict(checks=checks,failed_checks=[k for k,v in checks.items()if not v],passed=False,
                  local_fixture_pass=False,full_tt_pass=None))
    score['physical_read_windows']=[dict(conversion=j,valid=True,reset_V=0.,track_V=0.,conv_V=0.,minimum_original_clock_V=.9)for j in range(10)]
    score['common_mode_records']=[dict(conversion=j,valid=True,active_last_read_change_mV=-4.,readout_565_change_mV=5.)for j in range(10)]
    score['local_reset_records']=[dict(conversion=j,valid=True,raw_pair_V=[0.,0.],at_s=j*1e-9,original_clock_V=0.)for j in range(10)]
    return dict(candidate_id=index,phase='local',portable_deck_sha256=portable_sha,
        build_manifest_sha256=selection.SOURCE_MANIFEST_SHA,tran_sha256='a'*64,scoring=score)


def variant(index):
    return dict(index=index,tier='targeted_control'if index<2 else'bounded_cross',drive_mask='none'if index%2==0 else'b0',
        bridge_trim_percent=0 if index<3 else 4,front_shift_ps=index,msb_extra_setup_ps=0,
        b1_compare_delay_ps=0,b0_compare_delay_ps=index%3,b1_assist_offset_ps=10)


def fake_campaign():
    def build(_source,_wave,index,full=False):
        return f'portable-{index}'.encode(),dict(wave={'test':index})
    variants=SimpleNamespace(build=build,variant_spec=variant)
    return SimpleNamespace(variants=variants,approval_record=lambda root,approved:dict(approved=approved))


def write_json(path,obj):
    path.write_bytes(selection._json_bytes(obj))


def make_candidate(root,index,campaign):
    directory=root/f'lane-{index%5}'/f'candidate-{index:05d}';local=directory/'local';local.mkdir(parents=True)
    portable,meta=campaign.variants.build(None,None,index);digest=selection.sha_bytes(portable)
    receipt=phase(index,digest);write_json(local/'phase_receipt.json',receipt)
    bench=b'private source bytes remain source-only\n';(local/'bench.scs').write_bytes(bench)
    case=dict(schema=selection.SOURCE_CAMPAIGN_SCHEMA,candidate_id=index,phase='local',variant=variant(index),
        portable_deck_sha256=digest,bench_sha256=selection.sha_bytes(bench),wave=meta['wave'],local_receipt_sha256=None)
    write_json(local/'case.json',case)
    intent=dict(format=selection.SOURCE_CAMPAIGN_SCHEMA,case_id=f'{index}_local',
        case_sha256=selection.sha_file(local/'case.json'),design_source_sha256=selection.SOURCE_MANIFEST_SHA)
    write_json(local/'execution_intent.json',intent)
    status=dict(intent,status='spectre_completed',exit_code=0,
        input_deck_sha256_before=case['bench_sha256'],input_deck_sha256_after=case['bench_sha256'])
    write_json(local/'run_status.json',status)
    outputs={name:selection.sha_file(local/name)for name in
        ('phase_receipt.json','case.json','execution_intent.json','run_status.json','bench.scs')}
    retirement=dict(output_sha256=outputs,retired_raw_inventory=[dict(sha256='a'*64,bytes=123)],solver_exit=None)
    write_json(local/'retirement_receipt.json',retirement)
    write_json(local/'raw_cleanup_complete.json',dict(retirement_receipt_sha256=selection.sha_file(local/'retirement_receipt.json'),retired_bytes=123))
    result=dict(candidate_id=index,variant=variant(index),local_passed=False,full_passed=False,
        local_receipt_sha256=selection.sha_file(local/'phase_receipt.json'),full_receipt_sha256=None)
    write_json(directory/'result.json',result)
    for path in directory.rglob('*'):
        if path.is_file():os.utime(path,(1,1))
    return directory


class NearSelectionTests(unittest.TestCase):
    def test_only_exact_two_failed_prefilters_and_error_vector_admitted(self):
        receipt=phase(0,'b'*64);self.assertTrue(selection.validate_receipt(receipt,0,'b'*64))
        altered=copy.deepcopy(receipt);altered['scoring']['raw_decisions'][8]['bits_msb_to_lsb'][-1]=0
        with self.assertRaisesRegex(ValueError,'Raw decisions'):selection.validate_receipt(altered,0,'b'*64)
        altered=copy.deepcopy(receipt);altered['scoring']['gate']['checks']['all_original_raw_bits_resolved']=False
        with self.assertRaisesRegex(ValueError,'failures beyond'):selection.validate_receipt(altered,0,'b'*64)
        altered=copy.deepcopy(receipt);altered['portable_deck_sha256']='c'*64
        with self.assertRaisesRegex(ValueError,'provenance'):selection.validate_receipt(altered,0,'b'*64)
        altered=copy.deepcopy(receipt);altered['scoring']['common_mode_records'][0]['readout_565_change_mV']=11.
        with self.assertRaisesRegex(ValueError,'Common-mode valid flag'):selection.validate_receipt(altered,0,'b'*64)

    def test_selection_is_deterministic_category_first_and_reference_required(self):
        records=[dict(candidate_id=i,variant=variant(i))for i in range(6)]
        selected=selection.select_candidates(records,5)
        self.assertEqual(selected[0]['candidate_id'],0)
        self.assertEqual(selected,selection.select_candidates(list(reversed(records)),5))
        self.assertEqual(len({r['candidate_id']for r in selected}),5)
        self.assertNotEqual(selected[1]['variant']['tier'],records[0]['variant']['tier'])
        with self.assertRaisesRegex(ValueError,'Reference'):selection.select_candidates(records[1:])

    def test_genuine_all_unresolved_scalar_counts_are_noneligible_not_malformed(self):
        import near_scoring
        receipt=phase(0,'b'*64);score=receipt['scoring']
        for word,bits in zip(score['codes'],score['raw_decisions']):
            word.update(comparator_code=None,comparator_error=None,comparator_registered_agreement=False)
            bits['bits_msb_to_lsb']=[None]*7
        score['counts'].update(resolved_raw_trials=0,available_comparator_codes=0,
            comparator_registered_agreements=0,wrong_comparator_codes=0,maximum_abs_comparator_code_error=None)
        for key in ('all_original_raw_bits_resolved','all_comparator_registered_codes_agree',
                    'maximum_abs_code_error_at_most_1','wrong_code_limit',
                    'conversion8_exact42_with_unmodified_ideal_prefix'):
            score['gate']['checks'][key]=False
        score['gate']['failed_checks']=[key for key,value in score['gate']['checks'].items()if not value]
        self.assertFalse(near_scoring.eligible(receipt,0,'b'*64,selection.SOURCE_MANIFEST_SHA))

    def test_export_consumer_cutoff_and_cross_account_input_pins(self):
        with temporary_workspace()as temporary:
            work=Path(temporary).resolve();home=work/'source_home'
            root=home/'ecen720_28nm'/'runs'/selection.SOURCE_ROOT_BASENAME;root.mkdir(parents=True)
            campaign=fake_campaign();write_json(root/'approval.json',dict(approved=True))
            for index in range(4):make_candidate(root,index,campaign)
            # A completed-looking newer result cannot enter this finite historical selection.
            future=selection._timestamp(selection.CUTOFF_UTC).timestamp()+10
            os.utime(root/'lane-3'/'candidate-00003'/'result.json',(future,future))
            bundle=work/'export'
            with patch.object(selection,'_campaign',return_value=(campaign,{'local':(None,None)})),patch.object(Path,'home',return_value=home):
                saved=selection.export_source(root,bundle,work/'dependency',limit=5)
            loaded=selection.load_selection(bundle)
            self.assertEqual(saved['completed_candidate_count'],3)
            self.assertEqual(saved['eligible_candidate_count'],3)
            self.assertEqual(set(loaded['selected_ids']),{0,1,2})
            self.assertFalse(json.loads((bundle/'source-capture.json').read_bytes())['is_original_0217_atomic_snapshot'])
            self.assertEqual(loaded['source_account_fingerprint'],hashlib.sha256(str(home.resolve()).encode()).hexdigest())
            self.assertEqual((bundle/'candidate-00000.json').read_bytes(),
                (root/'lane-0'/'candidate-00000'/'local'/'phase_receipt.json').read_bytes())
            self.assertFalse(any(p.suffix=='.scs'or'raw'in p.name for p in bundle.iterdir()))
            self.assertTrue(selection.verify_candidate_input(loaded,0,b'portable-0',variant(0)))
            with self.assertRaisesRegex(ValueError,'SHA differs'):
                selection.verify_candidate_input(loaded,0,b'portable-other',variant(0))
            (bundle/'candidate-00000.json').write_bytes(b'{}\n')
            with self.assertRaisesRegex(ValueError,'hash differs'):selection.load_selection(bundle)

    def test_same_basename_outside_current_home_is_rejected_before_dependency_read(self):
        with temporary_workspace()as temporary:
            work=Path(temporary).resolve();fake=work/selection.SOURCE_ROOT_BASENAME;fake.mkdir()
            home=work/'home';home.mkdir()
            with patch.object(Path,'home',return_value=home),patch.object(selection,'_campaign')as load:
                with self.assertRaisesRegex(ValueError,'exact canonical source'):
                    selection.export_source(fake,work/'export',work/'dependency')
                load.assert_not_called()

    def test_source_retirement_and_live_input_mutations_rejected(self):
        with temporary_workspace()as temporary:
            root=Path(temporary).resolve()/selection.SOURCE_ROOT_BASENAME;root.mkdir();campaign=fake_campaign()
            directory=make_candidate(root,0,campaign)
            self.assertEqual(selection._attest_candidate(root,0,campaign,{'local':(None,None)})[0]['candidate_id'],0)
            (directory/'local'/'raw').mkdir()
            with self.assertRaisesRegex(ValueError,'retirement'):selection._attest_candidate(root,0,campaign,{'local':(None,None)})
            (directory/'local'/'raw').rmdir();(directory/'local'/'bench.scs').write_bytes(b'changed source')
            with self.assertRaisesRegex(ValueError,'output changed'):selection._attest_candidate(root,0,campaign,{'local':(None,None)})


if __name__=='__main__':unittest.main()

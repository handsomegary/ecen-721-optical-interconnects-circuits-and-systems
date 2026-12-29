"""Check the gated transfer runner, its immutable inputs, and durable observations."""

from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import shutil
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import patch
from uuid import uuid4

import test_metrics
import transfer


def write_new(path, value):
    with path.open('x', encoding='ascii', newline='\n') as stream:
        json.dump(value, stream, allow_nan=False)


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parent / ('transfer_test_' + uuid4().hex)
        self.root.mkdir()
        self.addCleanup(self.remove_fixture)
        self.mocks = ExitStack()
        self.addCleanup(self.mocks.close)
        write_new(self.root/'approval.json', {'approved': True})
        manifest = self.root/'manifest'
        manifest.write_bytes(b'reviewed-inputs\n')
        self.mocks.enter_context(patch.object(transfer, 'MANIFEST', manifest))

    def remove_fixture(self):
        if self.root.resolve(strict=True).parent != Path(__file__).resolve().parent:
            raise ValueError('Unexpected test fixture path')
        shutil.rmtree(self.root)

    def mock(self, name, **kwargs):
        return self.mocks.enter_context(patch.object(transfer, name, **kwargs))

    def test_actual_seven_physical_builds_keep_the_same_full_probe_and_stimulus(self):
        pins = set()
        base, ref = transfer.build(0)
        self.assertEqual(hashlib.sha256(base).hexdigest(), transfer.audit.BASELINE_PORTABLE_SHA)
        for index in transfer.builder.case_ids():
            data, meta = transfer.build(index)
            pins.add(hashlib.sha256(data).hexdigest())
            self.assertEqual(meta['diagnostic']['case']['index'], index)
            self.assertEqual(meta['wave'], ref['wave'])
            self.assertTrue(transfer.metrics.required_nodes() <= {'time', *meta['wave']['saved_signals']})
        self.assertEqual(len(pins), 7)

    def test_mismatch_keeps_control_raw_and_records_difference(self):
        directory = self.root/'case-0'
        directory.mkdir()
        raw = directory/'raw'
        raw.mkdir()
        (raw/'transient').write_bytes(b'fixture')
        pin = 'a'*64
        old = Obj(full_pass=lambda r:False,
                  differences=lambda a,b:[dict(field='codes[10].comparator_code', source=127, replay=126)])
        self.mock('actual_job', return_value='100')
        self.mock('verify_approval', return_value={})
        self.mock('environment', return_value=(None,old,Obj(write_record=write_new),None,None,None))
        self.mock('winner',return_value=None)
        self.mock('previous_control',return_value={'portable_deck_sha256':pin,'scoring':{'gate':{'passed':False}}})
        self.mock('collect', return_value={'portable_sha256':pin,'scoring':{'gate':{'passed':False}}})
        retire = self.mock('retire')
        with self.assertRaisesRegex(ValueError,'mismatch'):
            transfer.run(self.root,0)
        retire.assert_not_called()
        self.assertTrue((raw/'transient').is_file())
        self.assertTrue(transfer.read(self.root/'CONTROL_MISMATCH.json')['differences'])
        self.assertFalse((self.root/'CONTROL.json').exists())

    def test_unverified_control_never_starts_variant_solver(self):
        self.mock('actual_job', return_value='103')
        self.mock('verify_approval', return_value={})
        self.mock('environment', return_value=(None,None,None,None,None,None))
        self.mock('winner', return_value=None)
        self.mock('control_proof', side_effect=ValueError('changed reference measurements'))
        solve = self.mock('collect')
        with self.assertRaisesRegex(ValueError,'changed reference'):
            transfer.run(self.root,3)
        solve.assert_not_called()

    def test_verified_first_pass_skips_all_remaining_work_in_this_element(self):
        self.mock('actual_job', return_value='104')
        self.mock('verify_approval', return_value={})
        self.mock('winner', return_value={'case_index':3, 'full_sha256':'c'*64})
        solve = self.mock('collect')
        self.assertEqual(transfer.run(self.root,4), dict(skipped=4,reason='verified TT pass'))
        solve.assert_not_called()

    def test_capture_binds_build_formal_and_analog_observations_before_cleanup(self):
        # This checks the normal collect/retire/checked path with synthetic voltages
        # and a fake solver. No network, PDK, scheduler, or external binary is used.
        values, wave, formal = test_metrics.fixture()
        formal['counts']={'conversions':12}
        formal['gate']={'passed':False}
        wave['saved_signals']=sorted(transfer.metrics.required_nodes()-{'time'})
        content=b'EXAMPLE-INPUT-TOKEN'
        portable=hashlib.sha256(content).hexdigest()
        approval=dict(portable_sha256={'0':portable})
        self.mock('build',return_value=(content,{'diagnostic':{'case':0},'wave':wave}))
        traceraw=b'unit-test-raw'
        tracepin=hashlib.sha256(traceraw).hexdigest()
        review=Obj(gm_center64=Obj(BASE=Obj(MODEL_TOKEN='TOKEN')),RAW_NAME='raw/tranResponse.tran')
        review.safe_raw=lambda *a,**kw:Obj(values=values,sha256=tracepin,sweep_names=['time'],
                                            unit=lambda n:'s' if n=='time' else 'V')
        origin=Obj(model_preflight=Obj(verify_private_kit=lambda *a:{'model_root':'SYNTHETIC'}),
                   verify_effective_scale=lambda *a:None)

        def solve(directory, input_sha, info, *args, **kwargs):
            self.assertEqual(input_sha,transfer.digest(directory/'bench.scs'))
            (directory/'raw').mkdir()
            (directory/'raw'/'tranResponse.tran').write_bytes(traceraw)
            for name in ('spectre.log','runner_stdout.log'):
                (directory/name).write_bytes(b'test observations')
            write_new(directory/'execution_intent.json', info)
            status=dict(info, status='spectre_completed', exit_code=0, slurm_job_id='990',
                        input_deck_sha256_before=input_sha, input_deck_sha256_after=input_sha,
                        raw_inventory=[{'path':'raw/tranResponse.tran','sha256':tracepin,'bytes':len(traceraw)}])
            write_new(directory/'run_status.json', status)
            return status

        def clean(common, directory, inventory, proof):
            attested=transfer.read(proof)['output_sha256']
            self.assertEqual(attested['measurements.json'],transfer.digest(directory/'measurements.json'))
            self.assertEqual(transfer.read(directory/'phase_receipt.json')['measurements_sha256'],
                             attested['measurements.json'])
            self.assertEqual(transfer.read(directory/'phase_receipt.json')['paired_sha256'],
                             attested['paired_to_control.json'])
            self.assertEqual(transfer.digest(directory/'raw'/'tranResponse.tran'),inventory[0]['sha256'])
            (directory/'raw'/'tranResponse.tran').unlink()
            (directory/'raw').rmdir()

        common=Obj(run_classic=solve,environment=lambda:(None,{}))
        source=Obj(base=Obj(run=Obj(__globals__={'original':origin}),review=review),
                   common=common,score=test_metrics.Score)
        campaign=Obj(write_record=write_new, retire_raw=clean, SOLVER_TIMEOUT=480, RAW_FILE_BYTES=150000000,
                     MAX_RAW_TOTAL_BYTES=180000000)
        old=Obj(scoring=Obj(required_nodes=lambda:frozenset({'time'}),score_full=lambda *a:formal))
        self.mock('environment',return_value=(None,old,campaign,source,None,None))
        self.mocks.enter_context(patch.dict(os.environ, PAM4_PDK_ROOT=str(self.root)))
        result=transfer.collect(self.root,0,'990',approval)
        directory=self.root/'case-0'
        self.assertTrue((directory/'raw').is_dir())
        self.assertEqual(result['scoring']['evaluation_authority'],transfer.SCHEMA)
        self.assertEqual(result['portable_sha256'],portable)
        measured=transfer.read(directory/'measurements.json')
        self.assertEqual(measured['frames'][10]['trials'][-1]['decision'],1)
        paired=transfer.read(directory/'paired_to_control.json')
        self.assertTrue(all(r['delta_compare_held_lsb']==0. for r in paired['rows']))
        self.assertEqual(result['transient_sha256'],tracepin)
        transfer.retire(self.root,0)
        self.assertEqual(transfer.checked(self.root,0,approval),result)
        self.assertFalse((directory/'raw').exists())
        (directory/'measurements.json').write_bytes(b'{}\n')
        with self.assertRaises(ValueError):
            transfer.checked(self.root,0,approval)

    def test_success_marker_is_published_after_completed_scoring_and_cleanup(self):
        approval={}
        directory=self.root/'case-3'
        directory.mkdir()
        write_new(self.root/'CONTROL.json', {'matched':True})
        write_new(directory/'phase_receipt.json', {'test_pin':True})
        self.mock('actual_job', return_value='103')
        self.mock('verify_approval',return_value=approval)
        self.mock('winner',side_effect=[None, {'case_index':3}])
        self.mock('control_proof',return_value={'matched':True})
        calls=[]
        ret={'scoring':{'gate':{'full_tt_pass':True},'counts':{'conversions':12}}}
        self.mock('collect',side_effect=lambda *a:calls.append('collect') or ret)
        self.mock('retire',side_effect=lambda *a:calls.append('retire'))
        self.mock('checked',side_effect=lambda *a:calls.append('checked') or ret)
        campaign=Obj(atomic_new=lambda path,value:calls.append('winner') or write_new(path,value))
        self.mock('environment',return_value=(None,Obj(full_pass=lambda s:True),campaign,None,None,None))
        result=transfer.run(self.root,3)
        self.assertEqual(result['case_index'],3)
        self.assertEqual(calls,['collect','retire','checked','winner'])
        self.assertEqual(transfer.read(self.root/'SUCCESS.json')['full_sha256'],
                         transfer.digest(directory/'phase_receipt.json'))


if __name__ == '__main__':
    unittest.main()

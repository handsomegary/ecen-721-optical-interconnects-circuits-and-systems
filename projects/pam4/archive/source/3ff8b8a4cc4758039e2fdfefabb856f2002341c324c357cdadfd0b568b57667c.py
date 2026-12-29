"""Exercise retained-run evidence and both collectors with synthetic native PSF."""

from contextlib import ExitStack, nullcontext
import os
from pathlib import Path
from shutil import copyfileobj
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import c0_payload_rescore as rescore


formal = rescore.formal
review = rescore.review
common = rescore.common


def write_fixture(path, meta, names):
    spec = meta['clock_spec']
    clocks = {'X_ck0':spec['primary_clocks'][0]}
    clocks.update({'B%d_ck%d' % (c['bank'],c['branch']):c for c in spec['secondary_clocks']
                   if 'B%d_ck%d' % (c['bank'],c['branch']) in names})
    master = clocks.pop('X_ck0')
    pulses = [('X_ck0',master['first_rise_midpoint_s'],master['first_fall_midpoint_s'],master['period'])]
    pulses += [(name,row['first_open_midpoint_s'],row['first_close_midpoint_s'],row['period_s'])
               for name,row in clocks.items()]
    strobe = spec['strobe_period_s']
    static = ''.join(f'"{name}" .21\n' for name in names if name not in clocks and name!='X_ck0')
    with path.open('x',encoding='ascii',newline='\n') as stream:
        stream.write('TYPE\n"sec" FLOAT DOUBLE PROP("units" "s")\n"scalar" FLOAT DOUBLE\n'
                     'SWEEP\n"time" "sec"\nTRACE\n')
        stream.write(''.join(f'"{name}" "scalar"\n' for name in names))
        stream.write('VALUE\n')
        for index in range(round(meta['stop_s']/strobe)+1):
            time = index*strobe
            stream.write(f'"time" {time:.17g}\n')
            for name,on,off,period in pulses:
                value = .9 if time>=on and (time-on)%period<off-on else 0.
                stream.write(f'"{name}" {value}\n')
            stream.write(static)
        stream.write('END\n')


def exclusive_copy(source, target):
    with Path(source).open('rb') as src, Path(target).open('xb') as dst:
        copyfileobj(src,dst)


class PayloadReplayTest(unittest.TestCase):
    def test_original_collection_then_window_rescore(self):
        job = rescore.EXPECTED_JOBS[0]
        _, meta = formal.deck.render(*job)
        names = review.save_names((review.R5/'quiet.scs').read_text(encoding='ascii'))
        ffe = dict(normalization_training_mean_V=0.,normalization_training_centered_RMS_V=.01,
                   weights_on_normalized_input=[0.]*8+[1.]+[0.]*8,bias_in_target_symbol_units=0.)
        threshold = dict(polarity=1.,thresholds_V=[-.02,0.,.02],class_means_strictly_ordered=True)
        detectors = dict(raw_FFE=ffe,ADC_FFE=ffe,raw_three_threshold=threshold,
                         ADC_three_threshold=threshold,ADC_fullscale_differential_Vpp=.1)
        score = rescore.formal_score
        calibration = dict(schema=score.CALIBRATION_SCHEMA,phase=-1,historical_frozen_sha256=review.FROZEN_SHA,
                           fit_tx_symbol_indices=list(score.FIT),fit_read_cutoff_s=score.FIT_READ_CUTOFF_S,
                           selections={name:dict(lag=2,last_train_read_s=3.9e-9,detectors=detectors)
                                       for name in score.aligned.PLANES})
        with TemporaryDirectory(prefix='c0-native-replay-') as folder, ExitStack() as stack:
            root = Path(folder).resolve()
            if os.name=='nt':
                stack.enter_context(patch.object(os,'getuid',return_value=root.stat().st_uid,create=True))
                stack.enter_context(patch.object(os,'link',side_effect=exclusive_copy))
                stack.enter_context(patch.object(formal.original,'lock_case',return_value=nullcontext()))
                resource = SimpleNamespace(RLIMIT_FSIZE=1,RUSAGE_CHILDREN=2,
                                           getrusage=lambda _:SimpleNamespace(ru_maxrss=280000))
                stack.enter_context(patch.dict(sys.modules,{'resource':resource}))
            stack.enter_context(patch.dict(os.environ,SLURM_JOB_ID='789'))
            stack.enter_context(patch.object(formal.original.model_preflight,'verify_private_kit',
                                              return_value={'model_root':'/fixture/model-kit'}))
            pins = {'selected_phase.json':'a'*64,'selected_codes.json':'b'*64}
            directory,_ = formal.stage_case(root,job,root,pins)
            (directory/'.study_owned').write_text('789\n',encoding='ascii')

            def stub_solver(argv, *,cwd,**_):
                self.assertEqual(argv[1:],formal.original.ARGUMENTS)
                (cwd/'spectre.log').write_text('scalefactor = 0.900\nSpectre completes with 0 errors\n',encoding='ascii')
                (cwd/'raw').mkdir()
                write_fixture(cwd/review.RAW_NAME,meta,names)
                return SimpleNamespace(returncode=0)

            with patch.object(common.subprocess,'run',side_effect=stub_solver) as solver:
                common.run_classic(directory,common.sha(directory/'bench.scs'),
                    dict(format=formal.SCHEMA,case_id=meta['case_id'],case_sha256=common.sha(directory/'case.json'),
                         design_source_sha256=common.sha(formal.MANIFEST),selection_files_sha256=pins),
                    formal.TIMEOUT_S,'/fixture/spectre',{})
                original = formal.collect(root,job,calibration,pins)
                functions = review.collect_r5.original_functions(review.R5/'source_dir')
                case_id, result = rescore.measure_case(root,job,calibration,pins,functions,{'time',*names})
            solver.assert_called_once()
            self.assertEqual(case_id,meta['case_id'])
            self.assertEqual(result['tran_sha256'],original['tran_sha256'])
            self.assertEqual(result['original_measurement_sha256'],common.sha(directory/formal.MEASURE))
            for plane, scores in result['planes'].items():
                self.assertEqual(scores['full']['symbol_errors'],formal.metric(original,plane)['symbol_errors'])
                self.assertEqual(scores['late_rescore']['sample_count'],176)
                self.assertGreaterEqual(scores['late_rescore']['first_ffe_input_read_s'],rescore.CUTOFF_S)


if __name__=='__main__':
    unittest.main()

"""Exercise the runner and native-shaped PSF collection with a stub solver."""

from contextlib import ExitStack, nullcontext
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

import sar7_run as sar


def write_test_psf(path, wave):
    names = sorted(sar.score.required_traces(wave)-{'time'})
    rows = {0.: {}, wave['stop_s']: {}}
    for row in wave['conversions']:
        rows[row['sample_s']] = {'srcp': .45+row['source_diff_V']/2, 'srcn': .45-row['source_diff_V']/2}
        end_values = rows.setdefault(row['end_s'],{})
        for trial, pair in zip(row['trials'], row['code_pairs'], strict=True):
            output = [.9,0.] if row['expected_code']>>trial['bit']&1 else [0.,.9]
            for t in (trial['compare_s']+1e-12,trial['read_s']):
                rows[t] = dict(zip(trial['cmp_pair'],output))
            rows[trial['pre_s']] = {}
            rows[trial['compare_s']] = {}
            end_values.update(zip(pair,output))
    pieces = ['TYPE','"seconds" FLOAT DOUBLE PROP("units" "s")','"real" FLOAT DOUBLE',
              'SWEEP','"time" "seconds"','TRACE',*(f'"{n}" "real"' for n in names),'VALUE']
    for timestamp, values in sorted(rows.items()):
        pieces.append(f'"time" {timestamp:.17g}')
        pieces.extend(f'"{n}" {values.get(n,.45)}' for n in names)
    path.write_text('\n'.join([*pieces,'END','']),encoding='ascii')


class SarRunnerTest(unittest.TestCase):
    def test_task_record_and_collect_only_use_one_solver_invocation(self):
        case = sar.common.read(sar.PLAN)['cases'][0]
        _, metadata = sar.build(case)
        wave = metadata['wave']
        with TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder).resolve()
            resource = SimpleNamespace(RLIMIT_FSIZE=1,RUSAGE_CHILDREN=2,setrlimit=lambda *_:None,
                                       getrusage=lambda _:SimpleNamespace(ru_maxrss=4096))
            stack.enter_context(patch.dict(sys.modules,{'resource':resource}))
            stack.enter_context(patch.dict(os.environ,{'SLURM_JOB_ID':'758820'}))
            stack.enter_context(patch.object(sar.common,'checked_root',return_value=root))
            stack.enter_context(patch.object(sar.common,'environment',return_value=('/test/spectre',{})))
            stack.enter_context(patch.object(sar.original.model_preflight,'verify_private_kit',
                                             return_value={'model_root':'/test/private-kit'}))
            if os.name=='nt':
                stack.enter_context(patch.object(os,'getuid',return_value=root.stat().st_uid,create=True))
                stack.enter_context(patch.object(sar,'lock_case',return_value=nullcontext()))
                def exclusive_copy(source, target):
                    with Path(target).open('xb') as stream:
                        stream.write(Path(source).read_bytes())
                stack.enter_context(patch.object(os,'link',side_effect=exclusive_copy))

            def solver(argv, *,cwd,preexec_fn,**_):
                self.assertEqual(argv[1:],sar.original.ARGUMENTS)
                preexec_fn()
                raw = cwd/'raw'
                raw.mkdir()
                write_test_psf(raw/'tranResponse.tran.tran',wave)
                (cwd/'spectre.log').write_bytes(b'scalefactor = 0.90\nSpectre completes with 0 errors\n')
                return SimpleNamespace(returncode=0)

            mock = stack.enter_context(patch.object(sar.common.subprocess,'run',side_effect=solver))
            manifest = root/'manifest.txt'
            manifest.write_bytes(b'Fixture manifest\n')
            stack.enter_context(patch.object(sar,'MANIFEST',manifest))
            approval = root/'approval.json'
            sar.common.write_new(approval,dict(approved=True,platform='Olympus',campaign=sar.SCHEMA,
                                               case_ids=[case['case_id']],design_source_sha256=sar.common.sha(manifest)))
            report = sar.run(root,case,root,approval)
            self.assertTrue(report['logic_smoke_pass'])
            self.assertEqual(report['slurm_task_id'],'758820')
            self.assertEqual(report['tested_conversions'],12)
            self.assertEqual(sar.collect(root,case),report)
            mock.assert_called_once()
            saved = root/case['case_id']/'raw'/'tranResponse.tran.tran'
            self.assertEqual(sar.common.sha(saved),report['tran_sha256'])


if __name__ == '__main__':
    unittest.main()

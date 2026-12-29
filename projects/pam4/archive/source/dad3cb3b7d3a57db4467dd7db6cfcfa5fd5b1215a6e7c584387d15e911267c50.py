"""Stage, run or collect the Project #6 standalone SAR slice diagnostic."""

import argparse
from functools import partial
import hashlib
import os
from pathlib import Path
import re
import sys
import tempfile


ROOT = Path(__file__).resolve().parent
ORIGINAL = Path(os.environ.get('PAM4_C0_ORIGINAL_PACKAGE',
    ROOT.parent/'PAM4_PNSKEW_LP_GMTAP_C0_RUN_20261115')).resolve()
ORIGINAL_SHA = '35d3c9d50b1ef54cdcef09cc58b7aa361783eefb54692e635a8e233331aa59e0'
if hashlib.sha256((ORIGINAL/'SHA256SUMS.txt').read_bytes()).hexdigest()!=ORIGINAL_SHA:
    raise ValueError('Wrong original C0 dependency')
sys.path.insert(0,str(ORIGINAL))
import c0_run as original
from recover_bias import payload
from recover_switch64 import lock_case

import sar7_native as native
import sar7_score as score


common = original.common
review = original.review
PLAN = ROOT/'PLAN.json'
MANIFEST = ROOT/'SHA256SUMS.txt'
SCHEMA = 'pam4_r5_sar7_slice_v1'
TIMEOUT_S = 1200
MEASUREMENT = 'measurements.json'


def build(case):
    source, metrics = native.build(case,review.R5/'quiet.scs')
    bench = source.encode('ascii') if isinstance(source,str) else source
    return bench, dict(case=case, wave=metrics, portable_sha256=hashlib.sha256(bench).hexdigest())


def verify():
    for line in MANIFEST.read_text(encoding='ascii').splitlines():
        digest,name = line.split('  ',1)
        path = ROOT/name
        common.need(path.resolve().is_relative_to(ROOT) and common.sha(path)==digest, 'Package file differs: '+name)
    original.verify_package()
    plan = common.read(PLAN)
    common.need(plan['schema']==SCHEMA, 'Wrong SAR slice plan')
    for case in plan['cases']:
        source, _ = build(case)
        common.need((ROOT/'decks'/(case['case_id']+'.scs')).read_bytes()==source, 'Reviewed deck differs: '+case['case_id'])
    return plan['cases']


def stage(root, case, model_root):
    source, meta = build(case)
    proof = original.model_preflight.verify_private_kit(model_root,'tt')
    token = review.gm_center64.BASE.MODEL_TOKEN.encode('ascii')
    model = proof['model_root'].encode('utf-8')
    bench = source.replace(token,model)
    common.need(source.count(token)==1 and bench.replace(model,token)==source, 'Nonreversible model root substitution')
    stage_record = dict(meta, model_preflight=proof, bench_sha256=hashlib.sha256(bench).hexdigest())
    directory = root/case['case_id']
    if directory.exists():
        common.need(directory==directory.resolve(strict=True) and common.read(directory/'case.json')==stage_record
                    and (directory/'bench.scs').read_bytes()==bench, 'Existing staged case differs')
    else:
        directory.mkdir()
        with (directory/'bench.scs').open('xb') as stream:
            stream.write(bench)
        common.write_new(directory/'case.json',stage_record)
    return directory


def verify_approval(case, path):
    approval = common.read(path)
    ids = approval.get('case_ids', [])
    allowed = {row['case_id'] for row in common.read(PLAN)['cases']}
    common.need(approval['approved'] is True and approval['platform']=='Olympus'
                and approval['campaign']==SCHEMA and isinstance(ids,list)
                and len(ids)==len(set(ids)) and set(ids)<=allowed and case['case_id'] in ids
                and common.sha(MANIFEST)==approval['design_source_sha256'], 'Approval must cover this SAR slice manifest and case')


def evidence(case, directory):
    _, meta = build(case)
    names = ('bench.scs','case.json','run_status.json','execution_intent.json','spectre.log','.study_owned')
    hashes = {n:common.sha(common.owned_file(directory,directory/n)[0]) for n in names}
    staged = common.read(directory/'case.json')
    status = common.read(directory/'run_status.json')
    intent = common.read(directory/'execution_intent.json')
    job = (directory/'.study_owned').read_text(encoding='ascii').strip()
    common.need(all(staged.get(k)==v for k,v in meta.items()) and staged['bench_sha256']==hashes['bench.scs']
                and status['status']=='spectre_completed' and status['exit_code']==0
                and all(status.get(k)==v for k,v in intent.items())
                and intent['format']==SCHEMA and intent['case_id']==case['case_id']
                and intent['design_source_sha256']==common.sha(MANIFEST) and intent['case_sha256']==hashes['case.json']
                and intent['actual_argv'][1:]==original.ARGUMENTS and intent['simulator_build']==common.BUILD
                and intent['slurm_job_id']==job and job.isdecimal()
                and status['input_deck_sha256_before']==status['input_deck_sha256_after']==hashes['bench.scs']
                and status['spectre_log_sha256']==hashes['spectre.log'], 'Incomplete or mismatched solver evidence')
    token = review.gm_center64.BASE.MODEL_TOKEN.encode('ascii')
    model = staged['model_preflight']['model_root'].encode('utf-8')
    portable = (directory/'bench.scs').read_bytes().replace(model,token)
    common.need(hashlib.sha256(portable).hexdigest()==meta['portable_sha256'], 'Staged bench differs from reviewed source')
    log = (directory/'spectre.log').read_bytes()
    proof = common.classic_log(log.decode('utf-8',errors='replace'))
    original.verify_effective_scale(log)
    common.need(all(status.get(k)==v for k,v in proof.items())
                and not re.search(rb'\b(?:FATAL|USIMUWI-20006|SPECTRE-8059|SPECTRE-8061|SPECTRE-8282|SPECTRE-8287)\b',log,re.I),
                'Spectre reported a fatal condition or missing trace')
    return meta['wave'],status,hashes


def collect(root, case):
    directory = root/case['case_id']
    path = directory/MEASUREMENT
    with lock_case(directory):
        wave,status,hashes = evidence(case,directory)
        traces = [r for r in status['raw_inventory'] if r['path'] in ('raw/tranResponse.tran',review.RAW_NAME)]
        common.need(len(traces)==1, 'Expected one native SAR transient')
        if path.exists():
            report = common.read(common.owned_file(directory,path)[0])
            common.need(report['execution_files_sha256']==hashes and report['tran_sha256']==traces[0]['sha256'],
                        'Existing report has different source evidence')
            return report
        live = common.raw_inventory(directory)
        common.need(common.matches_historical_inventory(status['raw_inventory'],live), 'Retained transient differs')
        parser = partial(review.parse_selected,required=score.required_traces(wave))
        raw = review.safe_raw(directory,dict(status,raw_inventory=live),traces[0]['path'].removeprefix('raw/'),parser=parser)
        common.need(raw.unit('time')=='s' and raw.sweep_names==['time'], 'Expected one PSF time axis in seconds')
        report = score.measure(raw.values,wave)
        _,_,after = evidence(case,directory)
        common.need(after==hashes, 'Solver evidence changed during measurement')
        conversions = [row for row in report['conversions'] if row['scored']]
        delays = [trial['stable_rail_delay_s'] for row in conversions for trial in row['trial_results']
                  if trial['stable_rail_delay_s'] is not None]
        report.update(case=case,execution_files_sha256=hashes,tran_sha256=raw.sha256,slurm_task_id=status['slurm_job_id'],
                      solver_seconds=status['spectre_wall_seconds'],raw_bytes=sum(r['bytes'] for r in live),
                      max_abs_sample_error_lsb=max(abs(row['sample_diff_error_LSB']) for row in conversions),
                      max_observed_resolve_delay_s=max(delays,default=None))
        with tempfile.NamedTemporaryFile(dir=directory,delete=False) as stream:
            pending = Path(stream.name)
            try:
                stream.write(payload(report))
                stream.close()
                os.link(pending,path)
            finally:
                pending.unlink()
        return report


def run(root,case,model_root,approval):
    verify_approval(case,approval)
    directory = stage(common.checked_root(root),case,model_root)
    if not (directory/'run_status.json').exists():
        solver,env = common.environment()
        with (directory/'.study_owned').open('x',encoding='ascii') as stream:
            stream.write(os.environ['SLURM_JOB_ID']+'\n')
        common.run_classic(directory,common.sha(directory/'bench.scs'),
            dict(format=SCHEMA,case_id=case['case_id'],case_sha256=common.sha(directory/'case.json'),
                 design_source_sha256=common.sha(MANIFEST)),TIMEOUT_S,solver,env)
    return collect(root,case)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('verify','list','stage','run','collect-only'))
    parser.add_argument('--root',type=Path)
    parser.add_argument('--index',type=int)
    parser.add_argument('--model-root',type=Path)
    parser.add_argument('--approval',type=Path)
    args = parser.parse_args()
    cases = verify()
    if args.mode=='verify':
        print('SAR slice package, cases and original dependencies verified')
        return
    if args.mode=='list':
        for index,case in enumerate(cases):
            print(index,case['case_id'])
        return
    common.need(args.root is not None and args.index is not None and 0<=args.index<len(cases), 'Supply an existing run root and case index')
    root = args.root.absolute()
    common.need(root==root.resolve(strict=True) and root.is_dir(), 'Expected a real campaign directory')
    case = cases[args.index]
    if args.mode=='stage':
        common.need(args.model_root is not None,'Supply the existing private model root')
        print(stage(common.checked_root(root),case,args.model_root))
        return
    if args.mode=='run':
        common.need(args.approval is not None and args.model_root is not None,'Supply the approved case list and model root')
        run(root,case,args.model_root,args.approval)
    else:
        collect(root,case)
    print(root/case['case_id']/MEASUREMENT)


if __name__=='__main__':
    main()

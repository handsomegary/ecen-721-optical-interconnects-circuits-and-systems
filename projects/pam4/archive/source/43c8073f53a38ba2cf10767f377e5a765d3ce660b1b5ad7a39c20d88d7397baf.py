"""Full-load X4 adapter for the original TT scorer and retained waveform evidence."""
from hashlib import sha256
from pathlib import Path
import os
import sys

import drive_design

HERE = Path(__file__).resolve().parent
MANIFEST = HERE/'SHA256SUMS.txt'
AUTH = HERE/'AUTHORIZATION.json'
SCHEMA = 'pam4_ti112_full_load_drive_tt_20261126'
LOAD_MANIFEST = 'df3660aa3e64958fda8b2bcf3389b25ab27486447a2a3b037585b630a92513ec'
LOAD_NAME = 'PAM4_TI112_CML_LOAD_DIAGNOSTIC_TT_20261126'
load_package = Path(os.environ.get('PAM4_LOAD_PACKAGE', HERE.parent/LOAD_NAME)).resolve(strict=True)
sealed = (load_package/'SHA256SUMS.txt').read_bytes()
if sha256(sealed).hexdigest() != LOAD_MANIFEST:
    raise ValueError('Unexpected load diagnostic manifest')
for line in sealed.decode('ascii').splitlines():
    pin, name = line.split('  ', 1)
    if Path(name).name != name or sha256((load_package/name).read_bytes()).hexdigest()!=pin:
        raise ValueError('Changed load diagnostic package member: '+name)
sys.path.insert(0,str(load_package))
import load_run as load
if Path(load.__file__).resolve().parent != load_package:
    raise ValueError('Unexpected load diagnostic import location')

parent = load.parent
from ti_run import MAX_FILE, MAX_TOTAL, PHASE_SHA, digest, need, observe, probes, read, save, stack

EVIDENCE = (*parent.EVIDENCE, 'matched_x2.json')
POINTS = ('bus_at_master', 'primary_hold_at_master', 'primary_hold_at_low', 'primary_hold_at_main',
          'handoff_at_low', 'handoff_at_main')
FIELDS = load.case.FIELDS


def matched_x2(index, control, trial, control_sha):
    """Compare the two full-load strengths, preserving slots with invalid edges."""
    need(control['case']==parent.ti_design.case_spec(12+index) and trial['case']==drive_design.case_spec(index)
         and control['case']['stimulus']==trial['case']['stimulus'], 'Wrong full-load matching history')
    need(len(control['rows'])==len(trial['rows'])==12, 'Incomplete set of conversion slots')
    comparisons = []
    for slot, (base, new) in enumerate(zip(control['rows'],trial['rows'],strict=True)):
        need(base['conversion']==new['conversion']==slot and base['target_code']==new['target_code']==parent.TARGETS[slot]
             and base['target_diff_V']==new['target_diff_V'], 'Unmatched full-load target')
        row = dict(conversion=slot,target_code=base['target_code'])
        for point in POINTS:
            row[point] = {}
            for field in FIELDS:
                x2 = load.case.number(base,point,field)
                x4 = load.case.number(new,point,field)
                row[point][field] = dict(x2=x2,x4=x4,change=None if x2 is None or x4 is None else x4-x2)
        comparisons.append(row)
    return dict(control_case_index=12+index,control_measurements_sha256=control_sha,
                trial_case=trial['case'],control_checks=control['checks'],trial_checks=trial['checks'],
                comparisons=comparisons)


def comparison(root,index,approval,observations):
    path = Path(approval['cml_root'])/f'case-{12+index}'/'measurements.json'
    pin = digest(path)
    need(pin==read(root/'selection.json')['x2_measurements_sha256'][index], 'Changed X2 control')
    return matched_x2(index,read(path),observations,pin)


def execute(root, index, job, array, approval):
    _, _, _, source, _, _ = stack()
    portable, meta = drive_design.build(index)
    pin = sha256(portable).hexdigest()
    need(pin == approval['portable_sha256'][str(index)], 'Integrated physical input changed')
    original = source.base.run.__globals__['original']
    kit = original.model_preflight.verify_private_kit(Path(os.environ['PAM4_PDK_ROOT']), 'tt')
    simulator, env = source.common.environment()
    token = source.base.review.gm_center64.BASE.MODEL_TOKEN.encode('ascii')
    private = kit['model_root'].encode('utf-8')
    actual = portable.replace(token, private)
    need(portable.count(token) == 1 and actual.replace(private, token) == portable, 'Invalid TT staging')
    directory = root/f'case-{index}'
    directory.mkdir()
    with (directory/'bench.scs').open('xb') as stream:
        stream.write(actual)
    case = dict(schema=SCHEMA, selection_sha256=digest(root/'selection.json'), case_index=index, array_task_id=index, slurm_job_id=job, array_id=array,
                approval_sha256=digest(root/'approval.json'), winner_sha256=PHASE_SHA,
                portable_sha256=pin, bench_sha256=digest(directory/'bench.scs'), settings=meta['diagnostic'],
                wave=meta['wave'])
    save(directory/'case.json', case)
    source.common.run_classic(directory, case['bench_sha256'],
        dict(format=SCHEMA, case_id=f'ti112_full_drive_{index}', case_sha256=digest(directory/'case.json'),
             design_source_sha256=digest(MANIFEST)), read(AUTH)['solver_timeout_seconds'], simulator, env,
        max_solver_file_bytes=MAX_FILE)


def evidence(root, index, approval):
    directory = root/f'case-{index}'
    case = read(directory/'case.json')
    status = read(directory/'run_status.json')
    packet = read(root/'submission.json')
    need(directory == directory.resolve(strict=True) and case['schema'] == status['format'] == SCHEMA
         and packet['dependency'] == 'afterok:789304' and packet['parent_array_id'] == '789304'
         and case['selection_sha256'] == digest(root/'selection.json')
         and case['settings']['case'] == drive_design.case_spec(index)
         and packet['state'] == 'accepted' and packet['job_id'] == case['array_id']
         and case['approval_sha256'] == packet['approval_sha256'] == digest(root/'approval.json')
         and case['case_index'] == index and case['array_task_id'] == index
         and case['slurm_job_id'] == status['slurm_job_id'] and case['winner_sha256'] == PHASE_SHA
         and case['portable_sha256'] == approval['portable_sha256'][str(index)]
         and status['case_sha256'] == digest(directory/'case.json') and status['design_source_sha256'] == digest(MANIFEST)
         and status['status'] == 'spectre_completed' and status['exit_code'] == 0
         and status['input_deck_sha256_before'] == status['input_deck_sha256_after'] == case['bench_sha256']
         == digest(directory/'bench.scs') and status['spectre_log_sha256'] == digest(directory/'spectre.log'),
         'Invalid integrated run provenance')
    return directory, case, status


def analyze(root, index, approval):
    directory, case, status = evidence(root,index,approval)
    _, old, _, source, _, _ = stack()
    original=source.base.run.__globals__['original']
    original.verify_effective_scale((directory/'spectre.log').read_bytes())
    inventory=status['raw_inventory']
    need(sum(r['bytes'] for r in inventory)<=MAX_TOTAL,'RAW inventory exceeds approved case limit')
    trace=[r for r in inventory if r['path'] in ('raw/tranResponse.tran', source.base.review.RAW_NAME)]
    wave, diagnostic = case['wave'],case['settings']
    selected=old.scoring.required_nodes()|probes(diagnostic)
    need(len(trace)==1 and selected <= {'time',*wave['saved_signals']},'Missing admitted voltage probes')
    parsed=source.base.review.safe_raw(directory,status,trace[0]['path'].removeprefix('raw/'),
            parser=lambda p: source.base.review.parse_selected(p,required=selected,max_bytes=MAX_FILE),max_bytes=MAX_FILE)
    need(parsed.sha256==trace[0]['sha256'] and parsed.sweep_names==['time']
         and all(parsed.unit(k)==('s' if k=='time' else 'V') for k in selected), 'Unexpected transient or units')
    score=old.scoring.score_full(parsed.values,wave,source.score)
    score['evaluation_authority']=SCHEMA
    observed=observe(parsed.values,wave,diagnostic,source.score,old.full_pass(score))
    save(directory/'measurements.json',observed)
    matched = comparison(root,index,approval,observed)
    save(directory/'matched_x2.json',matched)
    receipt=dict(schema=SCHEMA,case_index=index,portable_sha256=case['portable_sha256'],approval_sha256=case['approval_sha256'],
                 selection_sha256=case['selection_sha256'],matched_x2_sha256=digest(directory/'matched_x2.json'),
                 winner_sha256=PHASE_SHA,job_id=case['slurm_job_id'],array_id=case['array_id'],
                 transient_sha256=parsed.sha256,scoring=score,stage_case_pass=observed['stage_case_pass'],
                 full_112gs_adc_pass=None,measurements_sha256=digest(directory/'measurements.json'))
    save(directory/'phase_receipt.json',receipt)


def checked_output(directory, case, status):
    receipt=read(directory/'phase_receipt.json')
    metrics=read(directory/'measurements.json')
    need(receipt['schema']==SCHEMA and receipt['case_index']==case['case_index']
         and receipt['portable_sha256']==case['portable_sha256'] and receipt['approval_sha256']==case['approval_sha256']
         and receipt['selection_sha256']==case['selection_sha256']
         and receipt['matched_x2_sha256']==digest(directory/'matched_x2.json')
         and metrics['case']==case['settings']['case'] and metrics['full_112gs_adc_pass'] is None
         and receipt['job_id']==case['slurm_job_id'] and receipt['array_id']==case['array_id']
         and receipt['winner_sha256']==PHASE_SHA and receipt['transient_sha256'] in {r['sha256'] for r in status['raw_inventory']}
         and receipt['measurements_sha256']==digest(directory/'measurements.json')
         and metrics['stage_case_pass']==receipt['stage_case_pass']==all(metrics['checks'].values())
         and receipt['full_112gs_adc_pass'] is None, 'Integrated measurement receipt differs')
    return receipt,metrics


def retire(directory, case, status):
    checked_output(directory,case,status)
    _, _, campaign, source, _, _ = stack()
    original=status['raw_inventory']
    proof_path=directory/'retirement_receipt.json'
    record=dict(inventory=original, output_sha256={n:digest(directory/n) for n in EVIDENCE})
    if not proof_path.exists():
        need(campaign.owned_raw(source.common,directory)==original,'Original RAW missing before retirement')
    save(proof_path,record)
    # A verified immutable retirement receipt permits resuming a partial cleanup.
    remaining=campaign.owned_raw(source.common,directory)
    need(all(r in original for r in remaining),'Changed RAW inventory during retirement')
    campaign.retire_raw(source.common,directory,remaining,proof_path)
    save(directory/'raw_cleanup_complete.json',dict(retirement_sha256=digest(proof_path),
         bytes_retired=sum(r['bytes'] for r in original)))


def checked(root,index,approval):
    directory,case,status=evidence(root,index,approval)
    receipt,metrics=checked_output(directory,case,status)
    retired,clean=read(directory/'retirement_receipt.json'),read(directory/'raw_cleanup_complete.json')
    need(retired==dict(inventory=status['raw_inventory'],output_sha256={n:digest(directory/n) for n in EVIDENCE})
         and clean==dict(retirement_sha256=digest(directory/'retirement_receipt.json'),
                         bytes_retired=sum(r['bytes'] for r in retired['inventory']))
         and not (directory/'raw').exists(),'Incomplete retirement or changed output')
    need(read(directory/'matched_x2.json')==comparison(root,index,approval,metrics),
         'Full-load matched comparison changed')
    return receipt,metrics



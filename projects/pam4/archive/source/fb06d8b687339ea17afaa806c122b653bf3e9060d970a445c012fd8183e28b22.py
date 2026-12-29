"""Run one selected physical hold variant with the sealed parent scorer and retirement protocol."""
from hashlib import sha256
import os
from pathlib import Path
import sys

import hold_design

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "SHA256SUMS.txt"
AUTH = HERE / "AUTHORIZATION.json"
SCHEMA = "pam4_ti112_hold_memory_tt_20261126"
PARENT_PACKAGE = hold_design.base_package()
sys.path.insert(0, str(PARENT_PACKAGE))
import ti_run as parent

if Path(parent.__file__).resolve().parent != PARENT_PACKAGE or Path(parent.ti_design.__file__).resolve().parent != PARENT_PACKAGE:
    raise ValueError("Original runner/physical design was not loaded from the checked parent")
from ti_run import (EVIDENCE, MAX_FILE, MAX_TOTAL, PHASE_SHA, digest, need,
                    observe, probes, read, save, stack)


def execute(root, index, group, job, array, approval):
    _, _, _, source, _, _ = stack()
    portable, meta = hold_design.build(group,index)
    pin = sha256(portable).hexdigest()
    need(pin == approval['portable_sha256'][str(group)][str(index)], 'Integrated physical input changed')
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
    case = dict(schema=SCHEMA, case_index=index, array_task_id=index, cml_group_index=group,
                selection_sha256=digest(root/'selection.json'), slurm_job_id=job, array_id=array,
                approval_sha256=digest(root/'approval.json'), winner_sha256=PHASE_SHA,
                portable_sha256=pin, bench_sha256=digest(directory/'bench.scs'), settings=meta['diagnostic'],
                wave=meta['wave'])
    save(directory/'case.json', case)
    source.common.run_classic(directory, case['bench_sha256'],
        dict(format=SCHEMA, case_id=f'ti112_hold_{index}', case_sha256=digest(directory/'case.json'),
             design_source_sha256=digest(MANIFEST)), read(AUTH)['solver_timeout_seconds'], simulator, env,
        max_solver_file_bytes=MAX_FILE)


def evidence(root, index, group, approval):
    directory = root/f'case-{index}'
    case = read(directory/'case.json')
    status = read(directory/'run_status.json')
    packet = read(root/'submission.json')
    need(directory == directory.resolve(strict=True) and case['schema'] == status['format'] == SCHEMA
         and packet['dependency'] == 'afterok:788760' and case['cml_group_index'] == group
         and case['selection_sha256'] == digest(root/'selection.json')
         and case['settings']['case'] == hold_design.case_spec(group,index)
         and packet['state'] == 'accepted' and packet['job_id'] == case['array_id']
         and case['approval_sha256'] == packet['approval_sha256'] == digest(root/'approval.json')
         and case['case_index'] == index and case['array_task_id'] == index
         and case['slurm_job_id'] == status['slurm_job_id'] and case['winner_sha256'] == PHASE_SHA
         and case['portable_sha256'] == approval['portable_sha256'][str(group)][str(index)]
         and status['case_sha256'] == digest(directory/'case.json') and status['design_source_sha256'] == digest(MANIFEST)
         and status['status'] == 'spectre_completed' and status['exit_code'] == 0
         and status['input_deck_sha256_before'] == status['input_deck_sha256_after'] == case['bench_sha256']
         == digest(directory/'bench.scs') and status['spectre_log_sha256'] == digest(directory/'spectre.log'),
         'Invalid integrated run provenance')
    return directory, case, status


def analyze(root, index, group, approval):
    directory, case, status = evidence(root,index,group,approval)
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
    receipt=dict(schema=SCHEMA,case_index=index,portable_sha256=case['portable_sha256'],approval_sha256=case['approval_sha256'],
                 selection_sha256=case['selection_sha256'], cml_group_index=group,
                 winner_sha256=PHASE_SHA,job_id=case['slurm_job_id'],array_id=case['array_id'],
                 transient_sha256=parsed.sha256,scoring=score,stage_case_pass=observed['stage_case_pass'],
                 full_112gs_adc_pass=None,measurements_sha256=digest(directory/'measurements.json'))
    save(directory/'phase_receipt.json',receipt)


def checked_output(directory, case, status):
    receipt=read(directory/'phase_receipt.json')
    metrics=read(directory/'measurements.json')
    need(receipt['schema']==SCHEMA and receipt['case_index']==case['case_index']
         and receipt['portable_sha256']==case['portable_sha256'] and receipt['approval_sha256']==case['approval_sha256']
         and receipt['selection_sha256']==case['selection_sha256'] and receipt['cml_group_index']==case['cml_group_index']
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


def checked(root,index,group,approval):
    directory,case,status=evidence(root,index,group,approval)
    receipt,metrics=checked_output(directory,case,status)
    retired,clean=read(directory/'retirement_receipt.json'),read(directory/'raw_cleanup_complete.json')
    need(retired==dict(inventory=status['raw_inventory'],output_sha256={n:digest(directory/n) for n in EVIDENCE})
         and clean==dict(retirement_sha256=digest(directory/'retirement_receipt.json'),
                         bytes_retired=sum(r['bytes'] for r in retired['inventory']))
         and not (directory/'raw').exists(),'Incomplete retirement or changed output')
    return receipt,metrics

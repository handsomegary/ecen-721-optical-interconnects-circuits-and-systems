"""Run a full-load X4 comparison when the matched load-removal data isolate a downstream error."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

import drive_case as case
import drive_design
from drive_case import digest, load, need, parent, read, save

HERE = Path(__file__).resolve().parent
FILES = {"AUTHORIZATION.json", "DEPENDENCIES.md", "HANDOFF_zh_TW.md", "drive_design.py", "drive_case.py",
         "drive_run.py", "drive_submit.py", "drive.sbatch", "test_drive_design.py", "test_drive_run.py",
         "test_drive_submit.py"}
ARRAY = '789304'
DEPENDENCY = 'afterok:' + ARRAY
GROUP = 4
CASES = range(3)
CHECKS = ('edges_pass', 'source_target_pass', 'primary_clock_train')


def verify():
    seen = set()
    for line in case.MANIFEST.read_text(encoding='ascii').splitlines():
        pin, name = line.split('  ',1)
        need(name in FILES and name not in seen and digest(HERE/name)==pin, 'Changed drive package member: '+name)
        seen.add(name)
    need(seen==FILES,'Incomplete drive package')
    auth = read(case.AUTH)
    need(auth['schema']==case.SCHEMA and auth['parent_array_id']==ARRAY and auth['corner']=='tt'
         and auth['execution_account']=='first' and auth['maximum_concurrent_cpus']==3
         and auth['maximum_solver_runs']==3 and auth['solver_timeout_seconds']==3600,'Unexpected drive authorization')
    pins = {}
    old_inputs = set(read(parent.AUTH)['portable_sha256'].values())
    for source in (load.hold.case.AUTH, load.case.AUTH):
        for group in read(source)['portable_sha256'].values():
            old_inputs.update(group.values())
    for index in CASES:
        data,meta = drive_design.build(index)
        pins[str(index)] = sha256(data).hexdigest()
        d,w = meta['diagnostic'],meta['wave']
        need(d['case']==drive_design.case_spec(index) and pins[str(index)]==meta['portable_sha256']
             and d['winner_portable_sha256']==parent.SLICE_SHA
             and tuple(item['expected_code'] for item in w['conversions'])==parent.TARGETS
             and (parent.probes(d)|parent.stack()[1].scoring.required_nodes()) <= {'time',*w['saved_signals']},
             'Incorrect physical case, SAR or observation protocol')
    need(pins==auth['portable_sha256'] and len(set(pins.values()))==3 and not old_inputs.intersection(pins.values()),
         'Unauthorized or duplicate full-load input')
    return pins


def approval_record(root, approved):
    import drive_submit
    owner,home = drive_submit.io.local_identity()
    prior,ticket_pin,approval_pin = drive_submit.parent_admission()
    up = read(prior/'approval.json')
    need(root==root.resolve(strict=True) and root.is_dir() and root.parent==prior.parent==home/'ecen720_28nm'/'runs'
         and root.name.startswith(drive_submit.PREFIX) and not root in (prior,Path(up['cml_root']),Path(up['parent_root'])),
         'Use a dedicated first-account full-load run root')
    return dict(schema=case.SCHEMA,approved=approved,root=str(root),first_account_fingerprint=parent.first_account(owner,home),
                parent_root=str(prior),parent_approval_sha256=approval_pin,parent_submission_sha256=ticket_pin,
                parent_array_id=ARRAY,dependency=DEPENDENCY,cml_root=up['cml_root'],max_concurrent_cpus=3,
                manifest_sha256=digest(case.MANIFEST),authorization_sha256=digest(case.AUTH),portable_sha256=verify())


def verify_approval(root):
    expected = approval_record(root,True)
    need(read(root/'approval.json')==expected, 'Changed full-load drive approval')
    return expected


def gate(loaded, reduced, paired):
    """Use the same 12 target slots for both peaks and the pointwise held-node limits."""
    need(len(loaded)==len(reduced)==len(paired)==3,'All three histories are required')
    summary = []
    for index, (original, new, pair) in enumerate(zip(loaded,reduced,paired,strict=True)):
        need(original['case']==parent.ti_design.case_spec(12+index)
             and new['case']==load.load_design.case_spec(GROUP,index), 'Unexpected matched diagnostic history')
        if not all(m['checks'][key] for m in (original,new) for key in CHECKS):
            return dict(action='skip',reason='invalid_source_or_clock',apertures=summary)
        for aperture in load.case.APERTURES:
            rows = [r for r in pair['comparisons'] if r['aperture']==aperture]
            need([r['conversion'] for r in rows]==list(range(12)),'Incomplete paired aperture')
            diff = [r['target_error_lsb'] for r in rows]
            cm = [r['cm_error_mV'] for r in rows]
            for field in diff+cm:
                need(all(field[k] is not None for k in ('loaded','reduced','loaded_hold','reduced_hold')),
                     'Missing voltages at valid sampling edges')
            old_peak = max(abs(f['loaded']) for f in diff)
            new_peak = max(abs(f['reduced']) for f in diff)
            hold_diff = max(abs(f['reduced_hold']-f['loaded_hold']) for f in diff)
            hold_cm = max(abs(f['reduced_hold']-f['loaded_hold']) for f in cm)
            summary.append(dict(history=original['case']['stimulus'],aperture=aperture,slots=len(rows),
                                loaded_peak_lsb=old_peak,reduced_peak_lsb=new_peak,peak_improvement_lsb=old_peak-new_peak,
                                max_slot_hold_change_lsb=hold_diff,max_slot_hold_change_mV=hold_cm,
                                qualifies=(old_peak-new_peak>1. and hold_diff<=1. and hold_cm<=10.)))
    if all(s['qualifies'] for s in summary):
        return dict(action='simulate',reason='load_effect_with_stable_hold',apertures=summary)
    return dict(action='skip',reason='load_effect_or_hold_stability_insufficient',apertures=summary)


def verified_load(approval):
    """Replay all predecessor decisions from immutable files without writing into another run."""
    prior = Path(approval['parent_root'])
    need(digest(prior/'approval.json')==approval['parent_approval_sha256']
         and digest(prior/'submission.json')==approval['parent_submission_sha256'], 'Changed admitted load diagnostic')
    up = read(prior/'approval.json')
    ticket = read(prior/'submission.json')
    need(ticket['state']=='accepted' and ticket['job_id']==ARRAY and ticket['dependency']==load.DEPENDENCY
         and ticket['approval_sha256']==approval['parent_approval_sha256'] and up['approved'] is True
         and up['root']==str(prior) and up['cml_root']==approval['cml_root'], 'Wrong parent chain or account root')
    controls, upstream = load.verified_predecessors(up)
    choice = dict(schema=load.case.SCHEMA,diagnostic_only=True,parent_array_id=load.HOLD_ID,cml_array_id=load.CML_ID,
                  parent_submission_sha256=up['parent_submission_sha256'],approval_sha256=digest(prior/'approval.json'),
                  **upstream,**load.choose(controls,upstream['hold_stage_frontend_pass']))
    need(read(prior/'selection.json')==choice, 'Load selection differs from upstream replay')
    proofs, reduced, pairs = [],[],[]
    group = choice['cml_group_index']
    for i in CASES:
        if choice['action']=='skip':
            receipt = load.checked_skip(prior,i,choice)
            need(receipt['array_id']==ARRAY and receipt['solver_runs']==0, 'Wrong diagnostic skip receipt')
            proofs.append(dict(skipped_sha256=digest(prior/f'skipped-{i}.json')))
            continue
        need(not (prior/f'skipped-{i}.json').exists(),'Conflicting upstream terminal records')
        phase,measured = load.case.checked(prior,i,group,up)
        folder = prior/f'case-{i}'
        need(phase['array_id']==ARRAY and phase['case_index']==i
             and measured['case']==load.load_design.case_spec(group,i), 'Wrong measured diagnostic lane')
        cml_index = group*3+i
        matched = load.case.paired_measurements(controls[cml_index],measured,
                                                choice['cml_receipt_pins'][cml_index]['measurements'])
        need(read(folder/'paired_to_loaded.json')==matched,'Diagnostic pairing differs from verified measurements')
        reduced.append(measured)
        pairs.append(matched)
        proofs.append({name:digest(folder/(name+'.json')) for name in
                       ('phase_receipt','measurements','paired_to_loaded','retirement_receipt','raw_cleanup_complete')})
    pins = dict(parent_selection_sha256=digest(prior/'selection.json'),parent_terminal_receipts=proofs,
                x2_measurements_sha256=[choice['cml_receipt_pins'][12+i]['measurements'] for i in CASES])
    if group!=GROUP or choice['action']!='simulate':
        return dict(**pins,action='skip',reason='required_load_group_not_measured',apertures=[])
    return dict(**pins,**gate(controls[12:15],reduced,pairs))


def selection(root,approval):
    with load.hold.selection_lock(root):
        observed = verified_load(approval)
        choice = dict(schema=case.SCHEMA,parent_array_id=ARRAY,parent_approval_sha256=approval['parent_approval_sha256'],
                      parent_submission_sha256=approval['parent_submission_sha256'],
                      approval_sha256=digest(root/'approval.json'),**observed)
        save(root/'selection.json',choice)
    return choice


def skip_record(root,index,job,array,choice):
    return dict(schema=case.SCHEMA,state='skipped_before_solver',case_index=index,job_id=job,array_id=array,
                reason=choice['reason'],solver_runs=0,selection_sha256=digest(root/'selection.json'),
                approval_sha256=digest(root/'approval.json'))


def checked_skip(root,index,choice):
    ticket = read(root/'submission.json')
    skipped = read(root/f'skipped-{index}.json')
    need(ticket['state']=='accepted' and ticket['parent_array_id']==ARRAY and ticket['dependency']==DEPENDENCY
         and ticket['approval_sha256']==digest(root/'approval.json') and str(skipped['job_id']).isdecimal()
         and not (root/f'case-{index}').exists()
         and skipped==skip_record(root,index,skipped['job_id'],ticket['job_id'],choice),'Invalid drive skip receipt')
    return skipped


def run(root,index,recover=False):
    need(type(index) is int and index in CASES,'Unknown full-load lane')
    approval = verify_approval(root)
    job,array = (None,None) if recover else parent.lane_job(root,index)
    choice = selection(root,approval)
    directory = root/f'case-{index}'
    skipped = root/f'skipped-{index}.json'
    with parent.case_lock(root,index):
        if choice['action']=='skip':
            need(not directory.exists(),'Unexpected solver output for skipped full-load case')
            if not recover:
                save(skipped,skip_record(root,index,job,array,choice))
            return checked_skip(root,index,choice)
        need(not skipped.exists(),'Unexpected skip receipt for measured full-load case')
        if not directory.exists():
            need(not recover,'No existing solver data for recovery')
            case.execute(root,index,job,array,approval)
        if not (directory/'raw_cleanup_complete.json').exists():
            _,facts,status = case.evidence(root,index,approval)
            if not (directory/'phase_receipt.json').is_file():
                case.analyze(root,index,approval)
            _,metrics = case.checked_output(directory,facts,status)
            need(read(directory/'matched_x2.json')==case.comparison(root,index,approval,metrics),
                 'Matched data differ before retirement')
            case.retire(directory,facts,status)
        phase,_ = case.checked(root,index,approval)
    return dict(case_index=index,state='measured',stage_case_pass=phase['stage_case_pass'],
                phase_sha256=digest(directory/'phase_receipt.json'),full_112gs_adc_pass=None)


def report(root):
    approval = verify_approval(root)
    output = dict(schema=case.SCHEMA,dependency=DEPENDENCY,completed_cases=0,skipped_cases=0,cases=[],
                  approval_sha256=digest(root/'approval.json'),stage_frontend_pass=None,full_112gs_adc_pass=None)
    if not (root/'selection.json').is_file():
        return dict(output,status='awaiting_parent_selection')
    choice = selection(root,approval)
    output.update(selection=choice,selection_sha256=digest(root/'selection.json'))
    flags = []
    for i in CASES:
        d = root/f'case-{i}'
        if choice['action']=='skip' and (root/f'skipped-{i}.json').is_file():
            output['cases'].append(checked_skip(root,i,choice))
            output['skipped_cases']+=1
        elif choice['action']=='simulate' and (d/'raw_cleanup_complete.json').is_file():
            need(not (root/f'skipped-{i}.json').exists(),'Conflicting drive outputs')
            phase,metrics = case.checked(root,i,approval)
            flags.append(phase['stage_case_pass'])
            output['cases'].append(dict(case_index=i,state='measured',design=metrics['case'],checks=metrics['checks'],
                       clock_train=metrics['clock_train'],rows=metrics['rows'],scoring=phase['scoring'],job_id=phase['job_id'],
                       array_id=phase['array_id'],stage_case_pass=phase['stage_case_pass'],phase_sha256=digest(d/'phase_receipt.json'),
                       measurements_sha256=phase['measurements_sha256'],retirement_sha256=digest(d/'retirement_receipt.json'),
                       matched_x2_sha256=phase['matched_x2_sha256'],matched_x2=read(d/'matched_x2.json')))
            output['completed_cases']+=1
        else:
            output['cases'].append(dict(case_index=i,state='incomplete' if d.exists() else 'not_run'))
    output['status']='in_progress'
    if output['skipped_cases']==3:
        output['status']='skipped'
    if len(flags)==3:
        output.update(status='complete',stage_frontend_pass=all(flags))
    return output


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    cmds=parser.add_subparsers(dest='command',required=True)
    cmds.add_parser('verify')
    for command in ('approval-template','run','recover','report'):
        sub=cmds.add_parser(command)
        sub.add_argument('--root',type=Path,required=True)
        if command in ('run','recover'):
            sub.add_argument('--index',type=int,choices=CASES,required=True)
    args=parser.parse_args()
    if args.command=='verify':
        value=verify()
    else:
        root=args.root.resolve(strict=True)
        if args.command=='approval-template':
            value=approval_record(root,False)
            parent.stack()[2].write_record(root/'approval.json',value)
        elif args.command=='report':
            value=report(root)
        else:
            value=run(root,args.index,recover=args.command=='recover')
    print(json.dumps(value,indent=2,allow_nan=False))


if __name__=='__main__':
    main()

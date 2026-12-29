"""Conditional load diagnosis following the completed CML and hold-memory arrays."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

import load_case as case
import load_design
from load_case import digest, hold, need, parent, read, save

HERE = Path(__file__).resolve().parent
FILES = {"AUTHORIZATION.json", "DEPENDENCIES.md", "HANDOFF_zh_TW.md",
         "load_design.py", "load_case.py", "load_run.py", "load_submit.py", "load.sbatch",
         "test_load_design.py", "test_load_run.py", "test_load_submit.py"}
GROUPS = range(6)
CASES = range(3)
CML_ID = '788760'
HOLD_ID = '789270'
DEPENDENCY = 'afterok:' + HOLD_ID


def verify():
    entries = {}
    for line in case.MANIFEST.read_text(encoding="ascii").splitlines():
        pin, filename = line.split("  ", 1)
        need(filename in FILES and filename not in entries and digest(HERE/filename)==pin,
             "Diagnostic manifest mismatch: " + filename)
        entries[filename] = pin
    need(set(entries) == FILES, "Incomplete diagnostic package")
    auth = read(case.AUTH)
    need(auth["schema"] == case.SCHEMA and auth["diagnostic_only"] is True and auth["parent_array_id"] == HOLD_ID
         and auth["execution_account"] == "first" and auth["corner"] == "tt" and auth["maximum_solver_runs"] == 3
         and auth["solver_timeout_seconds"] == 3600, "Unexpected diagnostic authorization")
    full_inputs = set(parent.verify().values())
    for group in hold.verify().values():
        full_inputs.update(group.values())
    pins = {}
    for g in GROUPS:
        pins[str(g)] = {}
        for i in CASES:
            data, meta = load_design.build(g,i)
            pin = sha256(data).hexdigest()
            d, wave = meta["diagnostic"], meta["wave"]
            need(d["case"] == load_design.case_spec(g,i) and d["case"]["diagnostic_only"] is True
                 and d["winner_portable_sha256"] == parent.SLICE_SHA
                 and tuple(c["expected_code"] for c in wave["conversions"]) == parent.TARGETS
                 and (parent.probes(d) | parent.stack()[1].scoring.required_nodes()) <= {"time", *wave["saved_signals"]},
                 "Changed diagnostic physical case or scoring protocol")
            pins[str(g)][str(i)] = pin
    unique = {pin for group in pins.values() for pin in group.values()}
    need(auth['portable_sha256'] == pins and len(unique) == 18 and not unique & full_inputs,
         "Diagnostic inputs changed or repeat full-load inputs")
    return pins


def approval_record(root, approved):
    import load_submit
    owner, home = load_submit.io.local_identity()
    hold_root, submission_sha, approval_sha = load_submit.parent_admission()
    cml_root = Path(read(hold_root/'approval.json')['parent_root'])
    need(root == root.resolve(strict=True) and root.is_dir() and root.parent == cml_root.parent == hold_root.parent
         and root.parent == home/'ecen720_28nm'/'runs' and root.name.startswith(load_submit.PREFIX)
         and root not in (hold_root,cml_root), "Use a dedicated first-account diagnostic root")
    return dict(schema=case.SCHEMA, diagnostic_only=True, approved=approved, root=str(root),
                first_account_fingerprint=parent.first_account(owner,home),
                parent_root=str(hold_root), parent_array_id=HOLD_ID, parent_approval_sha256=approval_sha,
                parent_submission_sha256=submission_sha, cml_root=str(cml_root), cml_array_id=CML_ID,
                dependency=DEPENDENCY, manifest_sha256=digest(case.MANIFEST),
                authorization_sha256=digest(case.AUTH), portable_sha256=verify(), max_concurrent_cpus=3)


def verify_approval(root):
    expected = approval_record(root,True)
    need(read(root/'approval.json') == expected, "Changed diagnostic approval")
    return expected


def choose(measurements, hold_pass):
    """Prefer a near-target, clock/source-valid group with repeated downstream excess error."""
    need(len(measurements) == 18 and hold_pass in (True,False,None), "Parent data incomplete")
    for i, m in enumerate(measurements):
        need(m['case']==parent.ti_design.case_spec(i) and len(m['rows']) == 12
             and [r['conversion'] for r in m['rows']] == list(range(12))
             and tuple(r['target_code'] for r in m['rows']) == parent.TARGETS
             and m['stage_case_pass'] == all(m['checks'].values()), "Mismatched CML case")
    if hold_pass or any(all(m['stage_case_pass'] for m in measurements[g*3:g*3+3]) for g in GROUPS):
        return dict(action='skip',reason='production_frontend_already_passed',cml_group_index=None,candidates=[])
    candidates = []
    for g in GROUPS:
        batch=measurements[g*3:g*3+3]
        if not all(m['checks'][key] for m in batch for key in ('edges_pass','source_target_pass','primary_clock_train')):
            continue
        witnesses, slots, worst = [], set(), 0.
        for m in batch:
            for row in m['rows']:
                for port in case.APERTURES:
                    for field, threshold in zip(case.FIELDS,(1.,10.),strict=True):
                        inp = case.number(row,'primary_hold_at_'+port,field)
                        out = case.number(row,'handoff_at_'+port,field)
                        need(inp is not None and out is not None, "Missing observed aperture despite valid edges")
                        worst = max(worst,abs(out)/threshold)
                        if abs(out) - abs(inp) > threshold:
                            stim = m['case']['stimulus']
                            slots.add((stim,row['conversion']))
                            witnesses.append(dict(history=stim, conversion=row['conversion'], aperture=port,
                                field=field, hold_error=inp, handoff_error=out))
        if len(slots) >= 2:
            candidates.append(dict(group_index=g, hardware_group=batch[0]['case']['hardware_group'],
                                   worst_normalized_error=worst, witness_slots=len(slots), witnesses=witnesses))
    candidates.sort(key=lambda c:(c['worst_normalized_error'],-c['witness_slots'],c['group_index']))
    if not candidates:
        return dict(action='skip',reason='no_repeated_downstream_excess_error',cml_group_index=None,candidates=[])
    return dict(action='simulate',reason='repeated_downstream_excess_error',
                cml_group_index=candidates[0]['group_index'],candidates=candidates)


def verified_predecessors(approval):
    """Read all upstream proofs, replay the original hold selection, then validate all six terminal lanes."""
    cml_root, hold_root = Path(approval['cml_root']), Path(approval['parent_root'])
    hold_approval = hold.verify_approval(hold_root)
    need(digest(hold_root/'approval.json') == approval['parent_approval_sha256']
         and digest(hold_root/'submission.json') == approval['parent_submission_sha256']
         and hold_approval['parent_root'] == str(cml_root) and hold_approval['parent_array_id'] == CML_ID,
         'Changed admitted parent chain')
    cml_approval = parent.verify_approval(cml_root)
    pins, observed = [], []
    for i in range(18):
        phase, metrics = parent.checked(cml_root,i,cml_approval)
        d = cml_root/f'case-{i}'
        proof = {k:digest(d/(k+'.json')) for k in ('phase_receipt','measurements','retirement_receipt','raw_cleanup_complete')}
        need(phase['array_id']==CML_ID and phase['case_index']==i and phase['approval_sha256']==hold.PARENT_APPROVAL
             and phase['measurements_sha256']==proof['measurements'] and phase['stage_case_pass']==metrics['stage_case_pass'],
             "CML receipt binding mismatch")
        pins.append(proof)
        observed.append(metrics)
    selected = dict(schema=hold.case.SCHEMA, parent_array_id=CML_ID, parent_approval_sha256=hold.PARENT_APPROVAL,
                    parent_submission_sha256=hold_approval['parent_submission_sha256'],
                    approval_sha256=approval['parent_approval_sha256'], parent_receipt_pins=pins, **hold.choose(observed))
    need(read(hold_root/'selection.json') == selected, "Hold selection disagrees with verified CML measurements")
    proofs, flags = [], []
    for i in range(6):
        if selected['action']=='skip':
            receipt=hold.checked_skip(hold_root,i,selected)
            need(receipt['array_id']==HOLD_ID and receipt['solver_runs']==0, 'Wrong parent skip receipt')
            proofs.append(dict(skipped_sha256=digest(hold_root/f'skipped-{i}.json')))
        else:
            need(not (hold_root/f'skipped-{i}.json').exists(), 'Conflicting parent skip receipt')
            phase, measured=hold.case.checked(hold_root,i,selected['cml_group_index'],hold_approval)
            need(phase['array_id']==HOLD_ID and phase['case_index']==i and phase['stage_case_pass']==measured['stage_case_pass'],
                 'Wrong executed parent receipt')
            d=hold_root/f'case-{i}'
            proofs.append({k:digest(d/(k+'.json')) for k in ('phase_receipt','measurements','retirement_receipt','raw_cleanup_complete')})
            flags.append(phase['stage_case_pass'])
    passed = None if selected['action']=='skip' else (all(flags[:3]) or all(flags[3:]))
    return observed, dict(cml_receipt_pins=pins, hold_selection_sha256=digest(hold_root/'selection.json'),
                          hold_terminal_receipts=proofs, hold_completed_cases=len(flags), hold_skipped_cases=6-len(flags),
                          hold_stage_frontend_pass=passed)


def selection(root, approval):
    with hold.selection_lock(root):
        measurements, receipts = verified_predecessors(approval)
        record = dict(schema=case.SCHEMA, diagnostic_only=True, parent_array_id=HOLD_ID,cml_array_id=CML_ID,
                      parent_submission_sha256=approval['parent_submission_sha256'],
                      approval_sha256=digest(root/'approval.json'), **receipts,
                      **choose(measurements, receipts['hold_stage_frontend_pass']))
        save(root/'selection.json',record)
    return record


def skip_record(root, index, job, array, selected):
    return dict(schema=case.SCHEMA, diagnostic_only=True, state='skipped_before_solver', solver_runs=0,
                case_index=index,job_id=job,array_id=array,reason=selected['reason'],
                selection_sha256=digest(root/'selection.json'),approval_sha256=digest(root/'approval.json'))


def checked_skip(root, index, selected):
    ticket=read(root/'submission.json')
    receipt=read(root/f'skipped-{index}.json')
    need(ticket['state']=='accepted' and ticket['dependency']==DEPENDENCY
         and ticket['approval_sha256']==digest(root/'approval.json') and str(receipt['job_id']).isdecimal()
         and not (root/f'case-{index}').exists()
         and receipt==skip_record(root,index,receipt['job_id'],ticket['job_id'],selected),'Invalid load-diagnostic skip receipt')
    return receipt


def run(root,index,recover=False):
    need(type(index) is int and index in CASES,'Unknown diagnostic lane')
    approval=verify_approval(root)
    job,array=(None,None) if recover else parent.lane_job(root,index)
    selected=selection(root,approval)
    group=selected['cml_group_index']
    d=root/f'case-{index}'
    skipped=root/f'skipped-{index}.json'
    with parent.case_lock(root,index):
        if selected['action']=='skip':
            need(not d.exists(), 'Unexpected solver files for skipped diagnostic')
            if not recover:
                save(skipped,skip_record(root,index,job,array,selected))
            return checked_skip(root,index,selected)
        need(not skipped.exists(),'Diagnostic case has a skip receipt')
        if not d.exists():
            need(not recover,'No diagnostic solver output to recover')
            case.execute(root,index,group,job,array,approval)
        if not (d/'raw_cleanup_complete.json').exists():
            _,facts,status=case.evidence(root,index,group,approval)
            if not (d/'phase_receipt.json').is_file():
                case.analyze(root,index,group,approval)
            case.retire(d,facts,status)
        phase,_=case.checked(root,index,group,approval)
        return dict(case_index=index,state='measured',diagnostic_only=True,phase_sha256=digest(d/'phase_receipt.json'),
                    diagnostic_checks_pass=phase['diagnostic_checks_pass'],stage_frontend_pass=None,full_112gs_adc_pass=None)


def report(root):
    approval=verify_approval(root)
    result=dict(schema=case.SCHEMA,diagnostic_only=True,dependency=DEPENDENCY,completed_cases=0,skipped_cases=0,cases=[],
                stage_group_pass=None,stage_frontend_pass=None,full_112gs_adc_pass=None,
                approval_sha256=digest(root/'approval.json'))
    if not (root/'selection.json').is_file():
        result['status']='awaiting_parent_selection'
        return result
    chosen=selection(root,approval)
    result.update(selection=chosen,selection_sha256=digest(root/'selection.json'))
    for i in CASES:
        d=root/f'case-{i}'
        if chosen['action']=='skip' and (root/f'skipped-{i}.json').is_file():
            result['cases'].append(checked_skip(root,i,chosen))
            result['skipped_cases']+=1
        elif chosen['action']=='simulate' and (d/'raw_cleanup_complete.json').is_file():
            phase,metrics=case.checked(root,i,chosen['cml_group_index'],approval)
            control_index=chosen['cml_group_index']*3+i
            control=Path(approval['cml_root'])/f'case-{control_index}'/'measurements.json'
            paired=case.paired_measurements(read(control),metrics,chosen['cml_receipt_pins'][control_index]['measurements'])
            need(read(d/'paired_to_loaded.json')==paired, "Diagnostic pairing changed")
            result['cases'].append(dict(case_index=i, state='measured',job_id=phase['job_id'],array_id=phase['array_id'],
                diagnostic_only=True,diagnostic_checks_pass=phase['diagnostic_checks_pass'],checks=metrics['checks'],
                design=metrics['case'],rows=metrics['rows'],clock_train=metrics['clock_train'],scoring=phase['scoring'],
                paired=paired,phase_sha256=digest(d/'phase_receipt.json'), measurements_sha256=phase['measurements_sha256'],
                retirement_sha256=digest(d/'retirement_receipt.json'),paired_sha256=phase['paired_sha256']))
            result['completed_cases']+=1
        else:
            result['cases'].append(dict(case_index=i,state='incomplete' if d.exists() else 'not_run'))
    result['status']='in_progress'
    if result['skipped_cases']==len(CASES):
        result['status']='skipped'
    if result['completed_cases']==len(CASES):
        result['status']='complete'
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    cmds=parser.add_subparsers(dest='command',required=True)
    cmds.add_parser('verify')
    for name in ('approval-template','run','recover','report'):
        sub=cmds.add_parser(name)
        sub.add_argument('--root',type=Path,required=True)
        if name in ('run','recover'):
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

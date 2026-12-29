"""Verify, select and run the hold-memory successor of Olympus array 788760."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import math
from pathlib import Path

import hold_design
import hold_case as case
from hold_case import parent, need, read, digest

HERE = Path(__file__).resolve().parent
FILES = {'AUTHORIZATION.json', 'HANDOFF_zh_TW.md', 'DEPENDENCIES.md', 'hold_design.py',
         'test_hold_design.py', 'hold_run.py', 'hold_case.py', 'test_hold_run.py',
         'hold_submit.py', 'test_hold_submit.py', 'hold.sbatch'}
PARENT_ID = '788760'
PARENT_APPROVAL = '7d3d9496aacafe09e9050ca58f265997cfbd2d9cd9f3cd89904c00047678716f'
KEEP_LOADED = 'f27a4c4bbf8c5e58ba9ef0f17003c7cd099b28e4e297ad574599bdabfacd5373'
GROUPS = range(6)
CASES = range(6)
HISTORIES = ('plateau', 'alternate', 'multilevel')
PORTS = ('handoff_at_low', 'handoff_at_main')


def verify():
    seen = set()
    for line in case.MANIFEST.read_text(encoding='ascii').splitlines():
        pin, name = line.split('  ', 1)
        need(name in FILES and name not in seen and digest(HERE/name) == pin,
             'Successor manifest mismatch: ' + name)
        seen.add(name)
    need(seen == FILES, 'Incomplete successor manifest')
    auth = read(case.AUTH)
    need(auth['schema'] == case.SCHEMA and auth['keep_loaded_source_sha256'] == KEEP_LOADED
         and auth['parent_array_id'] == PARENT_ID and auth['maximum_solver_runs'] == len(CASES)
         and auth['maximum_concurrent_cpus'] == 6 and auth['solver_timeout_seconds'] == 3600
         and auth['corner'] == 'tt' and auth['execution_account'] == 'first', 'Invalid successor authority')
    originals = set(parent.verify().values())
    pins = {}
    distinct = set()
    for group in GROUPS:
        pins[str(group)] = {}
        for idx in CASES:
            deck, meta = hold_design.build(group, idx)
            pin = sha256(deck).hexdigest()
            diag, wave = meta['diagnostic'], meta['wave']
            need(diag['case'] == hold_design.case_spec(group, idx)
                 and diag['winner_portable_sha256'] == parent.SLICE_SHA
                 and tuple(i['expected_code'] for i in wave['conversions']) == parent.TARGETS
                 and parent.probes(diag) | parent.stack()[1].scoring.required_nodes() <= {'time', *wave['saved_signals']},
                 'Protocol, source, or probes changed')
            pins[str(group)][str(idx)] = pin
            distinct.add(pin)
    need(len(distinct) == 36 and not distinct & originals and auth['portable_sha256'] == pins,
         'Successor input pins differ or repeat')
    return pins


def approval_record(root, approved):
    import hold_submit
    owner, home = hold_submit.io.local_identity()
    src, ticket_pin = hold_submit.parent_admission()
    need(root.resolve(strict=True) == root and root.is_dir() and root.parent == src.parent
         and root.parent == home/'ecen720_28nm'/'runs' and root.name.startswith('pam4_ti112_hold_memory_tt_')
         and root != src, 'Use a fresh first-account successor root')
    return dict(schema=case.SCHEMA, approved=approved, root=str(root),
                first_account_fingerprint=parent.first_account(owner, home),
                parent_root=str(src), parent_array_id=PARENT_ID, parent_approval_sha256=PARENT_APPROVAL,
                parent_submission_sha256=ticket_pin, dependency='afterok:'+PARENT_ID,
                manifest_sha256=digest(case.MANIFEST), authorization_sha256=digest(case.AUTH),
                portable_sha256=verify(), max_concurrent_cpus=6)


def verify_approval(root):
    value = approval_record(root, True)
    need(value == read(root/'approval.json'), 'Changed successor approval')
    return value


def error(row, node):
    value = row[node]['target_error_lsb']
    need(type(value) in (float, int) and math.isfinite(value), 'Nonfinite measured error')
    return value


def hold_evidence(plateau, dynamic):
    """Pair conversions by target and slot; compare signs of the history-induced changes."""
    hit = []
    for p, d in zip(plateau['rows'], dynamic['rows'], strict=True):
        need(d['conversion'] == p['conversion'] and d['target_code'] == p['target_code'],
             'Mismatched history slots')
        held = error(d, 'primary_hold_at_master')
        delta = held - error(p, 'primary_hold_at_master')
        if abs(error(d, 'bus_at_master')) <= 1 and abs(held) > 1 and abs(delta) > 1:
            for port in PORTS:
                outcome = error(d, port)
                if abs(outcome) > 1 and delta * (outcome - error(p, port)) > 0:
                    hit.append(dict(history=dynamic['case']['stimulus'], conversion=d['conversion'],
                                    aperture=port, hold_error_lsb=held, hold_change_lsb=delta,
                                    handoff_error_lsb=outcome))
    return hit


def choose(metrics):
    need(len(metrics) == 18, 'All eighteen checked parent cases are required')
    for idx, m in enumerate(metrics):
        need(m['case'] == parent.ti_design.case_spec(idx) and len(m['rows']) == 12
             and m['stage_case_pass'] == all(m['checks'].values()), 'Invalid measured parent case')
    if any(all(m['stage_case_pass'] for m in metrics[g*3:g*3+3]) for g in GROUPS):
        return dict(action='skip', reason='parent_frontend_already_passed', cml_group_index=None, candidates=[])
    candidates = []
    for g in GROUPS:
        batch = metrics[g*3:g*3+3]
        plateau = batch[0]
        common = ('edges_pass', 'source_target_pass', 'primary_clock_train', 'handoff_cm_pass')
        if not all(m['checks'][k] for m in batch for k in common) or not plateau['checks']['handoff_diff_pass']:
            continue
        witnesses = [row for dynamic in batch[1:] for row in hold_evidence(plateau,dynamic)]
        if witnesses:
            peaks = [max(abs(error(row, port)) for row in m['rows'] for port in PORTS) for m in batch]
            candidates.append(dict(group_index=g, hardware_group=plateau['case']['hardware_group'],
                                   worst_diff_lsb=max(peaks), plateau_peak_lsb=peaks[0], witnesses=witnesses))
    candidates.sort(key=lambda c:(c['worst_diff_lsb'], c['plateau_peak_lsb'], c['group_index']))
    if not candidates:
        return dict(action='skip', reason='parent_has_no_qualified_hold_limited_group',
                    cml_group_index=None, candidates=[])
    return dict(action='simulate', reason='measured_hold_history_error',
                cml_group_index=candidates[0]['group_index'], candidates=candidates)


@contextmanager
def selection_lock(root):
    import fcntl
    with (root/'selection.lock').open('a+b') as lock:
        # Array elements share this record and must wait for its first full audit.
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def selection(root, approval, refresh=False):
    src = Path(approval['parent_root'])
    dest = root/'selection.json'
    with selection_lock(root):
        full = refresh or not dest.is_file()
        if full:
            old = parent.verify_approval(src)
        proofs, measurements = [], []
        for idx in range(18):
            d = src/f'case-{idx}'
            if full:
                phase, observed = parent.checked(src, idx, old)
            else:
                phase, observed = read(d/'phase_receipt.json'), read(d/'measurements.json')
            pins = {name:digest(d/(name+'.json')) for name in
                    ('phase_receipt','measurements','retirement_receipt','raw_cleanup_complete')}
            need(phase['array_id'] == PARENT_ID and phase['case_index'] == idx
                 and phase['approval_sha256'] == PARENT_APPROVAL
                 and phase['measurements_sha256'] == pins['measurements']
                 and phase['stage_case_pass'] == observed['stage_case_pass'], 'Parent receipt mismatch')
            proofs.append(pins)
            measurements.append(observed)
        record = dict(schema=case.SCHEMA, parent_array_id=PARENT_ID,
                      parent_approval_sha256=PARENT_APPROVAL,
                      parent_submission_sha256=approval['parent_submission_sha256'],
                      approval_sha256=digest(root/'approval.json'), parent_receipt_pins=proofs,
                      **choose(measurements))
        parent.save(dest, record)
    return record


def skip_receipt(root,index,job,array,selected):
    return dict(schema=case.SCHEMA,state='skipped_before_solver',case_index=index,job_id=job,
                array_id=array,reason=selected['reason'],selection_sha256=digest(root/'selection.json'),
                approval_sha256=digest(root/'approval.json'),solver_runs=0)


def run(root, index, recover=False):
    need(type(index) is int and index in CASES, 'Unknown hold case')
    approval = verify_approval(root)
    job, array = (None, None) if recover else parent.lane_job(root, index)
    chosen = selection(root, approval)
    group = chosen['cml_group_index']
    directory = root/f'case-{index}'
    skipped = root/f'skipped-{index}.json'
    with parent.case_lock(root,index):
        if chosen['action'] == 'skip':
            need(not directory.exists(), 'A skipped hold variant already has solver artifacts')
            if recover:
                return checked_skip(root,index,chosen)
            record = skip_receipt(root,index,job,array,chosen)
            parent.save(skipped, record)
            return record
        need(not skipped.exists(), 'Physical case already has a skip receipt')
        if not directory.exists():
            need(not recover, 'No previous solver execution to recover')
            case.execute(root,index,group,job,array,approval)
        if not (directory/'raw_cleanup_complete.json').exists():
            _, facts, status = case.evidence(root,index,group,approval)
            if not (directory/'phase_receipt.json').is_file():
                case.analyze(root,index,group,approval)
            case.retire(directory,facts,status)
        phase, _ = case.checked(root,index,group,approval)
    return dict(case_index=index, stage_case_pass=phase['stage_case_pass'],
                phase_sha256=digest(directory/'phase_receipt.json'), full_112gs_adc_pass=None)


def checked_skip(root,index,chosen):
    record = read(root/f'skipped-{index}.json')
    ticket = read(root/'submission.json')
    need(ticket['state'] == 'accepted' and ticket['dependency'] == 'afterok:'+PARENT_ID
         and ticket['approval_sha256'] == digest(root/'approval.json')
         and str(record['job_id']).isdecimal() and not (root/f'case-{index}').exists()
         and record == skip_receipt(root,index,record['job_id'],ticket['job_id'],chosen),
         'Invalid skip receipt')
    return record


def report(root):
    approval = verify_approval(root)
    output = dict(schema=case.SCHEMA, dependency='afterok:'+PARENT_ID, cases=[], hardware_groups=[],
                  completed_cases=0, skipped_cases=0, stage_frontend_pass=None, full_112gs_adc_pass=None,
                  approval_sha256=digest(root/'approval.json'))
    if not (root/'selection.json').exists():
        output['status']='awaiting_parent_selection'
        return output
    chosen = selection(root,approval,refresh=True)
    group = chosen['cml_group_index']
    output.update(selection_sha256=digest(root/'selection.json'), selection=chosen)
    for idx in CASES:
        d = root/f'case-{idx}'
        if chosen['action']=='skip' and (root/f'skipped-{idx}.json').exists():
            output['cases'].append(checked_skip(root,idx,chosen))
            output['skipped_cases']+=1
        elif chosen['action']=='simulate' and (d/'raw_cleanup_complete.json').exists():
            phase, measured = case.checked(root,idx,group,approval)
            output['cases'].append(dict(case_index=idx,state='measured',design=hold_design.case_spec(group,idx),
                array_id=phase['array_id'],job_id=phase['job_id'],checks=measured['checks'],rows=measured['rows'],
                clock_train=measured['clock_train'],scoring=phase['scoring'],stage_case_pass=phase['stage_case_pass'],
                phase_sha256=digest(d/'phase_receipt.json'),measurements_sha256=phase['measurements_sha256'],
                retirement_sha256=digest(d/'retirement_receipt.json')))
            output['completed_cases']+=1
        else:
            output['cases'].append(dict(case_index=idx,state='incomplete' if d.exists() else 'not_run'))
    if chosen['action']=='skip':
        output['status']='skipped' if output['skipped_cases']==len(CASES) else 'skip_in_progress'
        return output
    for start in (0,3):
        rows=output['cases'][start:start+3]
        done=all(r['state']=='measured' for r in rows)
        output['hardware_groups'].append(dict(hardware_group=hold_design.case_spec(group,start)['hardware_group'],
            histories=dict(zip(HISTORIES,range(start,start+3))), complete=done,
            stage_group_pass=all(r['stage_case_pass'] for r in rows) if done else None))
    passed=any(g['stage_group_pass'] for g in output['hardware_groups'])
    complete=output['completed_cases']==len(CASES)
    output.update(status='complete' if complete else 'in_progress',
                  stage_frontend_pass=True if passed else (False if complete else None))
    return output


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    cmds=parser.add_subparsers(dest='command',required=True)
    cmds.add_parser('verify')
    for name in ('approval-template','run','recover','report'):
        sub=cmds.add_parser(name)
        sub.add_argument('--root',type=Path,required=True)
        if name in ('run','recover'):
            sub.add_argument('--index',type=int,required=True)
    args=parser.parse_args()
    if args.command=='verify':
        result=verify()
    else:
        root=args.root.resolve(strict=True)
        if args.command=='approval-template':
            result=approval_record(root,False)
            parent.stack()[2].write_record(root/'approval.json',result)
        elif args.command=='report':
            result=report(root)
        else:
            result=run(root,args.index,recover=args.command=='recover')
    print(json.dumps(result,indent=2,allow_nan=False))


if __name__=='__main__':
    main()

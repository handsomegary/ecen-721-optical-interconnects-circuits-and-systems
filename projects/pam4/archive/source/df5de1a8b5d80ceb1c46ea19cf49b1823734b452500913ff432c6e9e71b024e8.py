"""Run the bounded loaded-aperture TI112 front-end experiment on the first account."""
import argparse
from bisect import bisect_left, bisect_right
from contextlib import contextmanager
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import time

import ti_design


HERE = Path(__file__).resolve().parent
MANIFEST = HERE / 'SHA256SUMS.txt'
AUTH = HERE / 'AUTHORIZATION.json'
SCHEMA = 'pam4_ti112_frontend_fix_tt_20261126'
WINNER_SHA = '2eaa3f2a41e16d3426fe1aa7ba01a4889a04e8101355026f1d35269febc9a398'
PHASE_SHA = 'b1e9069c95dfaccf4b7b55ac02bd58614ed1a4f7a17ee8307a69acdc1bdd3b0a'
SLICE_SHA = 'c31b89fd50406dbff7e9b5a97167b3a42d981f87209886cf5d8cbf7a7f68cf6e'
FINE_APPROVAL_SHA = '23f321a709d417b4a843c16edec1e4c94a4f596742c44d26a752b435b5343c41'
FIRST_ROOT = 'pam4_sar7_three_day_tt_20261118.WyIhU0'
FIRST_ADMISSION = '3a1eaa26c74c298152557b5bc3e42f6bfc21aca20ae8629cface63a75f10a0ab'
REOPEN_SHA = 'b61ba0f069e895fe0d6b9ff54e74daee0034329dbdbffab97f7ff0ce7d9589f0'
BASE_REPORT = '63f93e6dada2845c8428c052898e2a22efd9d795c954f5a928d45434a3865aa6'
FILES = {'SUCCESS.json', 'case3_phase_receipt.json', 'EVIDENCE_zh_TW.md','AUTHORIZATION.json', 'HANDOFF_zh_TW.md', 'DEPENDENCIES.md', 'ti_design.py', 'ti_run.py',
         'ti_submit.py', 'ti.sbatch', 'test_ti_design.py', 'test_ti_run.py', 'test_ti_submit.py'}
EVIDENCE = ('bench.scs', 'case.json', 'execution_intent.json', 'run_status.json', 'spectre.log',
            'runner_stdout.log', 'measurements.json', 'phase_receipt.json')
MAX_FILE = 512 * 1024**2
MAX_TOTAL = 600 * 1024**2
LANES = 6
CASE_IDS = tuple(range(18))
TARGETS = (64, 0, 127, 31, 96, 63, 65, 85, 42, 1, 126, 64)


def need(value, message):
    if not value:
        raise ValueError(message)


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def stack():
    return ti_design.prior().fine_design.prior().environment()


def verify():
    seen = set()
    for line in MANIFEST.read_text(encoding='ascii').splitlines():
        pin, name = line.split('  ', 1)
        need(name in FILES and name not in seen and digest(HERE/name) == pin, 'Invalid sealed file: ' + name)
        seen.add(name)
    need(seen == FILES, 'Incomplete integration package')
    auth = read(AUTH)
    need(auth['schema'] == SCHEMA and auth['source_phase_sha256'] == PHASE_SHA
         and auth['source_success_sha256'] == WINNER_SHA and auth['source_slice_sha256'] == SLICE_SHA
         and auth['authorization_source_sha256'] == '1749001f214fc0b2c4e667c1c7ed3e35c9cf09ae1bb58f1aee2ad07d2d9271c6'
         and auth['reopen_source_sha256'] == REOPEN_SHA and auth['baseline_report_sha256'] == BASE_REPORT
         and auth['execution_account'] == 'first' and auth['minutes_per_task'] == 120
         and auth['cpus_per_task'] == 1 and auth['qos'] == 'olympus-academic'
         and auth['cases'] == [ti_design.case_spec(i) for i in CASE_IDS]
         and auth['maximum_concurrent_cpus'] == LANES and auth['maximum_solver_runs'] == len(CASE_IDS)
         and auth['solver_timeout_seconds'] == 3600 and tuple(ti_design.case_ids()) == CASE_IDS,
         'Changed authorized integration batch')
    historical_winner(HERE)
    pins = {}
    for index in CASE_IDS:
        deck, meta = ti_design.build(index)
        pins[str(index)] = sha256(deck).hexdigest()
        need(tuple(c['expected_code'] for c in meta['wave']['conversions']) == TARGETS
             and meta['diagnostic']['winner_portable_sha256'] == SLICE_SHA
             and (stack()[1].scoring.required_nodes() | probes(meta['diagnostic'])) <= {'time', *meta['wave']['saved_signals']},
             'Changed slice protocol, winner, or saved probes')
    need(pins == auth['portable_sha256'] and len(set(pins.values())) == len(pins)
         and set(pins.values()).isdisjoint(auth['excluded_prior_inputs']), 'Unexpected physical builds')
    return pins


def historical_winner(source):
    success, phase = source/'SUCCESS.json', source/'case3_phase_receipt.json'
    need(digest(success) == WINNER_SHA and digest(phase) == PHASE_SHA,
         'Unexpected original TT pass or phase')
    marker, receipt = read(success), read(phase)
    need(marker['case_index'] == receipt['case_index'] == 3 and marker['full_sha256'] == PHASE_SHA
         and receipt['portable_sha256'] == SLICE_SHA and receipt['approval_sha256'] == FINE_APPROVAL_SHA
         and receipt['array_id'] == '769731' and receipt['slurm_job_id'] == '769735'
         and stack()[1].full_pass(receipt['scoring']), 'Original physical full-TT winner binding differs')


def first_account(owner, home):
    runs = home/'ecen720_28nm'/'runs'
    source = runs/FIRST_ROOT
    proof = source/'campaign_submission.json'
    need(proof.is_file() and proof.resolve(strict=True) == proof and digest(proof) == FIRST_ADMISSION,
         'Missing or changed original first-account campaign receipt')
    binding = read(proof)['packet']['binding']
    need(binding['owner'] == owner and binding['root'] == str(source),
         'Effective account does not match the original first-account campaign')
    return sha256(str(home).encode()).hexdigest()


def approval_record(root, approved):
    from ti_submit import io, PREFIX
    owner, home = io.local_identity()
    fingerprint = first_account(owner, home)
    need(root.resolve(strict=True) == root and root.is_dir() and root.name.startswith(PREFIX)
         and root.parent == home/'ecen720_28nm'/'runs', 'Use a separate first-account run root')
    return dict(schema=SCHEMA, approved=approved, root=str(root), first_account_fingerprint=fingerprint,
                first_account_admission_sha256=FIRST_ADMISSION, reopen_source_sha256=REOPEN_SHA,
                baseline_report_sha256=BASE_REPORT, source_phase_sha256=PHASE_SHA,
                source_success_sha256=WINNER_SHA, source_slice_sha256=SLICE_SHA,
                manifest_sha256=digest(MANIFEST), authorization_sha256=digest(AUTH), portable_sha256=verify(),
                max_concurrent_cpus=LANES)


def verify_approval(root):
    approved = approval_record(root, True)
    need(read(root/'approval.json') == approved, 'Approval differs from evidence or finite case matrix')
    return approved


def lane_job(root, index):
    job, array = os.environ.get('SLURM_JOB_ID',''), os.environ.get('SLURM_ARRAY_JOB_ID','')
    need(job.isdecimal() and array.isdecimal() and os.environ.get('SLURM_CPUS_PER_TASK') == '1'
         and os.environ.get('SLURM_ARRAY_TASK_ID') == str(index), 'Wrong integration array element')
    for _ in range(30):
        if (root/'submission.json').is_file():
            ticket = read(root/'submission.json')
            need(ticket['approval_sha256'] == digest(root/'approval.json'), 'Wrong admission approval')
            if ticket['state'] == 'accepted':
                need(ticket['job_id'] == array, 'Wrong accepted integration array')
                return job, array
            need(ticket['state'] == 'submitting', 'Uncertain scheduler admission')
        time.sleep(1)
    raise ValueError('No accepted job receipt for this array')


@contextmanager
def case_lock(root, index):
    import fcntl
    with (root/f'case-{index}.lock').open('a+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def save(path, data):
    campaign = stack()[2]
    campaign.atomic_new(path, data)
    need(read(path) == data, 'Existing output differs: '+path.name)


def execute(root, index, job, array, approval):
    _, _, _, source, _, _ = stack()
    portable, meta = ti_design.build(index)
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
    case = dict(schema=SCHEMA, case_index=index, array_task_id=index, slurm_job_id=job, array_id=array,
                approval_sha256=digest(root/'approval.json'), winner_sha256=PHASE_SHA,
                portable_sha256=pin, bench_sha256=digest(directory/'bench.scs'), settings=meta['diagnostic'],
                wave=meta['wave'])
    save(directory/'case.json', case)
    source.common.run_classic(directory, case['bench_sha256'],
        dict(format=SCHEMA, case_id=f'ti112_{index}', case_sha256=digest(directory/'case.json'),
             design_source_sha256=digest(MANIFEST)), read(AUTH)['solver_timeout_seconds'], simulator, env,
        max_solver_file_bytes=MAX_FILE)


def evidence(root, index, approval):
    directory = root/f'case-{index}'
    case = read(directory/'case.json')
    status = read(directory/'run_status.json')
    packet = read(root/'submission.json')
    need(directory == directory.resolve(strict=True) and case['schema'] == status['format'] == SCHEMA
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


def falling_edge(grid, values, center, vdd):
    """Return the unique interpolated falling 50% crossing in the local clock window."""
    left = max(0, bisect_left(grid, center-3e-12)-1)
    right = min(len(grid), bisect_right(grid, center+3e-12)+1)
    crossings = []
    for j in range(left+1, right):
        if values[j-1] > 0.5*vdd >= values[j]:
            edge = grid[j-1]+(grid[j]-grid[j-1])*(values[j-1]-0.5*vdd)/(values[j-1]-values[j])
            if abs(edge-center) <= 3e-12:
                crossings.append(edge)
    return crossings[0] if len(crossings) == 1 else None


def primary_sequence(values, diagnostic, wave):
    grid = values['time']
    ui, period = diagnostic['slot_s'], diagnostic['bank_period_s']
    clocks = diagnostic['master_clock_nodes']
    need(len(set(clocks)) == len(clocks) == 8 and abs(ui*112e9-1) < 1e-9
         and abs(period/ui-8) < 1e-9 and abs(wave['period_s']/ui-64) < 1e-9, 'Changed bank timing plan')
    start = diagnostic['aperture_s'][0]
    # Mid-slot boundaries separate complete interior clock transitions from truncated endpoints.
    count = int(math.floor((grid[-1]-start)/ui-0.5))+1
    need(count >= 64, 'Short integration aperture trace')
    lower = start-0.5*ui
    upper = start+(count-0.5)*ui
    need(grid[0] <= lower < upper <= grid[-1], 'Incomplete clock observation interval')
    left, right = bisect_left(grid, lower)-1, bisect_right(grid, upper)
    observed = []
    threshold = 0.5 * wave['vdd_V']
    for bank, name in enumerate(clocks):
        volt = values[name]
        for j in range(max(1,left+1), min(len(grid),right+1)):
            if volt[j-1] > threshold >= volt[j]:
                t = grid[j-1]+(grid[j]-grid[j-1])*(volt[j-1]-threshold)/(volt[j-1]-volt[j])
                if lower <= t < upper:
                    observed.append((t, bank))
    observed.sort()
    matched = []
    for k, (edge, bank) in enumerate(observed):
        t = start+k*ui
        matched.append(dict(slot=k, actual_bank=bank, expected_bank=k%8, edge_s=edge, error_ps=(edge-t)*1e12))
    gaps = [1e12*(b[0]-a[0]) for a,b in zip(observed,observed[1:])]
    peak = max((abs(x['error_ps']) for x in matched), default=None)
    passed = (len(observed) == count and all(r['expected_bank'] == r['actual_bank'] for r in matched)
              and peak is not None and peak <= .5)
    return dict(expected_count=count, measured_count=len(observed), peak_edge_error_ps=peak,
                min_interval_ps=min(gaps,default=None), max_interval_ps=max(gaps,default=None),
                first_edge_s=observed[0][0] if observed else None, actual_clock_train_pass=passed,
                bank_order_errors=sum(r['actual_bank'] != r['expected_bank'] for r in matched),
                outliers=[r for r in matched if abs(r['error_ps']) > .5 or r['expected_bank'] != r['actual_bank']])


def probes(diagnostic):
    return {'time', *diagnostic['source_pair'], *diagnostic['bus_pair'], *diagnostic['primary_hold_pair'],
            *diagnostic['handoff_pair'], *diagnostic['master_clock_nodes'], diagnostic['track_clock_node'],
            diagnostic['low_track_clock_node'], 'mp', 'mn'}


def observe(values, wave, diagnostic, scorer, slice_pass):
    nodes = probes(diagnostic)
    grid = scorer.validate_trace_arrays(values, nodes, wave['stop_s'], wave['strobe_s'])
    sequence = primary_sequence(values, diagnostic, wave)
    vdd, lsb, nominal_cm = wave['vdd_V'], wave['lsb_V'], wave['input_cm_V']
    def at(pair, t, target):
        if t is None:
            return None
        pos, neg = [scorer.interpolate(grid, values[n], t) for n in pair]
        return dict(diff_V=pos-neg, target_error_lsb=(pos-neg-target)/lsb,
                    cm_V=(pos+neg)/2, cm_error_mV=1e3*((pos+neg)/2-nominal_cm))
    rows=[]
    for cv, intended, low, main, target in zip(wave['conversions'],diagnostic['aperture_s'],
            diagnostic['low_track_close_s'],diagnostic['track_close_s'],diagnostic['source_targets_V'],strict=True):
        need(cv['source_diff_V'] == target and intended < low < main < cv['sample_s'] and
             cv['index'] == len(rows), 'Incorrect selected input mapping or clock plan')
        edges=[falling_edge(grid,values[name],t,vdd) for name,t in zip(
            (diagnostic['master_clock_node'],diagnostic['low_track_clock_node'],diagnostic['track_clock_node']),
            (intended,low,main),strict=True)]
        tmaster,tlow,tmain = edges
        errors = [None if e is None else 1e12*(e-t) for e,t in zip(edges,(intended,low,main),strict=True)]
        timing = all(x is not None and abs(x) <= 0.5 for x in errors) and tmaster < tlow < tmain
        src = at(diagnostic['source_pair'],tmaster,target)
        bus = at(diagnostic['bus_pair'],tmaster,target)
        handoffs=[at(diagnostic['handoff_pair'],t,target) for t in (tlow,tmain)]
        rows.append(dict(conversion=cv['index'], target_code=cv['expected_code'], target_diff_V=target,
                         intended_edges_s=[intended,low,main], measured_edges_s=edges, edge_error_ps=errors,
                         source_at_master=src, bus_at_master=bus,
                         primary_hold_at_master=at(diagnostic['primary_hold_pair'],tmaster,target),
                         primary_hold_at_low=at(diagnostic['primary_hold_pair'],tlow,target),
                         primary_hold_at_main=at(diagnostic['primary_hold_pair'],tmain,target),
                         handoff_at_low=handoffs[0], handoff_at_main=handoffs[1],
                         sampled_dac=at(wave['dac_pair'],cv['sample_s'],target),
                         edges_pass=timing, source_target_pass=src is not None and abs(src['target_error_lsb']) <= .05,
                         handoff_diff_pass=all(x is not None and abs(x['target_error_lsb']) <= 1 for x in handoffs),
                         handoff_cm_pass=all(x is not None and abs(x['cm_error_mV']) <= 10 for x in handoffs)))
    need(len(rows)==12, 'Missing original twelve histories')
    checks={k:all(r[k] for r in rows) for k in ('edges_pass','source_target_pass','handoff_diff_pass','handoff_cm_pass')}
    checks.update(primary_clock_train=sequence['actual_clock_train_pass'], original_slice_code_gates=slice_pass)
    return dict(case=diagnostic['case'], rows=rows, clock_train=sequence, checks=checks,
                stage_case_pass=all(checks.values()), full_112gs_adc_pass=None)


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
    receipt=dict(schema=SCHEMA,case_index=index,portable_sha256=case['portable_sha256'],approval_sha256=case['approval_sha256'],
                 winner_sha256=PHASE_SHA,job_id=case['slurm_job_id'],array_id=case['array_id'],
                 transient_sha256=parsed.sha256,scoring=score,stage_case_pass=observed['stage_case_pass'],
                 full_112gs_adc_pass=None,measurements_sha256=digest(directory/'measurements.json'))
    save(directory/'phase_receipt.json',receipt)


def checked_output(directory, case, status):
    receipt=read(directory/'phase_receipt.json')
    metrics=read(directory/'measurements.json')
    need(receipt['schema']==SCHEMA and receipt['case_index']==case['case_index']
         and receipt['portable_sha256']==case['portable_sha256'] and receipt['approval_sha256']==case['approval_sha256']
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
    return receipt,metrics


def run(root,index,recover=False):
    need(type(index) is int and index in CASE_IDS,'Unknown integration case')
    approval=verify_approval(root)
    job,array=(None,None) if recover else lane_job(root,index)
    with case_lock(root,index):
        directory=root/f'case-{index}'
        if not directory.exists():
            need(not recover,'No solver output to recover')
            execute(root,index,job,array,approval)
        if not (directory/'raw_cleanup_complete.json').exists():
            directory,case,status=evidence(root,index,approval)
            if not (directory/'phase_receipt.json').is_file():
                analyze(root,index,approval)
            retire(directory,case,status)
        receipt,metrics=checked(root,index,approval)
    return dict(case_index=index,phase_sha256=digest(directory/'phase_receipt.json'),checks=metrics['checks'],
                stage_case_pass=receipt['stage_case_pass'],full_112gs_adc_pass=None)


def hardware_groups(cases, planned):
    """Require all three prescribed histories on the same physical hardware."""
    groups = {}
    for index, spec in planned.items():
        name = spec['hardware_group']
        hardware = {k:v for k,v in spec.items() if k not in ('stimulus', 'index')}
        fixed, members = groups.setdefault(name, (hardware, {}))
        need(fixed == hardware, 'Inconsistent hardware in a history group')
        need(spec['stimulus'] not in members, 'Duplicate history for physical group')
        members[spec['stimulus']] = index
    need(len(groups) == 6 and all(set(members) == {'plateau', 'alternate', 'multilevel'}
                                  for _, members in groups.values()), 'Incomplete planned hardware groups')
    result = []
    for spec, members in groups.values():
        complete = all(i in cases for i in members.values())
        passed = all(cases[i]['stage_case_pass'] for i in members.values()) if complete else None
        result.append(dict(**spec, histories=members, complete=complete, stage_group_pass=passed))
    return result


def report(root):
    approval=verify_approval(root)
    output,done,planned=[],{},{}
    for i in CASE_IDS:
        planned[i]=ti_design.case_spec(i)
        directory=root/f'case-{i}'
        if not (directory/'raw_cleanup_complete.json').is_file():
            output.append(dict(case_index=i,state='incomplete' if directory.exists() else 'not_run'))
            continue
        receipt,metrics=checked(root,i,approval)
        done[i]=receipt
        output.append(dict(case_index=i,state='measured',design=planned[i],job_id=receipt['job_id'],
                           array_id=receipt['array_id'],slice_counts=receipt['scoring']['counts'],
                           slice_gate=receipt['scoring']['gate'],codes=receipt['scoring']['codes'],
                           stage_case_pass=receipt['stage_case_pass'],checks=metrics['checks'],rows=metrics['rows'],
                           clock_train=metrics['clock_train'],phase_sha256=digest(directory/'phase_receipt.json'),
                           measurements_sha256=receipt['measurements_sha256'],
                           retirement_sha256=digest(directory/'retirement_receipt.json')))
    groups=hardware_groups(done,planned)
    passed=any(g['stage_group_pass'] for g in groups)
    return dict(schema=SCHEMA,cases=output,hardware_groups=groups,completed_cases=len(done),
                stage_frontend_pass=True if passed else (False if len(done)==len(planned) else None),
                full_112gs_adc_pass=None,baseline_report_sha256=BASE_REPORT,source_slice_sha256=SLICE_SHA,source_phase_sha256=PHASE_SHA,
                approval_sha256=digest(root/'approval.json'))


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
            stack()[2].write_record(root/'approval.json',result)
        elif args.command=='report':
            result=report(root)
        else:
            result=run(root,args.index,recover=args.command=='recover')
    print(json.dumps(result,indent=2,allow_nan=False))


if __name__=='__main__':
    main()

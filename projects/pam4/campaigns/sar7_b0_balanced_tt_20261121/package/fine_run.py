"""Execute the five physical b0 load cases and authenticate their original full TT results."""

import argparse
from datetime import datetime
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import time

import fine_design


HERE = Path(__file__).resolve().parent
MANIFEST = HERE / 'SHA256SUMS.txt'
AUTH = HERE / 'AUTHORIZATION.json'
SCHEMA = 'sar7_b0_balanced_tt_20261121'
SUMMARY_SHA = '3a58eb73ea03570ba4987a9298dfc2ea894014a304a5c5875289ff82edc3b244'
REPORT_SHA = 'd74e5a4e8b097863d354cff7946f692af65dd85e22f38c395cab02b81914ca53'
SOLVER_TIMEOUT = 900


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def verify():
    required = {'fine_run.py', 'fine_design.py', 'fine_submit.py', 'fine.sbatch', 'AUTHORIZATION.json',
                'HANDOFF_zh_TW.md', 'test_fine_run.py', 'test_fine_design.py', 'test_fine_submit.py'}
    pins = {}
    for line in MANIFEST.read_text(encoding='ascii').splitlines():
        pin, name = line.split('  ', 1)
        need(re.fullmatch(r'[A-Za-z0-9_]+\.(py|sbatch|md|json)', name) and name not in pins
             and digest(HERE / name) == pin, 'Invalid manifest entry: ' + name)
        pins[name] = pin
    applicable = {f.name for f in HERE.iterdir() if f.is_file() and f.suffix in ('.py', '.sbatch')}
    need(required == set(pins) and applicable <= required, 'Incomplete source manifest')
    auth = read(AUTH)
    need(auth['schema'] == SCHEMA and auth['source_margin_summary_sha256'] == SUMMARY_SHA
         and auth['prior_final_report_sha256'] == REPORT_SHA and auth['maximum_concurrent_cpus'] == 5
         and auth['maximum_solver_runs'] == 5 and auth['solver_timeout_seconds'] == SOLVER_TIMEOUT,
         'Incorrect authorized result or resource scope')
    built = {}
    loads = []
    for i in fine_design.case_ids():
        portable, meta = fine_design.build(i)
        built[str(i)] = sha256(portable).hexdigest()
        spec = meta['diagnostic']['case']
        loads.append([spec['p_aF'], spec['q_aF']])
    need(loads == auth['loads_aF'] and built == auth['portable_sha256'], 'Physical splits or SHA differ from authorization')
    prior = fine_design.prior()
    need(tuple(fine_design.case_ids()) == (0, 1, 2, 3, 4) and len(set(built.values())) == 5
         and prior.audit.BASELINE_PORTABLE_SHA not in built.values(), 'Unexpected physical matrix or baseline replay')
    return built


def history():
    prior = fine_design.prior()
    source = Path(os.environ['PAM4_SAR7_TRANSFER_ROOT']).expanduser().resolve(strict=True)
    summary_path = Path(os.environ['PAM4_SAR7_B0_MARGIN_SUMMARY']).expanduser().resolve(strict=True)
    report_path = Path(os.environ.get('PAM4_SAR7_TRANSFER_REPORT', source / 'transfer_report_20261121.json'))
    need(digest(report_path) == REPORT_SHA and digest(summary_path) == SUMMARY_SHA, 'Historical report changed')
    summary = read(summary_path)
    pins = summary['evidence']
    approval = prior.verify_approval(source, False)
    proof = prior.control_proof(source, approval)
    original = prior.checked(source, 0, approval)
    report = read(report_path)
    need(summary['solver_runs'] == 0 and summary['physical_full_tt_pass_from_this_analysis'] is None
         and report['winner'] is None and report['control_mismatch'] is None
         and digest(source/'CONTROL.json') == pins['control_sha256']
         and digest(source/'approval.json') == pins['approval_sha256'] == proof['approval_sha256']
         and proof['replay_sha256'] == report['cases'][0]['full_sha256'] == pins['full_sha256']['0']
         and original['measurements_sha256'] == report['cases'][0]['measurements_sha256'] == pins['measurements_sha256']['0']
         and pins['report_sha256'] == REPORT_SHA and original['scoring']['gate']['full_tt_pass'] is False,
         'Archived baseline evidence differs')
    return source, approval, pins


def approval_record(root, approved):
    source, previous, pins = history()
    pool = fine_design.prior().environment()[0]
    home = pool.second_home()
    need(root.is_dir() and root == root.resolve(strict=True) and root != source
         and root.parent == home/'ecen720_28nm'/'runs' and root.name.startswith('pam4_sar7_b0_balanced_tt_')
         and sha256(str(home).encode()).hexdigest() == previous['second_account_fingerprint'],
         'Use a dedicated run root on the approved second account')
    return dict(schema=SCHEMA, root=str(root), approved=approved, manifest_sha256=digest(MANIFEST),
                authorization_sha256=digest(AUTH), portable_sha256=verify(), source_root=str(source),
                source_account_fingerprint=previous['source_account_fingerprint'],
                second_account_fingerprint=previous['second_account_fingerprint'],
                transfer_report_sha256=REPORT_SHA, retained_summary_sha256=SUMMARY_SHA,
                control_sha256=pins['control_sha256'], control_full_sha256=pins['full_sha256']['0'],
                control_measurements_sha256=pins['measurements_sha256']['0'],
                max_concurrent_cpus=5, batch_ends_utc=read(AUTH)['batch_ends_utc'])


def verify_approval(root, live=True):
    expected = approval_record(root, True)
    need(read(root/'approval.json') == expected, 'Approved case matrix, account, or source evidence differs')
    if live:
        ends = datetime.fromisoformat(expected['batch_ends_utc'].replace('Z', '+00:00'))
        need(ends.tzinfo is not None and time.time() + SOLVER_TIMEOUT + 120 < ends.timestamp(),
             'Insufficient time remaining in approved batch')
    return expected


def actual_job(root, index):
    job = os.environ.get('SLURM_JOB_ID', '')
    array = os.environ.get('SLURM_ARRAY_JOB_ID', '')
    need(job.isdecimal() and array.isdecimal() and os.environ.get('SLURM_CPUS_PER_TASK') == '1'
         and os.environ.get('SLURM_ARRAY_TASK_ID') == str(index), 'Wrong one-CPU array allocation')
    for attempt in range(30):
        if (root/'submission.json').is_file():
            packet = read(root/'submission.json')
            need(packet['approval_sha256'] == digest(root/'approval.json'), 'Incorrect scheduler approval')
            if packet['state'] == 'accepted':
                need(packet['job_id'] == array, 'Array differs from accepted job ID')
                return job, array
            need(packet['state'] == 'submitting', 'Unknown scheduler admission outcome')
        if attempt < 29:
            time.sleep(1)
    raise ValueError('Missing accepted scheduler receipt')


def signed_b0(observed, values, scorer):
    """Retain signed y-minus-x voltage while the original accepted trace is available."""
    timebase = values['time']
    def difference(at):
        p = scorer.interpolate(timebase, values['XCMP0.y'], at)
        n = scorer.interpolate(timebase, values['XCMP0.x'], at)
        value = 1000 * (p-n)
        need(math.isfinite(value), 'Invalid internal differential voltage')
        return value

    for frame in observed['frames']:
        trial = frame['trials'][-1]
        need(trial['bit'] == 0, 'Misplaced final trial')
        compare, readout = trial['compare_s'], trial['read_s']
        delta = trial['measured_clk50_minus_compare_ps']
        instants = dict(compare=compare, plus5=compare+5e-12, read=readout)
        for delay in (2, 5):
            actual = None if delta is None else compare+(delta+delay)*1e-12
            instants[f'clk50_plus{delay}'] = (actual if actual is not None and timebase[0] <= actual <= readout else None)
        trial['signed_y_minus_x_mV'] = {k: None if at is None else difference(at) for k, at in instants.items()}


def collect(root, index, job, array, approval):
    prior = fine_design.prior()
    _, old, campaign, source, _, _ = prior.environment()
    portable, meta = fine_design.build(index)
    wave = meta['wave']
    directory = root/f'case-{index}'
    directory.mkdir()
    portable_sha = sha256(portable).hexdigest()
    need(portable_sha == approval['portable_sha256'][str(index)], 'Physical candidate differs from approval')
    origin = source.base.run.__globals__['original']
    kit = origin.model_preflight.verify_private_kit(Path(os.environ['PAM4_PDK_ROOT']), 'tt')
    simulator, env = source.common.environment()
    token = source.base.review.gm_center64.BASE.MODEL_TOKEN.encode('ascii')
    model = kit['model_root'].encode('utf-8')
    data = portable.replace(token, model)
    need(portable.count(token) == 1 and data.replace(model, token) == portable, 'Staged input round-trip differs')
    with (directory/'bench.scs').open('xb') as handle:
        handle.write(data)
    case = dict(schema=SCHEMA, case_index=index, slurm_job_id=job, array_id=array,
                approval_sha256=digest(root/'approval.json'), portable_sha256=portable_sha,
                bench_sha256=digest(directory/'bench.scs'), wave=wave, settings=meta['diagnostic'],
                control_full_sha256=approval['control_full_sha256'])
    campaign.write_record(directory/'case.json', case)
    status = source.common.run_classic(directory, case['bench_sha256'],
        dict(format=SCHEMA, case_id=f'b0_balanced_{index}', case_sha256=digest(directory/'case.json'),
             design_source_sha256=digest(MANIFEST)), SOLVER_TIMEOUT, simulator, env,
        max_solver_file_bytes=campaign.RAW_FILE_BYTES)
    origin.verify_effective_scale((directory/'spectre.log').read_bytes())
    inventory = status['raw_inventory']
    need(status['status'] == 'spectre_completed' and status['exit_code'] == 0 and status['slurm_job_id'] == job
         and status['input_deck_sha256_before'] == status['input_deck_sha256_after'] == case['bench_sha256']
         and sum(row['bytes'] for row in inventory) <= campaign.MAX_RAW_TOTAL_BYTES, 'Invalid solver completion')
    trace = [r for r in inventory if r['path'] in ('raw/tranResponse.tran', source.base.review.RAW_NAME)]
    nodes = old.scoring.required_nodes() | prior.metrics.required_nodes()
    need(len(trace) == 1 and nodes <= {'time', *wave['saved_signals']}, 'Missing physical measurement input')
    saved = source.base.review.safe_raw(directory, status, trace[0]['path'].removeprefix('raw/'),
        parser=lambda p: source.base.review.parse_selected(p, required=nodes), max_bytes=campaign.RAW_FILE_BYTES)
    need(saved.sha256 == trace[0]['sha256'] and saved.sweep_names == ['time'] and
         all(saved.unit(n) == ('s' if n == 'time' else 'V') for n in nodes), 'Invalid transient evidence')
    score = old.scoring.score_full(saved.values, wave, source.score)
    score['evaluation_authority'] = SCHEMA
    old.full_pass(score)
    observed = prior.metrics.measure(saved.values, wave, source.score, score)
    signed_b0(observed, saved.values, source.score)
    campaign.write_record(directory/'measurements.json', observed)
    base_path = Path(approval['source_root'])/'case-0'/'measurements.json'
    need(digest(base_path) == approval['control_measurements_sha256'], 'Baseline measurements changed')
    comparison = prior.metrics.compare(read(base_path), observed)
    campaign.write_record(directory/'paired_to_control.json', comparison)
    receipt = dict(schema=SCHEMA, case_index=index, slurm_job_id=job, array_id=array, portable_sha256=portable_sha,
                   approval_sha256=case['approval_sha256'], transient_sha256=saved.sha256,
                   control_full_sha256=approval['control_full_sha256'],
                   measurements_sha256=digest(directory/'measurements.json'),
                   paired_sha256=digest(directory/'paired_to_control.json'), scoring=score)
    campaign.write_record(directory/'phase_receipt.json', receipt)


def checked(root, index, approval):
    directory = root/f'case-{index}'
    receipt = read(directory/'phase_receipt.json')
    case, status = read(directory/'case.json'), read(directory/'run_status.json')
    retired, cleanup = read(directory/'retirement_receipt.json'), read(directory/'raw_cleanup_complete.json')
    packet = read(root/'submission.json')
    need(receipt['schema'] == case['schema'] == SCHEMA and case['case_index'] == receipt['case_index'] == index
         and packet['state'] == 'accepted' and packet['job_id'] == case['array_id'] == receipt['array_id']
         and case['slurm_job_id'] == status['slurm_job_id'] == receipt['slurm_job_id']
         and case['approval_sha256'] == receipt['approval_sha256'] == packet['approval_sha256'] == digest(root/'approval.json')
         and case['control_full_sha256'] == receipt['control_full_sha256'] == approval['control_full_sha256']
         and case['portable_sha256'] == approval['portable_sha256'][str(index)] == receipt['portable_sha256']
         and status['case_sha256'] == digest(directory/'case.json') and status['design_source_sha256'] == digest(MANIFEST)
         and status['input_deck_sha256_before'] == status['input_deck_sha256_after'] == case['bench_sha256']
         == digest(directory/'bench.scs') and status['status'] == 'spectre_completed' and status['exit_code'] == 0
         and receipt['measurements_sha256'] == digest(directory/'measurements.json')
         and receipt['paired_sha256'] == digest(directory/'paired_to_control.json')
         and retired['output_sha256'] == {name: digest(directory/name) for name in fine_design.prior().EVIDENCE}
         and status['raw_inventory'] == retired['inventory']
         and any(row['sha256'] == receipt['transient_sha256'] for row in retired['inventory'])
         and cleanup['retirement_sha256'] == digest(directory/'retirement_receipt.json')
         and cleanup['bytes_retired'] == sum(row['bytes'] for row in retired['inventory'])
         and not (directory/'raw').exists(), 'Incomplete physical evidence, retirement, or provenance')
    return receipt


def winner(root, approval):
    pool, old, _, _, _, _ = fine_design.prior().environment()
    if (root/'FIRST_SUCCESS.json').is_file():
        return pool.validate_first(read(root/'FIRST_SUCCESS.json'), approval['source_account_fingerprint'])
    if not (root/'SUCCESS.json').is_file():
        return None
    marker = read(root/'SUCCESS.json')
    index = marker['case_index']
    need(type(index) is int and index in fine_design.case_ids(), 'Winner outside finite physical matrix')
    result = checked(root, index, approval)
    need(marker == dict(case_index=index, full_sha256=digest(root/f'case-{index}'/'phase_receipt.json'),
                        control_full_sha256=approval['control_full_sha256'])
         and old.full_pass(result['scoring']), 'Winner failed formal TT validation')
    return marker


def run(root, index):
    need(type(index) is int and index in fine_design.case_ids(), 'Unexpected case')
    approval = verify_approval(root)
    job, array = actual_job(root, index)
    prior = fine_design.prior()
    _, old, campaign, _, _, _ = prior.environment()
    phase = root/f'case-{index}'
    if not (phase/'raw_cleanup_complete.json').is_file():
        if winner(root, approval) is not None:
            return dict(skipped=index, reason='verified full TT winner')
        need(not phase.exists(), 'Incomplete physical case retained for inspection; disallow a second solver')
        collect(root, index, job, array, approval)
        prior.retire(root, index)
    result = checked(root, index, approval)
    pin = digest(phase/'phase_receipt.json')
    if old.full_pass(result['scoring']):
        campaign.atomic_new(root/'SUCCESS.json', dict(case_index=index, full_sha256=pin,
                                                      control_full_sha256=approval['control_full_sha256']))
        winner(root, approval)
    return dict(case_index=index, full_sha256=pin, counts=result['scoring']['counts'], gate=result['scoring']['gate'])


def changes(baseline, scored, measured):
    rows = []
    for a, b, word, window, cm in zip(baseline['frames'], measured['frames'], scored['codes'],
                                      scored['physical_read_windows'], scored['common_mode_records'], strict=True):
        index = len(rows)
        need(all(r['conversion'] == index for r in (a, b, word, window, cm)) and
             a['target_code'] == b['target_code'] == word['expected_code'], 'Misaligned twelve-code report')
        old_bit, new_bit = a['trials'][-1], b['trials'][-1]
        same = old_bit['actual_prefix_code'] is not None and old_bit['actual_prefix_code'] == new_bit['actual_prefix_code']
        rows.append(dict(conversion=index, expected=word['expected_code'], control_code=a['comparator_code'],
                         measured_code=word['comparator_code'], registered_code=word['registered_565_code'],
                         signed_error=word['comparator_error'], same_upper_six=same,
                         control_prefix=old_bit['actual_prefix_code'], measured_prefix=new_bit['actual_prefix_code'],
                         control_b0=old_bit['decision'], measured_b0=new_bit['decision'],
                         cmp_reg_agree=word['comparator_registered_agreement'],
                         read_window_valid=window['valid'], common_mode_valid=cm['valid'],
                         signed_y_minus_x_mV=new_bit['signed_y_minus_x_mV']))
    need(len(rows) == 12, 'Missing physical conversion')
    return dict(rows=rows,
                corrected=[r['conversion'] for r in rows if r['control_code'] != r['expected'] and r['signed_error'] == 0],
                newly_wrong_or_unresolved=[r['conversion'] for r in rows if r['control_code'] == r['expected'] and r['signed_error'] != 0],
                upper_six_changed_or_unresolved=[r['conversion'] for r in rows if not r['same_upper_six']],
                protected_b0_or_prefix_changed=[i for i in (4, 5, 7) if not rows[i]['same_upper_six']
                                                or rows[i]['control_b0'] != rows[i]['measured_b0']])


def report(root):
    approval = verify_approval(root, False)
    prior = fine_design.prior()
    base = read(Path(approval['source_root'])/'case-0'/'measurements.json')
    output, measurements = [], {}
    for i in fine_design.case_ids():
        directory = root/f'case-{i}'
        if not (directory/'raw_cleanup_complete.json').is_file():
            output.append(dict(case_index=i, state='incomplete' if directory.exists() else 'not_run'))
            continue
        receipt = checked(root, i, approval)
        score = receipt['scoring']
        measured = read(directory/'measurements.json')
        measurements[i] = measured
        output.append(dict(case_index=i, state='measured', job_id=receipt['slurm_job_id'], array_id=receipt['array_id'],
                           settings=read(directory/'case.json')['settings'], gate=score['gate'], counts=score['counts'],
                           full_tt_pass=prior.environment()[1].full_pass(score), versus_control=changes(base, score, measured),
                           measurements_sha256=receipt['measurements_sha256'], paired_sha256=receipt['paired_sha256'],
                           retirement_sha256=digest(directory/'retirement_receipt.json'),
                           full_sha256=digest(directory/'phase_receipt.json')))
    pairs = [dict(from_case=a, to_case=b, comparison=prior.metrics.compare(measurements[a], measurements[b]))
             for a,b in ((0,1),(0,2),(0,3),(0,4),(1,2),(3,4)) if a in measurements and b in measurements]
    return dict(schema=SCHEMA, approval_sha256=digest(root/'approval.json'), winner=winner(root,approval),
                control_full_sha256=approval['control_full_sha256'], cases=output, paired_physical=pairs)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    actions = cli.add_subparsers(dest='cmd', required=True)
    actions.add_parser('verify')
    for action in ('approval-template', 'run', 'report', 'import-first-success'):
        p = actions.add_parser(action)
        p.add_argument('--root', type=Path, required=True)
        if action == 'run':
            p.add_argument('--index', type=int, required=True)
        if action == 'import-first-success':
            p.add_argument('--proof', type=Path, required=True)
    args = cli.parse_args()
    if args.cmd == 'verify':
        value = verify()
    elif args.cmd == 'run':
        value = run(args.root.resolve(strict=True), args.index)
    elif args.cmd == 'report':
        value = report(args.root.resolve(strict=True))
    else:
        root = args.root.resolve(strict=True)
        pool, _, campaign, _, _, _ = fine_design.prior().environment()
        if args.cmd == 'approval-template':
            value = approval_record(root, False)
            campaign.write_record(root/'approval.json', value)
        else:
            approval = verify_approval(root, False)
            proof = read(args.proof)
            value = pool.validate_first(proof, approval['source_account_fingerprint'])
            campaign.atomic_new(root/'FIRST_SUCCESS.json', proof)
            need(read(root/'FIRST_SUCCESS.json') == proof, 'First-account proof differs')
    print(json.dumps(value, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()

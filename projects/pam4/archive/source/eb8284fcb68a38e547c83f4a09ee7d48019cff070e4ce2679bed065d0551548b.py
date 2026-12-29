"""Run and attest the seven finite SAR7 physical TT cases on the second account."""

import argparse
from datetime import datetime
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import time

import audit
import builder
import metrics


HERE = Path(__file__).resolve().parent
MANIFEST = HERE/'SHA256SUMS.txt'
AUTH = HERE/'AUTHORIZATION.json'
SCHEMA = 'sar7_transfer_diagnostic_tt_20261121'
SOLVER_TIMEOUT = 900
FILES = {'transfer.py', 'builder.py', 'audit.py', 'metrics.py', 'submit.py', 'transfer.sbatch',
         'test_transfer.py', 'test_builder.py', 'test_audit.py', 'test_metrics.py', 'test_submit.py',
         'AUTHORIZATION.json', 'HANDOFF_zh_TW.md'}
EVIDENCE = ('bench.scs', 'case.json', 'execution_intent.json', 'run_status.json', 'spectre.log',
            'runner_stdout.log', 'measurements.json', 'paired_to_control.json', 'phase_receipt.json')


def need(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    return audit.digest(audit.file_bytes(path))


def read(path):
    return json.loads(audit.file_bytes(path))


def verify_files():
    seen = set()
    for row in audit.file_bytes(MANIFEST).decode('ascii').splitlines():
        pin, name = row.split('  ', 1)
        need(name in FILES and name not in seen and digest(HERE/name) == pin, 'Package file differs: ' + name)
        seen.add(name)
    need(seen == FILES and read(AUTH)['prior_final_report_sha256'] == audit.REPORT_SHA,
         'Incomplete batch or changed history')


@lru_cache(maxsize=1)
def environment():
    pool = audit.predecessor()
    old = pool.prior()
    campaign, source, parents = old.dependencies()
    base, meta = campaign.variants.build(*parents['full'], 0, full=True)
    need(sha256(base).hexdigest() == audit.BASELINE_PORTABLE_SHA, 'Unexpected physical full baseline')
    return pool, old, campaign, source, base, meta


def build(index):
    need(type(index) is int and index in builder.case_ids(), 'Unknown physical case')
    _, _, _, _, base, meta = environment()
    data, result = builder.build(base, meta, index)
    need(meta['wave'] == result['wave'] and len(result['wave']['conversions']) == 12
         and metrics.required_nodes() <= {'time', *result['wave']['saved_signals']},
         'Wave protocol changed or analog observations unavailable')
    return data, result


def verify():
    verify_files()
    pins = {str(i): sha256(build(i)[0]).hexdigest() for i in builder.case_ids()}
    need(list(builder.case_ids()) == list(range(7)) and pins['0'] == audit.BASELINE_PORTABLE_SHA
         and len(set(pins.values())) == len(pins), 'Case matrix or baseline differs')
    return pins


def approval_record(root, approved):
    pool, _, _, _, _, _ = environment()
    home = pool.second_home()
    need(root.is_dir() and root == root.resolve(strict=True) and root.parent == home/'ecen720_28nm'/'runs'
         and root.name.startswith('pam4_sar7_transfer_tt_'), 'Use a dedicated second-account run root')
    history = audit.load_audit(root/'history_audit.json')
    _, prior_approval = pool.pilot_context()
    identity = sha256(str(home).encode('utf-8')).hexdigest()
    need(history['second_account_fingerprint'] == identity == prior_approval['second_account_fingerprint']
         and prior_approval['source_account_fingerprint'] != identity, 'Wrong executing account')
    return dict(schema=SCHEMA, approved=approved, root=str(root),
                manifest_sha256=digest(MANIFEST), authorization_sha256=digest(AUTH),
                source_account_fingerprint=prior_approval['source_account_fingerprint'],
                second_account_fingerprint=identity, history_audit_sha256=digest(root/'history_audit.json'),
                baseline_full_receipt_sha256=history['baseline']['full_receipt_sha256'],
                portable_sha256=verify(), max_concurrent_cpus=6, batch_ends_utc=read(AUTH)['batch_ends_utc'])


def verify_approval(root, live=True):
    approval = approval_record(root, True)
    need(read(root/'approval.json') == approval, 'Approved candidate matrix or source evidence differs')
    if live:
        end = datetime.fromisoformat(approval['batch_ends_utc'].replace('Z','+00:00')).timestamp()
        need(time.time()+SOLVER_TIMEOUT+120 < end, 'Insufficient time remaining in this finite batch')
    return approval


def checked(root, index, approval):
    directory = root/f'case-{index}'
    receipt = read(directory/'phase_receipt.json')
    case, status = read(directory/'case.json'), read(directory/'run_status.json')
    retired, cleanup = read(directory/'retirement_receipt.json'), read(directory/'raw_cleanup_complete.json')
    need(case['case_index'] == receipt['case_index'] == index and
         case['slurm_job_id'] == status['slurm_job_id'] == receipt['slurm_job_id']
         and case['approval_sha256'] == receipt['approval_sha256'] == digest(root/'approval.json')
         and case['portable_sha256'] == approval['portable_sha256'][str(index)] == receipt['portable_sha256']
         and status['case_sha256'] == digest(directory/'case.json') and status['design_source_sha256'] == digest(MANIFEST)
         and status['input_deck_sha256_before'] == status['input_deck_sha256_after'] == case['bench_sha256']
         == digest(directory/'bench.scs') and status['status'] == 'spectre_completed' and status['exit_code'] == 0
         and receipt['measurements_sha256'] == digest(directory/'measurements.json')
         and receipt['paired_sha256'] == digest(directory/'paired_to_control.json')
         and retired['output_sha256'] == {name: digest(directory/name) for name in EVIDENCE}
         and status['raw_inventory'] == retired['inventory']
         and any(row['sha256'] == receipt['transient_sha256'] for row in retired['inventory'])
         and cleanup['retirement_sha256'] == digest(directory/'retirement_receipt.json')
         and not (directory/'raw').exists(), 'Incomplete measurement, retirement, or provenance')
    return receipt


def previous_control(root, approval):
    pool, old, _, _, _, _ = environment()
    directory, _ = pool.pilot_context()
    receipt = directory/'candidate-00000'/'full'/old.RECEIPT
    need(digest(receipt) == approval['baseline_full_receipt_sha256'], 'Historical baseline changed')
    return old.checked_phase(directory, 'full', 0)


def control_proof(root, approval):
    replay = checked(root, 0, approval)
    old = environment()[1]
    previous = previous_control(root, approval)
    need(replay['portable_sha256'] == previous['portable_deck_sha256'] and
         all(replay['scoring'][k] == previous['scoring'][k] for k in old.scoring.NUMERICAL_FIELDS)
         and replay['scoring']['gate'] == previous['scoring']['gate'], 'Control differs from candidate 0 full receipt')
    marker = dict(matched=True, original_sha256=approval['baseline_full_receipt_sha256'],
                  replay_sha256=digest(root/'case-0'/'phase_receipt.json'), approval_sha256=digest(root/'approval.json'))
    need(read(root/'CONTROL.json') == marker, 'Missing or changed validated control')
    return marker


def winner(root, approval):
    pool, old, _, _, _, _ = environment()
    if (root/'FIRST_SUCCESS.json').is_file():
        return pool.validate_first(read(root/'FIRST_SUCCESS.json'), approval['source_account_fingerprint'])
    if not (root/'SUCCESS.json').is_file():
        return None
    marker = read(root/'SUCCESS.json')
    index = marker['case_index']
    need(type(index) is int and index in builder.case_ids()[1:], 'Invalid winner ID')
    control_proof(root, approval)
    receipt = checked(root, index, approval)
    need(marker == dict(case_index=index, full_sha256=digest(root/f'case-{index}'/'phase_receipt.json'),
                        control_sha256=digest(root/'CONTROL.json')) and old.full_pass(receipt['scoring']),
         'Unverified formal TT winner')
    return marker


def actual_job(root, index):
    phase = 'control' if index == 0 else 'variants'
    job = os.environ.get('SLURM_JOB_ID', '')
    array = os.environ.get('SLURM_ARRAY_JOB_ID')
    need(job.isdecimal() and os.environ.get('SLURM_CPUS_PER_TASK') == '1'
         and ((index == 0 and array is None and 'SLURM_ARRAY_TASK_ID' not in os.environ) or
              (index > 0 and array and array.isdecimal() and os.environ.get('SLURM_ARRAY_TASK_ID') == str(index))),
         'Case must execute in its approved one-CPU allocation')
    for attempt in range(20):
        packet = read(root/'submission.json')
        need(packet['approval_sha256'] == digest(root/'approval.json'), 'Scheduler approval mismatch')
        item = packet['jobs'][phase]
        if item['state'] == 'accepted':
            need(item['job_id'] == (job if index == 0 else array), 'Unapproved scheduler allocation')
            return job
        need(item['state'] in ('planned','submitting'), 'Uncertain scheduler admission')
        if attempt < 19:
            time.sleep(1)
    raise ValueError('Missing scheduler receipt')


def collect(root, index, job, approval):
    _, old, campaign, source, _, _ = environment()
    portable, meta = build(index)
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
    case = dict(schema=SCHEMA, case_index=index, slurm_job_id=job, approval_sha256=digest(root/'approval.json'),
                portable_sha256=portable_sha, bench_sha256=digest(directory/'bench.scs'), wave=wave,
                settings=meta['diagnostic'])
    campaign.write_record(directory/'case.json', case)
    status = source.common.run_classic(directory, case['bench_sha256'],
        dict(format=SCHEMA, case_id=f'transfer_{index}', case_sha256=digest(directory/'case.json'),
             design_source_sha256=digest(MANIFEST)), SOLVER_TIMEOUT, simulator, env,
        max_solver_file_bytes=campaign.RAW_FILE_BYTES)
    origin.verify_effective_scale((directory/'spectre.log').read_bytes())
    inventory = status['raw_inventory']
    need(status['status'] == 'spectre_completed' and status['exit_code'] == 0 and status['slurm_job_id'] == job
         and status['input_deck_sha256_before'] == status['input_deck_sha256_after'] == case['bench_sha256']
         and sum(row['bytes'] for row in inventory) <= campaign.MAX_RAW_TOTAL_BYTES, 'Invalid solver completion')
    trace = [r for r in inventory if r['path'] in ('raw/tranResponse.tran', source.base.review.RAW_NAME)]
    nodes = old.scoring.required_nodes() | metrics.required_nodes()
    need(len(trace) == 1 and nodes <= {'time', *wave['saved_signals']}, 'Missing physical measurement input')
    saved = source.base.review.safe_raw(directory, status, trace[0]['path'].removeprefix('raw/'),
        parser=lambda p: source.base.review.parse_selected(p, required=nodes), max_bytes=campaign.RAW_FILE_BYTES)
    need(saved.sha256 == trace[0]['sha256'] and saved.sweep_names == ['time'] and
         all(saved.unit(n) == ('s' if n == 'time' else 'V') for n in nodes), 'Invalid transient evidence')
    formal = old.scoring.score_full(saved.values, wave, source.score)
    formal['evaluation_authority'] = SCHEMA
    observed = metrics.measure(saved.values, wave, source.score, formal)
    campaign.write_record(directory/'measurements.json', observed)
    reference = read(root/'case-0'/'measurements.json') if index else observed
    comparison = metrics.compare(reference, observed)
    campaign.write_record(directory/'paired_to_control.json', comparison)
    receipt = dict(schema=SCHEMA, case_index=index, slurm_job_id=job, portable_sha256=portable_sha,
                   approval_sha256=case['approval_sha256'], transient_sha256=saved.sha256,
                   measurements_sha256=digest(directory/'measurements.json'),
                   paired_sha256=digest(directory/'paired_to_control.json'), scoring=formal)
    campaign.write_record(directory/'phase_receipt.json', receipt)
    return receipt


def retire(root, index):
    _, _, campaign, source, _, _ = environment()
    directory = root/f'case-{index}'
    inventory = read(directory/'run_status.json')['raw_inventory']
    receipt = read(directory/'phase_receipt.json')
    need(receipt['measurements_sha256'] == digest(directory/'measurements.json') and
         receipt['paired_sha256'] == digest(directory/'paired_to_control.json') and
         any(r['sha256'] == receipt['transient_sha256'] for r in inventory), 'Measurements not ready for RAW retirement')
    proof = directory/'retirement_receipt.json'
    campaign.write_record(proof, dict(inventory=inventory, output_sha256={n:digest(directory/n) for n in EVIDENCE}))
    campaign.retire_raw(source.common, directory, inventory, proof)
    campaign.write_record(directory/'raw_cleanup_complete.json', dict(retirement_sha256=digest(proof),
                          bytes_retired=sum(row['bytes'] for row in inventory)))


def run(root, index):
    approval = verify_approval(root)
    need(index in builder.case_ids(), 'Unknown case')
    job = actual_job(root, index)
    if winner(root, approval):
        return dict(skipped=index, reason='verified TT pass')
    _, old, campaign, _, _, _ = environment()
    if index:
        control_proof(root, approval)
    result = collect(root, index, job, approval)
    old.full_pass(result['scoring'])
    if index == 0:
        previous = previous_control(root, approval)
        differences = old.differences(previous, result)
        if result['portable_sha256'] != previous['portable_deck_sha256'] or differences or result['scoring']['gate'] != previous['scoring']['gate']:
            campaign.write_record(root/'CONTROL_MISMATCH.json', dict(differences=differences,
                                  original_portable_sha256=previous['portable_deck_sha256'],
                                  replay_portable_sha256=result['portable_sha256'],
                                  previous_gate=previous['scoring']['gate'], replay_gate=result['scoring']['gate']))
            raise ValueError('Full control mismatch; diagnostic output and RAW retained')
    retire(root, index)
    result = checked(root, index, approval)
    pin = digest(root/f'case-{index}'/'phase_receipt.json')
    if index == 0:
        campaign.write_record(root/'CONTROL.json', dict(matched=True, original_sha256=approval['baseline_full_receipt_sha256'],
                              replay_sha256=pin, approval_sha256=digest(root/'approval.json')))
        control_proof(root, approval)
    elif old.full_pass(result['scoring']):
        campaign.atomic_new(root/'SUCCESS.json', dict(case_index=index, full_sha256=pin,
                            control_sha256=digest(root/'CONTROL.json')))
        winner(root, approval)
    return dict(case_index=index, receipt_sha256=pin, counts=result['scoring']['counts'], gate=result['scoring']['gate'])


def report(root):
    approval = verify_approval(root, False)
    history = audit.load_audit(root/'history_audit.json', approval['history_audit_sha256'])
    baseline = history['baseline']['signed_errors']
    cases, measured = [], {}
    for index in builder.case_ids():
        directory = root/f'case-{index}'
        if not (directory/'raw_cleanup_complete.json').is_file():
            cases.append(dict(case_index=index, state='incomplete' if directory.exists() else 'not_run'))
            continue
        if index:
            control_proof(root, approval)
        receipt = checked(root, index, approval)
        measured[index] = read(directory/'measurements.json')
        score = receipt['scoring']
        errors = [r['comparator_error'] for r in score['codes']]
        cases.append(dict(case_index=index, state='measured', job_id=receipt['slurm_job_id'], counts=score['counts'],
            failed_checks=score['gate']['failed_checks'], codes=score['codes'], signed_errors=errors,
            corrected=[i for i, (a,b) in enumerate(zip(baseline,errors,strict=True)) if a != 0 and b == 0],
            newly_wrong_or_unresolved=[i for i, (a,b) in enumerate(zip(baseline,errors,strict=True)) if a == 0 and b != 0],
            full_tt_pass=score['gate']['full_tt_pass'], measurements_sha256=receipt['measurements_sha256'],
            paired_to_control_sha256=receipt['paired_sha256'],
            full_sha256=digest(directory/'phase_receipt.json')))
    pairs = []
    for a, b in ((1, 2), (3, 4), (5, 6)):
        if a in measured and b in measured:
            pairs.append(dict(from_case=a, to_case=b, comparison=metrics.compare(measured[a], measured[b])))
    mismatch = root/'CONTROL_MISMATCH.json'
    return dict(schema=SCHEMA, history_audit_sha256=approval['history_audit_sha256'],
                prior_vector_groups=len(history['vector_histogram']), winner=winner(root, approval),
                control_mismatch=read(mismatch) if mismatch.exists() else None,
                cases=cases, paired_physical_axes=pairs)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest='cmd', required=True)
    sub.add_parser('verify')
    for cmd in ('approval-template', 'run', 'report', 'import-first-success'):
        p = sub.add_parser(cmd)
        p.add_argument('--root', type=Path, required=True)
        if cmd == 'run':
            p.add_argument('--index', type=int, required=True)
        if cmd == 'import-first-success':
            p.add_argument('--proof', type=Path, required=True)
    args = cli.parse_args()
    if args.cmd == 'verify':
        result = verify()
    elif args.cmd == 'approval-template':
        result = approval_record(args.root, False)
        environment()[2].write_record(args.root/'approval.json', result)
    elif args.cmd == 'run':
        result = run(args.root, args.index)
    elif args.cmd == 'import-first-success':
        approval = verify_approval(args.root, False)
        proof = read(args.proof)
        pool, _, campaign, _, _, _ = environment()
        result = pool.validate_first(proof, approval['source_account_fingerprint'])
        campaign.atomic_new(args.root/'FIRST_SUCCESS.json', proof)
        need(read(args.root/'FIRST_SUCCESS.json') == proof, 'Different first-account success already present')
    else:
        result = report(args.root)
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()

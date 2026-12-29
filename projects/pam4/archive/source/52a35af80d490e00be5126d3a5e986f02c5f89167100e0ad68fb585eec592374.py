"""Continue a finite, disjoint set of physical SAR7 TT cases after the five-case pilot."""

import argparse
from functools import lru_cache
import hashlib
import importlib
import json
import os
from pathlib import Path
import signal
import sys
import time

import near_pool


HERE = Path(__file__).resolve().parent
MANIFEST = HERE / 'SHA256SUMS.txt'
AUTH = HERE / 'AUTHORIZATION.json'
PILOT_RUN = 'pam4_sar7_near_full_tt_20261121.NX6NVa'
END_UTC = '2026-11-23T21:00:00Z'
SLOTS = 6


def need(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    need(path.is_file() and path.resolve(strict=True) == path, 'Missing or redirected file: ' + path.name)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    digest(path)
    return json.loads(path.read_bytes())


@lru_cache(maxsize=1)
def prior():
    parent = near_pool.PILOT_PACKAGE
    need(digest(parent/'SHA256SUMS.txt') == near_pool.PILOT_PACKAGE_SHA, 'Wrong original pilot package')
    for line in (parent/'SHA256SUMS.txt').read_text('ascii').splitlines():
        pin, name = line.split('  ', 1)
        need(Path(name).name == name and digest(parent/name) == pin, 'Original pilot file changed')
    sys.path.insert(0, str(parent))
    try:
        module = importlib.import_module('near_campaign')
    finally:
        sys.path.pop(0)
    need(Path(module.__file__).resolve().parent == parent, 'Loaded a different pilot implementation')
    return module


def verify_files():
    names = {'AUTHORIZATION.json', 'HANDOFF_zh_TW.md', 'pool_campaign.py', 'near_pool.py', 'pool_submit.py',
             'pool.sbatch', 'test_near_pool.py', 'test_pool_campaign.py', 'test_pool_submit.py'}
    seen = set()
    for line in MANIFEST.read_text('ascii').splitlines():
        pin, name = line.split('  ', 1)
        need(name in names and name not in seen and digest(HERE/name) == pin, 'Invalid pool package inventory')
        seen.add(name)
    need(seen == names and read(AUTH)['previous_set_sha256'] == near_pool.PILOT_SELECTION_SHA,
         'Incomplete package or changed finite selection')


def second_home():
    import pwd
    home = Path(pwd.getpwuid(os.geteuid()).pw_dir).resolve(strict=True)
    need(home == Path.home().resolve(strict=True), 'Account home differs from effective identity')
    return home


def pilot_context():
    old = prior()
    directory = second_home()/'ecen720_28nm'/'runs'/PILOT_RUN
    approval = old.verify_approval(directory, for_execution=False)
    need(approval['selection_manifest_sha256'] == near_pool.PILOT_SELECTION_SHA and
         approval['selected_ids'] == list(near_pool.PILOT_IDS), 'Wrong second-account pilot selection')
    packet = read(directory/'near_submission.json')['packet']
    need(packet['phase'] == 'COMPLETE' and packet['binding']['approval_sha256'] == digest(directory/'approval.json')
         and packet['jobs']['reference']['job_id'] == '769627' and packet['jobs']['full']['job_id'] == '769628'
         and all(packet['jobs'][p]['state'] == 'ACCEPTED' for p in ('reference', 'full'))
         and packet['jobs']['full']['dependency'] == 'afterok:769627', 'Wrong pilot submission')
    return directory, approval


def pilot_state(root=None):
    directory, approval = pilot_context()
    old = prior()
    reference = directory/'REFERENCE.json'
    if not reference.is_file():
        return dict(state='waiting', reason='reference pending')
    if read(reference).get('matched') is not True:
        return dict(state='blocked', reason='reference mismatch')
    if not (old.phase_dir(directory, 'local', 0)/'raw_cleanup_complete.json').is_file():
        return dict(state='waiting', reason='reference verification pending')
    batch = old.selection_io.load_selection(directory/'selection')
    old.reference_proof(directory, approval, batch)
    marker = old.winner(directory, approval)
    if marker:
        return dict(state='passed', candidate_id=marker['candidate_id'], full_receipt_sha256=marker['full_receipt_sha256'])
    failures = {}
    for index in near_pool.PILOT_IDS:
        phase = old.phase_dir(directory, 'full', index)
        if not (phase/'raw_cleanup_complete.json').is_file():
            continue
        measured = old.checked_phase(directory, 'full', index)['scoring']
        pin = digest(phase/old.RECEIPT)
        if old.full_pass(measured):
            return dict(state='passed', candidate_id=index, full_receipt_sha256=pin)
        checks = measured['gate']
        need(measured['mode'] == 'full' and measured['formal_full_tt_screen_applicable'] is True
             and measured['counts']['expected_raw_trials'] == 84 and measured['counts']['conversions'] == 12
             and checks['full_tt_pass'] is False and checks['passed'] is False
             and bool(checks['failed_checks']) and set(checks['failed_checks']) ==
             {name for name, value in checks['checks'].items() if value is False}, 'Invalid pilot failure evidence')
        failures[str(index)] = pin
    return dict(state='all_failed' if len(failures) == 5 else 'waiting', failed_receipts=failures,
                reference_sha256=digest(reference))


def approval_record(root, approved):
    home = second_home()
    root = Path(root).absolute()
    need(root.is_dir() and root.resolve(strict=True) == root and root.parent == home/'ecen720_28nm'/'runs'
         and root.name.startswith('pam4_sar7_near_pool_tt_'), 'Use a new second-account pool root')
    _, historical = pilot_context()
    pool = near_pool.load_pool(root/'selection', candidate_ids=[])
    need(pool['source_account_fingerprint'] == historical['source_account_fingerprint']
         and historical['second_account_fingerprint'] == hashlib.sha256(str(home).encode()).hexdigest()
         and historical['second_account_fingerprint'] != pool['source_account_fingerprint'], 'Wrong account pairing')
    return dict(schema='pam4_sar7_near_pool_tt_20261121', root=str(root), approved=approved, account_role='second',
                lanes=SLOTS, selected_ids=pool['selected_ids'], ends_utc=END_UTC,
                previous_set_sha256=near_pool.PILOT_SELECTION_SHA, bundle_manifest_sha256=digest(MANIFEST),
                authorization_sha256=digest(AUTH), selection_manifest_sha256=pool['bundle_manifest_sha256'],
                second_account_fingerprint=historical['second_account_fingerprint'],
                source_account_fingerprint=pool['source_account_fingerprint'])


def verify_approval(root, *, for_execution=True):
    verify_files()
    approval = approval_record(root, True)
    need(read(root/'approval.json') == approval, 'Exact reviewed approval is required')
    if for_execution:
        need(time.time() < prior().END, 'Authorization expired')
    return approval


def first_status(export=None):
    """Executed by Claude on the source account, reading the independent campaign."""
    old = prior()
    campaign, _, _ = old.dependencies()
    directory = second_home()/'ecen720_28nm'/'runs'/old.selection_io.SOURCE_ROOT_BASENAME
    need(read(directory/'approval.json') == campaign.approval_record(directory, True), 'Wrong source execution')
    if not campaign.see_success(directory):
        return dict(state='no_verified_winner')
    marker = read(directory/'SUCCESS.json')
    index = marker['candidate_id']
    base = directory/f'lane-{index%5}'/f'candidate-{index:05d}'
    proof = dict(source_account_fingerprint=old.selection_io.account_fingerprint(), marker=marker,
                 local=(base/'local'/old.RECEIPT).read_text('ascii'), full=(base/'full'/old.RECEIPT).read_text('ascii'))
    validate_first(proof, proof['source_account_fingerprint'])
    if export is not None:
        need(directory not in export.resolve().parents, 'Export the stop evidence outside the source run')
        campaign.write_record(export, proof)
    return dict(state='passed', candidate_id=index, full_receipt_sha256=marker['phase_receipt_sha256'][1])


def validate_first(proof, expected_source):
    old = prior()
    marker = proof['marker']
    index = marker['candidate_id']
    need(type(index) is int and index >= 0 and proof['source_account_fingerprint'] == expected_source
         and marker['manifest_sha256'] == old.scoring.SOURCE_MANIFEST_SHA256 and marker['lane'] == index % 5,
         'Wrong first-account winner origin')
    records = [json.loads(proof[phase]) for phase in ('local', 'full')]
    need([hashlib.sha256(proof[phase].encode('ascii')).hexdigest() for phase in ('local','full')]
         == marker['phase_receipt_sha256'], 'First-account winner receipt pins differ')
    campaign, _, baseline = old.dependencies()
    for phase, record in zip(('local', 'full'), records, strict=True):
        rebuilt = campaign.variants.build(*baseline[phase], index, full=phase == 'full')[0]
        need(record['candidate_id'] == index and record['phase'] == phase
             and record['portable_deck_sha256'] == hashlib.sha256(rebuilt).hexdigest()
             and record['build_manifest_sha256'] == marker['manifest_sha256'], 'Wrong first-account physical candidate')
    campaign.scoring.validate_local_interlock(records[0], candidate_id=index,
                                             local_portable_sha256=records[0]['portable_deck_sha256'])
    need(old.full_pass(records[1]['scoring']), 'First-account winner lacks formal full success')
    return dict(account='first', candidate_id=index, full_receipt_sha256=marker['phase_receipt_sha256'][1])


def checked_full(root, index):
    old = prior()
    receipt = old.checked_phase(root, 'full', index)
    phase = old.phase_dir(root, 'full', index)
    return receipt['scoring'], digest(phase/old.RECEIPT)


def winner(root, approval):
    if (root/'FIRST_SUCCESS.json').is_file():
        return validate_first(read(root/'FIRST_SUCCESS.json'), approval['source_account_fingerprint'])
    if not (root/'SUCCESS.json').is_file():
        return None
    marker = read(root/'SUCCESS.json')
    index = marker['candidate_id']
    need(type(index) is int and index in approval['selected_ids'], 'Winner outside finite pool')
    score, pin = checked_full(root, index)
    need(marker == dict(candidate_id=index, full_receipt_sha256=pin, approval_sha256=digest(root/'approval.json'),
                        pilot_gate_sha256=digest(root/'PILOT_GATE.json')) and prior().full_pass(score),
         'Invalid pool success marker')
    return dict(account='second', candidate_id=index, full_receipt_sha256=pin)


def actual_job(root, lane, segment):
    job = os.environ.get('SLURM_JOB_ID', '')
    array = os.environ.get('SLURM_ARRAY_JOB_ID', '')
    need(type(lane) is int and 0 <= lane < SLOTS and segment == 0 and job.isdecimal() and array.isdecimal()
         and os.environ.get('SLURM_ARRAY_TASK_ID') == str(lane) and os.environ.get('SLURM_CPUS_PER_TASK') == '1',
         'Use the approved one-CPU array element')
    for i in range(20):
        packet = read(root/'pool_submission.json')['packet']
        need(packet['binding']['approval_sha256'] == digest(root/'approval.json'), 'Allocation approval changed')
        record = packet['jobs']['segment_0']
        if record.get('state') == 'ACCEPTED':
            need(record['job_id'] == array, 'Array master differs from submission receipt')
            return job
        need(record.get('state') in ('PLANNED', 'SUBMITTING'), 'Ambiguous scheduler acceptance')
        if i < 19:
            time.sleep(1)
    raise ValueError('Missing accepted scheduler allocation')


def run_lane(root, lane, segment):
    start = time.time()
    approval = verify_approval(root)
    old = prior()
    job = actual_job(root, lane, segment)
    pilot = pilot_state(root)
    if pilot['state'] == 'passed':
        return dict(stopped='pilot_pass', pilot=pilot)
    need(pilot['state'] == 'all_failed', 'Five complete pilot misses and an exact reference are required')
    campaign, source, baseline = old.dependencies()
    gate = root/'PILOT_GATE.json'
    campaign.atomic_new(gate, pilot)
    need(read(gate) == pilot, 'Pilot proofs changed between lanes')
    ids = approval['selected_ids'][lane::SLOTS]
    pool = near_pool.load_pool(root/'selection', candidate_ids=ids, expected_sha=approval['selection_manifest_sha256'])
    cutoff = min(old.END, start + 12*3600, int(os.environ.get('SLURM_JOB_END_TIME') or start + 12*3600),
                 int(os.environ.get('PAM4_POOL_END_EPOCH') or old.END))
    stopping = False
    def stop(*_):
        nonlocal stopping
        stopping = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGUSR1, stop)
    completed = []
    reason = 'finite_lane_complete'
    for index in ids:
        if winner(root, approval):
            reason = 'verified_tt_pass'
            break
        if stopping or cutoff - time.time() < campaign.SOLVER_TIMEOUT + 150:
            reason = 'time_or_signal'
            break
        directory = old.phase_dir(root, 'full', index)
        if not directory.parent.exists():
            local = campaign.variants.build(*baseline['local'], index, full=False)
            old.selection_io.verify_candidate_input(pool, index, local[0], campaign.variants.variant_spec(index))
            row = next(item for item in pool['candidates'] if item['candidate_id'] == index)
            need(digest(root/'selection'/row['phase_receipt_file']) == row['phase_receipt_sha256'], 'Changed local receipt')
            original = pool['receipts'][index]
            need(old.scoring.eligible(original, index, hashlib.sha256(local[0]).hexdigest(),
                                      old.scoring.SOURCE_MANIFEST_SHA256), 'Lost local eligibility')
            full = campaign.variants.build(*baseline['full'], index, full=True)
            old.collect(root, index, 'full', job, full, original, campaign, source)
            old.retire(directory, campaign, source)
        score, pin = checked_full(root, index)
        completed.append(index)
        if old.full_pass(score):
            campaign.atomic_new(root/'SUCCESS.json', dict(candidate_id=index, full_receipt_sha256=pin,
                approval_sha256=digest(root/'approval.json'), pilot_gate_sha256=digest(gate)))
            need(winner(root, approval), 'Winner publication failed')
            reason = 'verified_tt_pass'
            break
    summary = dict(lane=lane, job=job, assigned=len(ids), completed=completed, stop=reason)
    campaign.write_record(root/f'lane-{lane}.json', summary)
    return summary


def report(root):
    approval = verify_approval(root, for_execution=False)
    old = prior()
    pilot = pilot_state(root)
    scored, partial, unstarted = [], [], []
    for index in approval['selected_ids']:
        directory = old.phase_dir(root, 'full', index)
        if not (directory/'raw_cleanup_complete.json').is_file():
            (partial if directory.parent.exists() else unstarted).append(index)
            continue
        score, pin = checked_full(root, index)
        scored.append(dict(candidate_id=index, counts=score['counts'], failed_checks=score['gate']['failed_checks'],
                           full_tt_pass=old.full_pass(score), last_two=score['codes'][-2:], full_receipt_sha256=pin))
    return dict(pilot=pilot, winner=winner(root, approval), completed=len(scored), results=scored,
                incomplete=partial, unstarted=unstarted)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='cmd', required=True)
    for cmd in ('verify', 'pilot-status', 'first-status', 'approval-template', 'import-first-success', 'run', 'report'):
        entry = sub.add_parser(cmd)
        if cmd not in ('verify', 'pilot-status', 'first-status'):
            entry.add_argument('--root', required=True, type=Path)
        if cmd == 'first-status':
            entry.add_argument('--export', type=Path)
        if cmd == 'import-first-success':
            entry.add_argument('--proof', required=True, type=Path)
        if cmd == 'run':
            entry.add_argument('--lane', type=int, required=True)
            entry.add_argument('--segment', type=int, required=True)
    args = parser.parse_args()
    verify_files()
    old = prior()
    if args.cmd == 'verify':
        result = old.verify()
    elif args.cmd == 'pilot-status':
        result = pilot_state()
    elif args.cmd == 'first-status':
        result = first_status(args.export)
    elif args.cmd == 'approval-template':
        result = approval_record(args.root, False)
        old.dependencies()[0].write_record(args.root/'approval.json', result)
        result = {'selected': len(result['selected_ids']), 'lanes': SLOTS, 'approved': False}
    elif args.cmd == 'import-first-success':
        approval = verify_approval(args.root, for_execution=False)
        proof = read(args.proof)
        result = validate_first(proof, approval['source_account_fingerprint'])
        old.dependencies()[0].atomic_new(args.root/'FIRST_SUCCESS.json', proof)
        need(read(args.root/'FIRST_SUCCESS.json') == proof, 'Different source winner already present')
    elif args.cmd == 'run':
        result = run_lane(args.root, args.lane, args.segment)
    else:
        result = report(args.root)
    print(json.dumps(result, allow_nan=False, indent=2))


if __name__ == '__main__':
    main()

"""Reference-gated physical TT validation of the exported near-pass candidates."""

import argparse
from datetime import datetime
from functools import lru_cache
from hashlib import sha256
import importlib
import json
import os
from pathlib import Path
import re
import sys
import time

import near_scoring as scoring
import near_selection as selection_io


HERE = Path(__file__).resolve().parent
MANIFEST = HERE / 'SHA256SUMS.txt'
AUTH = HERE / 'AUTHORIZATION.json'
SCHEMA = 'pam4_sar7_near_full_tt_20261121'
END = datetime.fromisoformat('2026-11-23T21:00:00+00:00').timestamp()
RECEIPT = 'phase_receipt.json'
EVIDENCE = ('bench.scs', 'case.json', 'execution_intent.json', 'run_status.json',
            'spectre.log', 'runner_stdout.log', RECEIPT)


def need(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    need(path.is_file() and path.resolve(strict=True) == path, 'Missing or redirected file: ' + path.name)
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    digest(path)
    return json.loads(path.read_bytes())


def verify_package():
    required = {'near_campaign.py', 'near_submit.py', 'near.sbatch', 'near_scoring.py',
                'near_selection.py', 'near_dependencies.py', 'DEPENDENCIES.md', 'HANDOFF_zh_TW.md',
                'AUTHORIZATION.json'}
    names = set()
    for line in MANIFEST.read_text(encoding='ascii').splitlines():
        value, name = line.split('  ', 1)
        need(name not in names and (name in required or re.fullmatch(r'test_near_[a-z_]+\.py', name)),
             'Unexpected package inventory')
        need(digest(HERE / name) == value, 'Package hash differs for ' + name)
        names.add(name)
    need(required <= names and read(AUTH)['source_campaign_manifest_sha256'] == scoring.SOURCE_MANIFEST_SHA256,
         'Package inventory or original campaign pin differs')


@lru_cache(maxsize=1)
def dependencies():
    parent = scoring.SOURCE_PACKAGE
    need(digest(parent / 'SHA256SUMS.txt') == scoring.SOURCE_MANIFEST_SHA256, 'Wrong three-day campaign')
    sys.path.insert(0, str(parent))
    try:
        campaign = importlib.import_module('campaign')
    finally:
        sys.path.pop(0)
    need(Path(campaign.__file__).resolve().parent == parent, 'Wrong imported three-day campaign')
    source, case = campaign.verify()
    return campaign, source, campaign.parents(source, case)


def verify():
    verify_package()
    campaign, _, baseline = dependencies()
    pins = {}
    for phase in ('local', 'full'):
        data, _ = campaign.variants.build(*baseline[phase], 0, full=phase == 'full')
        pins[phase] = sha256(data).hexdigest()
    need(pins['local'] == campaign.LOCAL_PARENT_SHA and
         pins['full'] == '75889f32f0d3e5d07c29283de0be28a4fa896e3543c6ee0a7fe88a4cb0d38f9f',
         'Reference stimulus differs')
    return pins


def root_on_second(root):
    import pwd
    home = Path(pwd.getpwuid(os.geteuid()).pw_dir).resolve(strict=True)
    root = Path(root).absolute()
    need(home == Path.home().resolve(strict=True) and root.is_dir() and root.resolve(strict=True) == root
         and root.parent == home/'ecen720_28nm'/'runs' and root.name.startswith('pam4_sar7_near_full_tt_'),
         'Use a dedicated canonical run root under the executing account')
    return root, sha256(str(home).encode('utf-8')).hexdigest()


def approval_record(root, approved):
    root, fingerprint = root_on_second(root)
    batch = selection_io.load_selection(root/'selection')
    need(datetime.fromisoformat(batch['source_cutoff_utc'].replace('Z', '+00:00')) ==
         datetime.fromisoformat(read(AUTH)['source_capture_cutoff_utc'].replace('Z', '+00:00')),
         'Selection falls outside the authorized historical capture')
    need(fingerprint != batch['source_account_fingerprint'], 'Second account must differ from source')
    return dict(schema=SCHEMA, approved=approved, root=str(root), selected_ids=batch['selected_ids'],
                reference_id=0, second_account_fingerprint=fingerprint,
                source_account_fingerprint=batch['source_account_fingerprint'],
                selection_manifest_sha256=batch['bundle_manifest_sha256'], bundle_manifest_sha256=digest(MANIFEST),
                authorization_sha256=digest(AUTH), max_cpus=5, ends_utc='2026-11-23T21:00:00Z')


def verify_approval(root, *, for_execution=True):
    verify_package()
    approval = approval_record(root, True)
    need(read(root/'approval.json') == approval, 'Approved package, account or finite selection differs')
    if for_execution:
        need(time.time() < END, 'The delegated window has ended')
    return approval


def phase_dir(root, phase, index):
    return root / (f'reference-{index:05d}' if phase == 'local' else f'candidate-{index:05d}') / phase


def execution_job(root, phase, slot):
    actual = os.environ.get('SLURM_JOB_ID', '')
    array = os.environ.get('SLURM_ARRAY_JOB_ID')
    need(actual.isdecimal() and os.environ.get('SLURM_CPUS_PER_TASK') == '1', 'Use a one-CPU Slurm allocation')
    need((phase == 'reference' and array is None and 'SLURM_ARRAY_TASK_ID' not in os.environ)
         or (phase == 'full' and array and array.isdecimal() and os.environ.get('SLURM_ARRAY_TASK_ID') == str(slot)),
         'Allocation differs from the requested phase or array slot')
    # A very short job can start between scheduler acceptance and the submitter's atomic receipt update.
    for attempt in range(16):
        record = read(root/'near_submission.json')
        packet = record['packet']
        need(packet['binding']['approval_sha256'] == digest(root/'approval.json'), 'Dispatcher approval differs')
        info = packet['jobs'][phase]
        if info.get('state') == 'ACCEPTED':
            need(info['job_id'] == (actual if phase == 'reference' else array), 'Unrecognized scheduler allocation')
            return actual
        need(info.get('state') in ('PLANNED', 'SUBMITTING'), 'Scheduler admission is ambiguous')
        if attempt < 15:
            time.sleep(1)
    raise ValueError('No durable scheduler acceptance for this allocation')


def differences(first, second):
    rows = []

    def walk(path, a, b):
        if isinstance(a, dict) and isinstance(b, dict) and set(a) == set(b):
            for name in sorted(a):
                walk(path + '.' + name, a[name], b[name])
        elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
            for i, (x, y) in enumerate(zip(a, b)):
                walk(f'{path}[{i}]', x, y)
        elif a != b:
            rows.append(dict(field=path, source=a, replay=b))

    for field in scoring.NUMERICAL_FIELDS:
        walk(field, first['scoring'][field], second['scoring'][field])
    return rows


def collect(root, index, phase, job, build, initial, campaign, source):
    """Run the reviewed classic solver and score the original physical nodes."""
    directory = phase_dir(root, phase, index)
    directory.parent.mkdir()
    directory.mkdir()
    portable, meta = build
    wave = meta['wave']
    portable_sha = sha256(portable).hexdigest()
    original = source.base.run.__globals__['original']
    kit = original.model_preflight.verify_private_kit(Path(os.environ['PAM4_PDK_ROOT']), 'tt')
    solver, env = source.common.environment()
    token = source.base.review.gm_center64.BASE.MODEL_TOKEN.encode('ascii')
    model = kit['model_root'].encode('utf-8')
    bench = portable.replace(token, model)
    need(portable.count(token) == 1 and bench.replace(model, token) == portable, 'Physical input round-trip differs')
    with (directory/'bench.scs').open('xb') as handle:
        handle.write(bench)
    case = dict(schema=SCHEMA, candidate_id=index, phase=phase, portable_deck_sha256=portable_sha,
                bench_sha256=digest(directory/'bench.scs'), wave=wave, variant=campaign.variants.variant_spec(index),
                source_local_receipt_sha256=digest(root/'selection'/f'candidate-{index:05d}.json'),
                local_portable_sha256=initial['portable_deck_sha256'], approval_sha256=digest(root/'approval.json'),
                slurm_job_id=job)
    campaign.write_record(directory/'case.json', case)
    need(time.time() + campaign.SOLVER_TIMEOUT + 120 < END, 'Insufficient authorized runtime for one phase')
    status = source.common.run_classic(directory, case['bench_sha256'],
        dict(format=SCHEMA, case_id=f'{index}_{phase}', case_sha256=digest(directory/'case.json'),
             design_source_sha256=digest(MANIFEST)), campaign.SOLVER_TIMEOUT, solver, env,
        max_solver_file_bytes=campaign.RAW_FILE_BYTES)
    original.verify_effective_scale((directory/'spectre.log').read_bytes())
    inventory = status['raw_inventory']
    need(status['slurm_job_id'] == job and status['exit_code'] == 0 and status['status'] == 'spectre_completed'
         and status['input_deck_sha256_before'] == status['input_deck_sha256_after'] == case['bench_sha256']
         and sum(row['bytes'] for row in inventory) <= campaign.MAX_RAW_TOTAL_BYTES,
         'Solver completion, input attestation, or RAW size differs')
    traces = [row for row in inventory if row['path'] in ('raw/tranResponse.tran', source.base.review.RAW_NAME)]
    need(len(traces) == 1, 'Expected one attested transient')
    requested = scoring.required_nodes()
    need(requested <= {'time', *wave['saved_signals']}, 'Missing original measurements')
    data = source.base.review.safe_raw(directory, status, traces[0]['path'].removeprefix('raw/'),
        parser=lambda path: source.base.review.parse_selected(path, required=requested), max_bytes=campaign.RAW_FILE_BYTES)
    need(data.sha256 == traces[0]['sha256'] and data.sweep_names == ['time'] and
         all(data.unit(name) == ('s' if name == 'time' else 'V') for name in requested), 'Invalid transient evidence')
    measured = (campaign.scoring.characterize(data.values, wave, source.score, mode='local') if phase == 'local'
                else scoring.score_full(data.values, wave, source.score))
    receipt = dict(candidate_id=index, portable_deck_sha256=portable_sha, phase=phase, scoring=measured,
                   build_manifest_sha256=digest(MANIFEST), tran_sha256=data.sha256)
    campaign.write_record(directory/RECEIPT, receipt)
    return receipt


def retire(directory, campaign, source):
    status = read(directory/'run_status.json')
    inventory = status['raw_inventory']
    receipt = read(directory/RECEIPT)
    need(any(row['sha256'] == receipt['tran_sha256'] for row in inventory), 'Scored transient missing from retirement')
    record = directory/'retirement_receipt.json'
    campaign.write_record(record, dict(output_sha256={name: digest(directory/name) for name in EVIDENCE},
                                       retired_raw_inventory=inventory))
    campaign.retire_raw(source.common, directory, inventory, record)
    campaign.write_record(directory/'raw_cleanup_complete.json', dict(retirement_receipt_sha256=digest(record),
                          retired_bytes=sum(row['bytes'] for row in inventory)))


def checked_phase(root, phase, index):
    directory = phase_dir(root, phase, index)
    record = read(directory/RECEIPT)
    case, status = read(directory/'case.json'), read(directory/'run_status.json')
    retirement = read(directory/'retirement_receipt.json')
    cleanup = read(directory/'raw_cleanup_complete.json')
    need(record['phase'] == phase and record['candidate_id'] == case['candidate_id'] == index
         and case['phase'] == phase and record['build_manifest_sha256'] == digest(MANIFEST)
         and record['portable_deck_sha256'] == case['portable_deck_sha256']
         and case['approval_sha256'] == digest(root/'approval.json')
         and case['source_local_receipt_sha256'] == digest(root/'selection'/f'candidate-{index:05d}.json')
         and status['status'] == 'spectre_completed' and status['exit_code'] == 0
         and status['slurm_job_id'] == case['slurm_job_id']
         and status['case_sha256'] == digest(directory/'case.json')
         and status['design_source_sha256'] == digest(MANIFEST)
         and status['input_deck_sha256_before'] == status['input_deck_sha256_after'] == digest(directory/'bench.scs')
         and retirement['output_sha256'] == {name: digest(directory/name) for name in EVIDENCE}
         and status['raw_inventory'] == retirement['retired_raw_inventory']
         and any(r['sha256'] == record['tran_sha256'] for r in status['raw_inventory'])
         and cleanup['retirement_receipt_sha256'] == digest(directory/'retirement_receipt.json')
         and not (directory/'raw').exists(), 'Incomplete phase provenance or RAW retirement')
    return record


def reference_proof(root, approval, selection):
    original = selection['receipts'][0]
    replay = checked_phase(root, 'local', 0)
    expected = dict(matched=True, approval_sha256=digest(root/'approval.json'),
                    selection_manifest_sha256=approval['selection_manifest_sha256'],
                    original_sha256=digest(root/'selection'/'candidate-00000.json'),
                    replay_sha256=digest(phase_dir(root, 'local', 0)/RECEIPT), differences=[])
    need(read(root/'REFERENCE.json') == expected and scoring.reference_matches(original, replay),
         'Second-account reference lacks an exact verified match')
    return expected


def full_pass(measured):
    gate = measured['gate']
    if gate['full_tt_pass'] is False:
        return False
    checks = {'all_original_raw_bits_resolved', 'all_comparator_registered_codes_agree',
              'maximum_abs_code_error_at_most_1', 'wrong_code_limit',
              'all_original_physical_read_windows_valid', 'all_active_and_readout_common_modes_within_10mV'}
    counts = measured['counts']
    need(measured['mode'] == 'full' and measured['formal_full_tt_screen_applicable'] is True
         and gate['full_tt_pass'] is True and gate['passed'] is True and not gate['failed_checks']
         and set(gate['checks']) == checks and all(value is True for value in gate['checks'].values())
         and counts['expected_raw_trials'] == counts['resolved_raw_trials'] == 84
         and counts['conversions'] == counts['available_comparator_codes'] == counts['available_registered_codes']
         == counts['comparator_registered_agreements'] == counts['valid_physical_read_windows']
         == counts['valid_common_mode_frames'] == 12 and counts['maximum_abs_comparator_code_error'] in (0, 1)
         and 0 <= counts['wrong_comparator_codes'] <= 6, 'Full TT pass contradicts formal measurements')
    return True


def winner(root, approval):
    marker = root/'SUCCESS.json'
    if not marker.exists():
        return None
    result = read(marker)
    index = result['candidate_id']
    need(type(index) is int and index in approval['selected_ids'], 'Winner outside finite selection')
    receipt = checked_phase(root, 'full', index)
    need(result == dict(candidate_id=index, full_receipt_sha256=digest(phase_dir(root, 'full', index)/RECEIPT),
                        reference_sha256=digest(root/'REFERENCE.json'), approval_sha256=digest(root/'approval.json'))
         and full_pass(receipt['scoring']), 'Winner lacks original full TT evidence')
    return result


def run(root, mode, slot=None):
    approval = verify_approval(root)
    batch = selection_io.load_selection(root/'selection')
    need((mode == 'reference' and slot is None) or (mode == 'full' and type(slot) is int
         and 0 <= slot < len(approval['selected_ids'])), 'Invalid phase or candidate slot')
    index = 0 if mode == 'reference' else approval['selected_ids'][slot]
    job = execution_job(root, mode, slot)
    if mode == 'full':
        reference_proof(root, approval, batch)
        if winner(root, approval):
            return {'skipped_after_tt_pass': index}
    campaign, source, baseline = dependencies()
    local = campaign.variants.build(*baseline['local'], index, full=False)
    selection_io.verify_candidate_input(batch, index, local[0], campaign.variants.variant_spec(index))
    first = batch['receipts'][index]
    need(scoring.eligible(first, index, sha256(local[0]).hexdigest(), scoring.SOURCE_MANIFEST_SHA256),
         'Original local measurements do not meet necessary conditions')
    phase = 'local' if mode == 'reference' else 'full'
    build = local if phase == 'local' else campaign.variants.build(*baseline['full'], index, full=True)
    second = collect(root, index, phase, job, build, first, campaign, source)
    directory = phase_dir(root, phase, index)
    if mode == 'reference':
        delta = differences(first, second)
        match = not delta and scoring.reference_matches(first, second)
        marker = dict(matched=match, approval_sha256=digest(root/'approval.json'),
                      selection_manifest_sha256=approval['selection_manifest_sha256'],
                      original_sha256=digest(root/'selection'/'candidate-00000.json'),
                      replay_sha256=digest(directory/RECEIPT), differences=delta)
        campaign.write_record(root/'REFERENCE.json', marker)
        need(match, 'Reference differs; see REFERENCE.json. Full dependency is blocked and reference RAW retained.')
        retire(directory, campaign, source)
        return reference_proof(root, approval, batch)
    retire(directory, campaign, source)
    second = checked_phase(root, 'full', index)
    if full_pass(second['scoring']):
        campaign.atomic_new(root/'SUCCESS.json', dict(candidate_id=index, full_receipt_sha256=digest(directory/RECEIPT),
                            reference_sha256=digest(root/'REFERENCE.json'), approval_sha256=digest(root/'approval.json')))
        winner(root, approval)
    return dict(candidate_id=index, counts=second['scoring']['counts'], gate=second['scoring']['gate'])


def report(root):
    approval = verify_approval(root, for_execution=False)
    reference = read(root/'REFERENCE.json') if (root/'REFERENCE.json').exists() else None
    verified = False
    if reference and reference.get('matched') and (phase_dir(root, 'local', 0)/'raw_cleanup_complete.json').is_file():
        reference_proof(root, approval, selection_io.load_selection(root/'selection'))
        verified = True
    results = []
    for index in approval['selected_ids']:
        directory = phase_dir(root, 'full', index)
        if not (directory/'raw_cleanup_complete.json').is_file():
            results.append(dict(candidate_id=index, state='incomplete' if directory.exists() else 'not_run'))
            continue
        need(verified, 'Completed full phase lacks verified cross-account reference')
        receipt = checked_phase(root, 'full', index)
        measured = receipt['scoring']
        results.append(dict(candidate_id=index, state='scored', job=read(directory/'case.json')['slurm_job_id'],
                            full_tt_pass=measured['gate']['full_tt_pass'], counts=measured['counts'],
                            failed_checks=measured['gate']['failed_checks'], codes=measured['codes'],
                            full_receipt_sha256=digest(directory/RECEIPT)))
    return dict(schema=SCHEMA, selected_ids=approval['selected_ids'], reference=reference,
                reference_verified=verified, winner=winner(root, approval), results=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest='command', required=True)
    subs.add_parser('verify')
    for name in ('approval-template', 'reference', 'full', 'report'):
        sub = subs.add_parser(name)
        sub.add_argument('--root', required=True, type=Path)
        if name == 'full':
            sub.add_argument('--slot', required=True, type=int)
    args = parser.parse_args()
    if args.command == 'verify':
        result = verify()
    elif args.command == 'approval-template':
        verify()
        approval = approval_record(args.root, False)
        dependencies()[0].write_record(args.root/'approval.json', approval)
        result = dict(template='approval.json', selected_ids=approval['selected_ids'])
    elif args.command == 'report':
        result = report(args.root)
    else:
        result = run(args.root, args.command, getattr(args, 'slot', None))
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()

"""Run an approved, bounded SAR7 campaign without a live handoff session."""

import argparse
import copy
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import signal
import sys
import time
from uuid import uuid4

import campaign_scoring as scoring
import campaign_variants as variants


HERE = Path(__file__).resolve().parent
MANIFEST = HERE / 'SHA256SUMS.txt'
AUTHORIZATION = HERE / 'AUTHORIZATION.json'
SCHEMA = 'pam4_sar7_three_day_tt_v1'
ROOT_PREFIX = 'pam4_sar7_three_day_tt_'
PARENT_MANIFEST_SHA = '319b4068899ddde6792e32c5d5ebd7da509ee0da2eb7f80787a8b4692a1be8cc'
LOCAL_PARENT_SHA = 'db3c6692813786c5e508d1a8a2a8c476a67bd0a3e1f06f850dcfc5742dc07ecd'
SOURCE_PACKAGE = Path(os.environ.get('PAM4_SAR7_CASE29_PACKAGE',
    HERE.parent / 'PAM4_SAR7_B1_DIAGNOSTIC_PARALLEL_RESEAL_20261118')).resolve()
END = datetime(2026, 11, 23, 21, tzinfo=timezone.utc).timestamp()
LANES = 5
SEGMENTS = 6
SEGMENT_SECONDS = 12 * 3600
CAMPAIGN_SECONDS = SEGMENTS * SEGMENT_SECONDS
SOLVER_TIMEOUT = 540
RAW_FILE_BYTES = 150_000_000
MAX_RAW_TOTAL_BYTES = 180_000_000
FINISH_RESERVE_S = SOLVER_TIMEOUT + 120
SUCCESS = 'SUCCESS.json'
AUTH = dict(schema=SCHEMA, goal='SAR7 physical 1.75 GS/s TT, original 12/84/565ps gate',
    source_1555='087c9b1c3435e73e9b8a39859be57fc36552b4b0dae32f388bd9e9c1ae9fed36',
    source_1455='c05fc63946605e50404237b92868b740c9e1d839716edc3b79c8e43c548cf530',
    source_1345='9ff230bfd418b0c27d153e7b62f4998b5d82ddf34a9364ee7cf05aa5d2a7935a',
    audit_summary_sha256='885a8707d0ceeb30d7a593e9e282c266220803fc984704adfd3e081a36a43a1d',
    ends_utc='2026-11-23T21:00:00Z', lanes=LANES, segments=SEGMENTS,
    cpus_per_task=1, segment_wall_hours=12, maximum_scheduled_cpu_hours=360,
    max_accepted_arrays=SEGMENTS, max_array_elements=LANES*SEGMENTS,
    local_before_full=True, new_c1_c2_work=False, PVT=False, integration_112gs=False)


def need(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def atomic_new(path, value):
    """Durably publish complete JSON without overwriting another lane."""
    tmp = path.with_name(f'.{path.name}.{uuid4().hex}.tmp')
    try:
        with tmp.open('xb') as f:
            f.write((json.dumps(value, indent=2, ensure_ascii=True, allow_nan=False) + '\n').encode('ascii'))
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(tmp, path)
        except FileExistsError:
            return False
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        return True
    finally:
        tmp.unlink(missing_ok=True)


def write_record(path, value):
    need(atomic_new(path, value), 'Receipt already exists: ' + path.name)
    need(read(path) == value, 'Receipt failed read-back: ' + path.name)


def verify():
    rows = [line.split('  ', 1) for line in MANIFEST.read_text(encoding='ascii').splitlines()]
    names = [name for _, name in rows]
    required = {'campaign.py', 'campaign_variants.py', 'campaign_scoring.py', 'AUTHORIZATION.json',
                'HANDOFF_zh_TW.md', 'submit_campaign.py', 'sar7_campaign.sbatch'}
    need(len(names) == len(set(names)) and required <= set(names)
         and all(n in required or re.fullmatch(r'test_[a-z0-9_]+\.py', n) for n in names),
         'Unexpected campaign payload list')
    for value, name in rows:
        path = HERE / name
        need(path.resolve() == path and digest(path) == value and b'\r' not in path.read_bytes(),
             'Campaign file differs: ' + name)
    need(read(AUTHORIZATION) == AUTH, 'Campaign authorization differs')
    need(digest(SOURCE_PACKAGE/'SHA256SUMS.txt') == PARENT_MANIFEST_SHA, 'Wrong case29 dependency')
    sys.path.insert(0, str(SOURCE_PACKAGE))
    try:
        import sar7_b1_parallel as source
    finally:
        sys.path.pop(0)
    need(Path(source.__file__).resolve().parent == SOURCE_PACKAGE, 'Wrong case29 module')
    case, meta = source.verify_case('tail_assist')
    need(meta['portable_sha256'] == LOCAL_PARENT_SHA, 'Wrong local case29 stimulus')
    return source, case


def check_root(root):
    root = Path(root).absolute()
    runs = (Path.home()/'ecen720_28nm'/'runs').resolve(strict=True)
    need(root == root.resolve(strict=True) and root.is_dir() and root.parent == runs
         and root.name.startswith(ROOT_PREFIX), 'Use a dedicated canonical Olympus campaign root')
    return root


def approval_record(root, approved):
    return dict(approved=approved, platform='Olympus', campaign=SCHEMA, authorized_run_root=str(root),
                candidate_count=variants.variant_count(), design_source_sha256=digest(MANIFEST),
                authorization_sha256=digest(AUTHORIZATION), local_then_full=True,
                max_array_elements=SEGMENTS*LANES, max_scheduled_cpu_hours=360)


def verify_approval(root):
    verify()
    root = check_root(root)
    path = root/'approval.json'
    need(path.is_file() and path.resolve() == path
         and read(path) == approval_record(root, True), 'Exact campaign approval is required')
    need(time.time() < END, 'Five-day authorization ended')
    return root


def parents(source, case):
    local, meta = source.build(case)
    need(sha256(local).hexdigest() == LOCAL_PARENT_SHA, 'Wrong local case29 bytes')
    _, base_meta = source.parent.build(source.parent.case_record())
    wave = copy.deepcopy(base_meta['wave'])
    need(len(wave['conversions']) == 12 and base_meta['portable_sha256'] == source.PARENT_DECK_SHA,
         'Wrong 12-code physical parent')
    need(wave['conversions'][:10] == meta['wave']['conversions'], 'Full and local histories disagree')
    stop = re.compile(rb'(?m)^(tranResponse[ \t]+tran[^\n]*?\bstop=)([^\s]+)')
    matches = list(stop.finditer(local))
    need(len(matches) == 1 and float(matches[0][2]) == meta['wave']['stop_s'], 'Wrong local transient stop')
    full = stop.sub(lambda match: match[1] + format(wave['stop_s'], '.16g').encode('ascii'), local)
    wave['saved_signals'] = list(meta['wave']['saved_signals'])
    return {'local': (local, meta['wave']), 'full': (full, wave)}


def owned_raw(common, directory):
    raw = directory/'raw'
    if not raw.exists():
        need(not raw.is_symlink(), 'Refuse a redirected partial raw directory')
        return []
    need(raw.is_dir() and raw.resolve(strict=True) == raw, 'Refuse a redirected raw directory')
    if not any(raw.iterdir()):
        return []
    return common.raw_inventory(directory)


def retire_raw(common, directory, inventory, receipt):
    """Unlink only attested files in this isolated, finished phase."""
    need(receipt.is_file() and owned_raw(common, directory) == inventory,
         'Raw or receipt changed before retirement')
    raw = directory/'raw'
    for item in inventory:
        path, info = common.owned_file(directory, directory/item['path'])
        need(raw in path.parents and common.same_identity(info, item), 'Raw retirement path differs')
        path.unlink()
    if raw.exists():
        need(raw.resolve(strict=True) == raw, 'Retirement path redirected')
        for folder, _, _ in os.walk(raw, topdown=False, followlinks=False):
            path = Path(folder)
            need(path.resolve(strict=True) == path, 'Unexpected raw directory')
            path.rmdir()


def execute_phase(candidate, index, phase, building, source, kit, solver, env, local=None, local_build_sha=None):
    common = source.common
    portable, meta = building
    wave = meta['wave']
    portable_sha = sha256(portable).hexdigest()
    if phase == 'full':
        # Bind the prerequisite before any full-case staging or solver launch.
        local_dir = candidate/'local'
        local_path = local_dir/'phase_receipt.json'
        retirement = local_dir/'retirement_receipt.json'
        checked = read(retirement)
        cleanup = read(local_dir/'raw_cleanup_complete.json')
        status = read(local_dir/'run_status.json')
        need(read(local_path) == local and local['build_manifest_sha256'] == digest(MANIFEST)
             and status['status'] == 'spectre_completed' and status['exit_code'] == 0
             and cleanup['retirement_receipt_sha256'] == digest(retirement)
             and not (local_dir/'raw').exists()
             and any(r['sha256'] == local['tran_sha256'] for r in checked['retired_raw_inventory'])
             and all(digest(local_dir/n) == value for n, value in checked['output_sha256'].items()),
             'Local production receipt or completion evidence changed')
        scoring.validate_local_interlock(local, candidate_id=index, local_portable_sha256=local_build_sha)
        wave['campaign_binding'] = {'candidate_id': index, 'local_portable_deck_sha256': local_build_sha}
    directory = candidate/phase
    directory.mkdir()
    token = source.base.review.gm_center64.BASE.MODEL_TOKEN.encode('ascii')
    model = kit['model_root'].encode('utf-8')
    bench = portable.replace(token, model)
    need(portable.count(token) == 1 and bench.replace(model, token) == portable, 'Private root substitution differs')
    bench_sha = sha256(bench).hexdigest()
    with (directory/'bench.scs').open('xb') as f:
        f.write(bench)
    case_path = directory/'case.json'
    write_record(case_path, dict(schema=SCHEMA, candidate_id=index, phase=phase, portable_deck_sha256=portable_sha,
                    bench_sha256=bench_sha, wave=wave, variant=variants.variant_spec(index),
                    local_receipt_sha256=None if local is None else digest(candidate/'local'/'phase_receipt.json')))
    build_manifest = digest(MANIFEST)
    scoring_result, tran_sha = None, None
    failure = None
    try:
        status = common.run_classic(directory, bench_sha,
            dict(format=SCHEMA, case_id=f'{index}_{phase}', case_sha256=digest(case_path),
                 design_source_sha256=build_manifest), SOLVER_TIMEOUT, solver, env,
            max_solver_file_bytes=RAW_FILE_BYTES)
        source.base.run.__globals__['original'].verify_effective_scale((directory/'spectre.log').read_bytes())
        inventory = status['raw_inventory']
        need(sum(row['bytes'] for row in inventory) <= MAX_RAW_TOTAL_BYTES, 'Unexpected raw bundle size')
        traces = [row for row in inventory if row['path'] in ('raw/tranResponse.tran', source.base.review.RAW_NAME)]
        need(len(traces) == 1, 'Expected one completed transient')
        requested = scoring.required_nodes()
        need(requested <= {'time', *wave['saved_signals']}, 'Trial lacks original gate signals')
        data = source.base.review.safe_raw(directory, status, traces[0]['path'].removeprefix('raw/'),
            parser=lambda path: source.base.review.parse_selected(path, required=requested), max_bytes=RAW_FILE_BYTES)
        need(data.sha256 == traces[0]['sha256'] and data.sweep_names == ['time'] and
             all(data.unit(name) == ('s' if name == 'time' else 'V') for name in requested), 'Invalid transient evidence')
        tran_sha = data.sha256
        scoring_result = scoring.characterize(data.values, wave, source.score, mode=phase, local_pass_receipt=local)
    except ValueError as exc:
        # Only a recorded nonzero solver failure is a candidate miss. Broken
        # provenance/collection is an infrastructure stop with evidence retained.
        record = directory/'run_status.json'
        need(record.is_file() and read(record)['exit_code'] != 0, str(exc))
        failure = read(record)['exit_code']
        inventory = owned_raw(common, directory)
    receipt = dict(candidate_id=index, portable_deck_sha256=portable_sha, phase=phase, scoring=scoring_result,
                   build_manifest_sha256=build_manifest, tran_sha256=tran_sha)
    name = directory/'phase_receipt.json'
    write_record(name, receipt)
    evidence_names = ('bench.scs', 'case.json', 'execution_intent.json', 'run_status.json',
                      'spectre.log', 'runner_stdout.log', name.name)
    retirement = directory/'retirement_receipt.json'
    write_record(retirement, dict(
        output_sha256={n: digest(directory/n) for n in evidence_names if (directory/n).is_file()},
        retired_raw_inventory=inventory, solver_exit=failure))
    retire_raw(common, directory, inventory, name)
    write_record(directory/'raw_cleanup_complete.json', dict(retirement_receipt_sha256=digest(retirement),
                                                              retired_bytes=sum(r['bytes'] for r in inventory)))
    return receipt


def passed(receipt):
    return receipt['scoring'] is not None and receipt['scoring']['gate']['passed'] is True


def see_success(root):
    path = root/SUCCESS
    if not path.exists():
        return False
    marker = read(path)
    index, lane = marker['candidate_id'], marker['lane']
    need(path.resolve() == path and type(index) is int and 0 <= index < variants.variant_count()
         and lane == index % LANES and marker['manifest_sha256'] == digest(MANIFEST), 'Invalid success marker')
    candidate = root/f'lane-{lane}'/f'candidate-{index:05d}'
    local, full = (candidate/p/'phase_receipt.json' for p in ('local', 'full'))
    need([digest(p) for p in (local, full)] == marker['phase_receipt_sha256'], 'Success receipt bytes differ')
    for name, receipt in zip(('local', 'full'), (read(local), read(full)), strict=True):
        need(receipt['phase'] == name and receipt['candidate_id'] == index and passed(receipt)
             and receipt['build_manifest_sha256'] == digest(MANIFEST), 'Success must have both passing original gates')
    return True


def elapsed_limits(root, segment):
    clock = root/'CAMPAIGN_START.json'
    if segment == 0:
        atomic_new(clock, dict(started_unix=time.time(), manifest_sha256=digest(MANIFEST)))
    record = read(clock)
    need(record['manifest_sha256'] == digest(MANIFEST), 'Campaign clock belongs to another package')
    return min(record['started_unix']+CAMPAIGN_SECONDS, END), time.monotonic()+SEGMENT_SECONDS-250


def run(root, segment, lane, source, case):
    need(os.name == 'posix' and 0 <= segment < SEGMENTS and 0 <= lane < LANES
         and os.environ.get('SLURM_ARRAY_TASK_ID') == str(lane)
         and os.environ.get('SLURM_CPUS_PER_TASK') == '1'
         and str(os.environ.get('SLURM_ARRAY_JOB_ID', '')).isdecimal(), 'Use the approved one-CPU array lane')
    if see_success(root):
        return
    common = source.common
    wall_end, segment_end = elapsed_limits(root, segment)
    stopping = False

    def stop(_signum, _frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)

    def remaining():
        return min(wall_end - time.time(), segment_end - time.monotonic())

    lane_path = root/f'lane-{lane}'
    lane_path.mkdir(exist_ok=True)
    need(lane_path.resolve() == lane_path, 'Use a real campaign lane')
    proof_path = lane_path/f'segment-{segment}.json'
    need(not proof_path.exists(), 'Segment already completed')
    model_root = Path(os.environ['PAM4_PDK_ROOT'])
    kit = source.base.run.__globals__['original'].model_preflight.verify_private_kit(model_root, 'tt')
    solver, env = common.environment()
    baseline = parents(source, case)
    new = 0
    for index in range(lane, variants.variant_count(), LANES):
        if stopping or remaining() < 2*FINISH_RESERVE_S or see_success(root):
            break
        candidate = lane_path/f'candidate-{index:05d}'
        if candidate.exists():
            need(candidate.resolve() == candidate and (candidate/'result.json').is_file(),
                 'Incomplete prior candidate must be reconciled')
            continue
        candidate.mkdir()
        local_build = variants.build(*baseline['local'], index, full=False)
        local = execute_phase(candidate, index, 'local', local_build, source, kit, solver, env)
        full = None
        if passed(local) and not see_success(root):
            need(not stopping and remaining() >= FINISH_RESERVE_S, 'Insufficient time for passed local fixture; keep receipt')
            full = execute_phase(candidate, index, 'full', variants.build(*baseline['full'], index, full=True),
                                 source, kit, solver, env, local, sha256(local_build[0]).hexdigest())
        write_record(candidate/'result.json', dict(candidate_id=index, variant=variants.variant_spec(index),
            local_passed=passed(local), full_passed=full is not None and passed(full),
            local_receipt_sha256=digest(candidate/'local'/'phase_receipt.json'),
            full_receipt_sha256=None if full is None else digest(candidate/'full'/'phase_receipt.json')))
        new += 1
        if full is not None and passed(full):
            atomic_new(root/SUCCESS, dict(candidate_id=index, lane=lane, manifest_sha256=digest(MANIFEST),
                phase_receipt_sha256=[digest(candidate/p/'phase_receipt.json') for p in ('local', 'full')]))
            need(see_success(root), 'Full pass marker not verifiable')
            break
    write_record(proof_path, dict(segment=segment, lane=lane, new_candidates_completed=new,
        success=see_success(root), stopped_by_signal=stopping, wall_end_unix=wall_end,
        job_id=os.environ['SLURM_JOB_ID'], manifest_sha256=digest(MANIFEST)))


def report(root):
    counts = dict(completed_candidates=0, local_passes=0, full_completed=0, full_passes=0, incomplete_candidates=0)
    shortlist = []
    for lane in range(LANES):
        for candidate in sorted((root/f'lane-{lane}').glob('candidate-*')):
            result_path = candidate/'result.json'
            if not result_path.is_file():
                counts['incomplete_candidates'] += 1
                continue
            result = read(result_path)
            local_path = candidate/'local'/'phase_receipt.json'
            need(digest(local_path) == result['local_receipt_sha256'], 'Local result receipt differs')
            full_path = candidate/'full'/'phase_receipt.json'
            if result['full_receipt_sha256'] is not None:
                need(digest(full_path) == result['full_receipt_sha256'], 'Full result receipt differs')
                counts['full_completed'] += 1
            counts['completed_candidates'] += 1
            counts['local_passes'] += result['local_passed']
            counts['full_passes'] += result['full_passed']
            local = read(local_path)['scoring']
            if local is not None:
                failed = local['gate']['failed_checks']
                shortlist.append((len(failed), result['candidate_id'], failed, result['variant']))
    return dict(schema=SCHEMA, counts=counts, success=see_success(root),
                winner=read(root/SUCCESS) if (root/SUCCESS).is_file() else None,
                shortlist=[dict(failed_checks=failed, candidate_id=index, variant=variant)
                           for _, index, failed, variant in sorted(shortlist)[:12]])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode', choices=('verify', 'approval-template', 'run', 'report'))
    p.add_argument('--root', type=Path)
    p.add_argument('--segment', type=int)
    p.add_argument('--lane', type=int)
    args = p.parse_args()
    source, case = verify()
    if args.mode == 'verify':
        baseline = parents(source, case)
        for phase, inputs in baseline.items():
            for index in (0, variants.variant_count()-1):
                _, meta = variants.build(*inputs, index, full=phase == 'full')
                need(scoring.required_nodes() <= {'time', *meta['wave']['saved_signals']}, 'Insufficient scoring nodes')
        print(json.dumps(dict(candidate_count=variants.variant_count(), authorization=AUTH)))
        return
    need(args.root is not None, 'Supply the approved campaign root')
    root = check_root(args.root)
    if args.mode == 'report':
        print(json.dumps(report(root), indent=2))
        return
    if args.mode == 'approval-template':
        need(not any(root.iterdir()), 'Use an empty campaign root for approval')
        write_record(root/'approval.json', approval_record(root, False))
        return
    verify_approval(root)
    need(args.segment is not None and args.lane is not None, 'Supply segment and lane')
    run(root, args.segment, args.lane, source, case)


if __name__ == '__main__':
    main()

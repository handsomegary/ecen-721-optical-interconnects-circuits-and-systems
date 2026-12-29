"""One comparator input-history experiment on the frozen case23 fixture."""

import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
from types import FunctionType

import replay_fixture as fixture

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / 'SHA256SUMS.txt'
PLAN = ROOT / 'PLAN.json'
AUTHORIZATION = ROOT / 'AUTHORIZATION.json'
SCHEMA = 'pam4_sar7_input_history_v1'
CASE_ID = 'sar7_24_tt_b1_input_history'
ROOT_PREFIX = 'pam4_sar7_input_history_'
PARENT_MANIFEST_SHA = 'f98875b1a3f79f86469668c8048730f0a32a12e7286d4a60cffef0c2db872381'
PARENT_DECK_SHA = 'ae60badd4499e1b572cfe3aada353a3f62b0ac78578a1142809f071f22b2518b'
SOURCE_SUMMARY_SHA = '6139242337932516bf32d938f7ed19fe176cbc1b116869641c66e461ce835bae'
SOURCE_TRAN_SHA = '04d0f9ce086b8c49b9961f5dba00f2f95ad44c28b204f986bf02414843a1e9c9'
DIRECTION_NOTE_SHA = 'ea2dd6c9a2883e30bbf8707f4bb48249616ff673557d2209c22c601c237d8dfc'
EARLIEST_SUBMIT = datetime(2026, 11, 18, 5, 15, tzinfo=timezone.utc)
TRACE_ENV = 'PAM4_SAR7_INPUT_HISTORY_TRACE'
TRACE_NAME = 'case23_input_history.json'
TIMEOUT_S = 540
SUMMARY_NAME = 'sar7_input_history_summary.json'
SELECTED = {'time', 'clk1', 'q1p', 'q1n', 'XCMP1.x', 'XCMP1.y', 'diag_p', 'diag_n'}
FILES = {
    'sar7_input_history.py', 'case23_trace.py', 'replay_fixture.py', 'test_sar7_input_history.py',
    'c2_slot_lease.py', 'test_c2_slot_lease.py', 'sar7_input_history.sbatch',
    'PLAN.json', 'AUTHORIZATION.json', 'HANDOFF_zh_TW.md',
}

PARENT = Path(os.environ.get('PAM4_SAR7_CML_DRIVE2_PACKAGE',
    ROOT.parent / 'PAM4_SAR7_CML_DRIVE2_LEASE_FIX_20261117')).resolve()
if hashlib.sha256((PARENT / 'SHA256SUMS.txt').read_bytes()).hexdigest() != PARENT_MANIFEST_SHA:
    raise ValueError('Expected the exact completed case23 fixture package')
sys.path.insert(0, str(PARENT))
import sar7_cml_drive2 as parent
sys.path.pop(0)

base, common, native, score = parent.base, parent.common, parent.native, parent.score
AUTH_RECORD = dict(parent.AUTH_RECORD,
    scope='One short TT b1 input-history diagnostic using retained case23 transient; no ADC validation',
    direction_note='20261117T2315_user_sar7_read_papers_decide_next.md',
    direction_note_sha256=DIRECTION_NOTE_SHA,
    not_before_utc=EARLIEST_SUBMIT.isoformat())
PLAN_RECORD = dict(schema=SCHEMA, authorization=AUTH_RECORD, cases=[dict(
    case_id=CASE_ID, parent_job='761986', parent_manifest_sha256=PARENT_MANIFEST_SHA,
    parent_deck_sha256=PARENT_DECK_SHA, source_summary_sha256=SOURCE_SUMMARY_SHA,
    source_tran_sha256=SOURCE_TRAN_SHA, source_conversion=8, diagnostic_bit=1,
    compare_ps=453.5, read_after_compare_ps=44, release_after_compare_ps=46,
    source_grid_ps=.25, target_frames=[1,3,5,7,9,11],
    target_modes=['control_positive','control_negative','dynamic','onset_held','dynamic_mirror','onset_held_mirror'],
    guards_mV=5, threads=1, max_solver=1, adc_scoring_applicable=False)])


def verify_package():
    common.need(common.read(PLAN) == PLAN_RECORD and common.read(AUTHORIZATION) == AUTH_RECORD,
                'The frozen replay plan or authorization differs')
    data = MANIFEST.read_bytes()
    entries = [line.split('  ', 1) for line in data.decode('ascii').splitlines()]
    common.need(b'\r' not in data and len(entries) == len(FILES) and {n for _, n in entries} == FILES,
                'Unexpected manifest or payload inventory')
    for digest, name in entries:
        path = ROOT / name
        common.need(path.resolve() == path and common.sha(path) == digest and b'\r' not in path.read_bytes(),
                    'Payload differs or is not LF: ' + name)
    _, meta = parent.verify()
    common.need(Path(parent.__file__).resolve().parent == PARENT and common.sha(parent.MANIFEST) == PARENT_MANIFEST_SHA
                and meta['portable_sha256'] == PARENT_DECK_SHA, 'Frozen physical source differs')
    return meta


def case_record():
    return dict(case_id=CASE_ID, corner='tt', diagnostic_bit=1, source_conversion=8,
                physical_parent_job='761986', adc_scoring_applicable=False)


def trace_path():
    configured = os.environ.get(TRACE_ENV)
    common.need(bool(configured), 'Set the exact extracted trace inside the new run root')
    path = Path(configured)
    common.need(path.is_absolute() and path == path.resolve(strict=True) and path.is_file()
                and path.name == TRACE_NAME and path.parent.name.startswith(ROOT_PREFIX),
                'Use the canonical trace file in the new isolated run root')
    common.need(path.stat().st_size <= 128 * 1024, 'Unexpectedly large trace')
    return path


def build(case):
    common.need(case == case_record(), 'Only the frozen input-history case is supported')
    trace_data = trace_path().read_bytes()
    trace = json.loads(trace_data)
    source, old = parent.build(parent.case_record())
    common.need(old['portable_sha256'] == hashlib.sha256(source).hexdigest() == PARENT_DECK_SHA,
                'Wrong immutable case23 source bytes')
    bench, trials, counts = fixture.input_patch(source, trace, native.PERIOD)
    wave = copy.deepcopy(old['wave'])
    wave['saved_signals'].extend(('diag_p', 'diag_n'))
    common.need(SELECTED <= {'time', *wave['saved_signals']}, 'Expected b1 diagnostic signal inventory')
    return bench, dict(case=case, wave=wave, trials=trials, patch_counts=counts,
        portable_sha256=hashlib.sha256(bench).hexdigest(), input_trace_sha256=hashlib.sha256(trace_data).hexdigest(),
        parent_deck_sha256=PARENT_DECK_SHA, parent_manifest_sha256=PARENT_MANIFEST_SHA,
        source_summary_sha256=SOURCE_SUMMARY_SHA, source_tran_sha256=SOURCE_TRAN_SHA,
        authorization=AUTH_RECORD, authorization_sha256=common.sha(AUTHORIZATION), adc_scoring_applicable=False)


def verify():
    verify_package()
    case = case_record()
    return case, build(case)[1]


def approval_record(root, meta, approved):
    common.need(trace_path().parent == root, 'The trace must belong to the exact approved run root')
    return dict(approved=approved, platform='Olympus', campaign=SCHEMA, case_ids=[CASE_ID],
                authorized_run_root=str(root), design_source_sha256=common.sha(MANIFEST),
                deck_sha256_by_case={CASE_ID: meta['portable_sha256']},
                input_trace_sha256=meta['input_trace_sha256'])


def verify_approval(case, path):
    common.need(common.read(path) == approval_record(path.parent, build(case)[1], True),
                'Approval must bind the exact root, payload manifest, trace and portable build')


def execution_namespace():
    context = dict(base.run.__globals__)
    context.update(build=build, PLAN=PLAN, MANIFEST=MANIFEST, SCHEMA=SCHEMA, TIMEOUT_S=TIMEOUT_S,
                   collect=collect_diagnostic, verify_approval=verify_approval)
    context['stage'] = FunctionType(base.stage.__code__, context)
    context['evidence'] = FunctionType(base.evidence.__code__, context)
    return context


def collect_diagnostic(root, case):
    directory = root / CASE_ID
    path = directory / 'measurements.json'
    evidence = execution_namespace()['evidence']
    with base.lock_case(directory):
        wave, status, hashes = evidence(case, directory)
        _, meta = build(case)
        live = common.raw_inventory(directory)
        common.need(common.matches_historical_inventory(status['raw_inventory'], live), 'Live raw inventory differs')
        traces = [row for row in live if row['path'] in ('raw/tranResponse.tran', base.review.RAW_NAME)]
        common.need(len(traces) == 1, 'Expected one completed transient')
        provenance = dict(schema=SCHEMA, case=case, slurm_job_id=status['slurm_job_id'],
            execution_files_sha256=hashes, tran_sha256=traces[0]['sha256'],
            input_trace_sha256=meta['input_trace_sha256'], portable_deck_sha256=meta['portable_sha256'],
            manifest_sha256=common.sha(MANIFEST), authorization_sha256=common.sha(AUTHORIZATION),
            source_summary_sha256=SOURCE_SUMMARY_SHA, source_tran_sha256=SOURCE_TRAN_SHA,
            parent_manifest_sha256=PARENT_MANIFEST_SHA, parent_deck_sha256=PARENT_DECK_SHA,
            solver_seconds=status['spectre_wall_seconds'], raw_bytes=sum(x['bytes'] for x in live),
            adc_scoring_applicable=False, selected_nodes=sorted(SELECTED), psf_parse_count=1)
        if path.exists():
            report = common.read(common.owned_file(directory, path)[0])
            common.need(all(report.get(k) == v for k, v in provenance.items()), 'Existing replay report provenance differs')
            return report

        calls = 0

        def parse(path):
            nonlocal calls
            calls += 1
            common.need(calls == 1, 'Only one case24 result parse is permitted')
            return base.review.parse_selected(path, required=SELECTED)

        raw = base.review.safe_raw(directory, dict(status, raw_inventory=live),
                                   traces[0]['path'].removeprefix('raw/'), parser=parse)
        common.need(calls == 1 and raw.sha256 == traces[0]['sha256'] and raw.sweep_names == ['time']
                    and raw.unit('time') == 's' and all(raw.unit(n) == 'V' for n in SELECTED - {'time'}),
                    'Wrong transient, trace list or units')
        report = fixture.characterize(raw.values, meta['trials'], score, vdd=wave['vdd_V'])
        common.need(evidence(case, directory) == (wave, status, hashes) and common.raw_inventory(directory) == live,
                    'Solver evidence changed during collection')
        report.update(provenance)
        common.write_new(path, report)
        return report


def existing_stage(root, case, model_root):
    directory = root / CASE_ID
    common.need(directory.is_dir() and directory == directory.resolve(strict=True), 'Run requires prior byte-exact stage')
    source, meta = build(case)
    proof = base.original.model_preflight.verify_private_kit(model_root, 'tt')
    token = base.review.gm_center64.BASE.MODEL_TOKEN.encode('ascii')
    model = proof['model_root'].encode('utf-8')
    bench = source.replace(token, model)
    common.need(source.count(token) == 1 and bench.replace(model, token) == source, 'Nonreversible model root substitution')
    expected = dict(meta, model_preflight=proof, bench_sha256=hashlib.sha256(bench).hexdigest())
    common.need(common.read(directory / 'case.json') == expected and (directory / 'bench.scs').read_bytes() == bench,
                'Staged diagnostic differs')
    return directory


def run(root, case, model_root, approval):
    verify_approval(case, approval)
    receipt = parent.query_submission(datetime.now(timezone.utc))
    common.need(datetime.fromisoformat(receipt['submit_time_utc']) >= EARLIEST_SUBMIT,
                'Accepted job predates the input-history direction')
    receipt['direction_note_sha256'] = DIRECTION_NOTE_SHA
    existing_stage(root, case, model_root)
    path = root / 'submission_proof.json'
    if path.exists():
        common.need(common.read(path) == receipt, 'No second accepted job for this root')
    else:
        common.write_new(path, receipt)
    context = execution_namespace()
    context['stage'] = existing_stage
    return FunctionType(base.run.__code__, context)(root, case, model_root, approval)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('verify-package', 'verify', 'approval-template', 'stage', 'run', 'collect-only'))
    parser.add_argument('--root', type=Path)
    parser.add_argument('--approval', type=Path)
    parser.add_argument('--model-root', type=Path)
    args = parser.parse_args()
    if args.mode == 'verify-package':
        verify_package()
        print('verified package', common.sha(MANIFEST), 'parent', PARENT_DECK_SHA)
        return
    case, meta = verify()
    if args.mode == 'verify':
        print(CASE_ID, meta['portable_sha256'], meta['input_trace_sha256'], 'ADC screen N/A')
        return
    common.need(args.root is not None and args.approval is not None, 'Supply isolated root and approval')
    root = common.checked_root(args.root)
    approval = args.approval.absolute()
    common.need(root.name.startswith(ROOT_PREFIX) and approval.parent == root and approval.resolve() == approval,
                'Use a dedicated real run root and own approval')
    if args.mode == 'approval-template':
        common.write_new(approval, approval_record(root, meta, False))
        return
    common.need(common.read(approval) == approval_record(root, meta, True), 'Exact replay approval differs')
    if args.mode in ('stage', 'run'):
        common.need(args.model_root is not None and datetime.now(timezone.utc) >= EARLIEST_SUBMIT,
                    'Use the existing approved private model root after the authorization start')
        if args.mode == 'stage':
            print(execution_namespace()['stage'](root, case, args.model_root))
            return
        report = run(root, case, args.model_root, approval)
    else:
        report = collect_diagnostic(root, case)
    summary = root / SUMMARY_NAME
    if summary.exists():
        common.need(common.read(summary) == report, 'Existing input-history summary differs')
    else:
        common.write_new(summary, report)
    print(json.dumps(dict(summary=SUMMARY_NAME, sha256=common.sha(summary), adc_screen='not_applicable')))


if __name__ == '__main__':
    main()

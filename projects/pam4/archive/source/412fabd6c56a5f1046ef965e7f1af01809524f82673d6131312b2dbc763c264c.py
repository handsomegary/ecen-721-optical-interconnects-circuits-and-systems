"""Build and run two bounded case21-derived bit1 diagnostics on Olympus."""

import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from types import FunctionType

import b1_parallel_metrics as metrics
import raw_isolation_patch
import tail_assist_patch

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / 'SHA256SUMS.txt'
PLAN = ROOT / 'PLAN.json'
AUTHORIZATION = ROOT / 'AUTHORIZATION.json'
SCHEMA = 'pam4_sar7_b1_parallel_v1'
ROOT_PREFIX = 'pam4_sar7_b1_parallel_'
PARENT_MANIFEST_SHA = '40a490ab88adfb1bbc370e52f80ced9bfd7954f5be56e3adc93dfcb8f51d650b'
PARENT_DECK_SHA = '532f9e8f79e9d4c9f668080a76a74b63b9681a01115f16703bc79e12754f70ec'
PARENT_SUMMARY_SHA = '7b93590f85c18b85b1cca6dae343d5e550d7b582d3922ee01a3fdb57a1eea851'
CASE24_SUMMARY_SHA = '51577d182a51b4142ca73b1dd7419dcf14a8bbb15f5c0a99e877ab5fee86ed1e'
CASE25_SUMMARY_SHA = 'ea938c9f28eddf1eca6ad951a54088ce190c9ed86c60518aa9d08e99ee6a99e8'
CASE26_SUMMARY_SHA = '5e02fc2a19bbde757ec52b049f482d08f036873a3265c9559ac56f69824d7864'
CASE27_SUMMARY_SHA = '2e3e6353a437d4d9abf027f08fe636feaecbc95cfaf8d4ebda227a5a5e99778c'
AUTH_SOURCE_SHA = '9ff230bfd418b0c27d153e7b62f4998b5d82ddf34a9364ee7cf05aa5d2a7935a'
CAPACITY_SOURCE_SHA = '062ff663de1f9b68b5ba14eeb1f947c21b5f4375a543731180fc6d491b1edb36'
START = datetime(2026, 11, 18, 20, 50, tzinfo=timezone.utc)
TIMEOUT_S = 540
SUMMARY = 'sar7_b1_parallel_summary.json'
FRAME_COUNT = 10
FILES = {
    'sar7_b1_parallel.py', 'raw_isolation_patch.py', 'tail_assist_patch.py', 'b1_parallel_metrics.py',
    'test_sar7_b1_parallel.py', 'submit_parallel.py', 'test_submit_parallel.py',
    'sar7_b1_parallel.sbatch', 'PLAN.json', 'AUTHORIZATION.json', 'HANDOFF_zh_TW.md',
}
VARIANTS = dict(raw_isolation='sar7_28_tt_b1_raw_isolation_local',
                tail_assist='sar7_29_tt_b1_tail_assist_local')
PATCHES = dict(raw_isolation=raw_isolation_patch, tail_assist=tail_assist_patch)

PARENT = Path(os.environ.get('PAM4_SAR7_ACCEPT_GAP_PACKAGE',
    ROOT.parent / 'PAM4_SAR7_ACCEPT_GAP_PILOT_20261117')).resolve()
if hashlib.sha256((PARENT / 'SHA256SUMS.txt').read_bytes()).hexdigest() != PARENT_MANIFEST_SHA:
    raise ValueError('Expected the frozen case21 fixture package')
sys.path.insert(0, str(PARENT))
import sar7_accept_gap as parent
sys.path.pop(0)

base, common, native, score = parent.base, parent.common, parent.native, parent.score
AUTH_RECORD = dict(schema='pam4_sar7_tt_goal_authorization_v1',
    user_quote='先至少修到TT過吧', source_note='20261118T1345_user_sar7_until_tt_pass.md',
    source_note_sha256=AUTH_SOURCE_SHA, goal_authorization_starts_utc='2026-11-18T19:45:00Z',
    capacity_source_note='20261118T1450_user_sar7_parallel5.md', capacity_source_sha256=CAPACITY_SOURCE_SHA,
    starts_utc='2026-11-18T20:50:00Z', no_expiry=True,
    scope='Two short case21-based b1 comparisons toward frozen 1.75 GS/s TT acceptance',
    max_solver_cases_this_packet=2, max_accepted_slurm_jobs=2, cpus_this_job=1, max_concurrent_sar7_jobs=5,
    concurrency_counts_running_and_pending=True, c2_mutation_authorized=False,
    full_adc_packet_requires_local_pass=True,
    excluded=['C1/C2 long tests', 'more than 5 SAR jobs or more than one CPU per job', 'PVT', '112 GS/s integration', 'other projects'])
PLAN_RECORD = dict(schema=SCHEMA, authorization=AUTH_RECORD, cases=[dict(
    case_id=case_id, variant=variant, stage='local_b1_parallel_fixture', parent_job='761700',
    parent_manifest_sha256=PARENT_MANIFEST_SHA, parent_deck_sha256=PARENT_DECK_SHA,
    parent_summary_sha256=PARENT_SUMMARY_SHA, case24_summary_sha256=CASE24_SUMMARY_SHA,
    case25_summary_sha256=CASE25_SUMMARY_SHA, case26_summary_sha256=CASE26_SUMMARY_SHA,
    case27_summary_sha256=CASE27_SUMMARY_SHA,
    frame_indices=list(range(FRAME_COUNT)), replaced_comparator_bit=1,
    intervention=('lower input gate width and retain original loaded final driver' if variant=='raw_isolation'
                  else 'one physical tail replica enabled at original compare plus 10 ps'), original_b1_compare_ps=453.5,
    original_read_ps=[497.5, 552.0], local_readout_ps=565.,
    full_adc_screen_applicable=False, automatic_followup=False) for variant,case_id in VARIANTS.items()])


def case_record(variant):
    common.need(variant in VARIANTS, 'Unknown approved variant')
    return dict(case_id=VARIANTS[variant], variant=variant, corner='tt', stage='local_b1_parallel_fixture',
                frame_count=FRAME_COUNT, full_adc_screen_applicable=False)


def build(case):
    variant = case['variant']
    common.need(case == case_record(variant), 'Only the frozen local fixture is supported')
    source, old = parent.build(parent.case_record())
    common.need(old['portable_sha256'] == hashlib.sha256(source).hexdigest() == PARENT_DECK_SHA,
                'Wrong immutable case21 source bytes')
    wave = copy.deepcopy(old['wave'])
    wave['conversions'] = wave['conversions'][:FRAME_COUNT]
    # Include the last original 565 ps readout and reset. Keep the existing 0.25 ps strobe grid.
    wave['stop_s'] = round(FRAME_COUNT * native.PERIOD / wave['strobe_s']) * wave['strobe_s']
    patch = PATCHES[variant]
    selected = metrics.required_nodes() | patch.EXTRA_SIGNALS
    signals = sorted(selected - {'time', *wave['saved_signals']})
    bench, counts = patch.apply_patch(source, old['wave']['stop_s'], wave['stop_s'], signals)
    wave['saved_signals'].extend(signals)
    common.need(selected <= {'time', *wave['saved_signals']}, 'Missing required local signals')
    return bench, dict(case=case, wave=wave, patch_counts=counts,
        portable_sha256=hashlib.sha256(bench).hexdigest(), parent_deck_sha256=PARENT_DECK_SHA,
        parent_manifest_sha256=PARENT_MANIFEST_SHA, parent_summary_sha256=PARENT_SUMMARY_SHA,
        case24_summary_sha256=CASE24_SUMMARY_SHA, case25_summary_sha256=CASE25_SUMMARY_SHA,
        case26_summary_sha256=CASE26_SUMMARY_SHA, case27_summary_sha256=CASE27_SUMMARY_SHA,
        authorization=AUTH_RECORD,
        authorization_sha256=common.sha(AUTHORIZATION), full_adc_screen_applicable=False)


def verify_manifest():
    common.need(common.read(PLAN) == PLAN_RECORD and common.read(AUTHORIZATION) == AUTH_RECORD,
                'Frozen parallel plan or authorization differs')
    manifest = MANIFEST.read_bytes()
    entries = [line.split('  ', 1) for line in manifest.decode('ascii').splitlines()]
    common.need(b'\r' not in manifest and len(entries) == len(FILES) and {n for _, n in entries} == FILES,
                'Unexpected payload inventory')
    for digest, name in entries:
        path = ROOT / name
        common.need(path.resolve() == path and common.sha(path) == digest and b'\r' not in path.read_bytes(),
                    'Payload differs or is not LF: ' + name)
    _, old = parent.verify()
    common.need(Path(parent.__file__).resolve().parent == PARENT and common.sha(parent.MANIFEST) == PARENT_MANIFEST_SHA
                and old['portable_sha256'] == PARENT_DECK_SHA, 'Frozen physical source differs')


def verify_case(variant):
    verify_manifest()
    case = case_record(variant)
    return case, build(case)[1]


def approval_record(root, variant, meta, approved):
    return dict(approved=approved, platform='Olympus', campaign=SCHEMA, case_ids=[VARIANTS[variant]],
                authorized_run_root=str(root), design_source_sha256=common.sha(MANIFEST),
                deck_sha256_by_case={VARIANTS[variant]: meta['portable_sha256']})


def verify_approval(case, path):
    common.need(common.read(path) == approval_record(path.parent, case['variant'], build(case)[1], True),
                'Approval must bind the exact root, payload manifest and portable build')


def execution_namespace():
    context = dict(base.run.__globals__)
    context.update(build=build, PLAN=PLAN, MANIFEST=MANIFEST, SCHEMA=SCHEMA, TIMEOUT_S=TIMEOUT_S,
                   collect=collect_diagnostic, verify_approval=verify_approval)
    context['stage'] = FunctionType(base.stage.__code__, context)
    context['evidence'] = FunctionType(base.evidence.__code__, context)
    return context


def add_variant_diagnostics(report, values, wave, variant):
    time = values['time']
    lo, hi = .2 * wave['vdd_V'], .8 * wave['vdd_V']
    extras = sorted(PATCHES[variant].EXTRA_SIGNALS)
    diagnostics = []
    for frame in wave['conversions']:
        b1 = next(t for t in frame['trials'] if t['bit'] == 1)
        start, read = b1['compare_s'], b1['read_s']
        instants = dict(pre=b1['pre_s'], compare=start, before_assist=start + 9e-12,
                        assist_marker=start + 10e-12, after_assist=start + 11e-12,
                        plus_15ps=start + 15e-12, read=read, terminal_read=frame['end_s'])
        samples = {phase: {node: score.interpolate(time, values[node], when) for node in extras}
                   for phase, when in instants.items()}
        if variant == 'tail_assist':
            clock = 'clk1_boost'
            valid = samples['before_assist'][clock] <= lo and samples['after_assist'][clock] >= hi
            valid = valid and samples['read'][clock] >= hi and samples['terminal_read'][clock] >= hi
        else:
            pre = samples['pre']
            valid = all(pre['XCMP1.raw_i1' + side] <= lo and pre['XCMP1.raw_i2' + side] >= hi for side in 'pn')
        diagnostics.append(dict(conversion=frame['index'], phase_time_s=instants,
                                phase_values_V=samples, variant_signal_contract_valid=valid))
    report['variant'] = variant
    report['variant_node_diagnostics'] = diagnostics
    contract = all(row['variant_signal_contract_valid'] for row in diagnostics)
    gate = report['gate']
    gate['checks']['all_10_variant_signal_contracts_valid'] = contract
    if not contract:
        gate['local_fixture_pass'] = False
        gate['failed_checks'].append('all_10_variant_signal_contracts_valid')


def collect_diagnostic(root, case):
    directory = root / case['case_id']
    path = directory / 'measurements.json'
    evidence = execution_namespace()['evidence']
    with base.lock_case(directory):
        wave, status, hashes = evidence(case, directory)
        _, meta = build(case)
        live = common.raw_inventory(directory)
        common.need(common.matches_historical_inventory(status['raw_inventory'], live), 'Live raw inventory differs')
        traces = [row for row in live if row['path'] in ('raw/tranResponse.tran', base.review.RAW_NAME)]
        common.need(len(traces) == 1, 'Expected one completed transient')
        selected = metrics.required_nodes() | PATCHES[case['variant']].EXTRA_SIGNALS
        provenance = dict(schema=SCHEMA, case=case, slurm_job_id=status['slurm_job_id'],
            execution_files_sha256=hashes, tran_sha256=traces[0]['sha256'],
            portable_deck_sha256=meta['portable_sha256'], manifest_sha256=common.sha(MANIFEST),
            authorization_sha256=common.sha(AUTHORIZATION), source_case21_summary_sha256=PARENT_SUMMARY_SHA,
            source_case24_summary_sha256=CASE24_SUMMARY_SHA, source_case25_summary_sha256=CASE25_SUMMARY_SHA,
            source_case26_summary_sha256=CASE26_SUMMARY_SHA, source_case27_summary_sha256=CASE27_SUMMARY_SHA,
            parent_manifest_sha256=PARENT_MANIFEST_SHA,
            parent_deck_sha256=PARENT_DECK_SHA, solver_seconds=status['spectre_wall_seconds'],
            raw_bytes=sum(row['bytes'] for row in live), full_adc_screen_applicable=False,
            selected_nodes=sorted(selected), psf_parse_count=1)
        if path.exists():
            report = common.read(common.owned_file(directory, path)[0])
            common.need(all(report.get(k) == v for k, v in provenance.items()), 'Existing result provenance differs')
            return report

        calls = 0

        def parse(path):
            nonlocal calls
            calls += 1
            common.need(calls == 1, 'Only one fixture result parse is permitted')
            return base.review.parse_selected(path, required=selected)

        raw = base.review.safe_raw(directory, dict(status, raw_inventory=live),
                                   traces[0]['path'].removeprefix('raw/'), parser=parse)
        expected_units = {'time': 's'}
        common.need(calls == 1 and raw.sha256 == traces[0]['sha256'] and raw.sweep_names == ['time']
                    and all(raw.unit(n) == expected_units.get(n, 'V') for n in selected),
                    'Wrong transient, trace list or units')
        report = metrics.characterize(raw.values, wave, score)
        add_variant_diagnostics(report, raw.values, wave, case['variant'])
        report['metrics_schema'] = report.pop('schema')
        common.need(evidence(case, directory) == (wave, status, hashes) and common.raw_inventory(directory) == live,
                    'Solver evidence changed during collection')
        report.update(provenance)
        common.write_new(path, report)
        return report


def existing_stage(root, case, model_root):
    directory = root / case['case_id']
    common.need(directory.is_dir() and directory == directory.resolve(strict=True), 'Run requires prior byte-exact stage')
    return execution_namespace()['stage'](root, case, model_root)


def submission_receipt(now, runner=subprocess.run):
    job_id = os.environ.get('SLURM_JOB_ID', '')
    common.need(re.fullmatch(r'[0-9]+', job_id) is not None, 'Run requires an actual Slurm job')
    env = dict(os.environ, SLURM_TIME_FORMAT='%s', TZ='UTC', LC_ALL='C')
    result = runner(['scontrol', '--oneliner', 'show', 'job', job_id], env=env, timeout=15,
                    check=True, capture_output=True, text=True)
    ids = re.findall(r'(?:^|\s)JobId=(\d+)(?=\s|$)', result.stdout)
    times = re.findall(r'(?:^|\s)SubmitTime=(\d+)(?=\s|$)', result.stdout)
    common.need(ids == [job_id] and len(times) == 1, 'Ambiguous Slurm submission evidence')
    submitted = datetime.fromtimestamp(int(times[0]), timezone.utc)
    common.need(START <= submitted <= now, 'Accepted job predates authorization or is in the future')
    return dict(slurm_job_id=job_id, submit_time_utc=submitted.isoformat(),
                authorization_source_sha256=AUTH_SOURCE_SHA, capacity_source_sha256=CAPACITY_SOURCE_SHA)


def run(root, case, model_root, approval):
    verify_approval(case, approval)
    receipt = submission_receipt(datetime.now(timezone.utc))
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
    parser.add_argument('mode', choices=('verify', 'approval-template', 'stage', 'run', 'collect-only'))
    parser.add_argument('--variant', choices=VARIANTS)
    parser.add_argument('--root', type=Path)
    parser.add_argument('--approval', type=Path)
    parser.add_argument('--model-root', type=Path)
    args = parser.parse_args()
    if args.mode == 'verify':
        verify_manifest()
        for variant in (VARIANTS if args.variant is None else (args.variant,)):
            case = case_record(variant)
            print(case['case_id'], build(case)[1]['portable_sha256'], 'local fixture only')
        return
    common.need(args.variant is not None, 'Supply the approved variant')
    case, meta = verify_case(args.variant)
    common.need(args.root is not None and args.approval is not None, 'Supply isolated root and approval')
    root = common.checked_root(args.root)
    approval = args.approval.absolute()
    common.need(root.name.startswith(ROOT_PREFIX) and approval.parent == root and approval.resolve() == approval,
                'Use a dedicated real run root and its own approval')
    if args.mode == 'approval-template':
        common.write_new(approval, approval_record(root, args.variant, meta, False))
        return
    verify_approval(case, approval)
    if args.mode in ('stage', 'run'):
        common.need(args.model_root is not None and datetime.now(timezone.utc) >= START,
                    'Use the existing approved private model root after authorization')
        if args.mode == 'stage':
            print(execution_namespace()['stage'](root, case, args.model_root))
            return
        report = run(root, case, args.model_root, approval)
    else:
        report = collect_diagnostic(root, case)
    summary = root / SUMMARY
    if summary.exists():
        common.need(common.read(summary) == report, 'Existing fixture summary differs')
    else:
        common.write_new(summary, report)
    print(json.dumps(dict(summary=SUMMARY, sha256=common.sha(summary),
                          local_fixture_pass=report['gate']['local_fixture_pass'],
                          full_adc_screen='not_applicable')))


if __name__ == '__main__':
    main()

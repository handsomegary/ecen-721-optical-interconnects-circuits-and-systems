"""Read the frozen case29 transient once and write only a compact audit."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

import case29_trace_metrics as metrics


HERE = Path(__file__).resolve().parent
MANIFEST = HERE / 'SHA256SUMS.txt'
PLAN = HERE / 'PLAN.json'
FILES = {'case29_retained_audit.py', 'case29_trace_metrics.py',
         'test_case29_trace_metrics.py', 'PLAN.json', 'HANDOFF_zh_TW.md'}
SCHEMA = 'pam4_sar7_case29_retained_audit_v1'
SOURCE_NAME = 'pam4_sar7_b1_parallel_20261118.TC3mSK'
OUT_PREFIX = 'pam4_sar7_case29_retained_audit_'
OUTPUT = 'sar7_case29_retained_audit_summary.json'
SOURCE_PACKAGE = Path(os.environ.get('PAM4_SAR7_CASE29_PACKAGE',
    HERE.parent / 'PAM4_SAR7_B1_DIAGNOSTIC_PARALLEL_RESEAL_20261118')).resolve()
SOURCE_MANIFEST_SHA = '319b4068899ddde6792e32c5d5ebd7da509ee0da2eb7f80787a8b4692a1be8cc'
RAW_SHA = '88191d358458be11718c0f4af8b08dc538b62d64dfd81a9eaab9648f9bb1f31a'
SUMMARY_SHA = '805ff0458db46ab47305ea589f52721e9d63c71cd87037f4c4809173c6cff275'
PROOF_SHA = '3b07225f9fab202679e2ef77902f4fccb279bb539356d086a3ddbfb6837a4e8e'
OUTBOX_SHA = '61cb33bb34cd927e347242a5a75c695409af982611269a13baeef6520fd44dc5'
CASE_SHA = 'b4a4662b683c97adc3b9f8f086a70742c1fd6b6d1b34c3b67f56022c6e777d9c'
BENCH_SHA = '1bc5d7e4ea273f799d3f72ba24f223d982d7d0410438e7fef64764fea7036798'
CASE_ID = 'sar7_29_tt_b1_tail_assist_local'
JOB_ID = '763344'
RAW_BYTES = 101547890
EXPECTED_CODES = (64, 0, 127, 31, 96, 63, 65, 85, 42, 1)
OBSERVED_CODES = (64, 0, 127, 31, 95, 64, 64, 86, 43, 0)
PLAN_RECORD = dict(schema=SCHEMA, source_case_id=CASE_ID, source_slurm_job_id=JOB_ID,
    source_manifest_sha256=SOURCE_MANIFEST_SHA, source_summary_sha256=SUMMARY_SHA,
    source_tran_sha256=RAW_SHA, source_tran_bytes=RAW_BYTES, source_outbox_sha256=OUTBOX_SHA,
    conversions=list(range(10)), expected_codes=list(EXPECTED_CODES), original_read_codes=list(OBSERVED_CODES),
    accepted_jobs=0, solvers=0, raw_parse_limit=1, source_write_allowed=False,
    formal_adc_screen_applicable=False)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def need(ok, message):
    if not ok:
        raise ValueError(message)


def verify():
    entries = [row.split('  ', 1) for row in MANIFEST.read_text(encoding='ascii').splitlines()]
    need(len(entries) == len(FILES) and {name for _, name in entries} == FILES,
         'Unexpected audit inventory')
    for hash_value, name in entries:
        file = HERE / name
        need(file.resolve() == file and digest(file) == hash_value and b'\r' not in file.read_bytes(),
             'Audit payload hash or LF differs: ' + name)
    need(json.loads(PLAN.read_bytes()) == PLAN_RECORD, 'Frozen audit plan differs')
    need(digest(SOURCE_PACKAGE / 'SHA256SUMS.txt') == SOURCE_MANIFEST_SHA,
         'Use the exact completed case29 package')
    sys.path.insert(0, str(SOURCE_PACKAGE))
    try:
        import sar7_b1_parallel as source
    finally:
        sys.path.pop(0)
    need(Path(source.__file__).resolve().parent == SOURCE_PACKAGE, 'Wrong case29 module')
    case, meta = source.verify_case('tail_assist')
    need(case['case_id'] == CASE_ID and metrics.required_nodes() <= {'time', *meta['wave']['saved_signals']},
         'Frozen case29 does not carry every required trace')
    return source, case


def approval_record(source_root, output_root, approved):
    return dict(approved=approved, platform='Olympus', campaign=SCHEMA,
                case_ids=[CASE_ID], source_run_root=str(source_root), authorized_run_root=str(output_root),
                design_source_sha256=digest(MANIFEST), source_manifest_sha256=SOURCE_MANIFEST_SHA,
                source_job_id=JOB_ID, source_summary_sha256=SUMMARY_SHA, source_tran_sha256=RAW_SHA,
                accepted_jobs=0, solvers=0)


def pinned_owned(common, root, name, required_sha):
    path, _ = common.owned_file(root, root / name)
    need(common.sha(path) == required_sha, 'Completed evidence differs: ' + name)
    return path


def capture_source(source, case, source_root):
    common = source.common
    directory = source_root / CASE_ID
    need(directory.is_dir() and directory.resolve(strict=True) == directory, 'Unexpected case directory')
    source.verify_approval(case, common.owned_file(source_root, source_root / 'approval.json')[0])
    proof = pinned_owned(common, source_root, 'submission_proof.json', PROOF_SHA)
    summary = pinned_owned(common, source_root, source.SUMMARY, SUMMARY_SHA)
    pinned_owned(common, directory, 'measurements.json', SUMMARY_SHA)
    evidence = source.execution_namespace()['evidence'](case, directory)
    wave, status, hashes = evidence
    report = common.read(summary)
    need(case == report['case'] and status['slurm_job_id'] == report['slurm_job_id'] == common.read(proof)['slurm_job_id'] == JOB_ID,
         'Wrong completed job or fixture')
    need(hashes['case.json'] == CASE_SHA and hashes['bench.scs'] == BENCH_SHA
         and hashes == report['execution_files_sha256'] and report['tran_sha256'] == RAW_SHA
         and report['manifest_sha256'] == SOURCE_MANIFEST_SHA
         and status['cpus_allocated'] == status['requested_threads'] == 1,
         'Case evidence does not bind to the completed result')
    live = common.raw_inventory(directory)
    need(common.matches_historical_inventory(status['raw_inventory'], live), 'Source raw inventory differs')
    traces = [item for item in live if item['path'] in ('raw/tranResponse.tran', source.base.review.RAW_NAME)]
    need(len(traces) == 1 and traces[0]['sha256'] == RAW_SHA and traces[0]['bytes'] == RAW_BYTES,
         'Wrong retained transient')
    return directory, wave, status, hashes, report, live, traces[0]['path']


def audit(source, case, source_root, output_root, approval):
    common = source.common
    approval_path, _ = common.owned_file(output_root, approval)
    approval_sha = common.sha(approval_path)
    need(common.read(approval_path) == approval_record(source_root, output_root, True),
         'Approval must bind this audit and its completed source')
    output = output_root / OUTPUT
    need(not output.exists() and not output.is_symlink(), 'Audit summary already exists')
    evidence = capture_source(source, case, source_root)
    directory, wave, status, hashes, original, live, relative_raw = evidence
    required = metrics.required_nodes()
    calls = 0

    def parse(path):
        nonlocal calls
        calls += 1
        need(calls == 1, 'Only one retained PSF parse is permitted')
        return source.base.review.parse_selected(path, required=required)

    data = source.base.review.safe_raw(directory, dict(status, raw_inventory=live),
                                       relative_raw.removeprefix('raw/'), parser=parse)
    need(calls == 1 and data.sha256 == RAW_SHA and data.sweep_names == ['time']
         and all(data.unit(name) == ('s' if name == 'time' else 'V') for name in required),
         'Wrong retained sweep or units')
    report = metrics.characterize(data.values, wave, source.score, EXPECTED_CODES)
    historical = [(r['conversion'], r['expected_code'], r['comparator_code']) for r in original['codes']]
    reproduced = [(r['conversion'], r['expected_code'], r['cmp_code']) for r in report['frames']]
    need(reproduced == historical and tuple(row[2] for row in reproduced) == OBSERVED_CODES,
         'Audit did not reproduce original raw-read codes')
    need(capture_source(source, case, source_root) == evidence and common.sha(approval_path) == approval_sha,
         'Source or approval changed during analysis')
    report.update(schema=SCHEMA, plan=PLAN_RECORD, audit_manifest_sha256=digest(MANIFEST),
                  audit_approval_sha256=approval_sha, source_execution_evidence_sha256=hashes,
                  source_submission_proof_sha256=PROOF_SHA, source_gate=original['gate'],
                  source_psf_parse_count=calls, original_read_codes_reproduced=True,
                  selected_trace_names=sorted(required), accepted_jobs=0, solvers=0)
    common.write_new(output, report)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('verify', 'approval-template', 'audit'))
    parser.add_argument('--source-root', type=Path)
    parser.add_argument('--root', type=Path)
    args = parser.parse_args()
    source, case = verify()
    if args.mode == 'verify':
        print(json.dumps(PLAN_RECORD, sort_keys=True))
        return
    need(os.name == 'posix' and args.source_root is not None and args.root is not None,
         'Use Olympus and supply both canonical run roots')
    source_root = source.common.checked_root(args.source_root)
    root = source.common.checked_root(args.root)
    runspace = (Path.home() / 'ecen720_28nm' / 'runs').resolve(strict=True)
    need(source_root == runspace / SOURCE_NAME and root.parent == runspace and root.name.startswith(OUT_PREFIX),
         'Use only the completed original source and a dedicated audit output root')
    approval = root / 'approval.json'
    if args.mode == 'approval-template':
        need(not any(root.iterdir()), 'Use a fresh audit output root')
        source.common.write_new(approval, approval_record(source_root, root, False))
    else:
        output = audit(source, case, source_root, root, approval)
        print(json.dumps(dict(summary=output.name, sha256=digest(output), solver_runs=0)))


if __name__ == '__main__':
    main()

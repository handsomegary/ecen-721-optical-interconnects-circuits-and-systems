"""Audit the 369 retired full-TT receipts by code, SAR decision and condition."""

import argparse
from collections import Counter, defaultdict
from functools import lru_cache
from hashlib import sha256
import importlib
import json
import os
from pathlib import Path
import re
import sys


HERE = Path(__file__).resolve().parent
HISTORY_PACKAGE = Path(os.environ.get('PAM4_SAR7_POOL_PACKAGE',
    HERE.parent / 'PAM4_SAR7_NEAR_POOL_TT_20261121')).resolve()
POOL_PACKAGE_SHA = '8438f1b787305933e8e3245883b34d664780cf77bf7e75330ee9624ec768eada'
POOL_SELECTION_SHA = '5283126d4ef3504667423728a13e358c1ae7c97077a759a172e185f442258db0'
REPORT_SHA = 'e39900e857d0697f88e5eae183e07c23f0bca3630c8a88b44d67d768e11c8274'
BASELINE_PORTABLE_SHA = '75889f32f0d3e5d07c29283de0be28a4fa896e3543c6ee0a7fe88a4cb0d38f9f'
POOL_RUN = 'pam4_sar7_near_pool_tt_20261121.KlVF2u'
REPORT_NAME = 'near_pool_final_report_20261121.json'
SCHEMA = 'pam4_sar7_transfer_receipt_audit_20261121'
EXPECTED = (64, 0, 127, 31, 96, 63, 65, 85, 42, 1, 126, 64)
BASELINE_VECTOR = [0, 0, 0, 0, -1, 1, -1, 1, 1, -1, 1, 0]
CONDITIONS = ('tier', 'drive_mask', 'bridge_trim_percent')
TIMINGS = ('front_shift_ps', 'msb_extra_setup_ps', 'b1_compare_delay_ps',
           'b0_compare_delay_ps', 'b1_assist_offset_ps')


def need(ok, message):
    if not ok:
        raise ValueError(message)


def file_bytes(path):
    path = Path(path).absolute()
    need(path.is_file() and path.resolve(strict=True) == path, 'Missing or redirected audit input: ' + path.name)
    return path.read_bytes()


def digest(data):
    return sha256(data).hexdigest()


def encode(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('ascii')


@lru_cache(maxsize=1)
def predecessor():
    manifest = file_bytes(HISTORY_PACKAGE/'SHA256SUMS.txt')
    need(digest(manifest) == POOL_PACKAGE_SHA, 'Unexpected original pool package manifest')
    for row in manifest.decode('ascii').splitlines():
        pin, name = row.split('  ', 1)
        need(Path(name).name == name and digest(file_bytes(HISTORY_PACKAGE/name)) == pin, 'Changed pool dependency')
    sys.path.insert(0, str(HISTORY_PACKAGE))
    try:
        pool = importlib.import_module('pool_campaign')
    finally:
        sys.path.pop(0)
    need(Path(pool.__file__).resolve().parent == HISTORY_PACKAGE
         and Path(pool.near_pool.__file__).resolve().parent == HISTORY_PACKAGE, 'Wrong imported pool package')
    pool.verify_files()
    return pool


def measure_codes(score):
    """Independently reconstruct signed word errors using the original seven raw decisions."""
    gate = score['gate']
    need(score['mode'] == 'full' and score['formal_full_tt_screen_applicable'] is True
         and gate['passed'] is False and gate['full_tt_pass'] is False
         and gate['failed_checks'] == ['wrong_code_limit']
         and gate['checks']['wrong_code_limit'] is False, 'Expected an original full wrong-count-only miss')
    counts = score['counts']
    need(counts['conversions'] == counts['available_comparator_codes'] == counts['available_registered_codes']
         == counts['comparator_registered_agreements'] == counts['valid_physical_read_windows']
         == counts['valid_common_mode_frames'] == 12
         and counts['expected_raw_trials'] == counts['resolved_raw_trials'] == 84, 'Incomplete prior physical counts')
    codes, errors, first_bits = [], [], []
    for i, (target, word, raw) in enumerate(zip(EXPECTED, score['codes'], score['raw_decisions'], strict=True)):
        bits = raw['bits_msb_to_lsb']
        need(word['conversion'] == raw['conversion'] == i and word['expected_code'] == target
             and len(bits) == 7 and all(type(bit) is int and bit in (0, 1) for bit in bits),
             'Changed expected stimulus, raw decision or conversion number')
        observed = sum(bit << (6 - k) for k, bit in enumerate(bits))
        error = observed - target
        need(word['comparator_code'] == word['registered_565_code'] == observed
             and word['comparator_registered_agreement'] is True
             and word['comparator_error'] == word['registered_error'] == error, 'Raw, cmp/reg or signed errors disagree')
        codes.append(observed)
        errors.append(error)
        first_bits.append((target ^ observed).bit_length() - 1 if error else None)
    need(counts['wrong_comparator_codes'] == sum(error != 0 for error in errors) == 7
         and counts['maximum_abs_comparator_code_error'] == max(abs(error) for error in errors) == 1,
         'Actual signed error count differs from completed historical report')
    return codes, errors, first_bits


def summarize(rows):
    """Group exact joint error vectors before comparing individual conversion histograms."""
    need(len({row['candidate_id'] for row in rows}) == len(rows) and any(row['candidate_id'] == 0 for row in rows),
         'Missing baseline or duplicate audit candidate')
    rows = sorted(rows, key=lambda row: row['candidate_id'])
    by_vector = defaultdict(list)
    for row in rows:
        by_vector[tuple(row['signed_errors'])].append(row)
    patterns = sorted(by_vector, key=lambda key: (-len(by_vector[key]), key))
    vector_id = {key: i for i, key in enumerate(patterns)}
    vectors = [dict(vector_id=i, count=len(by_vector[pattern]), signed_errors=list(pattern),
                    first_differing_bits=by_vector[pattern][0]['first_differing_bits'],
                    candidate_ids=[r['candidate_id'] for r in by_vector[pattern]]) for i, pattern in enumerate(patterns)]

    def grouped(names):
        result = defaultdict(Counter)
        for row in rows:
            key = tuple(row['variant'][name] for name in names)
            result[key][vector_id[tuple(row['signed_errors'])]] += 1
        return [dict(condition=dict(zip(names, key, strict=True)), candidate_count=sum(result[key].values()),
                     vector_counts=[dict(vector_id=i, count=n) for i, n in sorted(result[key].items())])
                for key in sorted(result)]

    by_code = []
    for i, target in enumerate(EXPECTED):
        observed = Counter(row['codes'][i] for row in rows)
        bits = Counter(row['first_differing_bits'][i] for row in rows if row['first_differing_bits'][i] is not None)
        by_code.append(dict(conversion=i, expected_code=target, correct_count=observed[target],
                            wrong_count=len(rows)-observed[target],
                            observed=[dict(code=code, count=n) for code, n in sorted(observed.items())],
                            first_differing_bits=[dict(bit=bit, count=n) for bit, n in sorted(bits.items(), reverse=True)]))
    witnesses = [[row['candidate_id'], row['full_receipt_sha256']] for row in rows]
    baseline = next(row for row in rows if row['candidate_id'] == 0)
    return dict(schema=SCHEMA, pool_report_sha256=REPORT_SHA, pool_selection_manifest_sha256=POOL_SELECTION_SHA,
                pool_package_manifest_sha256=POOL_PACKAGE_SHA, candidate_count=len(rows), expected_codes=list(EXPECTED),
                baseline=baseline, vector_histogram=vectors, condition_groups=grouped(CONDITIONS),
                timing_groups={name: grouped([name]) for name in TIMINGS}, by_conversion=by_code,
                receipt_set_sha256=digest(encode(witnesses)), receipt_pins=witnesses)


def verified_report(path):
    data = file_bytes(path)
    need(digest(data) == REPORT_SHA, 'Final pool report SHA differs')
    report = json.loads(data)
    need(report['winner'] is None and report['completed'] == len(report['results']) == 364
         and report['incomplete'] == report['unstarted'] == [], 'Unexpected terminal pool state')
    return report


def run_audit(output, report=None):
    pool = predecessor()
    old = pool.prior()
    campaign, _, _ = old.dependencies()
    directory = pool.second_home()/'ecen720_28nm'/'runs'/POOL_RUN
    pilot_root, pilot_approval = pool.pilot_context()
    approved = pool.verify_approval(directory, for_execution=False)
    output = Path(output).absolute()
    need(output.parent.is_dir() and output.parent.resolve(strict=True) == output.parent
         and not any(folder == output or folder in output.parents
                     for folder in (directory, pilot_root, HISTORY_PACKAGE, HERE)),
         'Write audit into a separate real staging or diagnostic root')
    report = verified_report(report or directory/REPORT_NAME)
    packet = pool.read(directory/'pool_submission.json')['packet']
    job = packet['jobs']['segment_0']
    need(packet['phase'] == 'COMPLETE' and job['state'] == 'ACCEPTED' and job['job_id'] == '769634'
         and job['dependency'] == 'afterok:769628' and job['array'] == '0-5%6'
         and packet['binding']['approval_sha256'] == pool.digest(directory/'approval.json')
         and approved['selection_manifest_sha256'] == POOL_SELECTION_SHA
         and approved['second_account_fingerprint'] == pilot_approval['second_account_fingerprint'],
         'Pool admission, account identity or exact transport differs')
    pilot = pool.pilot_state()
    need(pilot['state'] == 'all_failed' and report['pilot'] == pilot, 'Verified pilot reference or failure proofs differ')
    indices = approved['selected_ids']
    result_rows = report['results']
    need(indices == [r['candidate_id'] for r in result_rows] and len(set(indices)) == 364
         and set(indices).isdisjoint(pool.near_pool.PILOT_IDS), 'Historical report set/order differs from approval')
    by_id = {r['candidate_id']: r for r in result_rows}
    rows = []
    for group, folder, selected in (('pilot', pilot_root, pool.near_pool.PILOT_IDS), ('pool', directory, indices)):
        for index in selected:
            receipt = old.checked_phase(folder, 'full', index)
            phase = old.phase_dir(folder, 'full', index)
            pin = pool.digest(phase/old.RECEIPT)
            score = receipt['scoring']
            if group == 'pool':
                expected = dict(candidate_id=index, counts=score['counts'], failed_checks=score['gate']['failed_checks'],
                                full_tt_pass=old.full_pass(score), last_two=score['codes'][-2:], full_receipt_sha256=pin)
                need(expected == by_id[index], 'Full receipt differs from the frozen report')
            else:
                need(pin == pilot['failed_receipts'][str(index)], 'Pilot phase receipt SHA differs')
            spec = campaign.variants.variant_spec(index)
            need(old.read(phase/'case.json')['variant'] == spec, 'Case condition differs from the frozen registry')
            codes, errors, first_bits = measure_codes(score)
            rows.append(dict(candidate_id=index, cohort=group, full_receipt_sha256=pin,
                             portable_deck_sha256=receipt['portable_deck_sha256'], codes=codes, signed_errors=errors,
                             first_differing_bits=first_bits, variant={key: spec[key] for key in CONDITIONS + TIMINGS}))
    result = summarize(rows)
    result['second_account_fingerprint'] = approved['second_account_fingerprint']
    result['pilot_reference_sha256'] = pilot['reference_sha256']
    validate_summary(result)
    # The old campaign's exclusive, durable writer publishes the final JSON only after every witness is checked.
    if not output.exists():
        campaign.atomic_new(output, result)
    need(json.loads(file_bytes(output)) == result, 'Different audit already exists at destination')
    return result


def validate_summary(summary):
    base = summary['baseline']
    pins = summary['receipt_pins']
    need(summary['schema'] == SCHEMA and summary['candidate_count'] == len(pins) == 369
         and summary['pool_report_sha256'] == REPORT_SHA and summary['pool_selection_manifest_sha256'] == POOL_SELECTION_SHA
         and summary['pool_package_manifest_sha256'] == POOL_PACKAGE_SHA and summary['expected_codes'] == list(EXPECTED)
         and summary['receipt_set_sha256'] == digest(encode(pins)) and len({i for i, _ in pins}) == 369
         and all(type(i) is int and re.fullmatch('[0-9a-f]{64}', h) for i,h in pins), 'Unbound audit summary')
    need(base['candidate_id'] == 0 and base['cohort'] == 'pilot'
         and base['signed_errors'] == BASELINE_VECTOR
         and base['codes'] == [a+b for a,b in zip(EXPECTED, BASELINE_VECTOR, strict=True)]
         and base['full_receipt_sha256'] == dict(pins)[0] and base['portable_deck_sha256'] == BASELINE_PORTABLE_SHA,
         'Candidate zero differs from the measured reference')
    need(sum(row['count'] for row in summary['vector_histogram']) == 369
         and re.fullmatch('[0-9a-f]{64}', summary['second_account_fingerprint'])
         and re.fullmatch('[0-9a-f]{64}', summary['pilot_reference_sha256']), 'Incomplete audit')


def load_audit(path, expected_sha=None):
    """Consumers pass the audit file SHA bound in the new approval."""
    data = file_bytes(path)
    need(expected_sha is None or digest(data) == expected_sha, 'Audit file SHA differs from approval')
    result = json.loads(data)
    validate_summary(result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='cmd', required=True)
    run = commands.add_parser('run')
    run.add_argument('--output', type=Path, required=True)
    run.add_argument('--report', type=Path)
    check = commands.add_parser('verify')
    check.add_argument('--input', type=Path, required=True)
    check.add_argument('--sha256', required=True)
    args = parser.parse_args()
    if args.cmd == 'run':
        path = args.output
        summary = run_audit(path, args.report)
    else:
        path = args.input
        summary = load_audit(path, args.sha256)
    print(json.dumps(dict(candidate_count=summary['candidate_count'], vector_count=len(summary['vector_histogram']),
                          baseline=summary['baseline']['signed_errors'], audit_sha256=digest(file_bytes(path)))))


if __name__ == '__main__':
    main()

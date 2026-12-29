"""Read only the authenticated full-TT receipts and retained analog measurements."""

from hashlib import sha256
import json
from math import isfinite
from pathlib import Path


REPORT_SHA = 'd74e5a4e8b097863d354cff7946f692af65dd85e22f38c395cab02b81914ca53'
HISTORY_SHA = 'fc3aa3ab8a25f65e4a710c8d4a76194d45e5f48824acf2e092b5d5c19b36cdc9'
APPROVAL_SHA = '0b15e9d8a50955711b9aab3a5ce7042eda044b513751e1a01ef06e41bcee94c5'
ORIGINAL_SHA = '9d7a9b555a04012a16c3a101b154af3e5ac007744e326ee2a567dfa045ea274b'
TRANSFER_SCHEMA = 'sar7_transfer_diagnostic_tt_20261121'
TARGETS = (64, 0, 127, 31, 96, 63, 65, 85, 42, 1, 126, 64)
CASE_CODES = {
    0: (64, 0, 127, 31, 95, 64, 64, 86, 43, 0, 127, 64),
    5: (64, 0, 126, 30, 94, 64, 64, 86, 42, 0, 126, 64),
    6: (65, 1, 127, 31, 95, 65, 65, 87, 43, 1, 127, 65),
}
PHASES = ('pre', 'compare', 'plus5', 'read')
FIELDS = ('held_lsb', 'sense_output_in_adc_lsb', 'held_cm_V', 'sense_cm_V')
TIMING = ('measured_clk50_minus_compare_ps', 'first_saved_abs_xy_ge_20mV_since_compare_ps')


def need(condition, message):
    if not condition:
        raise ValueError(message)


def read_local_bytes(path):
    path = Path(path).resolve(strict=True)
    need(path.is_file(), 'Missing input: ' + path.name)
    return path.read_bytes()


def read_record(path, expected_sha=None):
    data = read_local_bytes(path)
    pin = sha256(data).hexdigest()
    need(expected_sha is None or pin == expected_sha, 'SHA-256 mismatch: ' + path.name)
    return json.loads(data), pin


def finite(value):
    need(type(value) in (float, int) and isfinite(value), 'Missing or nonfinite measurement')
    return value


def read_case(index, measurements, score, report_case):
    codes = CASE_CODES[index]
    errors = [code - target for code, target in zip(codes, TARGETS, strict=True)]
    failed = {'wrong_code_limit'}
    if index != 0:
        failed.add('maximum_abs_code_error_at_most_1')
    gate = score['gate']
    counts = score['counts']
    need(score['mode'] == 'full' and score['formal_full_tt_screen_applicable'] is True
         and gate['passed'] is False and gate['full_tt_pass'] is False
         and set(gate['failed_checks']) == set(report_case['failed_checks']) == failed
         and score['codes'] == report_case['codes'] and counts == report_case['counts']
         and errors == report_case['signed_errors'], 'Formal gates or codes differ')
    for key in ('conversions', 'available_comparator_codes', 'available_registered_codes',
                'comparator_registered_agreements', 'valid_physical_read_windows', 'valid_common_mode_frames'):
        need(counts[key] == 12, 'Incomplete formal frames: ' + key)
    need(counts['expected_raw_trials'] == counts['resolved_raw_trials'] == 84
         and counts['wrong_comparator_codes'] == sum(e != 0 for e in errors)
         and counts['maximum_abs_comparator_code_error'] == max(map(abs, errors)), 'Formal counts differ')
    need(measurements['schema'] == 'sar7_transfer_probe_v1' and measurements['lsb_V'] == .1 / 128,
         'Unknown probe or ADC units')
    result = []
    for i, (target, code, word, raw, frame) in enumerate(zip(
            TARGETS, codes, score['codes'], score['raw_decisions'], measurements['frames'], strict=True)):
        need(word['conversion'] == raw['conversion'] == frame['conversion'] == i
             and word['expected_code'] == frame['target_code'] == target
             and word['comparator_code'] == word['registered_565_code'] == frame['comparator_code']
             == frame['registered_565_code'] == code and word['comparator_registered_agreement'] is True
             and word['comparator_error'] == word['registered_error'] == errors[i], 'Conversion differs')
        for bit, decision, trial in zip(range(6, -1, -1), raw['bits_msb_to_lsb'], frame['trials'], strict=True):
            prefix = (code >> (bit + 1)) << (bit + 1)
            need(trial['bit'] == bit and type(decision) is int and type(trial['decision']) is int
                 and trial['decision'] == decision == ((code >> bit) & 1)
                 and trial['target_bit'] == ((target >> bit) & 1) and trial['actual_prefix_code'] == prefix
                 and trial['prefix_matches_target'] is (prefix == ((target >> (bit + 1)) << (bit + 1))),
                 'Trial, raw bit, or prefix differs')
        b0 = frame['trials'][-1]
        row = dict(conversion=i, target=target, base_code=code, decision=b0['decision'],
                   actual_prefix_code=b0['actual_prefix_code'], sampled_held_mV=finite(frame['sampled_held_mV']),
                   held_minus_target_lsb=finite(frame['held_minus_target_lsb']),
                   compare_to_read_ps=finite(b0['compare_to_read_ps']),
                   phases={phase: {k: finite(b0['phases'][phase][k]) for k in FIELDS} for phase in PHASES})
        for key in TIMING:
            value = b0[key]
            row[key] = None if value is None else finite(value)
        result.append(row)
    return result


def load_evidence(root: Path, report: Path):
    """Return sanitized twelve-row observations for baseline and both b0 load sides, plus hashes."""
    report_data, report_sha = read_record(report, REPORT_SHA)
    entries = report_data['cases']
    need(report_data['schema'] == TRANSFER_SCHEMA and report_data['winner'] is None
         and report_data['control_mismatch'] is None and report_data['history_audit_sha256'] == HISTORY_SHA
         and report_data['prior_vector_groups'] == 1 and [c['case_index'] for c in entries] == list(range(7))
         and all(c['state'] == 'measured' and c['full_tt_pass'] is False for c in entries),
         'Unexpected transfer report or winner')
    control, control_pin = read_record(root / 'CONTROL.json')
    need(control['matched'] is True and control['original_sha256'] == ORIGINAL_SHA
         and control['approval_sha256'] == APPROVAL_SHA and control['replay_sha256'] == entries[0]['full_sha256'],
         'Control replay provenance differs')
    pins = dict(report_sha256=report_sha, history_audit_sha256=HISTORY_SHA, control_sha256=control_pin,
                approval_sha256=APPROVAL_SHA, measurements_sha256={}, full_sha256={})
    cases = {}
    for index in CASE_CODES:
        case = entries[index]
        directory = root / f'case-{index}'
        receipt, full = read_record(directory / 'phase_receipt.json', case['full_sha256'])
        measurements, measured = read_record(directory / 'measurements.json', case['measurements_sha256'])
        need(receipt['schema'] == TRANSFER_SCHEMA and receipt['case_index'] == index
             and receipt['approval_sha256'] == APPROVAL_SHA and receipt['measurements_sha256'] == measured
             and receipt['slurm_job_id'] == case['job_id']
             and receipt['scoring']['evaluation_authority'] == TRANSFER_SCHEMA, 'Phase provenance differs')
        cases[index] = read_case(index, measurements, receipt['scoring'], case)
        pins['full_sha256'][str(index)] = full
        pins['measurements_sha256'][str(index)] = measured
    return cases, pins

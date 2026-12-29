"""Pure SAR7 local/full TT scoring and candidate-bound local interlock.

The caller supplies the existing project score module and one parsed waveform.
It separately verifies byte-exact run evidence and the local receipt file. No
execution, filesystem access, parent-global mutation, or threshold fitting is
performed here.
"""

import re


SCHEMA = 'pam4_sar7_campaign_scoring_v1'
PS = 1e-12
EXPECTED_CODES = (64, 0, 127, 31, 96, 63, 65, 85, 42, 1, 126, 64)
COMMON_CHECKS = (
    'all_original_raw_bits_resolved', 'all_comparator_registered_codes_agree',
    'maximum_abs_code_error_at_most_1', 'wrong_code_limit',
    'all_original_physical_read_windows_valid',
    'all_active_and_readout_common_modes_within_10mV',
)
LOCAL_CHECKS = COMMON_CHECKS + ('conversion8_exact42_with_unmodified_ideal_prefix',
                               'all_local_bit1_raw_resets_valid')


def required_nodes():
    names = {'time', 'srcp', 'srcn', 'mp', 'mn', 'lp', 'ln', 'conv', 'reset', 'track'}
    for bit in range(7):
        names.update((f'clk{bit}', f'q{bit}p', f'q{bit}n', f'bit{bit}', f'bit{bit}b'))
    return frozenset(names)


def _need(condition, message):
    if not condition:
        raise ValueError(message)


def _sha(value):
    return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value) is not None


def validate_local_interlock(receipt, *, candidate_id, local_portable_sha256):
    """Validate a bound, successful local result before full stage/submission.

    This checks receipt contents and internal scoring consistency. The wrapper
    must also verify the receipt's immutable file/job/manifest/RAW provenance;
    a JSON object alone is not proof that a simulation happened.
    """
    _need(type(candidate_id) is int and candidate_id >= 0 and _sha(local_portable_sha256),
          'Invalid current candidate/local build binding')
    keys = {'candidate_id', 'portable_deck_sha256', 'phase', 'scoring',
            'build_manifest_sha256', 'tran_sha256'}
    _need(type(receipt) is dict and set(receipt) == keys, 'Missing or unexpected local receipt fields')
    _need(type(receipt['candidate_id']) is int and receipt['candidate_id'] == candidate_id
          and receipt['portable_deck_sha256'] == local_portable_sha256 and receipt['phase'] == 'local',
          'Local receipt is for a different candidate, build, or phase')
    _need(_sha(receipt['build_manifest_sha256']) and _sha(receipt['tran_sha256']),
          'Local receipt lacks manifest/RAW hashes')
    result = receipt['scoring']
    _need(type(result) is dict and result.get('schema') == SCHEMA and result.get('mode') == 'local',
          'Wrong local scoring schema or phase')
    gate, counts = result.get('gate', {}), result.get('counts', {})
    _need(gate.get('passed') is True and gate.get('local_fixture_pass') is True
          and gate.get('full_tt_pass') is None and gate.get('failed_checks') == [],
          'Full case requires an explicitly passed local gate')
    checks = gate.get('checks', {})
    _need(type(checks) is dict and set(checks) == set(LOCAL_CHECKS)
          and all(value is True for value in checks.values()), 'A local check is missing or failed')
    expected_counts = dict(conversions=10, expected_raw_trials=70, resolved_raw_trials=70,
        available_comparator_codes=10, available_registered_codes=10,
        comparator_registered_agreements=10, valid_physical_read_windows=10,
        valid_common_mode_frames=10, valid_local_raw_resets=10)
    _need(all(type(counts.get(key)) is int and counts[key] == value for key, value in expected_counts.items()),
          'Local passing counts are inconsistent')
    codes, decisions = result.get('codes'), result.get('raw_decisions')
    _need(type(codes) is list and type(decisions) is list and len(codes) == len(decisions) == 10,
          'Local receipt lacks all ten measured code/prefix records')
    errors = []
    for index, (row, raw) in enumerate(zip(codes, decisions, strict=True)):
        _need(type(row) is dict and type(raw) is dict and row.get('conversion') == raw.get('conversion') == index
              and row.get('expected_code') == EXPECTED_CODES[index], 'Changed local code history')
        bits = raw.get('bits_msb_to_lsb')
        _need(type(bits) is list and len(bits) == 7 and all(type(bit) is int and bit in (0, 1) for bit in bits),
              'An original local raw decision is unresolved')
        code = sum(bit << (6 - i) for i, bit in enumerate(bits))
        _need(type(row.get('comparator_code')) is int and type(row.get('registered_565_code')) is int
              and row['comparator_code'] == row['registered_565_code'] == code,
              'Local raw/comparator/register records disagree')
        errors.append(abs(code - EXPECTED_CODES[index]))
    _need(max(errors) <= 1 and sum(error != 0 for error in errors) <= 5
          and codes[8]['comparator_code'] == 42
          and decisions[8]['bits_msb_to_lsb'][:5] == [0, 1, 0, 1, 0],
          'Local code/error/prefix gate was not met')
    _need(counts.get('wrong_comparator_codes') == sum(error != 0 for error in errors)
          and counts.get('maximum_abs_comparator_code_error') == max(errors),
          'Local aggregate errors disagree with measured words')
    return True


def characterize(values, wave, score, *, mode, local_pass_receipt=None):
    """Return a small structured result with unchanged original rail criteria.

    ``mode`` is local(first10) or full(original12). A full protocol must carry
    campaign_binding={candidate_id,local_portable_deck_sha256} from the freshly
    built current candidate. The same interlock must run before full submission.
    """
    _need(mode in ('local', 'full'), 'Unknown scoring phase')
    if mode == 'full':
        binding = wave.get('campaign_binding')
        _need(type(binding) is dict and set(binding) == {'candidate_id', 'local_portable_deck_sha256'},
              'Full protocol lacks current candidate/local build binding')
        validate_local_interlock(local_pass_receipt, candidate_id=binding['candidate_id'],
                                 local_portable_sha256=binding['local_portable_deck_sha256'])
    else:
        _need(local_pass_receipt is None, 'Do not recycle a local receipt as local waveform evidence')
    n = 10 if mode == 'local' else 12
    conversions = wave['conversions']
    _need(len(conversions) == n and [row['index'] for row in conversions] == list(range(n))
          and tuple(row['expected_code'] for row in conversions) == EXPECTED_CODES[:n],
          'Changed original conversion/stimulus history')
    _need(wave['input_pair'] == ['srcp', 'srcn'] and wave['dac_pair'] == ['mp', 'mn']
          and wave.get('low_pair') == ['lp', 'ln'], 'Changed physical input/held bank pairs')
    time = score.validate_trace_arrays(values, required_nodes(), wave['stop_s'], wave['strobe_s'])
    measured = score.measure(values, wave)
    rows = measured['conversions']
    _need(len(rows) == measured['tested_conversions'] == n
          and all(len(row['trial_results']) == 7 for row in rows), 'Missing original raw decision records')
    vdd = wave['vdd_V']
    lo, hi = .2 * vdd, .8 * vdd

    def at(node, instant):
        _need(time[0] <= instant <= time[-1], 'Original scoring instant outside saved trace')
        return score.interpolate(time, values[node], instant)

    codes, raw, windows, common_modes, resets = [], [], [], [], []
    for conversion, row in zip(conversions, rows, strict=True):
        index, expected = conversion['index'], conversion['expected_code']
        trials = {trial['bit']: trial for trial in conversion['trials']}
        origin = index * wave['period_s']
        _need(abs((conversion['end_s'] - origin) / PS - 565.) < 1e-6
              and abs((trials[0]['read_s'] - origin) / PS - 552.) < 1e-6
              and abs((trials[1]['read_s'] - origin) / PS - 497.5) < 1e-6,
              'Changed original raw or565ps read deadline')
        cmp_code, reg_code = row['observed_comparator_code'], row['observed_registered_code']
        codes.append(dict(conversion=index, expected_code=expected, comparator_code=cmp_code,
            registered_565_code=reg_code, comparator_registered_agreement=cmp_code is not None and cmp_code == reg_code,
            comparator_error=None if cmp_code is None else cmp_code - expected,
            registered_error=None if reg_code is None else reg_code - expected))
        by_bit = {trial['bit']: trial['decision'] for trial in row['trial_results']}
        raw.append(dict(conversion=index, bits_msb_to_lsb=[by_bit[bit] for bit in range(6, -1, -1)]))
        final = conversion['end_s']
        clocks = [at(f'clk{bit}', final) for bit in range(7)]
        window = at('reset', final) <= lo and at('track', final) <= lo and min(clocks) >= hi
        windows.append(dict(conversion=index, reset_V=at('reset', final), track_V=at('track', final),
            conv_V=at('conv', final), minimum_original_clock_V=min(clocks), valid=window))
        sample_cm = row['sample_dac_common_mode_V']
        _, active_cm = score.differential(time, values, wave['dac_pair'], trials[0]['read_s'])
        _, final_cm = score.differential(time, values, wave['dac_pair'], final)
        common_modes.append(dict(conversion=index, active_last_read_change_mV=1000 * (active_cm - sample_cm),
            readout_565_change_mV=1000 * (final_cm - sample_cm),
            valid=abs(active_cm - sample_cm) <= .010 and abs(final_cm - sample_cm) <= .010))
        if mode == 'local':
            instant = trials[1]['pre_s']
            pair = [at('q1p', instant), at('q1n', instant)]
            resets.append(dict(conversion=index, at_s=instant, raw_pair_V=pair,
                original_clock_V=at('clk1', instant), valid=max(pair) <= lo and at('clk1', instant) <= lo))
    resolved = sum(bit is not None for row in raw for bit in row['bits_msb_to_lsb'])
    available = [row for row in codes if row['comparator_code'] is not None]
    errors = [abs(row['comparator_error']) for row in available]
    wrong = sum(error != 0 for error in errors)
    checks = dict(all_original_raw_bits_resolved=resolved == n * 7,
        all_comparator_registered_codes_agree=all(row['comparator_registered_agreement'] for row in codes),
        maximum_abs_code_error_at_most_1=len(available) == n and max(errors, default=2) <= 1,
        wrong_code_limit=len(available) == n and wrong <= (5 if mode == 'local' else 6),
        all_original_physical_read_windows_valid=all(row['valid'] for row in windows),
        all_active_and_readout_common_modes_within_10mV=all(row['valid'] for row in common_modes))
    if mode == 'local':
        checks.update(conversion8_exact42_with_unmodified_ideal_prefix=(codes[8]['comparator_code'] ==
            codes[8]['registered_565_code'] == 42 and raw[8]['bits_msb_to_lsb'][:5] == [0, 1, 0, 1, 0]),
            all_local_bit1_raw_resets_valid=all(row['valid'] for row in resets))
    passed = all(checks.values())
    return dict(schema=SCHEMA, mode=mode, decision_rail_levels_V=[lo, hi],
        counts=dict(conversions=n, expected_raw_trials=n * 7, resolved_raw_trials=resolved,
            available_comparator_codes=len(available), available_registered_codes=sum(
                row['registered_565_code'] is not None for row in codes),
            comparator_registered_agreements=sum(row['comparator_registered_agreement'] for row in codes),
            wrong_comparator_codes=wrong, maximum_abs_comparator_code_error=max(errors) if errors else None,
            valid_physical_read_windows=sum(row['valid'] for row in windows),
            valid_common_mode_frames=sum(row['valid'] for row in common_modes),
            valid_local_raw_resets=sum(row['valid'] for row in resets) if mode == 'local' else None),
        codes=codes, raw_decisions=raw, common_mode_records=common_modes,
        physical_read_windows=windows, local_reset_records=resets,
        formal_full_tt_screen_applicable=mode == 'full', local_interlock_verified=mode == 'full',
        gate=dict(passed=passed, local_fixture_pass=passed if mode == 'local' else None,
            full_tt_pass=passed if mode == 'full' else None, checks=checks,
            failed_checks=[name for name, valid in checks.items() if not valid]),
        limitations=['Local10-code70-bit success is not a complete12-code84-bit TT pass.',
            'Raw20/80 rails at original deadlines are authoritative; internal or late rails cannot rescue unresolved bits.',
            'Sample error and earlier-prefix errors are not independently relaxed or calibrated by this scorer.',
            'The caller must prove immutable run/job/build/RAW provenance in addition to this pure scoring/interlock.',
            'A deterministic TT short screen does not establish PVT, mismatch yield, DNL/INL, or BER.'])

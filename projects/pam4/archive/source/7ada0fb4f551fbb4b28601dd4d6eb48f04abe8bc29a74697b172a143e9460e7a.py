"""Pure ten-frame scoring for a matched bit1 raw-output drive experiment.

The single PSF parse, units, immutable evidence and package binding belong to
the caller. Historical score.measure determines every original raw deadline.
Internal/decode/reference evidence is diagnostic and cannot rescue raw rails.
"""

from bisect import bisect_left, bisect_right


SCHEMA = 'pam4_sar7_b1_rawdrive_metrics_v1'
PS = 1e-12
EXPECTED_CODES = (64, 0, 127, 31, 96, 63, 65, 85, 42, 1)
BASELINE_REGISTERED = (64, 0, 127, 31, 95, 64, 64, 86, 43, 0)
BASELINE_SUMMARY_SHA256 = '7b93590f85c18b85b1cca6dae343d5e550d7b582d3922ee01a3fdb57a1eea851'
BASELINE_READ = {
    0: dict(xy_pair_V=[.8916130551305225, .02622262937546127],
            raw_pair_V=[.0121901985503855, .8843493038364301]),
    2: dict(xy_pair_V=[.02511441126330751, .8920138505045639],
            raw_pair_V=[.8853327291695203, .011623790095221511]),
    7: dict(xy_pair_V=[.07195494882311455, .8684075539510405],
            raw_pair_V=[.8375467054908469, .042782733850697204]),
    8: dict(xy_pair_V=[.15903461827555038, .7785018000161384],
            raw_pair_V=[.7018720857234847, .11962456080386938]),
    9: dict(xy_pair_V=[.8910632006169791, .02765791932383619],
            raw_pair_V=[.01308639194653959, .88319531881736]),
}


def required_nodes():
    names = {'time', 'srcp', 'srcn', 'mp', 'mn', 'lp', 'ln', 'conv', 'reset', 'track',
             'sensep', 'sensen', 'XCMP1.x', 'XCMP1.y', 'qmid1p', 'qmid1n',
             'qdecode1p', 'qdecode1n', 'c1o', 'cb1o', 'c1z', 'cb1z', 'b1p', 'b1n', 'rhi', 'rlo'}
    for bit in range(7):
        names.update((f'clk{bit}', f'q{bit}p', f'q{bit}n', f'bit{bit}', f'bit{bit}b'))
    return frozenset(names)


def _need(condition, message):
    if not condition:
        raise ValueError(message)


def _grid(time, start, end):
    _need(time[0] <= start <= end <= time[-1], 'Raw-drive measurement outside stored trace')
    return [start, *time[bisect_right(time, start):bisect_left(time, end)], end] if start < end else [start]


def _runs(rows, key):
    result = []
    for row in rows:
        if not result or result[-1]['state'] != row[key]:
            result.append(dict(state=row[key], start_s=row['at_s'], end_s=row['at_s'], samples=1))
        else:
            result[-1]['end_s'] = row['at_s']
            result[-1]['samples'] += 1
    return result


def _trailing(rows, key, wanted):
    if wanted is None or not rows or rows[-1][key] != wanted:
        return dict(confirmed=False, first_passing_knot_s=None, previous_failing_knot_s=None)
    i = len(rows) - 1
    while i and rows[i - 1][key] == wanted:
        i -= 1
    return dict(confirmed=True, first_passing_knot_s=rows[i]['at_s'],
                previous_failing_knot_s=rows[i - 1]['at_s'] if i else None)


def characterize(values, wave, score):
    required = required_nodes()
    _need(required <= values.keys(), 'Missing matched raw-drive selected traces')
    conversions = wave['conversions']
    _need(len(conversions) == 10 and [c['index'] for c in conversions] == list(range(10)),
          'Expected original first ten conversion histories')
    _need(tuple(c['expected_code'] for c in conversions) == EXPECTED_CODES, 'Changed ten-code stimulus history')
    _need(wave['dac_pair'] == ['mp', 'mn'] and wave['input_pair'] == ['srcp', 'srcn']
          and wave.get('low_pair') == ['lp', 'ln'], 'Changed physical ADC input/held pairs')
    time = score.validate_trace_arrays(values, required, wave['stop_s'], wave['strobe_s'])
    original = score.measure(values, wave)
    measured = original['conversions']
    _need(len(measured) == original['tested_conversions'] == 10
          and all(len(row['trial_results']) == 7 for row in measured), 'Missing original seventy raw scores')
    vdd, lsb = wave['vdd_V'], wave['lsb_V']
    lo, hi = .2 * vdd, .8 * vdd

    def at(node, instant):
        _need(time[0] <= instant <= time[-1], 'Raw-drive sample outside stored trace')
        return score.interpolate(time, values[node], instant)

    def pair(nodes, instant):
        return [at(node, instant) for node in nodes]

    def classify(nodes, instant, reverse=False):
        voltage = pair(nodes, instant)
        return score.classify(*(reversed(voltage) if reverse else voltage), vdd)

    def command(gates):
        co, cbo, cz, cbz = gates
        o_on, z_on = co >= hi and cbo <= lo, cz >= hi and cbz <= lo
        o_off, z_off = co <= lo and cbo >= hi, cz <= lo and cbz >= hi
        if o_on and z_on:
            return 'both'
        if o_on and z_off:
            return 'O'
        if z_on and o_off:
            return 'Z'
        if o_off and z_off:
            return 'neither'
        return 'transition'

    def observe(instant):
        held, held_cm = score.differential(time, values, wave['dac_pair'], instant)
        sense, sense_cm = score.differential(time, values, ('sensep', 'sensen'), instant)
        gates = pair(('c1o', 'cb1o', 'c1z', 'cb1z'), instant)
        return dict(at_s=instant, held_diff_lsb=held / lsb, held_common_mode_V=held_cm,
            sense_pair_V=pair(('sensep', 'sensen'), instant), sense_diff_lsb=sense / lsb,
            sense_common_mode_V=sense_cm, xy_pair_V=pair(('XCMP1.x', 'XCMP1.y'), instant),
            xy_class_in_raw_polarity=classify(('XCMP1.x', 'XCMP1.y'), instant, reverse=True),
            raw_pair_V=pair(('q1p', 'q1n'), instant), raw_class=classify(('q1p', 'q1n'), instant),
            mid_pair_V=pair(('qmid1p', 'qmid1n'), instant),
            mid_class_in_raw_polarity=classify(('qmid1p', 'qmid1n'), instant, reverse=True),
            decode_pair_V=pair(('qdecode1p', 'qdecode1n'), instant),
            decode_class=classify(('qdecode1p', 'qdecode1n'), instant),
            reference_gates_V=gates, reference_command=command(gates),
            physical_bottom_pair_V=pair(('b1p', 'b1n'), instant),
            live_reference_pair_V=pair(('rhi', 'rlo'), instant))

    codes, details, resets, windows, cm_rows = [], [], [], [], []
    for conversion, row in zip(conversions, measured, strict=True):
        index, expected = conversion['index'], conversion['expected_code']
        trials = {trial['bit']: trial for trial in conversion['trials']}
        scored = {trial['bit']: trial for trial in row['trial_results']}
        current, following = trials[1], trials[0]
        compare, read, release = (current[k] for k in ('compare_s', 'read_s', 'trial_release_s'))
        origin = index * wave['period_s']
        _need(all(abs((actual - origin) / PS - nominal) < 1e-6 for actual, nominal in
            ((compare, 453.5), (read, 497.5), (release, 499.5), (following['compare_s'], 504.),
             (following['read_s'], 552.), (conversion['end_s'], 565.))), 'Changed original local read/timing contract')
        reset_at = current['pre_s']
        reset = observe(reset_at)
        reset_checks = dict(raw_positive_low=reset['raw_pair_V'][0] <= lo,
            raw_negative_low=reset['raw_pair_V'][1] <= lo, original_clock_inactive=at('clk1', reset_at) <= lo)
        resets.append(dict(conversion=index, at_s=reset_at, raw_pair_V=reset['raw_pair_V'],
            xy_pair_V=reset['xy_pair_V'], original_clock_V=at('clk1', reset_at),
            checks=reset_checks, valid=all(reset_checks.values())))
        prefix = [dict(bit=bit, decision=scored[bit]['decision'], expected_bit=(expected >> bit) & 1)
                  for bit in (6, 5, 4, 3, 2)]
        prefix_ideal = all(item['decision'] is not None and item['decision'] == item['expected_bit'] for item in prefix)
        phases = [('precompare', current['pre_s']), ('compare', compare),
                  ('compare_plus_15ps', compare + 15 * PS), ('compare_plus_30ps', compare + 30 * PS),
                  ('original_read', read), ('release', release), ('bit0_compare', following['compare_s']),
                  ('bit0_read', following['read_s'])]
        phase_records = {label: observe(instant) for label, instant in phases}
        samples = [observe(instant) for instant in _grid(time, compare, read)]
        # Measure the continuous final stored rail run, not a transient first hit.
        wanted = scored[1]['decision']
        xy_trailing = _trailing(samples, 'xy_class_in_raw_polarity', wanted)
        xy_ideal_trailing = _trailing(samples, 'xy_class_in_raw_polarity',
                                      (expected >> 1) & 1 if prefix_ideal else None)
        raw_trailing = _trailing(samples, 'raw_class', wanted)
        postrelease = [observe(instant) for instant in _grid(time, release, following['read_s'])]
        wanted_command = 'O' if wanted == 1 else 'Z' if wanted == 0 else None
        before_next = [observe(instant) for instant in _grid(time, release, following['compare_s'])]
        command_trailing = _trailing(before_next, 'reference_command', wanted_command)
        at_next = phase_records['bit0_compare']
        target = list(reversed(at_next['live_reference_pair_V'])) if wanted == 1 else \
                 at_next['live_reference_pair_V'] if wanted == 0 else None
        ranges = {node: [min(at(node, instant) for instant in _grid(time, compare, release)),
                         max(at(node, instant) for instant in _grid(time, compare, release))]
                  for node in ('XCMP1.x', 'XCMP1.y', 'q1p', 'q1n')}
        details.append(dict(conversion=index, expected_bit=(expected >> 1) & 1,
            prefix_before_bit1=prefix, prefix_is_ideal=prefix_ideal, phases=phase_records,
            raw_original_read_decision=wanted, xy_final_run_matching_raw=xy_trailing,
            xy_final_run_matching_ideal_when_prefix_valid=xy_ideal_trailing,
            raw_final_run_at_original_read=raw_trailing,
            raw_stable_delay_ps=None if scored[1]['stable_rail_delay_s'] is None else scored[1]['stable_rail_delay_s'] / PS,
            xy_stable_matching_raw_delay_ps=None if not xy_trailing['confirmed'] else
                (xy_trailing['first_passing_knot_s'] - compare) / PS,
            xy_stable_ideal_delay_ps=None if not xy_ideal_trailing['confirmed'] else
                (xy_ideal_trailing['first_passing_knot_s'] - compare) / PS,
            voltage_range_compare_through_release_V=ranges,
            input_polarity_runs=_runs([dict(at_s=item['at_s'], polarity=1 if item['sense_diff_lsb'] > 0
                else -1 if item['sense_diff_lsb'] < 0 else 0) for item in samples], 'polarity'),
            reference_path=dict(wanted_from_original_raw=wanted_command,
                postrelease_command_runs=_runs(postrelease, 'reference_command'),
                trailing_command_before_bit0_compare=command_trailing,
                command_margin_before_bit0_compare_ps=None if not command_trailing['confirmed'] else
                    (following['compare_s'] - command_trailing['first_passing_knot_s']) / PS,
                bit0_compare_target_bottom_pair_V=target,
                bit0_compare_bottom_errors_V=None if target is None else
                    [value - required for value, required in zip(at_next['physical_bottom_pair_V'], target)])))

        cmp_code, reg_code = row['observed_comparator_code'], row['observed_registered_code']
        codes.append(dict(conversion=index, expected_code=expected, comparator_code=cmp_code,
            registered_565_code=reg_code, comparator_registered_agreement=cmp_code is not None and cmp_code == reg_code,
            comparator_error=None if cmp_code is None else cmp_code - expected,
            registered_error=None if reg_code is None else reg_code - expected,
            baseline_case21_registered_code=BASELINE_REGISTERED[index]))
        final = conversion['end_s']
        clock_values = [at(f'clk{bit}', final) for bit in range(7)]
        valid_window = at('reset', final) <= lo and at('track', final) <= lo and min(clock_values) >= hi
        windows.append(dict(conversion=index, at_s=final, reset_V=at('reset', final), track_V=at('track', final),
            conv_V=at('conv', final), original_clocks_V=clock_values, valid=valid_window))
        sample_cm = row['sample_dac_common_mode_V']
        _, active_cm = score.differential(time, values, wave['dac_pair'], following['read_s'])
        _, final_cm = score.differential(time, values, wave['dac_pair'], final)
        cm_rows.append(dict(conversion=index, sample_held_common_mode_V=sample_cm,
            active_last_read_change_mV=1000 * (active_cm - sample_cm),
            readout_565_change_mV=1000 * (final_cm - sample_cm),
            valid=abs(active_cm - sample_cm) <= .010 and abs(final_cm - sample_cm) <= .010))

    raw_count = sum(trial['decision'] is not None for row in measured for trial in row['trial_results'])
    available = [row for row in codes if row['comparator_code'] is not None]
    errors = [abs(row['comparator_error']) for row in available]
    wrong = sum(row['comparator_error'] != 0 for row in available)
    checks = dict(all_70_original_raw_bits_resolved=raw_count == 70,
        all_10_comparator_registered_codes_agree=all(row['comparator_registered_agreement'] for row in codes),
        maximum_abs_code_error_at_most_1=len(available) == 10 and max(errors, default=2) <= 1,
        wrong_codes_at_most_5=len(available) == 10 and wrong <= 5,
        conversion8_exact42_and_unmodified_ideal_prefix=(codes[8]['comparator_code'] == codes[8]['registered_565_code'] == 42
            and [item['decision'] for item in details[8]['prefix_before_bit1']] == [0, 1, 0, 1, 0]),
        all_10_original_raw_reset_samples_valid=all(row['valid'] for row in resets),
        all_10_original_physical_read_windows_valid=all(row['valid'] for row in windows),
        all_10_active_and_readout_common_modes_within_10mV=all(row['valid'] for row in cm_rows))
    controls = []
    for index in (0, 2, 7, 8, 9):
        baseline = BASELINE_READ[index]
        controls.append(dict(conversion=index, candidate=details[index], code=codes[index],
            baseline_case21_at_original_read=dict(xy_pair_V=list(baseline['xy_pair_V']), raw_pair_V=list(baseline['raw_pair_V']),
                xy_class_in_raw_polarity=score.classify(*reversed(baseline['xy_pair_V']), vdd),
                raw_class=score.classify(*baseline['raw_pair_V'], vdd)),
            baseline_continuous_wave_peak_V=None))
    return dict(schema=SCHEMA, stage='local_ten_frame_matched_bit1_raw_drive',
        formal_adc_screen_applicable=False, adc_screen_pass=None,
        decision_rail_levels_V=[lo, hi], original_bit1_compare_ps=453.5, original_bit1_read_ps=497.5,
        original_bit0_compare_ps=504., original_bit0_read_ps=552., original_registered_readout_ps=565.,
        counts=dict(conversions=10, expected_raw_trials=70, resolved_raw_trials=raw_count,
            available_comparator_codes=len(available), comparator_registered_agreements=sum(
                row['comparator_registered_agreement'] for row in codes), wrong_comparator_codes=wrong,
            maximum_abs_comparator_code_error=max(errors) if errors else None,
            valid_raw_reset_samples=sum(row['valid'] for row in resets)),
        core_adc_measurement=original, codes=codes, bit1_diagnostics=details, controls=controls,
        reset_records=resets, physical_read_windows=windows, common_mode_records=cm_rows,
        baseline_case21_summary_sha256=BASELINE_SUMMARY_SHA256,
        gate=dict(local_fixture_pass=all(checks.values()), checks=checks,
            failed_checks=[name for name, passed in checks.items() if not passed]),
        limitations=[
            'This is a ten-history local screen; the full12-code84-bit case must independently pass unchanged original gates.',
            'Raw20/80 rails at the original497.5ps read remain authoritative; internal or late rails cannot rescue a failure.',
            'Bit1 output drive also changes internal x/y capacitive loading; the experiment does not assume a guaranteed speed improvement.',
            'Reference gate commands, sampled bottom proximity and input sign history are separate diagnostics, not independent ADC pass claims.',
            'Baseline read values are exact retained summary snapshots; baseline continuous-wave peaks are unavailable after raw retirement and are not fabricated.',
            'Voltage extrema and final rail runs include stored knots and exact interpolated endpoints; faster-than-strobe excursions can remain unobserved.',
            'A first passing final-run knot is conservative sampled evidence; a run beginning at the observation boundary is left-censored.',
            'This deterministic TT experiment does not establish noise, offset distribution, PVT, or mismatch yield.'
        ])

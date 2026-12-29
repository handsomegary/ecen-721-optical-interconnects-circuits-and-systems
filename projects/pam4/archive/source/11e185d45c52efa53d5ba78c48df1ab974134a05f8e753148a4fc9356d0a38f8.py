"""Pure local scoring of the case21-based bit1 double-tail comparator.

The caller owns provenance, units and the single selected-PSF parse.  Original
SAR read instants and the historical 20/80 rail scorer remain authoritative.
This ten-frame local experiment is not the complete twelve-code ADC screen.
"""

from bisect import bisect_left, bisect_right
import math


SCHEMA = 'pam4_sar7_b1_double_tail_metrics_v1'
PS = 1e-12
PRE_DELAY_PS = 6.
REGEN_DELAY_PS = 12.
EXPECTED_CODES = (64, 0, 127, 31, 96, 63, 65, 85, 42, 1)
BASELINE_REGISTERED = (64, 0, 127, 31, 95, 64, 64, 86, 43, 0)
BASELINE_SUMMARY_SHA256 = '7b93590f85c18b85b1cca6dae343d5e550d7b582d3922ee01a3fdb57a1eea851'


def required_nodes():
    """Return fixed names; every non-time selected trace has voltage units."""
    names = {'time', 'srcp', 'srcn', 'mp', 'mn', 'lp', 'ln', 'conv', 'reset', 'track',
             'sensep', 'sensen', 'clk1_pre', 'clk1_regenb', 'XCMP1.di_p', 'XCMP1.di_n',
             'XCMP1.lat_p', 'XCMP1.lat_n', 'XCMP1.x', 'XCMP1.y'}
    for bit in range(7):
        names.update((f'clk{bit}', f'q{bit}p', f'q{bit}n', f'bit{bit}', f'bit{bit}b'))
    return frozenset(names)


def _need(condition, message):
    if not condition:
        raise ValueError(message)


def _grid(time, start, end):
    _need(time[0] <= start <= end <= time[-1], 'Double-tail measurement outside saved trace')
    return [start, *time[bisect_right(time, start):bisect_left(time, end)], end] if start < end else [start]


def _runs(rows, key):
    runs = []
    for row in rows:
        if not runs or runs[-1]['state'] != row[key]:
            runs.append(dict(state=row[key], start_s=row['at_s'], end_s=row['at_s'], samples=1))
        else:
            runs[-1]['end_s'] = row['at_s']
            runs[-1]['samples'] += 1
    return runs


def _crossings(time, trace, start, end, half, direction):
    """Linear threshold crossings between saved clock knots, no extrapolation."""
    result = []
    first, last = max(0, bisect_left(time, start) - 1), min(len(time) - 1, bisect_right(time, end))
    for i in range(first, last):
        a, b = trace[i], trace[i + 1]
        crossed = a < half <= b if direction == 'rise' else a > half >= b
        if crossed and a != b:
            instant = time[i] + (half - a) * (time[i + 1] - time[i]) / (b - a)
            if start <= instant <= end:
                result.append(instant)
    return result


def characterize(values, wave, score):
    """Score one parsed waveform with historical ``score.measure`` unchanged."""
    required = required_nodes()
    _need(required <= values.keys(), 'Missing double-tail selected traces')
    conversions = wave['conversions']
    _need(len(conversions) == 10 and [c['index'] for c in conversions] == list(range(10)),
          'Expected the original first ten consecutive conversion histories')
    _need(tuple(c['expected_code'] for c in conversions) == EXPECTED_CODES, 'Changed ten-code stimulus history')
    _need(wave['dac_pair'] == ['mp', 'mn'] and wave['input_pair'] == ['srcp', 'srcn'],
          'Changed physical ADC input/held pairs')
    _need(wave.get('low_pair') == ['lp', 'ln'], 'Missing physical low-bank sample pair')
    time = score.validate_trace_arrays(values, required, wave['stop_s'], wave['strobe_s'])
    original = score.measure(values, wave)
    rows = original['conversions']
    _need(len(rows) == original['tested_conversions'] == 10
          and all(len(row['trial_results']) == 7 for row in rows), 'Missing original seventy trial scores')
    vdd, lsb, strobe = wave['vdd_V'], wave['lsb_V'], wave['strobe_s']
    lo, hi, half = .2 * vdd, .8 * vdd, .5 * vdd
    tolerance = max(1.01 * strobe, 1e-18)

    def at(node, instant):
        _need(time[0] <= instant <= time[-1], 'Double-tail sample outside saved trace')
        return score.interpolate(time, values[node], instant)

    def pair(nodes, instant):
        return [at(node, instant) for node in nodes]

    def classified(nodes, instant, reverse=False):
        observed = pair(nodes, instant)
        return score.classify(*(reversed(observed) if reverse else observed), vdd)

    def observe(instant):
        held, held_cm = score.differential(time, values, wave['dac_pair'], instant)
        sense, sense_cm = score.differential(time, values, ('sensep', 'sensen'), instant)
        di = pair(('XCMP1.di_p', 'XCMP1.di_n'), instant)
        return dict(at_s=instant, held_diff_lsb=held / lsb, held_common_mode_V=held_cm,
            sense_pair_V=pair(('sensep', 'sensen'), instant), sense_diff_lsb=sense / lsb,
            sense_common_mode_V=sense_cm, di_pair_V=di, di_n_minus_di_p_V=di[1] - di[0],
            latch_pair_V=pair(('XCMP1.lat_p', 'XCMP1.lat_n'), instant),
            latch_class=classified(('XCMP1.lat_p', 'XCMP1.lat_n'), instant),
            xy_pair_V=pair(('XCMP1.x', 'XCMP1.y'), instant),
            xy_class_in_raw_polarity=classified(('XCMP1.x', 'XCMP1.y'), instant, reverse=True),
            raw_pair_V=pair(('q1p', 'q1n'), instant), raw_class=classified(('q1p', 'q1n'), instant),
            clock_V={node: at(node, instant) for node in ('clk1', 'clk1_pre', 'clk1_regenb')})

    reset_records, clock_records, input_histories, code_records, read_windows, cm_records = [], [], [], [], [], []
    for conversion, measured in zip(conversions, rows, strict=True):
        index, expected = conversion['index'], conversion['expected_code']
        trials = {trial['bit']: trial for trial in conversion['trials']}
        scored = {trial['bit']: trial for trial in measured['trial_results']}
        original_compare, original_read = trials[1]['compare_s'], trials[1]['read_s']
        _need(abs((original_compare - index * wave['period_s']) / PS - 453.5) < 1e-6
              and abs((original_read - index * wave['period_s']) / PS - 497.5) < 1e-6
              and abs((trials[0]['read_s'] - index * wave['period_s']) / PS - 552.) < 1e-6
              and abs((conversion['end_s'] - index * wave['period_s']) / PS - 565.) < 1e-6,
              'Changed original bit1/bit0/readout deadlines')
        pre, regen = original_compare + PRE_DELAY_PS * PS, original_compare + REGEN_DELAY_PS * PS
        reset_at = pre - 2 * PS
        reset = observe(reset_at)
        reset_checks = dict(pre_clock_low=reset['clock_V']['clk1_pre'] <= lo,
            regeneration_disabled=reset['clock_V']['clk1_regenb'] >= hi,
            both_di_precharged_high=min(reset['di_pair_V']) >= hi,
            both_latch_nodes_reset_low=max(reset['latch_pair_V']) <= lo,
            both_xy_nodes_high=min(reset['xy_pair_V']) >= hi,
            both_raw_nodes_reset_low=max(reset['raw_pair_V']) <= lo)
        reset_records.append(dict(conversion=index, at_s=reset_at, observation=reset,
            checks=reset_checks, valid=all(reset_checks.values())))

        expected_edges = [('clk1', 'rise', original_compare), ('clk1_pre', 'rise', pre),
                          ('clk1_regenb', 'fall', regen)]
        observed_edges, edge_records = [], []
        for node, direction, nominal in expected_edges:
            edges = _crossings(time, values[node], conversion['sample_s'], conversion['end_s'], half, direction)
            valid = len(edges) == 1 and abs(edges[0] - nominal) <= tolerance
            observed_edges.append(edges[0] if len(edges) == 1 else None)
            edge_records.append(dict(node=node, direction=direction, expected_half_vdd_s=nominal,
                observed_half_vdd_s=edges, valid=valid))
        correct_order = all(t is not None for t in observed_edges) and observed_edges[0] < observed_edges[1] < observed_edges[2]
        clock_records.append(dict(conversion=index, edges=edge_records,
            correct_observed_order=correct_order, valid=correct_order and all(row['valid'] for row in edge_records)))

        prefix = [dict(bit=bit, decision=scored[bit]['decision'], expected_bit=(expected >> bit) & 1)
                  for bit in (6, 5, 4, 3, 2)]
        prefix_ideal = all(row['decision'] is not None and row['decision'] == row['expected_bit'] for row in prefix)
        phases = [('original_precompare', trials[1]['pre_s']), ('original_marker', original_compare),
                  ('marker_plus_5ps', original_compare + 5 * PS), ('preamp_enable', pre),
                  ('regeneration_enable', regen), ('original_read', original_read)]
        phase_records = {name: observe(instant) for name, instant in phases}
        sign_rows = []
        for instant in _grid(time, trials[1]['pre_s'], original_read):
            sense, _ = score.differential(time, values, ('sensep', 'sensen'), instant)
            sign_rows.append(dict(at_s=instant, sign=1 if sense > 0 else -1 if sense < 0 else 0))
        stable_delay = scored[1]['stable_rail_delay_s']
        input_histories.append(dict(conversion=index, expected_bit=(expected >> 1) & 1,
            prefix_before_bit1=prefix, prefix_is_ideal=prefix_ideal, phases=phase_records,
            input_polarity_runs=_runs(sign_rows, 'sign'), raw_at_original_read=scored[1]['decision'],
            raw_stable_delay_from_original_marker_ps=None if stable_delay is None else stable_delay / PS,
            raw_stable_delay_from_preamp_ps=None if stable_delay is None else stable_delay / PS - PRE_DELAY_PS,
            raw_stable_delay_from_regeneration_ps=None if stable_delay is None else stable_delay / PS - REGEN_DELAY_PS))

        cmp_code, reg_code = measured['observed_comparator_code'], measured['observed_registered_code']
        code_records.append(dict(conversion=index, expected_code=expected, comparator_code=cmp_code,
            registered_565_code=reg_code, comparator_registered_agreement=cmp_code is not None and cmp_code == reg_code,
            comparator_error=None if cmp_code is None else cmp_code - expected,
            registered_error=None if reg_code is None else reg_code - expected,
            case21_registered_code=BASELINE_REGISTERED[index]))
        final = conversion['end_s']
        clocks = [at(f'clk{bit}', final) for bit in range(7)]
        window_checks = dict(reset_inactive=at('reset', final) <= lo, track_inactive=at('track', final) <= lo,
            all_original_clock_markers_high=min(clocks) >= hi,
            preamp_clock_high=at('clk1_pre', final) >= hi, regeneration_clock_enabled=at('clk1_regenb', final) <= lo)
        read_windows.append(dict(conversion=index, at_s=final, reset_V=at('reset', final),
            track_V=at('track', final), conv_V=at('conv', final), original_clocks_V=clocks,
            preamp_clock_V=at('clk1_pre', final), regeneration_clock_bar_V=at('clk1_regenb', final),
            checks=window_checks, valid=all(window_checks.values())))
        sample_cm = measured['sample_dac_common_mode_V']
        _, active_cm = score.differential(time, values, wave['dac_pair'], trials[0]['read_s'])
        _, final_cm = score.differential(time, values, wave['dac_pair'], final)
        cm_records.append(dict(conversion=index, sample_held_common_mode_V=sample_cm,
            active_last_read_s=trials[0]['read_s'], active_last_read_change_mV=1000 * (active_cm - sample_cm),
            original_readout_s=final, readout_565_change_mV=1000 * (final_cm - sample_cm),
            valid=abs(active_cm - sample_cm) <= .010 and abs(final_cm - sample_cm) <= .010))

    raw_count = sum(trial['decision'] is not None for row in rows for trial in row['trial_results'])
    available_codes = [row for row in code_records if row['comparator_code'] is not None]
    errors = [abs(row['comparator_error']) for row in available_codes]
    wrong = sum(row['comparator_error'] != 0 for row in available_codes)
    c8 = code_records[8]
    checks = dict(all_70_original_raw_bits_resolved=raw_count == 70,
        all_10_comparator_registered_codes_agree=all(row['comparator_registered_agreement'] for row in code_records),
        maximum_abs_code_error_at_most_1=len(available_codes) == 10 and max(errors, default=math.inf) <= 1,
        wrong_codes_at_most_5=len(available_codes) == 10 and wrong <= 5,
        conversion8_exact_code42_with_ideal_prefix=(c8['comparator_code'] == c8['registered_565_code'] == 42
                                                   and input_histories[8]['prefix_is_ideal']),
        all_10_preamp_and_latch_resets_valid=all(row['valid'] for row in reset_records),
        all_10_observed_clock_sequences_valid=all(row['valid'] for row in clock_records),
        all_10_original_physical_read_windows_valid=all(row['valid'] for row in read_windows),
        all_10_active_and_readout_common_modes_within_10mV=all(row['valid'] for row in cm_records))
    return dict(schema=SCHEMA, stage='local_ten_frame_bit1_double_tail',
        formal_adc_screen_applicable=False, adc_screen_pass=None,
        decision_rail_levels_V=[lo, hi], original_bit1_compare_ps=453.5, preamp_enable_ps=459.5,
        regeneration_enable_ps=465.5, regeneration_clock_active_level='low', original_bit1_read_ps=497.5,
        original_bit0_read_ps=552., original_registered_readout_ps=565.,
        counts=dict(conversions=10, expected_raw_trials=70, resolved_raw_trials=raw_count,
            available_comparator_codes=len(available_codes), comparator_registered_agreements=sum(
                row['comparator_registered_agreement'] for row in code_records), wrong_comparator_codes=wrong,
            maximum_abs_comparator_code_error=max(errors) if errors else None,
            valid_resets=sum(row['valid'] for row in reset_records), valid_clock_sequences=sum(row['valid'] for row in clock_records)),
        core_adc_measurement=original, codes=code_records,
        bit1_input_and_internal_history=input_histories, reset_records=reset_records,
        clock_records=clock_records, physical_read_windows=read_windows, common_mode_records=cm_records,
        baseline_case21_summary_sha256=BASELINE_SUMMARY_SHA256,
        controls=[dict(conversion=index, code=code_records[index], bit1=input_histories[index])
                  for index in (0, 2, 7, 8, 9)],
        gate=dict(local_fixture_pass=all(checks.values()), checks=checks,
            failed_checks=[name for name, passed in checks.items() if not passed]),
        limitations=[
            'Ten original histories are a local screen only; a separate full12-code84-bit case must pass the unchanged original gates.',
            'Original497.5ps raw20/80 rails decide bit1; internal rails or a later output cannot rescue a missed original deadline.',
            'The preamp Di difference is an internal voltage, not input-referred offset or a calibrated gain measurement.',
            'An ideal-code bit expectation is conditional on the measured earlier prefix; conversion8 explicitly requires its ideal prefix.',
            'Clock crossings are interpolated from stored knots; ordering and reset evidence do not exclude faster-than-strobe excursions.',
            'One deterministic TT experiment does not establish comparator noise, mismatch yield, PVT robustness, or an architecture-wide conclusion.'
        ])

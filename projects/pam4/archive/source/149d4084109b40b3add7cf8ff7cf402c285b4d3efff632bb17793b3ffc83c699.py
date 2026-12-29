"""Pure, compact phase audit of retained case29; never infers latch causality."""

from bisect import bisect_left, bisect_right
import math

PS = 1e-12


def required_nodes():
    names = {'time', 'mp', 'mn', 'lp', 'ln', 'sensep', 'sensen', 'rhi', 'rlo', 'conv', 'reset', 'track'}
    for bit in range(7):
        names.update((f'clk{bit}', f'trial{bit}', f'q{bit}p', f'q{bit}n',
                      f'XCMP{bit}.x', f'XCMP{bit}.y', f'b{bit}p', f'b{bit}n',
                      f'c{bit}o', f'cb{bit}o', f'c{bit}z', f'cb{bit}z'))
    return frozenset(names)


def _need(condition, message):
    if not condition:
        raise ValueError(message)


def _sign(value):
    return 1 if value > 0 else -1 if value < 0 else 0


def _grid(time, start, end):
    _need(time[0] <= start <= end <= time[-1], 'Audit window outside retained waveform')
    return [start, *time[bisect_right(time, start):bisect_left(time, end)], end] if start < end else [start]


def _runs(points, key, compare):
    result = []
    for point in points:
        state = _sign(point[key])
        offset = (point['at_s'] - compare) / PS
        if not result or result[-1]['sign'] != state:
            result.append(dict(sign=state, start_offset_ps=offset, end_offset_ps=offset, samples=1))
        else:
            result[-1]['end_offset_ps'] = offset
            result[-1]['samples'] += 1
    return result


def characterize(values, wave, score, expected_codes):
    required = required_nodes()
    _need(required <= values.keys(), 'Missing selected retained audit nodes')
    time = values['time']
    _need(len(time) >= 2 and all(math.isfinite(v) for v in time)
          and all(b > a for a, b in zip(time, time[1:])), 'Invalid retained time grid')
    for node in required - {'time'}:
        _need(len(values[node]) == len(time) and all(math.isfinite(v) for v in values[node]), 'Invalid retained voltage array: ' + node)
    conversions = wave['conversions']
    _need(len(conversions) == len(expected_codes) == 10
          and [c['index'] for c in conversions] == list(range(10)), 'Expected original ten case29 histories')
    _need([c['expected_code'] for c in conversions] == list(expected_codes), 'Changed expected code sequence')
    _need(wave['dac_pair'] == ['mp', 'mn'] and wave.get('low_pair') == ['lp', 'ln'], 'Changed held/low physical pairs')
    _need(time[0] <= 0 and math.isclose(time[-1], wave['stop_s'], rel_tol=1e-8,
          abs_tol=max(1.01 * wave['strobe_s'], 1e-17)), 'Incomplete retained trace coverage')
    gap = max(b - a for a, b in zip(time, time[1:]))
    _need(0 < wave['strobe_s'] and gap <= 1.01 * wave['strobe_s'], 'Sparse retained trace grid')
    vdd, lsb = wave['vdd_V'], wave['lsb_V']
    _need(vdd > 0 and lsb > 0 and math.isfinite(vdd) and math.isfinite(lsb), 'Invalid voltage scale')
    low, high = .2 * vdd, .8 * vdd

    def at(node, instant):
        _need(time[0] <= instant <= time[-1], 'Audit phase outside retained waveform')
        return score.interpolate(time, values[node], instant)

    def pair(nodes, instant):
        return [at(node, instant) for node in nodes]

    def decision(bit, instant):
        return score.classify(*pair((f'q{bit}p', f'q{bit}n'), instant), vdd)

    def command(gates):
        co, cbo, cz, cbz = gates
        o_on, z_on = co >= high and cbo <= low, cz >= high and cbz <= low
        o_off, z_off = co <= low and cbo >= high, cz <= low and cbz >= high
        if o_on and z_on: return 'both'
        if o_on and z_off: return 'O'
        if z_on and o_off: return 'Z'
        if o_off and z_off: return 'neither'
        return 'transition'

    def reference(bit, actual_decision, instant):
        gates = pair((f'c{bit}o', f'cb{bit}o', f'c{bit}z', f'cb{bit}z'), instant)
        bottom = pair((f'b{bit}p', f'b{bit}n'), instant)
        rhi, rlo = at('rhi', instant), at('rlo', instant)
        _need(rhi > rlo, 'Live reference rails reversed or collapsed')
        targets = [rlo, rhi] if actual_decision == 1 else [rhi, rlo] if actual_decision == 0 else None
        errors = [value - target for value, target in zip(bottom, targets)] if targets is not None else None
        return dict(bit=bit, prior_original_read_decision=actual_decision,
            wanted_from_prior_raw='O' if actual_decision == 1 else 'Z' if actual_decision == 0 else None,
            command=command(gates), gates_V=gates, bottom_pair_V=bottom, live_reference_pair_V=[rhi, rlo],
            target_bottom_pair_V=targets, bottom_errors_V=errors,
            bottom_diff_V=bottom[0] - bottom[1], target_bottom_diff_V=None if targets is None else targets[0] - targets[1],
            differential_error_V=None if errors is None else errors[0] - errors[1],
            common_mode_error_V=None if errors is None else sum(errors) / 2)

    def phase(bit, instant, compare, previous_bit, previous_decision):
        held = pair(('mp', 'mn'), instant); sense = pair(('sensep', 'sensen'), instant)
        low_pair = pair(('lp', 'ln'), instant); xy = pair((f'XCMP{bit}.x', f'XCMP{bit}.y'), instant)
        trial_high = at(f'trial{bit}', instant) >= high and at('conv', instant) >= high
        own_reference = reference(bit, 1 if trial_high else None, instant)
        own_reference['trial_forced_decision'] = own_reference.pop('prior_original_read_decision')
        own_reference['wanted_from_current_trial'] = own_reference.pop('wanted_from_prior_raw')
        own_reference['target_basis'] = 'forced_O_only_while_actual_trial_and_conv_high'
        return dict(at_s=instant, offset_from_compare_ps=(instant - compare) / PS,
            held_diff_lsb=(held[0] - held[1]) / lsb, held_common_mode_V=sum(held) / 2,
            sense_diff_lsb=(sense[0] - sense[1]) / lsb, sense_common_mode_V=sum(sense) / 2,
            low_diff_lsb=(low_pair[0] - low_pair[1]) / lsb, low_common_mode_V=sum(low_pair) / 2,
            clock_V=at(f'clk{bit}', instant), trial_V=at(f'trial{bit}', instant),
            xy_pair_V=xy, internal_y_minus_x_V=xy[1] - xy[0],
            internal_class_in_raw_polarity=score.classify(xy[1], xy[0], vdd),
            raw_pair_V=pair((f'q{bit}p', f'q{bit}n'), instant), raw_class=decision(bit, instant),
            previous_reference=None if previous_bit is None else reference(previous_bit, previous_decision, instant),
            current_trial_forces_O=trial_high,
            current_reference=own_reference)

    frames, focus_trials, all_reads = [], [], []
    for conversion, expected in zip(conversions, expected_codes, strict=True):
        index = conversion['index']; trials = conversion['trials']
        _need([t['bit'] for t in trials] == list(range(6, -1, -1)), 'Changed trial ordering')
        rows, trial_map, prefix = [], {}, []
        first_wrong = None
        for trial in trials:
            bit, compare, read = trial['bit'], trial['compare_s'], trial['read_s']
            _need(trial['cmp_pair'] == [f'q{bit}p', f'q{bit}n'] and compare < read <= conversion['end_s'], 'Changed raw pair/timing')
            value = decision(bit, read); expected_bit = (expected >> bit) & 1
            ideal_prefix = all(d is not None and d == ((expected >> b) & 1) for b, d in prefix)
            item = dict(conversion=index, bit=bit, expected_bit=expected_bit,
                compare_s=compare, read_s=read, compare_raw_class=decision(bit, compare),
                read_raw_class=value, read_raw_pair_V=pair(trial['cmp_pair'], read),
                prefix_is_ideal=ideal_prefix, matches_ideal_bit=value == expected_bit,
                previous_read_bits=[dict(bit=b, decision=d) for b, d in prefix])
            if first_wrong is None and value != expected_bit:
                first_wrong = dict(bit=bit, expected_bit=expected_bit, read_raw_class=value,
                    kind='unresolved' if value is None else 'wrong', prefix_is_ideal=ideal_prefix)
            rows.append(item); all_reads.append(item); trial_map[bit] = (trial, item); prefix.append((bit, value))
        cmp_code = None if any(d is None for _, d in prefix) else sum(d << b for b, d in prefix)
        frames.append(dict(conversion=index, expected_code=expected, cmp_code=cmp_code,
            code_error=None if cmp_code is None else cmp_code - expected,
            first_wrong=first_wrong, raw_decisions=rows,
            original_sample_s=conversion['sample_s'], original_readout_s=conversion['end_s']))
        selected_bits = {0, 1}
        if first_wrong is not None: selected_bits.add(first_wrong['bit'])
        for bit in sorted(selected_bits, reverse=True):
            trial, item = trial_map[bit]; compare, read = trial['compare_s'], trial['read_s']
            previous_bit = bit + 1 if bit < 6 else None
            previous_trial, previous_item = trial_map[previous_bit] if previous_bit is not None else (None, None)
            previous_decision = None if previous_item is None else previous_item['read_raw_class']
            phases = [('precompare', compare - .5 * PS), ('compare', compare),
                      ('compare_plus_1ps', compare + PS), ('compare_plus_2ps', compare + 2 * PS),
                      ('compare_plus_5ps', compare + 5 * PS),
                      ('compare_plus_10ps', compare + 10 * PS), ('compare_plus_15ps', compare + 15 * PS), ('read', read)]
            if previous_trial is not None: phases.insert(0, ('previous_release', previous_trial['trial_release_s']))
            records = {label: phase(bit, instant, compare, previous_bit, previous_decision) for label, instant in phases}
            early = [phase(bit, instant, compare, previous_bit, previous_decision)
                     for instant in _grid(time, compare - .5 * PS, compare + 15 * PS)]
            sense_range = [min(p['sense_diff_lsb'] for p in early), max(p['sense_diff_lsb'] for p in early)]
            held_range = [min(p['held_diff_lsb'] for p in early), max(p['held_diff_lsb'] for p in early)]
            separation = next((i for i, p in enumerate(early) if abs(p['internal_y_minus_x_V']) >= .020), None)
            separation_proxy = None if separation is None else dict(
                first_observed_offset_ps=early[separation]['offset_from_compare_ps'],
                previous_sample_offset_ps=None if separation == 0 else early[separation - 1]['offset_from_compare_ps'],
                y_minus_x_V=early[separation]['internal_y_minus_x_V'], threshold_abs_V=.020)
            focus_trials.append(dict(conversion=index, bit=bit, expected_bit=item['expected_bit'],
                prefix_is_ideal=item['prefix_is_ideal'], original_read_raw_class=item['read_raw_class'],
                is_first_wrong=first_wrong is not None and bit == first_wrong['bit'], phases=records,
                early_window_ps=[-.5, 15], early_saved_and_endpoint_samples=len(early),
                early_sense_range_lsb=sense_range, early_held_range_lsb=held_range,
                early_sense_polarity_runs=_runs(early, 'sense_diff_lsb', compare),
                early_held_polarity_runs=_runs(early, 'held_diff_lsb', compare),
                early_internal_separation_proxy=separation_proxy,
                early_sense_changes_sign=sense_range[0] < 0 < sense_range[1],
                early_held_changes_sign=held_range[0] < 0 < held_range[1]))
    controls = [row for row in focus_trials if row['conversion'] in (0, 2, 7, 8, 9)]
    return dict(schema='pam4_sar7_case29_retained_trace_metrics_v1', adc_screen_applicable=False,
        adc_screen_pass=None, decision_rail_levels_V=[low, high], frames=frames, read_decisions=all_reads,
        focus_trials=focus_trials, comparison_controls=controls,
        summary=dict(conversions=len(frames), raw_trials=len(all_reads),
            resolved_raw_trials=sum(row['read_raw_class'] is not None for row in all_reads),
            first_wrong_bits=[dict(conversion=row['conversion'], first_wrong=row['first_wrong']) for row in frames],
            focus_trial_count=len(focus_trials), stored_maximum_gap_ps=gap / PS),
        limits=['Read-only observations do not alter or rescue original raw decisions or ADC gates',
            'Signs and the 20 mV internal separation proxy are timing observations, not proof of latch decision causality',
            'Previous reference targets follow actual prior original-read raw polarity; nonideal prefixes are explicit',
            'Current forced-O targets apply only while actual trial and conv are at20/80 high',
            'Stored knots and interpolated exact phase endpoints cannot exclude faster excursions',
            'Early histories are compact sign runs/ranges; no full raw trace or reconstructed missing waveform is emitted'])

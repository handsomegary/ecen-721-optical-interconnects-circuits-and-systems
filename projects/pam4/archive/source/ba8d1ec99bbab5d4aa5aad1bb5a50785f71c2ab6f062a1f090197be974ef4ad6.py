"""Pure scoring for the ten-frame physical reference-ready fixture.

No files, parser, simulator, or parent-module globals are touched here.  The
caller supplies the one already-validated selected PSF values, the original
trial timing protocol, and the historical sar7_score module.  A local fixture
pass is permission to attempt the separately gated full ADC case, never an
84-bit ADC pass.  Digital acknowledgement, physical reference proximity, and
victim input polarity are intentionally distinct observations.
"""

from bisect import bisect_left, bisect_right
import math


SCHEMA = 'pam4_sar7_ref_ready_metrics_v1'
PS = 1e-12
REFERENCE_TOLERANCE_V = .010
READY_BAND_PS = .5
SENSE_AFTER_COMPARE_PS = 5.
EXPECTED_CODES = (64, 0, 127, 31, 96, 63, 65, 85, 42, 1)
BASELINE_COMPARATOR = (64, 0, 127, 31, 95, 64, 64, 86, None, 0)
BASELINE_REGISTERED = (64, 0, 127, 31, 95, 64, 64, 86, 43, 0)
BASELINE_SUMMARY_SHA256 = '7b93590f85c18b85b1cca6dae343d5e550d7b582d3922ee01a3fdb57a1eea851'


def required_nodes():
    """Selected nodes, including the two already-saved reference currents."""
    names = {'time', 'rhi', 'rlo', 'armb1', 'armb2', 'convb', 'conv',
             'reset', 'track', 'mp', 'mn', 'sensep', 'sensen', 'V_RHI:p', 'V_RLO:p'}
    for bit in range(7):
        names.update((f'q{bit}p', f'q{bit}n', f'bit{bit}', f'bit{bit}b'))
    for bit in (1, 2):
        names.update((f'c{bit}o', f'cb{bit}o', f'c{bit}z', f'cb{bit}z',
                      f'qdecode{bit}p', f'qdecode{bit}n', f'b{bit}p', f'b{bit}n'))
    return frozenset(names)


def _need(condition, message):
    if not condition:
        raise ValueError(message)


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _grid(time, start, end):
    """Include exact band endpoints and every stored knot, without extrapolation."""
    _need(time[0] <= start <= end <= time[-1], 'Fixture interval outside saved trace')
    return [start, *time[bisect_right(time, start):bisect_left(time, end)], end] if start < end else [start]


def _runs(samples, key):
    result = []
    for row in samples:
        state = row[key]
        if not result or result[-1]['state'] != state:
            result.append(dict(state=state, start_s=row['at_s'], end_s=row['at_s'], samples=1))
        else:
            result[-1]['end_s'] = row['at_s']
            result[-1]['samples'] += 1
    return result


def _trailing(samples, key):
    """Conservative first passing stored/interpolated knot of the final run."""
    if not samples or not samples[-1][key]:
        return dict(confirmed=False, first_passing_knot_s=None, previous_failing_knot_s=None)
    index = len(samples) - 1
    while index and samples[index - 1][key]:
        index -= 1
    return dict(confirmed=True, first_passing_knot_s=samples[index]['at_s'],
                previous_failing_knot_s=samples[index - 1]['at_s'] if index else None)


def characterize(values, wave, score):
    """Return JSON-safe local metrics; ``score`` supplies classify/interpolate.

    Gated observations are 20 previous-bit acknowledgements/reference-ready
    bands, quiet guard samples, absence of simultaneous fully-on rail commands,
    and conversion8's ideal-prefix b2/b1/b0 raw outcomes plus b1/b0 sense signs.
    Other raw/code outcomes remain diagnostics for the subsequent full case.
    """
    required = required_nodes()
    _need(required <= values.keys(), 'Missing selected reference-ready traces')
    time = values['time']
    _need(len(time) >= 2 and all(_finite(x) for x in time), 'Invalid fixture time array')
    _need(all(b > a for a, b in zip(time, time[1:])), 'Fixture time must increase strictly')
    for node in required - {'time'}:
        _need(len(values[node]) == len(time) and all(_finite(v) for v in values[node]),
              'Invalid selected reference-ready trace array')
    vdd, lsb = wave['vdd_V'], wave['lsb_V']
    _need(_finite(vdd) and vdd > 0 and _finite(lsb) and lsb > 0, 'Invalid fixture voltage units')
    _need(wave['dac_pair'] == ['mp', 'mn'], 'Unexpected physical held-input pair')
    conversions = wave['conversions']
    _need(len(conversions) == 10 and [c['index'] for c in conversions] == list(range(10)),
          'Expected original first ten conversion histories')
    _need(tuple(c['expected_code'] for c in conversions) == EXPECTED_CODES,
          'Changed fixture reference-code history')
    _need(_finite(wave['period_s']) and wave['period_s'] > 0, 'Invalid fixture period')
    strobe = wave.get('strobe_s', 0.)
    _need(_finite(strobe) and strobe > 0, 'Expected the stored strobe interval')
    maximum_gap = max(b - a for a, b in zip(time, time[1:]))
    _need(maximum_gap <= strobe * 1.01, 'Sparse or missing fixture strobe samples')
    _need(_finite(wave['stop_s']) and time[0] <= 0
          and time[-1] >= wave['stop_s'] - strobe * 1.01,
          'Incomplete fixture trace coverage')
    lo, hi = .2 * vdd, .8 * vdd

    def at(node, instant):
        _need(time[0] <= instant <= time[-1], 'Fixture sample outside saved trace')
        return score.interpolate(time, values[node], instant)

    def pair(nodes, instant):
        return [at(node, instant) for node in nodes]

    def classify(nodes, instant):
        return score.classify(*pair(nodes, instant), vdd)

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

    def analog(instant):
        held = pair(('mp', 'mn'), instant)
        sense = pair(('sensep', 'sensen'), instant)
        return dict(held_pair_V=held, held_diff_lsb=(held[0] - held[1]) / lsb,
                    held_common_mode_V=sum(held) / 2, sense_pair_V=sense,
                    sense_diff_lsb=(sense[0] - sense[1]) / lsb,
                    sense_common_mode_V=sum(sense) / 2)

    raw_trials, per_conversion, by_conversion = [], [], {}
    for conversion in conversions:
        index, expected = conversion['index'], conversion['expected_code']
        trials = conversion['trials']
        _need([t['bit'] for t in trials] == list(range(6, -1, -1)), 'Changed seven-bit trial order')
        prefix, trial_map = [], {}
        for trial in trials:
            bit = trial['bit']
            _need(trial['cmp_pair'] == [f'q{bit}p', f'q{bit}n'], 'Unexpected original raw-output pair')
            launch, pre, compare, read, release = (trial[k] for k in
                ('launch_s', 'pre_s', 'compare_s', 'read_s', 'trial_release_s'))
            _need(all(_finite(x) for x in (launch, pre, compare, read, release))
                  and launch <= pre < compare < read < release <= conversion['end_s'],
                  'Invalid original fixture trial timing')
            decision = classify(trial['cmp_pair'], read)
            prefix_correct = all(value is not None and value == ((expected >> old_bit) & 1)
                                 for old_bit, value in prefix)
            samples = [dict(at_s=t, correct=(decision is not None and
                       classify(trial['cmp_pair'], t) == decision)) for t in _grid(time, compare, read)]
            trailing = _trailing(samples, 'correct')
            row = dict(conversion=index, bit=bit, expected_bit=(expected >> bit) & 1,
                original_read_s=read, raw_pair_V=pair(trial['cmp_pair'], read), raw_class=decision,
                ideal_prefix_before_trial=prefix_correct,
                prior_raw_bits=[dict(bit=b, decision=d) for b, d in prefix],
                raw_stable_from_s=trailing['first_passing_knot_s'],
                raw_stable_delay_ps=None if not trailing['confirmed'] else
                    (trailing['first_passing_knot_s'] - compare) / PS,
                at_precompare=analog(pre), at_compare=analog(compare),
                at_compare_plus_5ps=analog(compare + SENSE_AFTER_COMPARE_PS * PS), at_read=analog(read))
            raw_trials.append(row)
            trial_map[bit] = (trial, row)
            prefix.append((bit, decision))
        by_conversion[index] = trial_map
        code = None if any(d is None for _, d in prefix) else sum(d << b for b, d in prefix)
        registered_bits = [classify(nodes, conversion['end_s']) for nodes in conversion['code_pairs']]
        _need(len(registered_bits) == 7, 'Changed original registered output word')
        registered = None if None in registered_bits else sum(d << (6 - i) for i, d in enumerate(registered_bits))
        per_conversion.append(dict(conversion=index, expected_code=expected, comparator_code=code,
            registered_code=registered, comparator_registered_agreement=code is not None and code == registered,
            comparator_error=None if code is None else code - expected,
            registered_error=None if registered is None else registered - expected,
            baseline_case21_comparator_code=BASELINE_COMPARATOR[index],
            baseline_case21_registered_code=BASELINE_REGISTERED[index]))

    transitions, quiet_guards, overlap = [], [], []
    for conversion in conversions:
        index = conversion['index']
        for previous_bit, victim_bit in ((2, 1), (1, 0)):
            previous, previous_result = by_conversion[index][previous_bit]
            victim, victim_result = by_conversion[index][victim_bit]
            compare = victim['compare_s']
            decision = previous_result['raw_class']
            wanted = 'O' if decision == 1 else 'Z' if decision == 0 else None
            gate_nodes = (f'c{previous_bit}o', f'cb{previous_bit}o', f'c{previous_bit}z', f'cb{previous_bit}z')
            decode_nodes = (f'qdecode{previous_bit}p', f'qdecode{previous_bit}n')
            bottom_nodes = (f'b{previous_bit}p', f'b{previous_bit}n')

            def observe(instant):
                gates, bottom = pair(gate_nodes, instant), pair(bottom_nodes, instant)
                rhi, rlo = at('rhi', instant), at('rlo', instant)
                _need(rhi > rlo, 'Physical reference rails are reversed or collapsed')
                targets = [rlo, rhi] if decision == 1 else [rhi, rlo] if decision == 0 else None
                errors = None if targets is None else [value - target for value, target in zip(bottom, targets)]
                decoded = classify(decode_nodes, instant)
                state = command(gates)
                acknowledged = decision is not None and decoded == decision
                selected = wanted is not None and state == wanted
                physical = errors is not None and max(map(abs, errors)) <= REFERENCE_TOLERANCE_V
                return dict(at_s=instant, command=state, gates_V=gates, qdecode_pair_V=pair(decode_nodes, instant),
                    qdecode_class=decoded, acknowledgement=acknowledged, command_matches_previous_raw=selected,
                    bottom_pair_V=bottom, live_reference_pair_V=[rhi, rlo], target_bottom_pair_V=targets,
                    bottom_errors_V=errors, physical_reference_near_rails=physical,
                    ready=acknowledged and selected and physical,
                    armb_V=at(f'armb{previous_bit}', instant), conv_V=at('conv', instant),
                    convb_V=at('convb', instant), **analog(instant))

            band_start = compare - READY_BAND_PS * PS
            band = [observe(t) for t in _grid(time, band_start, compare)]
            release_samples = [observe(t) for t in _grid(time, previous['trial_release_s'], compare)]
            trailing = _trailing(release_samples, 'ready')
            ready = all(row['ready'] for row in band)
            reasons = []
            if decision is None:
                reasons.append('previous_raw_unresolved_at_original_read')
            if not all(row['acknowledgement'] for row in band):
                reasons.append('qdecode_acknowledgement_missing_or_contradictory')
            if not all(row['command_matches_previous_raw'] for row in band):
                reasons.append('O_Z_command_missing_or_contradictory')
            if not all(row['physical_reference_near_rails'] for row in band):
                reasons.append('physical_bottom_not_within_10mV_of_live_selected_rails')
            phase_offsets = (-.5, 0., .25, .5, 1., 2., 5.)
            phase_points = []
            for offset in phase_offsets:
                row = observe(compare + offset * PS)
                row['offset_from_victim_compare_ps'] = offset
                phase_points.append(row)
            transitions.append(dict(conversion=index, direction=f'b{previous_bit}_to_b{victim_bit}',
                previous_bit=previous_bit, victim_bit=victim_bit, previous_raw_class=decision,
                wanted_command=wanted, victim_original_raw_class=victim_result['raw_class'],
                victim_ideal_prefix=victim_result['ideal_prefix_before_trial'],
                nominal_compare_s=compare, final_reference_band_start_s=band_start,
                ready_before_compare=ready, failure_reasons=reasons,
                trailing_ready=trailing,
                trailing_acknowledgement=_trailing(release_samples, 'acknowledgement'),
                trailing_command=_trailing(release_samples, 'command_matches_previous_raw'),
                trailing_physical_reference=_trailing(release_samples, 'physical_reference_near_rails'),
                conservative_ready_margin_ps=None if not trailing['confirmed'] else
                    (compare - trailing['first_passing_knot_s']) / PS,
                ready_before_victim_read=observe(victim['read_s'])['ready'],
                ready_command_runs=_runs(release_samples, 'ready'),
                command_runs=_runs(release_samples, 'command'),
                final_band_max_abs_bottom_error_V=max((abs(error) for row in band
                    for error in row['bottom_errors_V'] or []), default=None),
                final_band_sense_range_lsb=[min(row['sense_diff_lsb'] for row in band),
                                            max(row['sense_diff_lsb'] for row in band)],
                final_band_held_range_lsb=[min(row['held_diff_lsb'] for row in band),
                                           max(row['held_diff_lsb'] for row in band)],
                phase_points=phase_points))

            for label, instant in (('pre_conversion_quiet', conversion['sample_s'] - 2 * PS),
                                   ('post_conversion_565ps', conversion['end_s'])):
                gates = pair(gate_nodes, instant)
                state = command(gates)
                quiet_guards.append(dict(conversion=index, bit=previous_bit, label=label, at_s=instant,
                    conv_V=at('conv', instant), reset_V=at('reset', instant), track_V=at('track', instant),
                    gates_V=gates, command=state, valid=at('conv', instant) <= lo and state == 'neither'))

    for bit in (2, 1):
        nodes = (f'c{bit}o', f'cb{bit}o', f'c{bit}z', f'cb{bit}z')
        full, plausible, full_first, plausible_first = 0, 0, None, None
        for i, instant in enumerate(time):
            co, cbo, cz, cbz = (values[node][i] for node in nodes)
            fully_on = co >= hi and cbo <= lo and cz >= hi and cbz <= lo
            half_proxy = co >= vdd / 2 and cbo <= vdd / 2 and cz >= vdd / 2 and cbz <= vdd / 2
            if fully_on:
                full += 1
                full_first = instant if full_first is None else full_first
            if half_proxy:
                plausible += 1
                plausible_first = instant if plausible_first is None else plausible_first
        overlap.append(dict(bit=bit, simultaneous_fully_on_20_80_samples=full,
            first_fully_on_sample_s=full_first, simultaneous_half_vdd_proxy_samples=plausible,
            first_half_vdd_proxy_sample_s=plausible_first))

    critical = []
    for bit in (2, 1, 0):
        trial, result = by_conversion[8][bit]
        expected = (EXPECTED_CODES[8] >> bit) & 1
        band = [dict(at_s=t, **analog(t)) for t in _grid(time, trial['compare_s'] - READY_BAND_PS * PS,
                                                       trial['compare_s'] + SENSE_AFTER_COMPARE_PS * PS)]
        sign = 1 if expected else -1
        signed_sense = [sign * row['sense_diff_lsb'] for row in band]
        signed_held = [sign * row['held_diff_lsb'] for row in band]
        signs_required = bit in (1, 0)
        correct_raw = result['raw_class'] == expected
        sense_sign = min(signed_sense) > 0
        critical.append(dict(conversion=8, bit=bit, expected_bit=expected,
            prefix_is_ideal=result['ideal_prefix_before_trial'], raw_class=result['raw_class'],
            raw_correct_at_original_read=correct_raw,
            input_sign_gate_required=signs_required,
            input_band_start_s=band[0]['at_s'], input_band_end_s=band[-1]['at_s'],
            sense_correct_nonzero_polarity_through_band=sense_sign,
            minimum_signed_sense_lsb=min(signed_sense),
            minimum_signed_held_lsb=min(signed_held),
            held_correct_nonzero_polarity_through_band=min(signed_held) > 0,
            sense_correct_polarity_runs=_runs([dict(at_s=row['at_s'], correct=
                sign * row['sense_diff_lsb'] > 0) for row in band], 'correct'),
            valid=result['ideal_prefix_before_trial'] and correct_raw and (sense_sign or not signs_required)))

    checks = dict(all_20_previous_raw_decisions_resolved=all(t['previous_raw_class'] is not None for t in transitions),
        all_20_acknowledged_and_reference_ready_before_compare=all(t['ready_before_compare'] for t in transitions),
        all_40_quiet_guard_samples_valid=all(row['valid'] for row in quiet_guards),
        no_simultaneous_fully_on_rail_commands=not any(row['simultaneous_fully_on_20_80_samples'] for row in overlap),
        conversion8_ideal_prefix_raw_and_sense_guards=all(row['valid'] for row in critical))
    reference_currents = []
    for conversion in conversions:
        start = conversion['trials'][0]['launch_s'] - 5 * PS
        end = conversion['end_s']
        samples = _grid(time, start, end)
        reference_currents.append(dict(conversion=conversion['index'], start_s=start, end_s=end,
            peak_abs_A={node: max(abs(at(node, instant)) for instant in samples)
                        for node in ('V_RHI:p', 'V_RLO:p')}))
    return dict(schema=SCHEMA, stage='local_physical_reference_ready_ten_frames',
        formal_adc_screen_applicable=False, adc_screen_pass=None,
        reference_tolerance_V=REFERENCE_TOLERANCE_V, readiness_band_ps=READY_BAND_PS,
        critical_sense_band_ps=[-READY_BAND_PS, SENSE_AFTER_COMPARE_PS],
        decision_rail_levels_V=[lo, hi], selected_required_nodes=sorted(required),
        stored_maximum_time_gap_ps=maximum_gap / PS,
        counts=dict(conversions=10, raw_trials=len(raw_trials), transitions=len(transitions),
            ready_transitions=sum(t['ready_before_compare'] for t in transitions),
            resolved_raw_trials=sum(t['raw_class'] is not None for t in raw_trials),
            quiet_guard_samples=len(quiet_guards), valid_quiet_guard_samples=sum(q['valid'] for q in quiet_guards)),
        transitions=transitions, raw_trials=raw_trials, critical_guards=critical,
        digital_guards=dict(quiet_samples=quiet_guards, simultaneous_enable=overlap),
        reference_source_current_diagnostic=dict(gated=False,
            global_peak_abs_A={node: max(map(abs, values[node])) for node in ('V_RHI:p', 'V_RLO:p')},
            conversion_active_and_postconv_peaks=reference_currents),
        baseline_case21_comparison=dict(source_summary_sha256=BASELINE_SUMMARY_SHA256,
            gated=False, per_conversion=per_conversion,
            focus_conversions=[c for c in per_conversion if c['conversion'] in (4, 7, 8, 9)]),
        focus_transition_records=[dict(conversion=t['conversion'], direction=t['direction'],
            wanted_command=t['wanted_command'], ready_before_compare=t['ready_before_compare'],
            conservative_ready_margin_ps=t['conservative_ready_margin_ps'],
            victim_original_raw_class=t['victim_original_raw_class'], failure_reasons=t['failure_reasons'])
            for t in transitions if t['conversion'] in (4, 7, 8, 9)],
        gate=dict(local_ready_fixture_pass=all(checks.values()), checks=checks,
                  failed_checks=[name for name, passed in checks.items() if not passed]),
        limitations=[
            'The local fixture preserves only the first ten histories and is not the original twelve-conversion/84-bit ADC screen.',
            'Reference acknowledgement requires both decoded rails; an O preselection without positive acknowledgement is not data ready.',
            'Bottom-plate proximity to live selected rails is separate from victim input polarity and is not an ADC-LSB settling proof.',
            'Correct sense sign throughout the stated band is a polarity guard, not proof of constant magnitude, offset, or regenerative decision causality.',
            'Bands include every stored knot and interpolated exact endpoints; excursions faster than the stored strobe can remain unobserved.',
            'A ready-arrival record brackets sampled evidence and does not claim an exact analog threshold-crossing instant.',
            'Fully-on20/80 simultaneous commands are gated; half-VDD overlap is only a conservative conduction proxy and does not measure transistor current.',
            'All70 raw/code results are diagnostic here; the subsequent full case must independently pass the unchanged original84-bit/565ps/CM/error gates.'
        ])

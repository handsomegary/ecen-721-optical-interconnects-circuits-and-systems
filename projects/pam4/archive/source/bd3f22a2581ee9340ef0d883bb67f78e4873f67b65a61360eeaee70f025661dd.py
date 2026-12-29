"""Pure input-history fixture and diagnostic classification; no ADC scoring or I/O."""

from bisect import bisect_left, bisect_right
import math
import re

PS = 1e-12
PERIOD = 1 / 1.75e9
VDD = .9
LSB = .1 / 128
COMPARE_PS = 453.5
TRACE_SCHEMA = 'pam4_sar7_case23_input_history_v1'
SOURCE_PINS = dict(case_id='sar7_23_tt_175gs_cml_drive2', job_id='761986',
    raw_sha256='04d0f9ce086b8c49b9961f5dba00f2f95ad44c28b204f986bf02414843a1e9c9',
    summary_sha256='6139242337932516bf32d938f7ed19fe176cbc1b116869641c66e461ce835bae',
    case_sha256='6bc061ba17c67ac85a4f63d8bcad7b3807680f7e87fa8febb97c8910d2da21a8',
    status_sha256='d456cfacfa221dde227cbed3677c4eebac402ba9cf22a88ee2baebbd7345ba55',
    measurement_sha256='ecba3123a675f21caf60429295288ab40e545ff146d49bea12fa87a8540102ca')
TARGET_MODES = ('control_positive', 'control_negative', 'dynamic', 'onset_held',
                'dynamic_mirror', 'onset_held_mirror')
ORIGINAL_READ_PAIR = (.12037447735687845, .7017137906299226)
JOIN_START_PS, JOIN_END_PS = -40., 76.
PHASE_REFERENCES = (
    (-.5, -.813056271678505, .8348982218243883),
    (0., -.7853908087514583, .837308007697488),
    (5., -.06011588556688707, None),
    (10., .2374232596582715, None),
    (15., .16461143381391707, .8307225661262079),
    (20., .10801995587996771, None),
    (30., .03182575488452244, .8347595540633566),
    (44., -.024895254055365967, .8348058362817856),
    (46., .4362698356345618, None),
)


def need(condition, message):
    if not condition:
        raise ValueError(message)


def validate_trace(trace, period_s):
    need(math.isfinite(period_s) and abs(period_s - PERIOD) <= 1e-24, 'Wrong native period')
    need(trace.get('schema') == TRACE_SCHEMA, 'Wrong trace schema')
    need(trace.get('units') == dict(offset='ps', voltage='V'), 'Wrong trace units')
    source = trace.get('source', {})
    need(all(source.get(k) == v for k, v in SOURCE_PINS.items()), 'Trace source pins differ')
    need(all(re.fullmatch(r'[0-9a-f]{64}', v or '') for k, v in source.items() if k.endswith('_sha256')), 'Malformed source hash')
    timing = trace.get('timing', {})
    need(all(timing.get(k) == v for k, v in dict(conversion=8, bit=1, offset_start_ps=-10,
         offset_end_ps=46, step_ps=.25).items()), 'Wrong trace extraction window')
    need(abs(timing.get('compare_s', -1) - (8 * period_s + COMPARE_PS * PS)) <= 1e-21, 'Wrong original compare origin')
    points = trace.get('points', [])
    need(len(points) == 225, 'Expected225 trace observations')
    for index, point in enumerate(points):
        need(set(point) == {'offset_ps', 'p_V', 'n_V'} and point['offset_ps'] == -10 + index * .25,
             'Trace grid is not the exact declared quarter-ps grid')
        need(all(isinstance(point[k], (int, float)) and math.isfinite(point[k]) and -.2 <= point[k] <= 1.1
                 for k in ('p_V', 'n_V')), 'Invalid trace voltage')
    proof = trace.get('proof', {})
    need(proof.get('psf_parse_count') == 1 and proof.get('source_unchanged') is True
         and proof.get('selected_nodes') == ['time', 'sensep', 'sensen'], 'Missing source parse/immutability proof')
    checks = trace.get('phase_checks', [])
    need(len(checks) == len(PHASE_REFERENCES)
         and [row.get('offset_ps') for row in checks] == [row[0] for row in PHASE_REFERENCES], 'Wrong source phase-check offsets/count')
    for check, (offset, expected_diff, expected_cm) in zip(checks, PHASE_REFERENCES):
        point = points[int((offset + 10) * 4)]
        actual_diff = (point['p_V'] - point['n_V']) / LSB
        actual_cm = (point['p_V'] + point['n_V']) / 2
        need(check.get('pass') is True and abs(check.get('expected_diff_lsb', math.inf) - expected_diff) <= 1e-12
             and check.get('expected_cm_V') == expected_cm, 'Wrong pinned source phase reference')
        need(abs(check.get('measured_diff_lsb', math.inf) - actual_diff) <= 1e-12
             and abs(check.get('measured_cm_V', math.inf) - actual_cm) <= 1e-12
             and abs(actual_diff - expected_diff) <= .01
             and (expected_cm is None or abs(actual_cm - expected_cm) <= 2e-5), 'Trace points disagree with measured phase proof')
    onset = points[40]['p_V'] - points[40]['n_V']
    need(abs(onset - PHASE_REFERENCES[1][1] * LSB) <= 1e-5, 'Wrong measured onset differential')
    return trace


def _number(value):
    return format(value, '.16g')


def _wave_card(side, position, points):
    chunks = []
    for index in range(0, len(points), 8):
        chunks.append(' '.join(_number(value) for point in points[index:index + 8]
                               for value in (point[0], point[position])))
    # Spectre physical continuation; at most eight time/value pairs per physical line.
    continuation = ' ' + chr(92) + '\n  '
    return f'V_DIAG_{side.upper()} (diag_{side} 0) vsource type=pwl wave=[' + continuation + continuation.join(chunks) + ']'


def _interp(points, instant, position):
    times = [point[0] for point in points]
    need(times[0] <= instant <= times[-1], 'Fixture interpolation outside declared support')
    index = bisect_left(times, instant)
    if index == 0 or times[index] == instant:
        return points[index][position]
    first, second = points[index - 1], points[index]
    fraction = (instant - first[0]) / (second[0] - first[0])
    return first[position] + fraction * (second[position] - first[position])


def _fixture_trials(trace, period_s):
    rows = trace['points']; first = rows[0]
    guard_cm = (first['p_V'] + first['n_V']) / 2
    guard = (guard_cm + .0025, guard_cm - .0025)
    onset = rows[40]['p_V'] - rows[40]['n_V']
    need(onset != 0, 'Onset polarity cannot be zero')
    trials = []
    for index in range(12):
        role = 'guard' if index % 2 == 0 else 'target'
        mode = 'guard' if role == 'guard' else TARGET_MODES[index // 2]
        compare = index * period_s + COMPARE_PS * PS
        points = [[compare + JOIN_START_PS * PS, *guard]]
        for point in rows:
            offset = point['offset_ps']; cm = (point['p_V'] + point['n_V']) / 2
            diff = point['p_V'] - point['n_V']
            if mode == 'guard':
                p, n = guard
            else:
                if mode == 'control_positive': diff = LSB
                elif mode == 'control_negative': diff = -LSB
                elif mode.startswith('onset_held') and offset >= 0: diff = onset
                if mode.endswith('_mirror'): diff = -diff
                p, n = cm + diff / 2, cm - diff / 2
            points.append([compare + offset * PS, p, n])
        points.append([compare + JOIN_END_PS * PS, *guard])
        expected = 1 if mode in ('guard', 'control_positive') else 0 if mode == 'control_negative' else int(onset > 0)
        if mode.endswith('_mirror'): expected = 1 - expected
        trials.append(dict(index=index, role=role, mode=mode, compare_s=compare, read_s=compare + 44 * PS,
            release_s=compare + 46 * PS, expected_onset_polarity=expected,
            onset_differential_V=onset if not mode.endswith('_mirror') else -onset,
            points=points, input_window_ps=[-10, 46], join_window_ps=[JOIN_START_PS, JOIN_END_PS],
            default_guard_pair_V=list(guard), expectation_reference='Onset sign is a diagnostic reference, not a dynamic-input correct ADC decision'))
    return trials


def input_patch(source, trace, period_s):
    validate_trace(trace, period_s)
    rows = source.decode('ascii').splitlines()
    original = 'XCMP1 (sensep sensen vdd vdd clk1 q1p q1n) SAR_CMP'
    need(sum(row.startswith('XCMP1 ') for row in rows) == 1 and rows.count(original) == 1,
         'Wrong, missing or duplicate original b1 comparator ports/cell')
    need(not any('diag_p' in row or 'diag_n' in row or row.startswith('V_DIAG_') for row in rows), 'Diagnostic nodes already exist')
    need(sum(row.startswith('save ') for row in rows) == 1, 'Expected one original save row')
    trials = _fixture_trials(trace, period_s)
    all_points = [[0., *trials[0]['default_guard_pair_V']]]
    for trial in trials: all_points.extend(trial['points'])
    all_points.append([12 * period_s, *trials[0]['default_guard_pair_V']])
    need(all(a[0] < b[0] for a, b in zip(all_points, all_points[1:])), 'Nonmonotonic fixture points')
    sources = []
    for side, position in (('p', 1), ('n', 2)):
        sources.append(_wave_card(side, position, all_points))
    output = []
    for row in rows:
        if row == original:
            output.extend(sources)
            row = 'XCMP1 (diag_p diag_n vdd vdd clk1 q1p q1n) SAR_CMP'
        if row.startswith('save '): row += ' diag_p diag_n'
        output.append(row)
    return ('\n'.join(output) + '\n').encode('ascii'), trials, dict(comparator_input_instances=1,
        ideal_stimulus_sources=2, saved_nodes_added=2, save_rows_changed=1, frames=12, targets=6,
        changed_pulse_rows=0, changed_device_cards=0)


def _sample_grid(time, start, stop):
    need(time[0] <= start < stop <= time[-1], 'Diagnostic window outside raw support')
    return [start, *time[bisect_right(time, start):bisect_left(time, stop)], stop]


def characterize(values, trials, score, vdd=VDD):
    required = {'time', 'diag_p', 'diag_n', 'clk1', 'q1p', 'q1n', 'XCMP1.x', 'XCMP1.y'}
    need(required <= values.keys(), 'Missing required b1 characterization trace')
    time = values['time']; need(len(time) >= 2 and all(a < b for a, b in zip(time, time[1:])), 'Invalid raw time grid')
    need(all(len(values[key]) == len(time) and all(math.isfinite(x) for x in values[key]) for key in required), 'Invalid diagnostic arrays')
    need(len(trials) == 12 and [row['index'] for row in trials] == list(range(12)), 'Expected twelve fixture frames')
    def at(node, instant): return score.interpolate(time, values[node], instant)
    def raw_pair(instant): return [at('q1p', instant), at('q1n', instant)]
    def raw_class(instant): return score.classify(*raw_pair(instant), vdd)
    rows = []
    for trial in trials:
        compare = trial['compare_s']; expected = trial['expected_onset_polarity']
        start, stop = compare - 10 * PS, compare + 46 * PS
        # The strict voltage check uses actual saved observations. Off-grid PWL corners can
        # appear inaccurate after a second interpolation across a deliberately sharp knot.
        overlay_times = list(time[bisect_left(time, start):bisect_right(time, stop)])
        need(len(overlay_times) >= 200, 'Insufficient native saved observations for input overlay')
        errors = [abs(at(node, instant) - _interp(trial['points'], instant, position))
                  for instant in overlay_times for node, position in (('diag_p', 1), ('diag_n', 2))]
        knot_errors = [abs(at(node, instant) - _interp(trial['points'], instant, position))
                       for instant, _, _ in trial['points'] if start <= instant <= stop
                       for node, position in (('diag_p', 1), ('diag_n', 2))]
        reset_at = compare - 10 * PS
        reset = dict(at_s=reset_at, raw_pair_V=raw_pair(reset_at), clock_V=at('clk1', reset_at),
            internal_xy_V=[at('XCMP1.x', reset_at), at('XCMP1.y', reset_at)])
        reset['pass'] = (max(reset['raw_pair_V']) <= .2 * vdd and reset['clock_V'] <= .2 * vdd
                         and min(reset['internal_xy_V']) >= .8 * vdd)
        read_pair = raw_pair(trial['read_s']); observed = score.classify(*read_pair, vdd)
        stable_times = _sample_grid(time, compare + 42 * PS, trial['read_s'])
        stable = all(raw_class(instant) == expected for instant in stable_times)
        arrival_times = _sample_grid(time, compare, trial['read_s'])
        classes = [raw_class(instant) for instant in arrival_times]
        first = next((instant for instant, result in zip(arrival_times, classes) if result == expected), None)
        last = len(classes) - 1
        while last >= 0 and classes[last] == expected: last -= 1
        stable_arrival = arrival_times[last + 1] if last < len(classes) - 1 else None
        rail_margin = min(read_pair[0] - .8 * vdd, .2 * vdd - read_pair[1]) if observed == 1 else min(read_pair[1] - .8 * vdd, .2 * vdd - read_pair[0]) if observed == 0 else None
        rows.append(dict(index=trial['index'], role=trial['role'], mode=trial['mode'], expected_onset_polarity=expected,
            original_read_delay_ps=44, raw_at_read=dict(pair_V=read_pair, classification=observed,
                matches_onset=observed == expected, rail_margin_V=rail_margin),
            stable_expected_42_to_44=stable,
            first_expected_rail_ps=None if first is None else (first - compare) / PS,
            stable_expected_rail_ps=None if stable_arrival is None else (stable_arrival - compare) / PS,
            reset=reset, input_reconstruction_native_samples=len(overlay_times),
            maximum_input_reconstruction_error_V=max(errors), input_reconstruction_valid=max(errors) <= 1e-5,
            maximum_interpolated_knot_error_V=max(knot_errors),
            interpolated_knot_error_is_diagnostic_only=True))
    by_mode = {row['mode']: row for row in rows if row['role'] == 'target'}
    guards = [row for row in rows if row['role'] == 'guard']
    controls = [by_mode['control_positive'], by_mode['control_negative'], *guards]
    valid = (all(row['reset']['pass'] and row['input_reconstruction_valid'] for row in rows)
             and all(row['stable_expected_42_to_44'] for row in controls))
    dynamic = by_mode['dynamic']; held = by_mode['onset_held']
    pair_error = max(abs(a - b) for a, b in zip(dynamic['raw_at_read']['pair_V'], ORIGINAL_READ_PAIR))
    reproduced = dynamic['raw_at_read']['classification'] is None and pair_error <= .05
    mirror = by_mode['dynamic_mirror']; held_mirror = by_mode['onset_held_mirror']
    mirror_pair_error = max(abs(a - b) for a, b in zip(mirror['raw_at_read']['pair_V'], reversed(ORIGINAL_READ_PAIR)))
    mirror_reproduced = mirror['raw_at_read']['classification'] is None and mirror_pair_error <= .05
    separation = valid and reproduced and held['stable_expected_42_to_44']
    corroborated = separation and mirror_reproduced and held_mirror['stable_expected_42_to_44']
    outcome = ('inconclusive_fixture_controls' if not valid else 'inconclusive_dynamic_replay_not_reproduced' if not reproduced
               else 'input_history_separation_mirror_corroborated' if corroborated
               else 'input_history_separation_one_polarity' if separation
               else 'inconclusive_or_insufficient_sampled_onset_overdrive')
    return dict(adc_screen_applicable=False, adc_screen='not_applicable', adc_screen_pass=None,
        trials=rows, controls=dict(required=len(controls), stable_expected_by_42=sum(row['stable_expected_42_to_44'] for row in controls),
            reset_valid=sum(row['reset']['pass'] for row in rows), input_valid=sum(row['input_reconstruction_valid'] for row in rows), valid=valid),
        replay=dict(original_missing_reproduced=reproduced, maximum_original_pair_error_V=pair_error,
            mirror_missing_corroborated=mirror_reproduced, maximum_mirror_pair_error_V=mirror_pair_error),
        outcome=outcome, onset_held_separation=separation, mirror_corroborated=corroborated,
        limits=['Ideal stiff replay removes live input source impedance and loading feedback; matching is required before causal interpretation',
            'Observed rails use original20/80 thresholds; first crossing and sampled stability through+44 are separate',
            'Dynamic onset sign is a diagnostic reference, not an ADC correctness claim; no full-SAR pass is asserted'])

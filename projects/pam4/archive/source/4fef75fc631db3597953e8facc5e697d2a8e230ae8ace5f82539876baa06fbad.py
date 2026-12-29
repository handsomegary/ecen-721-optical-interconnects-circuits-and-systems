"""Small, paired physical observations at the original 12-code SAR7 deadlines."""

from bisect import bisect_left, bisect_right


PS = 1e-12
SCHEMA = 'sar7_transfer_probe_v1'
BITS = tuple(range(6, -1, -1))


def need(ok, message):
    if not ok:
        raise ValueError(message)


def required_nodes():
    names = {'time', 'srcp', 'srcn', 'inp', 'inn', 'mp', 'mn', 'lp', 'ln',
             'sensep', 'sensen', 'rhi', 'rlo', 'conv'}
    for bit in BITS:
        names.update((f'clk{bit}', f'trial{bit}', f'b{bit}p', f'b{bit}n',
                      f'q{bit}p', f'q{bit}n', f'XCMP{bit}.x', f'XCMP{bit}.y'))
    return frozenset(names)


def measure(values, wave, score, formal):
    """Accept already-attested voltage traces; the caller binds RAW/receipt hashes."""
    time = score.validate_trace_arrays(values, required_nodes(), wave['stop_s'], wave['strobe_s'])
    lsb, vdd = wave['lsb_V'], wave['vdd_V']
    need(lsb == .1/128 and vdd > 0 and max(b-a for a,b in zip(time, time[1:])) <= 1.011*wave['strobe_s'],
         'Unexpected full-scale or sparse diagnostic grid')
    need(wave['input_pair'] == ['srcp', 'srcn'] and wave['dac_pair'] == ['mp', 'mn']
         and wave['low_pair'] == ['lp', 'ln'], 'Changed physical polarity or sample pairs')
    need(formal['mode'] == 'full' and len(wave['conversions']) == len(formal['codes'])
         == len(formal['raw_decisions']) == 12, 'Diagnostics require the original full frames')

    def at(node, instant):
        return score.interpolate(time, values[node], instant)

    def pair(pos, neg, instant):
        p, n = at(pos, instant), at(neg, instant)
        return p - n, .5*(p+n)

    def phase(bit, instant, previous):
        held, held_cm = pair('mp', 'mn', instant)
        sense, sense_cm = pair('sensep', 'sensen', instant)
        bottom, bottom_cm = pair(f'b{bit}p', f'b{bit}n', instant)
        ref, ref_cm = pair('rhi', 'rlo', instant)
        need(ref > 0, 'Live reference span collapsed')
        clock, trial, conv = [at(node, instant) for node in (f'clk{bit}', f'trial{bit}', 'conv')]
        previous_error_mV = None
        if previous in (0, 1):
            last, _ = pair(f'b{bit+1}p', f'b{bit+1}n', instant)
            target = -ref if previous else ref
            previous_error_mV = 1000*(last-target)
        return dict(held_lsb=held/lsb, held_cm_V=held_cm, sense_output_in_adc_lsb=sense/lsb,
                    sense_cm_V=sense_cm, clock_V=clock, trial_V=trial, bottom_diff_mV=1000*bottom,
                    bottom_cm_minus_ref_cm_mV=1000*(bottom_cm-ref_cm), reference_span_mV=1000*ref,
                    forced_trial_bottom_error_mV=1000*(bottom+ref) if min(trial, conv) >= .8*vdd else None,
                    prior_accepted_bottom_error_mV=previous_error_mV)

    def first_clock_edge(bit, start, end):
        node = f'clk{bit}'
        threshold = .5*vdd
        last_t, last_v = start, at(node, start)
        # Return only a bracketed rising edge, never an extrapolated event.
        left, right = bisect_right(time, start), bisect_left(time, end)
        for instant in [*time[left:right], end]:
            value = at(node, instant)
            if last_v < threshold <= value:
                return last_t + (instant-last_t)*(threshold-last_v)/(value-last_v)
            last_t, last_v = instant, value
        return None

    frames = []
    for index, (cv, code, raw) in enumerate(zip(wave['conversions'], formal['codes'],
                                                  formal['raw_decisions'], strict=True)):
        target, expected, sample = cv['source_diff_V'], cv['expected_code'], cv['sample_s']
        need(code['conversion'] == raw['conversion'] == cv['index'] == index
             and code['expected_code'] == expected and [t['bit'] for t in cv['trials']] == list(BITS)
             and len(raw['bits_msb_to_lsb']) == 7, 'Changed target, bit order or measurement row')
        source, source_cm = pair('srcp', 'srcn', sample)
        input_node, input_cm = pair('inp', 'inn', sample)
        sampled, sampled_cm = pair('mp', 'mn', sample)
        low, low_cm = pair('lp', 'ln', sample)
        frame = dict(conversion=index, target_code=expected, comparator_code=code['comparator_code'],
                     registered_565_code=code['registered_565_code'], sample_s=sample,
                     target_mV=1000*target, driven_source_mV=1000*source, input_pin_mV=1000*input_node,
                     sampled_held_mV=1000*sampled, sampled_low_bank_mV=1000*low,
                     source_minus_target_lsb=(source-target)/lsb, pin_minus_source_lsb=(input_node-source)/lsb,
                     held_minus_pin_lsb=(sampled-input_node)/lsb, held_minus_target_lsb=(sampled-target)/lsb,
                     low_minus_target_lsb=(low-target)/lsb, source_cm_V=source_cm, pin_cm_V=input_cm,
                     sampled_held_cm_V=sampled_cm, sampled_low_cm_V=low_cm, first_divergence_bit=None, trials=[])
        prefix = 0
        previous = None
        for t, decision in zip(cv['trials'], raw['bits_msb_to_lsb'], strict=True):
            bit, launch, compare, read = t['bit'], t['launch_s'], t['compare_s'], t['read_s']
            pre = t['pre_s']
            need(t['cmp_pair'] == [f'q{bit}p', f'q{bit}n'] and launch <= pre < compare < compare+5*PS < read,
                 'Unexpected diagnostic phase timing')
            q = [at(name, read) for name in t['cmp_pair']]
            need(score.classify(q[0], q[1], vdd) == decision, 'Raw probe differs from formal decision')
            ideal_bit = (expected >> bit) & 1
            if frame['first_divergence_bit'] is None and decision != ideal_bit:
                frame['first_divergence_bit'] = bit
            trial_code = None if prefix is None else prefix + (1 << bit)
            edge = first_clock_edge(bit, launch, read)
            early_end = min(read, compare+15*PS)
            early = [compare, *time[bisect_right(time, compare):bisect_left(time, early_end)], early_end]
            separation = next((instant for instant in early
                               if abs(at(f'XCMP{bit}.y', instant)-at(f'XCMP{bit}.x', instant)) >= .020), None)
            samples = {key: phase(bit, instant, previous) for key, instant in
                       (('pre', pre), ('compare', compare), ('plus5', compare+5*PS), ('read', read))}
            row = dict(bit=bit, target_bit=ideal_bit, decision=decision, q_read_V=q, actual_prefix_code=prefix,
                       prefix_matches_target=(prefix == ((expected >> (bit+1)) << (bit+1))),
                       ideal_trial_code_with_actual_prefix=trial_code,
                       ideal_target_margin_lsb=None if trial_code is None else target/lsb-(trial_code-64),
                       compare_s=compare, read_s=read, launch_to_compare_ps=(compare-launch)/PS,
                       compare_to_read_ps=(read-compare)/PS, measured_clk50_minus_compare_ps=(
                           None if edge is None else (edge-compare)/PS),
                       first_saved_abs_xy_ge_20mV_since_compare_ps=(
                           None if separation is None else (separation-compare)/PS), phases=samples)
            frame['trials'].append(row)
            prefix = None if decision is None or prefix is None else prefix + (decision << bit)
            previous = decision
        need(prefix == code['comparator_code'], 'Diagnostics and original comparator word disagree')
        frames.append(frame)
    return dict(schema=SCHEMA, lsb_V=lsb, vdd_V=vdd, frames=frames,
                interpretation=['Sense amplitude is an output voltage in ADC LSB units; gain is not inverted.',
                    'Ideal margin uses the zero-centered binary quantizer and actual prior raw decisions.',
                    'A live bottom-plate error is a voltage error on the switch, not an input-referred weight.',
                    'Clock crossings are interpolated. Internal separation is a sampled proxy, not a latch decision time.',
                    'These targeted histories do not measure static comparator offset, DNL/INL, yield or BER.'])


def compare(reference, case):
    """Compare the same bit and history in the reference and physical variant."""
    need(reference['schema'] == case['schema'] == SCHEMA and case['lsb_V'] == reference['lsb_V']
         and len(reference['frames']) == len(case['frames']) == 12, 'Incompatible transfer measurements')
    rows = []
    for base, cur in zip(reference['frames'], case['frames'], strict=True):
        need(base['conversion'] == cur['conversion'] and base['target_code'] == cur['target_code']
             and base['target_mV'] == cur['target_mV'], 'Different stimulus history')
        bits = {0}
        bits.update(bit for bit in (base['first_divergence_bit'], cur['first_divergence_bit']) if bit is not None)
        for bit in sorted(bits, reverse=True):
            first, second = base['trials'][6-bit], cur['trials'][6-bit]
            need(first['bit'] == second['bit'] == bit, 'Misaligned comparator slice')
            rows.append(dict(conversion=cur['conversion'], bit=bit, baseline_decision=first['decision'],
                variant_decision=second['decision'], baseline_first_divergence=base['first_divergence_bit'],
                variant_first_divergence=cur['first_divergence_bit'], comparable_prefix=(
                    first['actual_prefix_code'] is not None and first['actual_prefix_code'] == second['actual_prefix_code']),
                delta_sample_error_lsb=cur['held_minus_target_lsb']-base['held_minus_target_lsb'],
                delta_compare_held_lsb=second['phases']['compare']['held_lsb']-first['phases']['compare']['held_lsb'],
                delta_compare_sense_adc_lsb=(second['phases']['compare']['sense_output_in_adc_lsb']
                                               -first['phases']['compare']['sense_output_in_adc_lsb']),
                delta_plus5_held_lsb=second['phases']['plus5']['held_lsb']-first['phases']['plus5']['held_lsb']))
    return dict(schema=SCHEMA+'_paired', rows=rows)

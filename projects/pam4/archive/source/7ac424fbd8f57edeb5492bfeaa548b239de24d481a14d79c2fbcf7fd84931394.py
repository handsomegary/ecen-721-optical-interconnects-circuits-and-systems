"""Collect resolved decisions and analog settling from the 7-bit SAR smoke bench."""

from bisect import bisect_left, bisect_right
from collections.abc import Mapping
import math


def interpolate(time, trace, at):
    """Interpolate an observation within an admitted transient."""
    if not time[0] <= at <= time[-1]:
        raise ValueError('Observation outside saved transient')
    index = bisect_left(time, at)
    if time[index] == at:
        return trace[index]
    before = index - 1
    weight = (at-time[before])/(time[index]-time[before])
    return trace[before] + weight*(trace[index]-trace[before])


def classify(high_output, low_output, vdd):
    """Use the historical r5 20/80% rails as an evidence check for resolution."""
    if high_output >= .8*vdd and low_output <= .2*vdd:
        return 1
    if low_output >= .8*vdd and high_output <= .2*vdd:
        return 0
    return None


def rail_exit(time, values, pair, lo, hi, vdd):
    """Return final logic and first saved sample that remains at that logic until read."""
    high, low = (values[name] for name in pair)
    final = classify(interpolate(time, high, hi), interpolate(time, low, hi), vdd)
    if final is None:
        return None, None
    first, last = bisect_left(time, lo), bisect_right(time, hi)
    stable = None
    for index in range(last-1, first-1, -1):
        if classify(high[index], low[index], vdd) != final:
            break
        stable = time[index]
    return final, stable


def differential(time, values, pair, at):
    pos, neg = (interpolate(time, values[name], at) for name in pair)
    return pos-neg, (pos+neg)/2


def signed_diff_trace(time, values, pair, lo, hi):
    """Evaluate the differential and common mode at the saved interior and endpoints."""
    p, n = (values[name] for name in pair)
    start = differential(time, values, pair, lo)
    finish = differential(time, values, pair, hi)
    first, last = bisect_right(time, lo), bisect_left(time, hi)
    middle = [(p[k]-n[k], (p[k]+n[k])/2) for k in range(first,last)]
    return [start, *middle, finish]


def validate_trace_arrays(values, required, t_stop_s, strobe_s=0.):
    missing = set(required).difference(values)
    if missing:
        raise ValueError('Missing saved traces: '+', '.join(sorted(missing)))
    time = values['time']
    if len(time) < 2 or any(not math.isfinite(t) for t in time):
        raise ValueError('Expected a finite time sweep')
    if any(new <= old for old,new in zip(time,time[1:])):
        raise ValueError('Expected a strictly increasing time sweep')
    # A strobe-only transient can stop at the last grid point before t_stop.
    if not math.isclose(time[-1], t_stop_s, rel_tol=1e-8, abs_tol=max(strobe_s*1.01,1e-17)):
        raise ValueError('Saved transient does not reach the requested stop time')
    for name in required:
        if len(values[name]) != len(time) or any(not math.isfinite(v) for v in values[name]):
            raise ValueError('Incomplete or nonfinite saved trace: '+name)
    return time


def required_traces(protocol):
    names = {'time', *protocol['input_pair'], *protocol['dac_pair']}
    if 'low_pair' in protocol:
        names.update(protocol['low_pair'])
    for conversion in protocol['conversions']:
        for trial in conversion['trials']:
            names.update(trial['cmp_pair'])
        if 'code_pairs' in conversion:
            for pair in conversion['code_pairs']:
                names.update(pair)
    return names


def measure(waveform, protocol):
    """Report code correctness and whether each physical comparator resolved in time."""
    values = waveform if isinstance(waveform, Mapping) else waveform.values
    vdd, lsb = protocol['vdd_V'], protocol['lsb_V']
    if not math.isfinite(vdd) or vdd <= 0 or not math.isfinite(lsb) or lsb <= 0:
        raise ValueError('Expected positive finite VDD and LSB')
    if not protocol['conversions']:
        raise ValueError('Need at least one conversion to measure')
    t_stop_s = protocol['stop_s']
    time = validate_trace_arrays(values, required_traces(protocol), t_stop_s, protocol.get('strobe_s',0.))
    dac = protocol['dac_pair']
    result = []
    for index, conversion in enumerate(protocol['conversions']):
        if index != conversion['index']:
            raise ValueError('Expected contiguous conversion indices')
        trial_bits = [trial['bit'] for trial in conversion['trials']]
        if trial_bits != [6,5,4,3,2,1,0]:
            raise ValueError('Expected seven trials in descending significance')
        expected_code = conversion['expected_code']
        if type(expected_code) is not int or not 0 <= expected_code < 128:
            raise ValueError('Expected a 7-bit reference code')
        target_diff = conversion['source_diff_V']
        if not math.isfinite(target_diff):
            raise ValueError('Expected a finite ideal differential input')
        sample_s = conversion['sample_s']
        input_diff, input_cm = differential(time, values, protocol['input_pair'], sample_s)
        sampled_diff, sampled_cm = differential(time, values, dac, sample_s)
        trials = []
        previous = sample_s
        code = 0
        complete = True
        for trial in conversion['trials']:
            launched, before, compare, read = (trial[key] for key in ('launch_s','pre_s','compare_s','read_s'))
            if not previous < launched <= before < compare < read <= conversion['end_s']:
                raise ValueError('Overlapping or nonchronological SAR trial windows')
            bit = trial['bit']
            decision, stable = rail_exit(time,values,trial['cmp_pair'],compare,read,vdd)
            pre_compare_output = classify(*(interpolate(time,values[n],before) for n in trial['cmp_pair']),vdd)
            residue, cm = differential(time,values,dac,before)
            samples = signed_diff_trace(time,values,dac,before,read)
            end_diff, end_cm = samples[-1]
            local_sign = int(residue > 0) if residue else None
            if decision is None:
                complete = False
            else:
                code |= decision << bit
            trials.append(dict(bit=bit,decision=decision,expected_bit=(expected_code>>bit)&1,
                               residue_prelaunch_V=residue,dac_common_mode_prelaunch_V=cm,
                               dac_residue_at_read_V=end_diff,dac_common_mode_at_read_V=end_cm,
                               peak_dac_residue_excursion_during_trial_V=max(abs(x-residue) for x,_ in samples),
                               peak_dac_common_mode_excursion_during_trial_V=max(abs(x-cm) for _,x in samples),
                               comparator_agrees_with_prelaunch_residue_sign=(decision==local_sign)
                                   if decision is not None and local_sign is not None else None,
                               comparator_already_complementary_before_clock=pre_compare_output is not None,
                               stable_rail_delay_s=None if stable is None else stable-compare,
                               compare_to_read_s=read-compare,
                               dac_trial_settle_window_s=before-launched))
            previous = read
        decoded = code if complete else None
        output_code = None
        if 'code_pairs' in conversion:
            pairs = conversion['code_pairs']
            if len(pairs) != 7:
                raise ValueError('Expected seven registered output bit pairs')
            output_bits = [classify(*(interpolate(time, values[n], conversion['end_s']) for n in pair), vdd)
                           for pair in pairs]
            output_code = None if None in output_bits else sum(b << k for k,b in enumerate(reversed(output_bits)))
        final_dac_diff,final_dac_cm = differential(time,values,dac,conversion['end_s'])
        result.append(dict(index=index, scored=conversion.get('score',True),
                           expected_code=expected_code, observed_comparator_code=decoded,
                           registered_output_observed='code_pairs' in conversion,
                           observed_registered_code=output_code, target_input_diff_V=target_diff,
                           sample_input_diff_V=input_diff,
                           sample_input_common_mode_V=input_cm, sample_dac_diff_V=sampled_diff,
                           sample_dac_common_mode_V=sampled_cm, sample_diff_error_LSB=(sampled_diff-input_diff)/lsb,
                           sample_dac_error_from_target_LSB=(sampled_diff-target_diff)/lsb,
                           final_dac_residue_V=final_dac_diff,
                           final_dac_common_mode_V=final_dac_cm,
                           final_dac_common_mode_change_from_sample_V=final_dac_cm-sampled_cm,
                           trial_results=trials))
        if 'low_pair' in protocol:
            low_diff,low_cm = differential(time,values,protocol['low_pair'],sample_s)
            result[-1].update(sample_low_diff_V=low_diff,sample_low_common_mode_V=low_cm,
                              sample_low_error_from_target_LSB=(low_diff-target_diff)/lsb)
    included = [row for row in result if row['scored']]
    if not included:
        raise ValueError('Need at least one scored conversion')
    unresolved = sum(row['observed_comparator_code'] is None or
                     (row['registered_output_observed'] and row['observed_registered_code'] is None)
                     for row in included)
    wrong = sum(any(code is not None and code != row['expected_code'] for code in
                    (row['observed_comparator_code'],row['observed_registered_code'])) for row in included)
    return dict(status='measured',tested_conversions=len(included),unresolved_conversions=unresolved,
                wrong_conversions=wrong,logic_smoke_pass=unresolved==wrong==0,
                decision_rail_levels_V=[.2*vdd,.8*vdd],conversions=result)


def measure_psf(path, protocol, parse=None):
    """Measure a native transient using the admitted Spectre ASCII parser."""
    if parse is None:
        from gm_switch64_psf import parse_selected
        parse = parse_selected
    data = parse(path, required_traces(protocol))
    if data.sweep_names != ['time'] or data.unit('time') != 's':
        raise ValueError('Native transient must declare a time sweep in seconds')
    return dict(measure(data,protocol),raw_sha256=data.sha256)

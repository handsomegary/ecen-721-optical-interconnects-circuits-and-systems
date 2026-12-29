"""Focused probe tests on deterministic waveforms with known aperture and read signs."""

from array import array
from bisect import bisect_left
import copy
import unittest

import metrics


class Score:
    @staticmethod
    def validate_trace_arrays(values, required, stop, strobe):
        if not required <= values.keys() or values['time'][-1] != stop:
            raise ValueError('Incomplete trace')
        return values['time']

    @staticmethod
    def interpolate(time, values, instant):
        j = bisect_left(time, instant)
        if time[j] == instant:
            return values[j]
        frac = (instant-time[j-1])/(time[j]-time[j-1])
        return values[j-1] + frac*(values[j]-values[j-1])

    @staticmethod
    def classify(p, n, vdd):
        if p >= .8*vdd and n <= .2*vdd:
            return 1
        if n >= .8*vdd and p <= .2*vdd:
            return 0
        return None


def fixture():
    step = metrics.PS
    times = array('d', (i*step for i in range(12*210+1)))
    v = {node: array('d', [0.])*len(times) for node in metrics.required_nodes()}
    v['time'] = times
    lsb = .1/128
    wave = dict(input_pair=['srcp','srcn'], dac_pair=['mp','mn'], low_pair=['lp','ln'],
                lsb_V=lsb, vdd_V=1, strobe_s=step, stop_s=times[-1], conversions=[])
    formal = dict(mode='full', codes=[], raw_decisions=[])
    targets = [64,0,127,31,96,63,65,85,42,1,126,64]
    for i, target in enumerate(targets):
        start = 210*i
        observed = 127 if i == 10 else target
        decisions = [(observed >> bit) & 1 for bit in metrics.BITS]
        desired = (target-63.5)*lsb
        trials = []
        for j, bit in enumerate(metrics.BITS):
            launch = start+12+25*j
            trials.append(dict(bit=bit, launch_s=times[launch], pre_s=times[launch+1], compare_s=times[launch+2],
                               read_s=times[launch+20], cmp_pair=[f'q{bit}p', f'q{bit}n']))
            for k in range(start, start+210):
                v[f'q{bit}p'][k] = decisions[j]
                v[f'q{bit}n'][k] = 1-decisions[j]
                v[f'clk{bit}'][k] = int(k >= launch+3)
                v[f'trial{bit}'][k] = 1
                v[f'b{bit}p'][k] = .43
                v[f'b{bit}n'][k] = .47
                v[f'XCMP{bit}.y'][k] = .03 if k >= launch+6 else 0
        for k in range(start,start+210):
            v['srcp'][k], v['srcn'][k] = .5+desired/2, .5-desired/2
            v['inp'][k], v['inn'][k] = v['srcp'][k], v['srcn'][k]
            v['mp'][k], v['mn'][k] = v['inp'][k]+lsb*.125, v['inn'][k]-lsb*.125
            v['rhi'][k], v['rlo'][k], v['conv'][k] = .47,.43,1
        wave['conversions'].append(dict(index=i, expected_code=target, source_diff_V=desired,
                                        sample_s=times[start+4], trials=trials))
        formal['codes'].append(dict(conversion=i, expected_code=target, comparator_code=observed,
                                    registered_565_code=observed))
        formal['raw_decisions'].append(dict(conversion=i, bits_msb_to_lsb=decisions))
    return v, wave, formal


class TransferMetricsTests(unittest.TestCase):
    def test_signed_aperture_first_wrong_bit_ideal_margin_and_measured_edges(self):
        v, w, f = fixture()
        frames = metrics.measure(v,w,Score,f)['frames']
        self.assertEqual(sum(len(frame['trials']) for frame in frames),84)
        c10 = frames[10]
        self.assertEqual(c10['first_divergence_bit'],0)
        self.assertAlmostEqual(c10['held_minus_target_lsb'],.25)
        self.assertAlmostEqual(c10['source_minus_target_lsb'],0.)
        last = c10['trials'][-1]
        self.assertTrue(last['prefix_matches_target'])
        self.assertEqual(last['ideal_trial_code_with_actual_prefix'],127)
        self.assertAlmostEqual(last['ideal_target_margin_lsb'],-.5)
        self.assertAlmostEqual(last['measured_clk50_minus_compare_ps'],.5)
        self.assertAlmostEqual(last['first_saved_abs_xy_ge_20mV_since_compare_ps'],4.)
        self.assertAlmostEqual(last['phases']['compare']['prior_accepted_bottom_error_mV'],0.)
        self.assertAlmostEqual(last['phases']['compare']['forced_trial_bottom_error_mV'],0.)
        self.assertIsNone(frames[11]['first_divergence_bit'])

    def test_unresolved_prefix_has_no_invented_ideal_threshold_or_prior_target(self):
        values, wave, formal = fixture()
        for k in range(210):
            values['q6p'][k] = values['q6n'][k] = .5
        formal['raw_decisions'][0]['bits_msb_to_lsb'][0] = None
        formal['codes'][0]['comparator_code'] = None
        result = metrics.measure(values,wave,Score,formal)['frames'][0]
        self.assertEqual(result['first_divergence_bit'],6)
        self.assertIsNone(result['trials'][1]['ideal_target_margin_lsb'])
        self.assertIsNone(result['trials'][1]['phases']['compare']['prior_accepted_bottom_error_mV'])

    def test_paired_compare_uses_same_bit_and_flags_different_prefix(self):
        values, wave, formal = fixture()
        ref = metrics.measure(values,wave,Score,formal)
        changed = copy.deepcopy(ref)
        c10 = changed['frames'][10]
        c10['first_divergence_bit'] = 3
        c10['trials'][-1]['actual_prefix_code'] = 122
        c10['trials'][-1]['phases']['compare']['held_lsb'] += .4
        rows = [row for row in metrics.compare(ref,changed)['rows'] if row['conversion']==10]
        self.assertEqual([row['bit'] for row in rows], [3,0])
        self.assertTrue(rows[0]['comparable_prefix'])
        self.assertFalse(rows[1]['comparable_prefix'])
        self.assertAlmostEqual(rows[1]['delta_compare_held_lsb'],.4)

    def test_original_read_disagreement_or_missing_probe_is_rejected(self):
        values, wave, formal = fixture()
        formal['raw_decisions'][10]['bits_msb_to_lsb'][-1] = 0
        with self.assertRaisesRegex(ValueError,'formal decision'):
            metrics.measure(values,wave,Score,formal)
        del values['sensep']
        with self.assertRaisesRegex(ValueError,'Incomplete trace'):
            metrics.measure(values,wave,Score,formal)


if __name__ == '__main__':
    unittest.main()

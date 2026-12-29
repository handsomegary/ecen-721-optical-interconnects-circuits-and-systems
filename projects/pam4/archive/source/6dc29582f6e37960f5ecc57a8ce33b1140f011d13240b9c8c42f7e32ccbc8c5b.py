"""Focused synthetic regression for retained phase, target and prefix semantics."""

from array import array
from bisect import bisect_left
import unittest

import case29_trace_metrics as metrics


class Score:
    @staticmethod
    def classify(p, n, vdd):
        if p >= .8 * vdd and n <= .2 * vdd: return 1
        if n >= .8 * vdd and p <= .2 * vdd: return 0
        return None

    @staticmethod
    def interpolate(time, values, instant):
        i = bisect_left(time, instant)
        if i == 0 or time[i] == instant: return values[i]
        fraction = (instant - time[i - 1]) / (time[i] - time[i - 1])
        return values[i - 1] + fraction * (values[i] - values[i - 1])


def fixture():
    ps = metrics.PS; period = 100 * ps; step = .25 * ps
    time = array('d', (i * step for i in range(4001)))
    values = {key: array('d', [0.] * len(time)) for key in metrics.required_nodes() - {'time'}}
    values['time'] = time
    expected = [42] * 10; conversions = []
    for frame in range(10):
        origin = frame * period; trials = []
        for bit in range(6, -1, -1):
            compare = origin + (10 + (6 - bit) * 10) * ps
            trials.append(dict(bit=bit, cmp_pair=[f'q{bit}p', f'q{bit}n'],
                launch_s=compare - 2 * ps, pre_s=compare - .5 * ps,
                compare_s=compare, read_s=compare + 3 * ps, trial_release_s=compare + 5 * ps))
        conversions.append(dict(index=frame, expected_code=42, sample_s=origin + ps,
            end_s=origin + 90 * ps, trials=trials))
    wave=dict(conversions=conversions, vdd_V=.9, lsb_V=.1/128, period_s=period,
        strobe_s=step, stop_s=time[-1], dac_pair=['mp','mn'], low_pair=['lp','ln'])
    for i, instant in enumerate(time):
        frame = min(int(instant / period), 9)
        # conversion0 first fails b1; conversion1 first fails b2. Other frames are controls.
        for bit in range(7):
            value = (42 >> bit) & 1
            if (frame, bit) in ((0, 1), (1, 2)): value = 1 - value
            values[f'q{bit}p'][i], values[f'q{bit}n'][i] = ((.85,.05) if value else (.05,.85))
            values[f'XCMP{bit}.x'][i],values[f'XCMP{bit}.y'][i] = ((.05,.85) if value else (.85,.05))
            values[f'c{bit}o'][i],values[f'cb{bit}o'][i],values[f'c{bit}z'][i],values[f'cb{bit}z'][i] = ((.9,0,0,.9) if value else (0,.9,.9,0))
            values[f'b{bit}p'][i],values[f'b{bit}n'][i] = ((.42,.48) if value else (.48,.42))
            values[f'trial{bit}'][i]=.9
        values['rhi'][i],values['rlo'][i],values['conv'][i]=.48,.42,.9
        compare=conversions[frame]['trials'][-1]['compare_s']
        diff = -.001 if instant < compare + 5 * ps else .001
        values['sensep'][i],values['sensen'][i]=.835+diff/2,.835-diff/2
        values['mp'][i],values['mn'][i]=.76+diff/2,.76-diff/2
        values['lp'][i],values['ln'][i]=.45,.45
    return values,wave,expected


class RetainedMetricsTest(unittest.TestCase):
    def test_previous_command_first_wrong_prefix_and_sign_reversal(self):
        values,wave,expected=fixture();result=metrics.characterize(values,wave,Score,expected)
        self.assertEqual(result['summary']['resolved_raw_trials'],70)
        self.assertEqual(result['frames'][0]['first_wrong']['bit'],1)
        self.assertTrue(result['frames'][0]['first_wrong']['prefix_is_ideal'])
        b0=next(r for r in result['focus_trials'] if r['conversion']==0 and r['bit']==0)
        self.assertFalse(b0['prefix_is_ideal'])
        self.assertTrue(b0['early_sense_changes_sign'])
        self.assertEqual([r['sign'] for r in b0['early_sense_polarity_runs']],[-1,1])
        previous=b0['phases']['compare']['previous_reference']
        self.assertEqual(previous['prior_original_read_decision'],0)
        self.assertEqual(previous['wanted_from_prior_raw'],'Z')
        self.assertEqual(previous['command'],'Z')
        self.assertEqual(previous['target_bottom_pair_V'],[.48,.42])
        self.assertAlmostEqual(previous['common_mode_error_V'],0.)
        self.assertEqual(b0['phases']['compare']['current_reference']['wanted_from_current_trial'],'O')
        self.assertNotIn('wanted_from_prior_raw',b0['phases']['compare']['current_reference'])
        self.assertIn('previous_release',b0['phases'])
        b1=next(r for r in result['focus_trials'] if r['conversion']==1 and r['bit']==1)
        self.assertEqual(b1['phases']['compare']['previous_reference']['wanted_from_prior_raw'],'O')
        self.assertEqual(b1['phases']['compare']['previous_reference']['target_bottom_pair_V'],[.42,.48])
        self.assertFalse(b1['prefix_is_ideal'])
        self.assertEqual(result['frames'][2]['cmp_code'],42)
        self.assertIsNone(result['frames'][2]['first_wrong'])

    def test_missing_trace_fails_closed(self):
        values,wave,expected=fixture();del values['XCMP0.x']
        with self.assertRaisesRegex(ValueError,'Missing selected'):
            metrics.characterize(values,wave,Score,expected)


if __name__=='__main__':unittest.main()

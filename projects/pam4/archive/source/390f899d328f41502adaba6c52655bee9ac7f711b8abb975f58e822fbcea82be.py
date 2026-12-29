"""Exercise the score collector with synthetic 7-bit timelines and known errors."""

from copy import deepcopy
from types import SimpleNamespace
import unittest

import sar7_score


def smoke_fixture():
    stop = 160e-12
    time = [k*1e-12 for k in range(161)]
    values = {'time':time}
    for name in ('in_p','in_n','dac_p','dac_n'):
        values[name] = [.45]*len(time)
    protocol = dict(vdd_V=.9,lsb_V=.001,stop_s=stop,input_pair=['in_p','in_n'],
                    dac_pair=['dac_p','dac_n'],conversions=[])
    for index, code in enumerate((0b0101010,0b1010101)):
        start = 80*index
        ideal_diff = (code-63.5)*.001
        conversion = dict(index=index,expected_code=code,source_diff_V=ideal_diff,
                          sample_s=(start+2)*1e-12,end_s=(start+77)*1e-12,trials=[],code_pairs=[])
        for pair, shift in ((protocol['input_pair'],0.),(protocol['dac_pair'],.00025)):
            values[pair[0]][start+2] = .45 + (ideal_diff+shift)/2
            values[pair[1]][start+2] = .45 - (ideal_diff+shift)/2
        for bit in range(6,-1,-1):
            launch = start+5+10*(6-bit)
            bit_value = (code >> bit) & 1
            pair = [f'cmp{bit}p',f'cmp{bit}n']
            registered = [f'bit{bit}p',f'bit{bit}n']
            conversion['code_pairs'].append(registered)
            conversion['trials'].append(dict(bit=bit,launch_s=(launch-2)*1e-12,pre_s=(launch-1)*1e-12,
                                             compare_s=launch*1e-12,
                                             read_s=(launch+6)*1e-12,cmp_pair=pair))
            for name,v in zip(pair,(.9*bit_value,.9*(1-bit_value))):
                trace = values.setdefault(name,[.45]*len(time))
                for k in range(launch+3,launch+7):
                    trace[k] = v
            for name,v in zip(registered,(.9*bit_value,.9*(1-bit_value))):
                values.setdefault(name,[.45]*len(time))[start+77] = v
            residue = .0005*(2*bit_value-1)
            # Follow the comparator's intended sign, with a 0.5-mV CM step
            # during evaluation. The reported excursion should see the step.
            for k in range(launch-1,launch+7):
                cm = .45 + (.0005 if k >= launch+2 else 0.)
                values['dac_p'][k] = cm + residue/2
                values['dac_n'][k] = cm - residue/2
        protocol['conversions'].append(conversion)
    return values, protocol


class Sar7ScoreTests(unittest.TestCase):
    def test_decode_every_bit_both_ways_and_track_cm_excursion(self):
        values, protocol = smoke_fixture()
        data = sar7_score.measure(values,protocol)
        self.assertTrue(data['logic_smoke_pass'])
        self.assertEqual([r['observed_comparator_code'] for r in data['conversions']],[42,85])
        self.assertEqual([r['observed_registered_code'] for r in data['conversions']],[42,85])
        for row in data['conversions']:
            self.assertAlmostEqual(row['sample_diff_error_LSB'],.25)
            for bit in row['trial_results']:
                self.assertAlmostEqual(bit['stable_rail_delay_s'],3e-12,places=18)
                self.assertTrue(bit['comparator_agrees_with_prelaunch_residue_sign'])
                self.assertAlmostEqual(bit['peak_dac_common_mode_excursion_during_trial_V'],.0005)

    def test_wrong_bit_and_unresolved_are_distinct(self):
        values, protocol = smoke_fixture()
        for k in range(8,12):
            values['cmp6p'][k],values['cmp6n'][k] = .9,0.
        for k in range(88,92):
            values['cmp6p'][k] = values['cmp6n'][k] = .45
        report = sar7_score.measure(values,protocol)
        self.assertFalse(report['logic_smoke_pass'])
        self.assertEqual((report['wrong_conversions'],report['unresolved_conversions']),(1,1))
        first,second = report['conversions']
        self.assertEqual(first['observed_comparator_code'],106)
        self.assertFalse(first['trial_results'][0]['comparator_agrees_with_prelaunch_residue_sign'])
        self.assertIsNone(second['observed_comparator_code'])
        self.assertIsNone(second['trial_results'][0]['stable_rail_delay_s'])

    def test_active_registered_code_must_agree_with_comparator(self):
        values, protocol = smoke_fixture()
        values['bit0p'][77],values['bit0n'][77] = .9,0.
        data = sar7_score.measure(SimpleNamespace(values=values),protocol)
        self.assertFalse(data['logic_smoke_pass'])
        self.assertEqual(data['conversions'][0]['observed_comparator_code'],42)
        self.assertEqual(data['conversions'][0]['observed_registered_code'],43)
        self.assertEqual(data['wrong_conversions'],1)

    def test_missing_array_truncated_trace_and_skipped_bit_rejected(self):
        values, protocol = smoke_fixture()
        truncated = {name:trace[:-1] for name,trace in values.items()}
        with self.assertRaisesRegex(ValueError,'stop time'):
            sar7_score.measure(truncated,protocol)
        with self.assertRaisesRegex(ValueError,'Missing saved traces'):
            sar7_score.measure({n:t for n,t in values.items() if n != 'cmp6p'},protocol)
        skipped = deepcopy(protocol)
        skipped['conversions'][0]['trials'].pop(3)
        with self.assertRaisesRegex(ValueError,'Expected seven trials'):
            sar7_score.measure(values,skipped)


if __name__=='__main__':
    unittest.main()

import math
import re
import unittest

import sar7_native as native
import sar7_run as runner
import sar7_score as scorer


class NativeSliceTests(unittest.TestCase):
    def test_rendered_cases_cover_every_observation(self):
        for case in runner.common.read(runner.PLAN)['cases']:
            with self.subTest(case=case['case_id']):
                bench, generated = runner.build(case)
                deck = bench.decode('ascii')
                wave = generated['wave']
                save, = re.findall(r'^save ([^\n]+)', deck, re.M)
                self.assertEqual(save.split(), wave['saved_signals'])
                self.assertTrue(scorer.required_traces(wave) <= {'time',*save.split()})
                self.assertEqual(deck.count(native.MODEL_TOKEN), 1)
                self.assertEqual(len(re.findall(r'^XCMP\d+ .* SAR_CMP$', deck, re.M)), 7)
                self.assertEqual([row['expected_code'] for row in wave['conversions']], case['pattern_codes'])
                samples = [row['sample_s'] for row in wave['conversions']]
                self.assertTrue(all(math.isclose(b-a,1/1.75e9) for a,b in zip(samples,samples[1:])))
                for row in wave['conversions']:
                    previous = row['sample_s']
                    for trial in row['trials']:
                        self.assertLess(previous,trial['launch_s'])
                        self.assertLess(trial['launch_s'],trial['pre_s'])
                        self.assertLess(trial['pre_s'],trial['compare_s'])
                        self.assertLess(trial['compare_s'],trial['read_s'])
                        self.assertLess(trial['read_s'],trial['trial_release_s'])
                        previous = trial['trial_release_s']
                    self.assertLess(previous,row['end_s'])
                    self.assertLess(row['end_s']-row['sample_s'],wave['period_s'])
                self.assertLess(wave['conversions'][-1]['end_s'],wave['stop_s'])
                self.assertAlmostEqual(wave['stop_s']/wave['strobe_s'],round(wave['stop_s']/wave['strobe_s']))

    def test_unloaded_linear_cdac_code_centers(self):
        main = 15*(native.UNIT+native.UNIT_SHUNT)+native.BRIDGE+native.BRIDGE_SHUNT
        low = 8*(native.UNIT+native.UNIT_SHUNT)+native.BRIDGE+native.BRIDGE_SHUNT
        determinant = main*low-native.BRIDGE**2
        for fs in (.075,.100):
            span, _ = native.nominal_reference(fs)
            def residue(diff, bits):
                # The low dummy remains positive. A retained bit switches both
                # bottom plates to subtract its differential contribution.
                top_charge, low_charge = 0, native.UNIT*span
                for bit, weight in enumerate(native.WEIGHTS):
                    charge = native.UNIT*weight*span*(1-2*(bits>>bit&1))
                    if bit >= 3:
                        top_charge += charge
                    else:
                        low_charge += charge
                return diff+(top_charge*low+low_charge*native.BRIDGE)/determinant

            for target in range(128):
                diff = (target+.5-64)*fs/128
                code = 0
                for bit in native.BITS:
                    trial = code | 1<<bit
                    if residue(diff,trial) > 0:
                        code = trial
                self.assertEqual(code,target)


if __name__ == '__main__':
    unittest.main()

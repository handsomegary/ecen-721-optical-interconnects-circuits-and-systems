import bisect
from hashlib import sha256
import re
import unittest

import ti_design as ti


def pwl(deck, name):
    deck = deck.replace(chr(92)+'\n',' ')
    ports, source = ti._element(deck, name)
    if not source.startswith('vsource type=pwl wave=[') or not source.endswith(']'):
        raise AssertionError(name + ' is not an explicit test waveform')
    nums = list(map(float, source.split('[',1)[1][:-1].split()))
    return nums[::2], nums[1::2]


def value(wave, t):
    ts, vs = wave
    i = bisect.bisect_right(ts, t)
    if i == 0:
        return vs[0]
    if i == len(ts):
        return vs[-1]
    return vs[i-1] + (vs[i]-vs[i-1])*(t-ts[i-1])/(ts[i]-ts[i-1])


class DesignTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.builds = [(p.decode('ascii'), m) for p,m in (ti.build(i) for i in ti.case_ids())]
        cls.base,cls.parent,cls.r5 = ti.parents()

    def test_source_binding_and_eighteen_distinct_physical_cases(self):
        self.assertEqual(sha256(self.base.encode('ascii')).hexdigest(), ti.WIN_INPUT)
        self.assertEqual(len({m['portable_sha256'] for _,m in self.builds}), 18)
        self.assertEqual(ti.case_ids(),tuple(range(18)))
        for i,(text,meta) in enumerate(self.builds):
            self.assertEqual(sha256(text.encode('ascii')).hexdigest(), meta['portable_sha256'])
            self.assertEqual(meta['wave']['conversions'], self.parent['wave']['conversions'])
            self.assertEqual(meta['diagnostic']['case'], ti.case_spec(i))
            for key in ('period_s','strobe_s','stop_s','input_cm_V','vdd_V','lsb_V','fullscale_Vppd'):
                self.assertEqual(meta['wave'][key], self.parent['wave'][key])
        for bad in (-1, 18, True):
            with self.assertRaises(ValueError):
                ti.build(bad)

    def test_winning_slice_components_are_preserved(self):
        def original_rows(text):
            text = text.replace(chr(92)+'\n',' ')
            return [l for l in text.splitlines() if not l.startswith(('V_src','R_inp ','R_inn ','save '))]
        left = original_rows(self.base)
        for deck,meta in self.builds:
            # Remove the one inserted top-level front end, including its proxy
            # subcircuit. All untouched winner text must be byte-for-byte equal.
            prefix, rest = deck.split('subckt TIProxy ',1)
            last='XTIproxy63n '
            tail=rest.split('\n'+last,1)[1].split('\n',1)[1]
            self.assertEqual(original_rows(prefix+tail),left)
            self.assertNotIn('R_inp (srcp inp)', deck)
            self.assertNotIn('R_inn (srcn inn)', deck)
            self.assertLessEqual(max(map(len,deck.splitlines())), max(1200,max(map(len,self.base.splitlines()))+200))
            self.assertEqual(len(re.findall(r'^XTIproxy\d+[pn] ', deck,re.M)), 126)
            for kind in ('MTI1N','MTI1P'):
                self.assertEqual(len(re.findall('^'+kind+r'\d[pn] ',deck,re.M)),16)
            cells = meta['diagnostic']['case']['parallel_cells']
            for kind in ('MTIin','MTItail'):
                self.assertEqual(len(re.findall('^'+kind+r'\d[pn]_\d ',deck,re.M)),16*cells)

    def test_r5_geometry_and_physical_load_degeneration_and_parallel_cells(self):
        for deck,m in self.builds:
            c=m['diagnostic']['case']
            self.assertEqual((c['source_ohm'], c['hold_fF']), (1,5))
            self.assertEqual(ti._element(deck,'RTIinp'),('srcp ti_busp','resistor r=1'))
            self.assertEqual(ti._element(deck,'CTI10p'),('ti_h1p0 0','capacitor c=5e-15'))
            for role,name,ports in [('XSN0p','MTI1N0p','ti_h1p0 ti_phi1_0 ti_busp 0'),
                                    ('XSP0p','MTI1P0p','ti_h1p0 ti_phi1b_0 ti_busp vdd')]:
                self.assertEqual(ti._element(deck,name), (ports,ti._element(self.r5,role)[1]))
            cells = c['parallel_cells']
            circuit = m['diagnostic']['cml']
            self.assertEqual(circuit['pairs_per_bank'], cells)
            self.assertEqual(circuit['source_degeneration_per_pair_ohm'], c['degeneration_ohm'])
            self.assertEqual(circuit['supply_V'], .9)
            self.assertEqual(circuit['target_common_mode_V'], m['wave']['input_cm_V'])
            self.assertEqual(ti._element(deck,'VTIbias'), ('ti_nb 0',f'vsource dc={circuit["tail_gate_bias_V"]}'))
            elements = dict(re.findall(r'^([A-Za-z]\w*) \(([^\n]+)$', deck, re.M))
            for bank in range(8):
                for s, other in (('p','n'),('n','p')):
                    output = 'in'+other if bank==0 else f'ti_buf{other}{bank}'
                    self.assertEqual(elements[f'RTIload{bank}{s}'],
                                     f'vdd {output}) resistor r={c["load_per_cell_ohm"]/cells:g}')
                    self.assertEqual(circuit['load_per_output_ohm'], c['load_per_cell_ohm'] / cells)
                    for cell in range(cells):
                        em=f'ti_emit{s}{bank}_{cell}'
                        self.assertEqual(elements[f'MTIin{bank}{s}_{cell}'],
                                         f'{output} ti_h1{s}{bank} {em} 0) '+ti._element(self.r5,'B0_Fp')[1])
                        self.assertEqual(elements[f'MTItail{bank}{s}_{cell}'],
                                         f'{em} ti_nb 0 0) '+ti._element(self.r5,'B0_Tp')[1])
                        self.assertEqual(elements[f'RTIdeg{bank}_{cell}'],
                                         f'ti_emitp{bank}_{cell} ti_emitn{bank}_{cell}) resistor r={c["degeneration_ohm"]}')
            self.assertEqual(ti._element(deck,'Cbridge'), ('m l',ti._element(self.base,'Cbridgep')[1]))
            self.assertEqual(ti._element(deck,'Cunit0'), ('l refcm',ti._element(self.base,'Cunit0p')[1]))

    def test_physical_groups_cover_three_histories(self):
        expected = {'L1000_D250_X1','L1100_D250_X1','L1200_D250_X1',
                    'L1100_D125_X1','L1100_D250_X2','L1100_D125_X2'}
        groups = {}
        for _, meta in self.builds:
            spec = meta['diagnostic']['case']
            groups.setdefault(spec['hardware_group'], []).append(spec['stimulus'])
        self.assertEqual(set(groups), expected)
        for histories in groups.values():
            self.assertEqual(histories, ['plateau','alternate','multilevel'])

    def test_selected_slot_original_voltage_and_nonconstant_neighbors(self):
        for deck,m in self.builds:
            pos,neg = pwl(deck,'V_srcp'),pwl(deck,'V_srcn')
            diag=m['diagnostic']
            diff=lambda t:value(pos,t)-value(neg,t)
            for aperture,target in zip(diag['aperture_s'],diag['source_targets_V'],strict=True):
                for delta in (-1e-12,0.,1e-12):
                    self.assertAlmostEqual(diff(aperture+delta),target,places=12)
                    self.assertAlmostEqual((value(pos,aperture+delta)+value(neg,aperture+delta))/2,
                                           m['wave']['input_cm_V'],places=12)
            if diag['case']['stimulus']!='plateau':
                samples=[round(diff(diag['aperture_s'][0]+k*ti.UI),5) for k in range(1,64)]
                self.assertGreaterEqual(len(set(samples)),2 if diag['case']['stimulus']=='alternate' else 8)
                targets=[cv['expected_code'] for cv in m['wave']['conversions']]
                for slot in range(-4, 64*len(targets)):
                    aperture=ti.APERTURE+slot*ti.UI
                    if aperture > m['wave']['stop_s']:
                        break
                    expected=ti._slot_code(slot,diag['case']['stimulus'],targets)
                    self.assertAlmostEqual(diff(aperture)/m['wave']['lsb_V']+63.5,expected,places=9)

    def test_measured_clock_phase_map_wraparound_and_slot_proxy(self):
        deck,m=self.builds[0]
        for g in range(8):
            w=pwl(deck,f'Vti_phi1_{g}')
            wb=pwl(deck,f'Vti_phi1b_{g}')
            falls=[]
            for i in range(1,len(w[0])):
                if w[1][i-1]>.45 and w[1][i]<.45:
                    t=(w[0][i]+w[0][i-1])/2
                    if t < m['wave']['stop_s']:
                        falls.append(t)
            expected=[ti.APERTURE+g*ti.UI+q*ti.BANK for q in range(-2,110)
                      if 0 < ti.APERTURE+g*ti.UI+q*ti.BANK < m['wave']['stop_s']]
            self.assertEqual(len(falls),len(expected))
            for nominal,measured in zip(expected,falls):
                self.assertAlmostEqual(nominal,measured,places=19)
                self.assertAlmostEqual(value(wb,nominal),.45,places=9)
        for lane in (1,7,8,63):
            g=lane%8
            node='inp' if g==0 else 'ti_bufp'+str(g)
            self.assertEqual(ti._element(deck,f'XTIproxy{lane}p')[0].split()[0], node)
            for name,close in [('tm',65e-12),('tl',55e-12)]:
                wave=pwl(deck,f'Vti_{name}_{lane}')
                for q in (0,3,9):
                    t=close+lane*ti.UI+q*ti.FRAME
                    self.assertAlmostEqual(value(wave,t),.45,places=9)
                    self.assertGreater(value(wave,t-.6e-12),.89)
                    self.assertLess(value(wave,t+.6e-12),.01)


if __name__=='__main__':
    unittest.main()


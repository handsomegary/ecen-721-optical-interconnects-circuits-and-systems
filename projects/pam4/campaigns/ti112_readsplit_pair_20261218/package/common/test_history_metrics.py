import unittest
import json
from copy import deepcopy
from pathlib import Path
import history_metrics as m
import bridge_direct as q
from test_bridge_direct import fixture


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.data=json.loads(Path(m.__file__).with_name('history_vectors.json').read_bytes())['cases']
        self.base=q.reference()[0]

    def test_reproduce_previous(self):
        expected=((4.31634,3.52154,2),(2.87096,2.33526,8),(4.97322,4.02381,1),(3.28499,2.65459,8))
        for i,(g,n,k) in zip(('1','2','4','5'),expected,strict=True):
            refs=self.data[i]
            p=m.evaluate(refs['DIAGX2'],refs)['points']['55']
            self.assertAlmostEqual(p['M_lsb'],g,5)
            self.assertAlmostEqual(p['M_NEUTX2_lsb'],n,5)
            self.assertEqual(p['peak']['slot'],k)
            self.assertEqual(m.evaluate(refs['CAPX2'],refs)['points']['65']['M_lsb'],0.)
            self.assertFalse(m.evaluate(refs['RETX2'],refs)['points']['55']['below_RETX2'])

    def test_same_signed_slot(self):
        report=q.compare(fixture(),self.base)
        cases=deepcopy(report['cases'])
        for i in (1,2,4,5):
            for j,s in enumerate(cases[i]['slots']):
                for t in m.POINTS:
                    s['trial']['values']['hold'+t+'_lsb']=self.data[str(i)]['NEUTX2'][t][j]
        result=m.summarize(cases,q.TARGETS)['cases']
        for i in ('1','2','4','5'):
            for t in ('55','65'):
                r=result[i]['points'][t]
                self.assertEqual(r['M_lsb'],r['M_NEUTX2_lsb'])
                self.assertFalse(r['below_NEUTX2'])
        cases[3]['slots'][8]['trial']['values']['hold65_lsb']+=10.
        p=m.summarize(cases,q.TARGETS)['cases']['5']['points']['65']
        self.assertAlmostEqual(p['signed_E_lsb'][8],result['5']['points']['65']['signed_E_lsb'][8]-10.)
        self.assertEqual(p['peak']['slot'],8)

    def test_integrity(self):
        cases=q.compare(fixture(),self.base)['cases']
        for v in (float('inf'),float('nan')):
            with self.assertRaises(ValueError):
                m.peak([0.]*11+[v])
        cases[1]['slots'][1]['retx2']['values']['hold38_lsb']+=.1
        with self.assertRaises(ValueError):
            m.summarize(cases,q.TARGETS)
        cases[0]['slots'].reverse()
        with self.assertRaises(ValueError):
            m.summarize(cases,q.TARGETS)

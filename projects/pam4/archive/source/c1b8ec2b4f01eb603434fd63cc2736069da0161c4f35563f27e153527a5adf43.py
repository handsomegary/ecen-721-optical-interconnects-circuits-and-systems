"""Synthetic compact-only plotting tests. Temporary fixtures are not packaged demos."""
import copy
import csv
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "analysis"))
import plot_compact_results as plots
import plot_offline_eye as offline


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_fixture(root, *, available=True, shifted_voltage=0.):
    root.mkdir()
    n=64;origin=10e-9;ui=plots.UI_S
    held=root/'measurements.held_samples.csv';short=root/'measurements.short_waveform.csv'
    results={};labels=np.resize(np.array([-3.,-1.,1.,3.]),n)
    with held.open('w',encoding='utf-8',newline='')as stream:
        writer=csv.writer(stream);writer.writerow(plots.HELD_FIELDS)
        for point,lag,gain in [('primary',1,.01),('secondary',3,.007)]:
            voltage=labels*gain+np.linspace(-.0001,.0001,n)
            times=origin+np.arange(n)*ui
            results[point]={'sample_count':n,'integer_symbol_lag':lag,'first_read_s':float(times[0]),
                            'last_read_s':float(times[-1]),'held_min_V':float(voltage.min()),'held_max_V':float(voltage.max())}
            for i,(v,label,time)in enumerate(zip(voltage,labels,times)):
                writer.writerow([point,i,1152+i,1152+i+lag,time,time-1.5e-12,i%(8 if point=='primary' else 64),v,label,round(v/.001)*.001])
    held_binding={'path':'/original/guest/run/measurements.held_samples.csv','bytes':held.stat().st_size,
                  'rows':2*n,'sha256':digest(held),'units':'voltage V differential; time s; integer symbol indices'}
    short_binding={'available':False,'reason':'synthetic missing-native-node test'}
    if available:
        times=origin+np.arange(513)*ui/8
        phase=(times-origin)/ui
        output=.02*np.sin(np.pi*(phase+shifted_voltage))
        with short.open('w',encoding='utf-8',newline='')as stream:
            writer=csv.writer(stream);writer.writerow(plots.SHORT_FIELDS)
            writer.writerows(zip(times,output,.6+.001*np.cos(phase),.03*np.sin(np.pi*phase),.5+.5*np.cos(np.pi*phase/4)))
        short_binding={'available':True,'path':str(short),'bytes':short.stat().st_size,'rows':len(times),
            'sha256':digest(short),'columns':list(plots.SHORT_FIELDS),'units':plots.SHORT_UNITS,
            'window_s':[float(times[0]),float(times[-1])],'duration_UI':64,'native_interior_strobe_rows':511,
            'selection':'Predeclared first64UI from frozen expected validation primary read; identical for every case.'}
    doc={'format':plots.FORMAT,'status':'completed_frozen_numerical_diagnostic','measurement_complete':True,
         'validation_fitting_performed':False,'complete_ADC_verified':False,
         'units':{'time':'s','held_voltage':'V differential'},
         'case':{'case_id':'SYNTHETIC_ONLY','kind':'pam4_noiseless','delta_ui':0.,'noise_seed':None},
         'validation_label_index_range':[1152,1152+n-1],'results':results,
         'held_sample_csv':held_binding,'short_waveform_csv':short_binding}
    (root/'measurements.json').write_text(json.dumps(doc),encoding='utf-8')
    return doc


class CompactPlotTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name);self.run=self.base/'run'
        self.doc=write_fixture(self.run)

    def update(self):
        (self.run/'measurements.json').write_text(json.dumps(self.doc),encoding='utf-8')

    def test_reads_exactly_three_compact_artifacts_and_no_raw(self):
        (self.run/'raw').mkdir();(self.run/'raw'/'DO_NOT_READ.tran').write_text('SENTINEL',encoding='utf-8')
        called=[];real=plots._read_bounded
        def tracked(path):called.append(Path(path));return real(path)
        with mock.patch.object(plots,'_read_bounded',side_effect=tracked):data=plots.read_compact(self.run)
        self.assertEqual({p.name for p in called},{'measurements.json','measurements.held_samples.csv','measurements.short_waveform.csv'})
        self.assertEqual(len(data.held['primary']),64)
        self.assertEqual(len(data.held['secondary']),64)

    def test_fixed_phase_windows_do_not_align_to_voltage_data(self):
        first=plots.read_compact(self.run)
        other=self.base/'other';write_fixture(other,shifted_voltage=.37)
        second=plots.read_compact(other)
        origin_a,a=plots.phase_windows(first.short,'AFE_differential_V')
        origin_b,b=plots.phase_windows(second.short,'AFE_differential_V')
        self.assertEqual(origin_a,origin_b)
        self.assertEqual(len(a),63)
        for (phase_a,_),(phase_b,_)in zip(a,b):
            np.testing.assert_array_equal(phase_a,phase_b)
            self.assertAlmostEqual(phase_a[0],0);self.assertAlmostEqual(phase_a[-1],2)
        self.assertFalse(np.allclose(a[0][1],b[0][1]))

    def test_hash_and_truncation_rejected(self):
        held=self.run/'measurements.held_samples.csv';held.write_bytes(held.read_bytes()+b'bad\n')
        with self.assertRaisesRegex(ValueError,'SHA mismatch'):plots.read_compact(self.run)
        self.doc['held_sample_csv']['sha256']=digest(held);self.doc['held_sample_csv']['bytes']=held.stat().st_size;self.update()
        with self.assertRaisesRegex(ValueError,'row count'):plots.read_compact(self.run)

    def test_wrong_units_and_nonfinite_values_rejected(self):
        self.doc['units']['time']='ps';self.update()
        with self.assertRaisesRegex(ValueError,'units'):plots.read_compact(self.run)
        self.doc['units']['time']='s';self.update()
        short=self.run/'measurements.short_waveform.csv'
        rows=list(csv.reader(short.read_text(encoding='utf-8').splitlines()));rows[2][1]='NaN'
        with short.open('w',encoding='utf-8',newline='')as f:csv.writer(f).writerows(rows)
        self.doc['short_waveform_csv']['sha256']=digest(short);self.doc['short_waveform_csv']['bytes']=short.stat().st_size;self.update()
        with self.assertRaisesRegex(ValueError,'Nonfinite'):plots.read_compact(self.run)

    def test_original_descriptor_without_bytes_still_requires_hash_and_rows(self):
        del self.doc['held_sample_csv']['bytes'];del self.doc['short_waveform_csv']['bytes'];self.update()
        data=plots.read_compact(self.run)
        self.assertFalse(data.provenance['held_sample_csv']['declared_bytes_verified'])
        self.assertFalse(data.provenance['short_waveform_csv']['declared_bytes_verified'])

    def test_missing_short_clip_is_reported_without_inventing_eye(self):
        self.doc['short_waveform_csv']={'available':False,'reason':'Required saved nodes unavailable'};self.update()
        result=plots.render(self.run,self.base/'out_missing')
        self.assertEqual(result['analog_eye']['status'],'unavailable')
        self.assertIn('unavailable',result['analog_eye']['reason'])
        self.assertFalse((self.base/'out_missing'/'fixed_phase_analog_eye.png').exists())

    def test_rendered_statistics_are_sampled_only_and_input_is_unchanged(self):
        before={p.name:digest(p)for p in self.run.iterdir()if p.is_file()}
        out=self.base/'plots';result=plots.render(self.run,out)
        self.assertEqual(result['analog_eye']['overlapping_two_UI_windows'],63)
        self.assertFalse(result['post_FFE_continuous_eye_available']);self.assertFalse(result['long_time_BER_evidence'])
        self.assertEqual(sum(x['count']for x in result['distribution']['primary']['classes']),64)
        self.assertEqual(result['distribution']['primary']['units'],'V differential; counts')
        self.assertEqual((out/'sampled_level_distribution.png').read_bytes()[:8],b'\x89PNG\r\n\x1a\n')
        self.assertEqual((out/'fixed_phase_analog_eye.png').read_bytes()[:8],b'\x89PNG\r\n\x1a\n')
        self.assertIn('64 UI',json.dumps(result['limitations']))
        self.assertEqual(before,{p.name:digest(p)for p in self.run.iterdir()if p.is_file()})
        with self.assertRaisesRegex(ValueError,'new or empty'):plots.render(self.run,out)

    def test_frozen_lag_and_data_hiding_range_rejected(self):
        self.doc['results']['secondary']['integer_symbol_lag']=2;self.update()
        with self.assertRaisesRegex(ValueError,'lag'):plots.read_compact(self.run)
        self.doc['results']['secondary']['integer_symbol_lag']=3;self.update()
        with self.assertRaisesRegex(ValueError,'hide'):plots.render(self.run,self.base/'too_narrow',voltage_limit_V=.001)

    def test_offline_eye_deembeds_only_one_known_tau0_and_fixed_256UI(self):
        ui=plots.UI_S;t=np.arange(610*8)*ui/8;tau0=2*ui
        first=SimpleNamespace(time_s=t,vd_V=np.sin(2*np.pi*(t-tau0)/ui))
        shifted=SimpleNamespace(time_s=t,vd_V=np.sin(2*np.pi*((t-tau0)/ui+.37)))
        a=offline.fixed_windows(first,tau0,200,256);b=offline.fixed_windows(shifted,tau0,200,256)
        self.assertEqual(len(a),255)
        for (phase_a,value_a),(phase_b,_)in zip(a,b):
            np.testing.assert_array_equal(phase_a,phase_b)
            np.testing.assert_allclose(value_a,np.sin(2*np.pi*phase_a),atol=2e-12)
        self.assertFalse(np.allclose(a[0][1],b[0][1]))


if __name__=='__main__':unittest.main(verbosity=2)

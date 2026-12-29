"""Numerical/behavioral checks; these are not course or hardware pass criteria."""
import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "model"))
import pn_skew as m


class MathematicsTests(unittest.TestCase):
    def test_default_two_pole_is_20dB_at_56GHz_without_CTLE(self):
        hp,hn=m.two_pole_response()(np.array([56e9]))
        self.assertAlmostEqual(m.DEFAULT_TWO_POLE_HZ,56e9/3,places=5)
        self.assertAlmostEqual(20*np.log10(abs(hp[0])),-20.,places=12)
        np.testing.assert_array_equal(hp,hn)
    def test_full_matrix_matches_independent_branch_algebra(self):
        rng=np.random.default_rng(17)
        hp=rng.normal(size=32)+1j*rng.normal(size=32)
        hn=rng.normal(size=32)+1j*rng.normal(size=32)
        vd=rng.normal(size=32)+1j*rng.normal(size=32)
        vc=rng.normal(size=32)+1j*rng.normal(size=32)
        matrix=m.mixed_mode_matrix(hp,hn)
        actual=np.einsum('...ij,...j->...i',matrix,np.column_stack([vd,vc]))
        vp=hp*(vc+vd/2);vn=hn*(vc-vd/2)
        np.testing.assert_allclose(actual[:,0],vp-vn,rtol=1e-13,atol=1e-13)
        np.testing.assert_allclose(actual[:,1],(vp+vn)/2,rtol=1e-13,atol=1e-13)

    def test_zero_skew_identity_and_constant_common_mode(self):
        rng=np.random.default_rng(9)
        vd=np.repeat(rng.choice([-.3,-.1,.1,.3],128),16)
        trace=m.simulate_time(vd,.6,m.UI_S/16,m.matched_response,0,2*m.UI_S)
        delay=32
        np.testing.assert_allclose(trace.vd_V[delay:delay+len(vd)],vd,atol=2e-14)
        np.testing.assert_allclose(trace.vcm_V,.6,atol=2e-14)

    def test_analytic_cos_sin_matrix_matches_delayed_two_pole_branches(self):
        f=np.linspace(0,112e9,1001)
        response=m.two_pole_response(50e9)
        h=response(f)[0]
        for delta in (-.5,-.25,0,.2,.5):
            hp,hn=m.delayed_branches(f,response,delta*m.UI_S,2*m.UI_S)
            np.testing.assert_allclose(m.mixed_mode_matrix(hp,hn),
                m.matched_analytic_matrix(f,h,delta*m.UI_S,2*m.UI_S),atol=2e-14,rtol=2e-13)

    def test_half_UI_56GHz_is_exactly_ideal_minus_3dB(self):
        self.assertAlmostEqual(.5*m.UI_S*1e12,4.464285714285714,places=12)
        loss=m.ideal_differential_attenuation_db(np.array([-.5,.5])*m.UI_S)
        np.testing.assert_allclose(loss,[-3.010299956639812,-3.010299956639812],atol=1e-12)

    def test_average_latency_is_fixed_for_entire_scan(self):
        f=np.linspace(0,90e9,111);tau=2*m.UI_S
        reference=None
        for delta in np.linspace(-.5,.5,21)*m.UI_S:
            hp,hn=m.delayed_branches(f,m.matched_response,delta,tau)
            product=hp*hn
            if reference is None:reference=product
            np.testing.assert_allclose(product,reference,atol=3e-14)
            self.assertEqual(((tau+delta/2)+(tau-delta/2))/2,tau)

    def test_matched_constant_CM_does_not_create_DM(self):
        zero=np.zeros(2048)
        for delta in (-.5,0,.5):
            trace=m.simulate_time(zero,.7,m.UI_S/16,m.two_pole_response(),delta*m.UI_S,2*m.UI_S)
            np.testing.assert_allclose(trace.vd_V,0,atol=3e-14)
            np.testing.assert_allclose(trace.vcm_V,.7,atol=3e-14)

    def test_unit_common_mode_tone_matches_time_delay_and_complex_transfer(self):
        dt=m.UI_S/32;t=np.arange(512*32)*dt;frequency=56e9
        vc=.6+np.cos(2*np.pi*frequency*t)
        trace=m.simulate_time(np.zeros_like(t),vc,dt,m.matched_response,.5*m.UI_S,2*m.UI_S)
        hp,hn=m.delayed_branches(np.array([frequency]),m.matched_response,.5*m.UI_S,2*m.UI_S)
        expected=np.real((hp-hn)[0]*np.exp(2j*np.pi*frequency*t))
        region=slice(64*32,448*32)
        np.testing.assert_allclose(trace.vd_V[region],expected[region],atol=2e-12)
        self.assertAlmostEqual(abs((hp-hn)[0]),np.sqrt(2),places=13)

    def test_inverse_skew_symmetry_even_DM_odd_converted_CM(self):
        vd=np.repeat(np.random.default_rng(11).choice([-.3,-.1,.1,.3],256),16)
        plus=m.simulate_time(vd,.6,m.UI_S/16,m.two_pole_response(),.35*m.UI_S,2*m.UI_S)
        minus=m.simulate_time(vd,.6,m.UI_S/16,m.two_pole_response(),-.35*m.UI_S,2*m.UI_S)
        np.testing.assert_allclose(plus.vd_V,minus.vd_V,atol=2e-14)
        np.testing.assert_allclose(plus.vcm_V-.6,-(minus.vcm_V-.6),atol=2e-14)

    def test_56GHz_differential_tone_time_domain_three_dB_and_DM_to_CM(self):
        dt=m.UI_S/32;t=np.arange(512*32)*dt;frequency=56e9
        trace=m.simulate_time(np.cos(2*np.pi*frequency*t),.6,dt,m.matched_response,.5*m.UI_S,2*m.UI_S)
        hp,hn=m.delayed_branches(np.array([frequency]),m.matched_response,.5*m.UI_S,2*m.UI_S)
        matrix=m.mixed_mode_matrix(hp,hn)[0];phasor=np.exp(2j*np.pi*frequency*t)
        region=slice(64*32,448*32)
        np.testing.assert_allclose(trace.vd_V[region],np.real(matrix[0,0]*phasor[region]),atol=2e-12)
        np.testing.assert_allclose(trace.vcm_V[region]-.6,np.real(matrix[1,0]*phasor[region]),atol=2e-12)
        self.assertAlmostEqual(abs(matrix[0,0]),1/np.sqrt(2),places=13)
        self.assertAlmostEqual(abs(matrix[1,0]),1/(2*np.sqrt(2)),places=13)

    def test_oracle_is_only_known_delta_mathematical_inverse(self):
        vd=np.repeat(np.random.default_rng(5).choice([-.3,-.1,.1,.3],256),16)
        response=m.two_pole_response()
        baseline=m.simulate_time(vd,.6,m.UI_S/16,response,0,2*m.UI_S)
        for delta in (-.5,.15,.5):
            oracle=m.simulate_time(vd,.6,m.UI_S/16,response,delta*m.UI_S,2*m.UI_S,oracle_inverse=True)
            np.testing.assert_allclose(oracle.vd_V,baseline.vd_V,atol=2e-14)
            np.testing.assert_allclose(oracle.vcm_V,baseline.vcm_V,atol=2e-14)


class DetectorSeparationTests(unittest.TestCase):
    def setUp(self):
        self.train,self.validation,self.test=m.make_pam4_splits(321,(512,512,512))

    def test_split_streams_deterministic_and_independent(self):
        repeated=m.make_pam4_splits(321,(512,512,512))
        self.assertEqual([s.sha256 for s in repeated],[s.sha256 for s in (self.train,self.validation,self.test)])
        self.assertEqual(len({s.stream_id for s in repeated}),3)
        self.assertEqual(len({s.sha256 for s in repeated}),3)

    def test_test_cannot_be_supplied_for_training_or_validation(self):
        with self.assertRaises(ValueError):
            m.train_baseline_ffe(self.test,self.validation,self.test.symbols_V,self.validation.symbols_V)
        with self.assertRaises(ValueError):
            m.train_baseline_ffe(self.train,self.test,self.train.symbols_V,self.test.symbols_V)

    def test_frozen_FFE_no_test_label_or_per_skew_refit_leakage(self):
        detector=m.train_baseline_ffe(self.train,self.validation,self.train.symbols_V,self.validation.symbols_V)
        original=detector.sha256
        changed_test=m.make_pam4_splits(999,(512,512,512))[2]
        detector.predict(self.test.symbols_V);detector.predict(changed_test.symbols_V)
        repeated=m.train_baseline_ffe(self.train,self.validation,self.train.symbols_V,self.validation.symbols_V)
        self.assertEqual(original,detector.sha256)
        self.assertEqual(original,repeated.sha256)
        self.assertFalse(detector.provenance['test_labels_used_for_training_or_selection'])
        with self.assertRaises(ValueError):detector.taps[0]=100

    def test_FFE_causal_order_and_fixed_decision_latency(self):
        taps=np.zeros(17);taps[8]=1
        detector=m.FrozenFFE(taps,0)
        prediction,ids=detector.predict(self.test.symbols_V)
        np.testing.assert_array_equal(prediction,self.test.symbols_V[ids])
        self.assertEqual(detector.decision_delay,8)

    def test_imported_frozen_detector_roundtrip_no_fitting(self):
        detector=m.train_baseline_ffe(self.train,self.validation,self.train.symbols_V,self.validation.symbols_V)
        with tempfile.TemporaryDirectory(dir=HERE)as temp:
            path=Path(temp)/'detector.json';path.write_text(json.dumps(detector.to_dict()),encoding='utf-8')
            restored=m.load_frozen_ffe(path)
            self.assertEqual(restored.sha256,detector.sha256)
            bad=detector.to_dict();bad['units']['input']='mV';path.write_text(json.dumps(bad),encoding='utf-8')
            with self.assertRaises(ValueError):m.load_frozen_ffe(path)

    def test_raw_and_quantized_detectors_are_separately_trained_and_frozen(self):
        raw=m.train_baseline_ffe(self.train,self.validation,self.train.symbols_V,self.validation.symbols_V,input_conditioning='raw')
        qt,_=m.ideal_midrise_7bit(self.train.symbols_V,.4);qv,_=m.ideal_midrise_7bit(self.validation.symbols_V,.4)
        conditioning={'kind':'ideal_numeric_7bit_midrise','fullscale_Vpp':.4,'step_V':.4/128}
        quant=m.train_baseline_ffe(self.train,self.validation,qt,qv,input_conditioning=conditioning)
        self.assertNotEqual(raw.sha256,quant.sha256)
        self.assertEqual(raw.provenance['input_conditioning'],'raw')
        self.assertEqual(quant.provenance['input_conditioning'],conditioning)
        before=(raw.sha256,quant.sha256)
        sample,_=m.ideal_midrise_7bit(self.test.symbols_V*.8,.4)
        raw.predict(self.test.symbols_V);quant.predict(sample)
        self.assertEqual(before,(raw.sha256,quant.sha256))


class IdealQuantizerTests(unittest.TestCase):
    def test_midrise_step_centers_and_explicit_saturation_counts(self):
        q,info=m.ideal_midrise_7bit([-.3,-.2,-.001,0,.199,.2,.3],.4)
        self.assertEqual(info['step_V'],.4/128)
        self.assertEqual(info['clipped_low_samples'],1);self.assertEqual(info['clipped_high_samples'],1)
        np.testing.assert_allclose(q,[-.1984375,-.1984375,-.0015625,.0015625,.1984375,.1984375,.1984375],atol=1e-15)
        self.assertFalse(info['physical_ADC_qualification'])

    def test_quantizer_rejects_missing_invalid_fullscale_and_nonfinite_input(self):
        for fs in (0,-.4,np.nan,np.inf):
            with self.assertRaises(ValueError):m.ideal_midrise_7bit([0,.1],fs)
        with self.assertRaises(ValueError):m.ideal_midrise_7bit([0,np.nan],.4)


class StrictInputTests(unittest.TestCase):
    def test_wrong_unit_NaN_and_incomplete_time_record_rejected(self):
        with tempfile.TemporaryDirectory(dir=HERE)as temp:
            csv_path,meta=Path(temp)/'wave.csv',Path(temp)/'meta.json'
            csv_path.write_text('time_s,vp_V,vn_V\n0,.6,.6\n1e-12,.7,.5\n2e-12,.6,.6\n3e-12,.5,.7\n',encoding='utf-8')
            data={'units':{'time':'s','voltage':'V'},'complete':True,'source_id':'unit-test','role':'stimulus','expected_rows':4,'time_range_s':[0,3e-12]}
            meta.write_text(json.dumps(data),encoding='utf-8')
            t,vd,vc,_=m.load_time_csv(csv_path,meta)
            np.testing.assert_allclose(vd,[0,.2,0,-.2]);np.testing.assert_allclose(vc,.6)
            data['units']['time']='ps';meta.write_text(json.dumps(data),encoding='utf-8')
            with self.assertRaises(ValueError):m.load_time_csv(csv_path,meta)
            data['units']['time']='s';data['complete']=False;meta.write_text(json.dumps(data),encoding='utf-8')
            with self.assertRaises(ValueError):m.load_time_csv(csv_path,meta)
            data['complete']=True;meta.write_text(json.dumps(data),encoding='utf-8')
            csv_path.write_text('time_s,vp_V,vn_V\n0,.6,.6\n1e-12,nan,.5\n2e-12,.6,.6\n3e-12,.5,.7\n',encoding='utf-8')
            with self.assertRaises(ValueError):m.load_time_csv(csv_path,meta)

    def test_actual_H_requires_complete_bandwidth_and_explicit_units(self):
        with tempfile.TemporaryDirectory(dir=HERE)as temp:
            csv_path,meta=Path(temp)/'H.csv',Path(temp)/'meta.json'
            csv_path.write_text('frequency_Hz,Hp_real,Hp_imag,Hn_real,Hn_imag\n0,1,0,1,0\n112000000000,1,0,.9,0\n',encoding='utf-8')
            data={'units':{'frequency':'Hz','transfer':'V/V'},'complete':True,'source_id':'fixture','expected_rows':2,'frequency_range_Hz':[0,112e9]};meta.write_text(json.dumps(data),encoding='utf-8')
            response,_=m.load_transfer_csv(csv_path,meta)
            hp,hn=response(np.array([0,56e9,112e9]));self.assertEqual(hp.shape,(3,));self.assertAlmostEqual(hn[1].real,.95)
            with self.assertRaises(ValueError):response(np.array([113e9]))
            data['units']['frequency']='GHz';meta.write_text(json.dumps(data),encoding='utf-8')
            with self.assertRaises(ValueError):m.load_transfer_csv(csv_path,meta)

    def test_invalid_delay_and_nonfinite_trace_rejected(self):
        with self.assertRaises(ValueError):m.validate_skew(.51*m.UI_S,2*m.UI_S)
        with self.assertRaises(ValueError):m.validate_skew(0,0)
        with self.assertRaises(ValueError):m.simulate_time([0,np.nan],.6,m.UI_S/16,m.matched_response,0,2*m.UI_S)
        with self.assertRaises(ValueError):m.simulate_time([0,1],.6,1.,m.matched_response,0,2*m.UI_S)
        with self.assertRaises(ValueError):m.delayed_branches(np.array([0.,56e9]),lambda f:(np.full(len(f),np.nan),np.ones(len(f))),0,2*m.UI_S)

    def test_truncated_but_declared_complete_record_is_rejected(self):
        with tempfile.TemporaryDirectory(dir=HERE)as temp:
            csv_path,meta=Path(temp)/'wave.csv',Path(temp)/'meta.json'
            csv_path.write_text('time_s,vp_V,vn_V\n0,.6,.6\n1e-12,.7,.5\n2e-12,.6,.6\n3e-12,.5,.7\n',encoding='utf-8')
            data={'units':{'time':'s','voltage':'V'},'complete':True,'source_id':'truncated-fixture','role':'stimulus','expected_rows':6,'time_range_s':[0,5e-12]}
            meta.write_text(json.dumps(data),encoding='utf-8')
            with self.assertRaises(ValueError):m.load_time_csv(csv_path,meta)


if __name__=='__main__':unittest.main(verbosity=2)

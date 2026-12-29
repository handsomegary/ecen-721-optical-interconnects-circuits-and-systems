"""Generate reproducible offline artifacts; never launch a simulator or job.

Example:
 python run_offline_analysis.py --output ./results --channel two-pole
 python run_offline_analysis.py --output ./trace_results --time-csv input.csv
        --time-metadata input_metadata.json --delta-ui .5 --channel matched

External H uses the strict CSV/JSON contract documented in pn_skew.py.
External FFE uses FrozenFFE.to_dict() schema; coefficients are never retrained.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import scipy

import pn_skew as m


def save_json(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def save_csv(path, columns, rows):
    with Path(path).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream); writer.writerow(columns); writer.writerows(rows)


def select_response(args):
    if args.transfer_csv:
        if not args.transfer_metadata:
            raise ValueError("--transfer-metadata is required with actual H CSV")
        return m.load_transfer_csv(args.transfer_csv, args.transfer_metadata)
    if args.channel == "matched":
        return m.matched_response, {"kind": "illustrative_unity_matched_branches"}
    h=m.two_pole_response(args.pole_hz)
    return h, {"kind": "illustrative_matched_two_pole_NO_actual_CTLE", "each_pole_Hz": args.pole_hz,
               "zero_skew_voltage_gain_at_56GHz_dB":float(20*np.log10(abs(h(np.array([56e9]))[0][0]))),
               "missing_actual_r3_mixed_mode_H":True}


def demo(args, out, response, response_info):
    sps = args.samples_per_ui
    if not isinstance(sps, int) or sps < 4:
        raise ValueError("at least four integer samples/UI required")
    if args.skew_points < 3 or args.skew_points % 2 != 1:
        raise ValueError("odd skew point count >=3 required, including delta=0")
    tau = args.tau0_ui * m.UI_S
    m.validate_skew(.5 * m.UI_S, tau)
    splits = m.make_pam4_splits(args.seed, (args.training_symbols, args.validation_symbols, args.test_symbols), args.peak_V)
    train, validation, test = splits
    dt = m.UI_S / sps
    def trace(split, delta=0., oracle=False):
        return m.simulate_time(np.repeat(split.symbols_V, sps), args.common_mode_V,
                               dt, response, delta * m.UI_S, tau, oracle_inverse=oracle)
    baseline_train, baseline_validation = trace(train), trace(validation)
    training_samples=m.sample_symbols(baseline_train,len(train.symbols_V),tau)
    validation_samples=m.sample_symbols(baseline_validation,len(validation.symbols_V),tau)
    detectors={};training_modes={};quantizer_configuration=None
    if args.frozen_ffe:
        detectors['raw'] = m.load_frozen_ffe(args.frozen_ffe)
        training_modes['raw'] = "external_fixed_coefficients_imported; no fitting or phase search"
    else:
        detectors['raw']=m.train_baseline_ffe(train,validation,training_samples,validation_samples,input_conditioning='raw')
        training_modes['raw'] = "illustrative_model_train_only_at_zero_skew; validation_only_ridge_selection"
    if args.quantized_frozen_ffe and args.ideal_7bit_fullscale_Vpp is None:
        raise ValueError('--quantized-frozen-ffe requires an explicit ideal quantizer full scale')
    if args.ideal_7bit_fullscale_Vpp is not None:
        qt,qt_info=m.ideal_midrise_7bit(training_samples,args.ideal_7bit_fullscale_Vpp)
        qv,qv_info=m.ideal_midrise_7bit(validation_samples,args.ideal_7bit_fullscale_Vpp)
        conditioning={'kind':'ideal_numeric_7bit_midrise','fullscale_Vpp':args.ideal_7bit_fullscale_Vpp,'step_V':args.ideal_7bit_fullscale_Vpp/128}
        if args.quantized_frozen_ffe:
            qdet=m.load_frozen_ffe(args.quantized_frozen_ffe)
            if qdet.provenance.get('input_conditioning')!=conditioning:
                raise ValueError('external quantized FFE must declare the exact same ideal quantizer conditioning')
            training_modes['ideal_7bit']='external separately frozen quantized-input coefficients; no fitting'
        else:
            qdet=m.train_baseline_ffe(train,validation,qt,qv,input_conditioning=conditioning)
            training_modes['ideal_7bit']='separately trained at zero-skew quantized baseline; validation-only selection; frozen for scan'
        detectors['ideal_7bit']=qdet
        quantizer_configuration={'configuration':conditioning,'training_input':qt_info,'validation_input':qv_info,
                                 'stage':'one fixed sample/UI, BEFORE its separately frozen 17-tap FFE',
                                 'not_physical_ADC_or_7bit_pass_claim':True}
    signatures={name:detector.sha256 for name,detector in detectors.items()}
    levels = np.array([-1, -1/3, 1/3, 1]) * args.peak_V
    deltas = np.linspace(-.5, .5, args.skew_points)
    rows, summaries, traces = [], [], {}
    for delta in deltas:
        modeled, oracle = trace(test, delta), trace(test, delta, True)
        summary = {"delta_ui": float(delta), "delta_s": float(delta*m.UI_S),
                   "fixed_tau0_s": tau, "P_extra_delay_s": tau+delta*m.UI_S/2,
                   "N_extra_delay_s": tau-delta*m.UI_S/2,'modes':{}}
        for name,detector in detectors.items():
            sampled=m.sample_symbols(modeled,len(test.symbols_V),tau,phase_ui=detector.phase_ui)
            sampled_oracle=m.sample_symbols(oracle,len(test.symbols_V),tau,phase_ui=detector.phase_ui)
            clip_info=None;oracle_clip_info=None
            if name=='ideal_7bit':
                sampled,clip_info=m.ideal_midrise_7bit(sampled,args.ideal_7bit_fullscale_Vpp)
                sampled_oracle,oracle_clip_info=m.ideal_midrise_7bit(sampled_oracle,args.ideal_7bit_fullscale_Vpp)
            prediction,ids=detector.predict(sampled);oracle_prediction,oracle_ids=detector.predict(sampled_oracle)
            assert np.array_equal(ids,oracle_ids)and detector.sha256==signatures[name]
            score=m.score_symbols(prediction,test.symbols_V[ids],levels);upper=m.score_symbols(oracle_prediction,test.symbols_V[ids],levels)
            if name=='ideal_7bit':
                score['ADC_status']=upper['ADC_status']='ideal_numeric_midrise_only; physical ADC not qualified'
            summary['modes'][name]={'frozen_FFE_sha256':signatures[name],'modeled_frozen_FFE':score,
                'oracle_known_delta_inverse_branch_delay':upper,'quantizer_input':clip_info,'oracle_quantizer_input':oracle_clip_info}
            rows.append([name,delta,delta*m.UI_S,tau,score['mse_V2'],score['minimum_gap_V'],score['symbol_errors'],score['n_symbols'],
                score['observed_symbol_error_fraction'],upper['mse_V2'],upper['minimum_gap_V'],upper['symbol_errors'],signatures[name],
                None if clip_info is None else clip_info['clipped_low_samples'],None if clip_info is None else clip_info['clipped_high_samples']])
        summaries.append(summary)
        if np.isclose(delta, 0) or np.isclose(abs(delta), .5):
            traces[float(np.round(delta, 12))] = modeled
    for split in splits:
        save_csv(out/f"{split.role}_symbols.csv", ["symbol_index", "differential_symbol_V"], enumerate(split.symbols_V))
    save_csv(out/"frozen_ffe_scan.csv", ["mode","delta_ui", "delta_s", "fixed_tau0_s", "model_mse_V2", "model_minimum_gap_V",
             "model_symbol_errors", "model_evaluated_symbols", "model_observed_symbol_error_fraction",
             "oracle_mse_V2", "oracle_minimum_gap_V", "oracle_symbol_errors", "unchanged_FFE_sha256","input_clipped_low_samples","input_clipped_high_samples"], rows)
    frequencies = np.linspace(0, m.SIGNAL_NYQUIST_HZ, 401)
    matrix_rows = []
    for delta in deltas:
        hp, hn = m.delayed_branches(frequencies, response, delta*m.UI_S, tau)
        matrix = m.mixed_mode_matrix(hp, hn)
        for i, frequency in enumerate(frequencies):
            entries = matrix[i].ravel()
            matrix_rows.append([delta, frequency] + [part for z in entries for part in (z.real, z.imag)])
    save_csv(out/"mixed_mode_matrix.csv", ["delta_ui", "frequency_Hz", "Hdd_real", "Hdd_imag", "Hdc_real", "Hdc_imag",
             "Hcd_real", "Hcd_imag", "Hcc_real", "Hcc_imag"], matrix_rows)
    zero = next(x for x in summaries if np.isclose(x["delta_ui"], 0))
    ideal_half = float(m.ideal_differential_attenuation_db([.5*m.UI_S])[0])
    inputs = {"analysis_kind": "offline_mathematical_and_illustrative_linear_behavior_only",
              "not_actual_r3_or_r5_link_simulation": True, "no_simulator_or_PDK": True,
              "baud_Hz": m.BAUD_HZ, "UI_s": m.UI_S, "signal_Nyquist_Hz": m.SIGNAL_NYQUIST_HZ,
              "sample_interval_s": dt, "samples_per_UI": sps, "fixed_extra_common_latency_s": tau,
              "skew_convention": "P=tau0+delta/2; N=tau0-delta/2; average fixed",
              "scoring_timing": "ONE fixed known tau0 and detector phase for all skews; no per-skew xcorr/alignment",
              "common_mode_assumption_V": args.common_mode_V, "TX_Vppd":2*args.peak_V,"PAM4_levels_differential_V": levels.tolist(),
              "seed": args.seed, "splits": [{"role":s.role,"symbols":len(s.symbols_V),"stream_id":s.stream_id,"seed_state":s.seed_state,"sha256":s.sha256}for s in splits],
              "response": response_info, "training_modes_separately_frozen": training_modes,
              "noise": "none supplied; no invented measured noise, sigma, bandwidth or 20-seed noise claims",
              "ADC": "optional ideal numeric quantizer only; no physical ADC or BER qualification",
              "optional_ideal_quantizer":quantizer_configuration,
              "threshold_policy": "numerical tolerances and any later acceptance thresholds are proposed engineering criteria, not course specifications",
              "oracle_scope": "exact known delta; ideal independent inverse P/N delays including an advance; same frozen FFE; mathematical bound only, no physical compensation claim",
              "implementation_sha256":{name:hashlib.sha256((Path(__file__).parent/name).read_bytes()).hexdigest()for name in("pn_skew.py","run_offline_analysis.py")},
              "versions": {"numpy":np.__version__,"scipy":scipy.__version__,"matplotlib":matplotlib.__version__}}
    results = {"scope": inputs["analysis_kind"], "actual_r3_r5_status":"not_simulated_or_admitted",
               "separately_frozen_detectors":{name:det.to_dict()for name,det in detectors.items()}, "zero_skew_reference": zero, "sweep": summaries,
               "independent_matched_branch_reference": {"frequency_Hz":m.SIGNAL_NYQUIST_HZ,
                    "half_UI_delta_s":.5*m.UI_S,"attenuation_relative_to_zero_skew_dB":ideal_half,
                    "meaning":"ideal differential cos factor only, NOT actual r3/r5 loss"},
               "BER":None,"course_or_7bit_ADC_pass_claimed":False}
    save_json(out/"inputs.json", inputs);save_json(out/"results.json", results)
    for name,detector in detectors.items():save_json(out/f"frozen_ffe_{name}.json",detector.to_dict())
    fig, axes = plt.subplots(1,2,figsize=(10,4))
    axes[0].plot(deltas, m.ideal_differential_attenuation_db(deltas*m.UI_S));axes[0].set(xlabel="PN skew delta / UI",ylabel="Ideal Hdd / zero-skew Hdd (dB)",title="Matched branches at 56 GHz")
    axes[1].plot(deltas, 2*np.abs(np.sin(np.pi*m.SIGNAL_NYQUIST_HZ*deltas*m.UI_S)),label="unit CM tone → DM")
    axes[1].plot(deltas, .5*np.abs(np.sin(np.pi*m.SIGNAL_NYQUIST_HZ*deltas*m.UI_S)),label="unit DM tone → CM")
    axes[1].set(xlabel="PN skew delta / UI",ylabel="Voltage transfer magnitude (V/V)",title="Unit-tone transfer, not constant CM");axes[1].legend()
    fig.suptitle("Analytic references only — no actual link simulation");fig.tight_layout();fig.savefig(out/"analytic_mixed_mode.png",dpi=160);plt.close(fig)
    fig, axes = plt.subplots(1,2,figsize=(10,4))
    for mode in detectors:
        for name,label,style in [('modeled_frozen_FFE',mode+' separately frozen FFE','-'),('oracle_known_delta_inverse_branch_delay',mode+' ideal inverse-delay bound','--')]:
            axes[0].plot(deltas,[x['modes'][mode][name]['minimum_gap_V']for x in summaries],style,label=label)
            axes[1].plot(deltas,[x['modes'][mode][name]['mse_V2']for x in summaries],style,label=label)
    axes[0].set(xlabel="PN skew delta / UI",ylabel="Min level-conditioned 1–99% gap (V)")
    axes[1].set(xlabel="PN skew delta / UI",ylabel="Evaluated symbol MSE (V²)")
    for ax in axes:ax.legend(fontsize=8);ax.grid(alpha=.25)
    fig.suptitle("Illustrative channel only: optional ideal quantizer; no physical ADC/BER/r3/r5 qualification");fig.tight_layout();fig.savefig(out/"illustrative_frozen_ffe.png",dpi=160);plt.close(fig)
    first=int((64+args.tau0_ui)*sps);last=first+32*sps
    baseline=traces[0.];minus=traces[-.5];plus=traces[.5]
    save_csv(out/"short_time_trace.csv",["time_s","zero_skew_vd_V","minus_half_UI_vd_V","plus_half_UI_vd_V","zero_skew_vcm_V","minus_half_UI_vcm_V","plus_half_UI_vcm_V"],
             zip(baseline.time_s[first:last],baseline.vd_V[first:last],minus.vd_V[first:last],plus.vd_V[first:last],baseline.vcm_V[first:last],minus.vcm_V[first:last],plus.vcm_V[first:last]))
    print(json.dumps({"output":str(out),"scope":"illustrative offline model only","skew_points":len(deltas),"separately_unchanged_FFE_sha256":signatures,"ideal_half_UI_56GHz_dB":ideal_half}))


def actual_time_preview(args,out,response,response_info):
    if args.ideal_7bit_fullscale_Vpp is not None or args.frozen_ffe or args.quantized_frozen_ffe:
        raise ValueError('time-preview mode has no labeled splits; detector/quantizer scoring options cannot be silently applied')
    if not args.time_metadata:
        raise ValueError("--time-metadata required")
    t,vd,vc,metadata=m.load_time_csv(args.time_csv,args.time_metadata)
    if metadata["role"]=="observed_output" and (args.transfer_csv or args.channel!="matched"):
        raise ValueError("observed output already contains its link: use --channel matched for additional skew only")
    tau=args.tau0_ui*m.UI_S
    trace=m.simulate_time(vd,vc,t[1]-t[0],response,args.delta_ui*m.UI_S,tau)
    n=min(args.preview_samples,len(trace.time_s));save_csv(out/"time_output_preview.csv",["time_s","vp_V","vn_V","vd_V","vcm_V"],zip(trace.time_s[:n]+t[0],trace.vp_V[:n],trace.vn_V[:n],trace.vd_V[:n],trace.vcm_V[:n]))
    save_json(out/"inputs.json",{"scope":"external time record with additional behavioral PN delay only","input":metadata,"response":response_info,"delta_ui":args.delta_ui,"fixed_extra_tau0_s":tau,"input_samples":len(t)})
    save_json(out/"results.json",{"input_complete_verified":True,"modeled_samples":len(trace.time_s),"exported_preview_samples":n,"preview_is_not_full_waveform":n<len(trace.time_s),"symbol_metrics":None,"reason":"No labeled independent training/validation/test streams were supplied; no detector fitting or BER/ADC qualification inferred."})
    fig,ax=plt.subplots(figsize=(9,4));ax.plot((trace.time_s[:n]+t[0])*1e12,trace.vd_V[:n],label="modeled Vd");ax.plot((trace.time_s[:n]+t[0])*1e12,trace.vcm_V[:n],label="modeled Vcm");ax.set(xlabel="Time (ps)",ylabel="Voltage (V)",title="Additional delay model applied to supplied time record");ax.legend();fig.tight_layout();fig.savefig(out/"time_output_preview.png",dpi=160);plt.close(fig)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,required=True);p.add_argument("--channel",choices=("matched","two-pole"),default="two-pole");p.add_argument("--pole-hz",type=float,default=m.DEFAULT_TWO_POLE_HZ)
    p.add_argument("--samples-per-ui",type=int,default=16);p.add_argument("--tau0-ui",type=float,default=2.)
    p.add_argument("--seed",type=int,default=20261111);p.add_argument("--training-symbols",type=int,default=4096);p.add_argument("--validation-symbols",type=int,default=2048);p.add_argument("--test-symbols",type=int,default=4096)
    p.add_argument("--peak-V",type=float,default=.2);p.add_argument("--common-mode-V",type=float,default=.6);p.add_argument("--skew-points",type=int,default=21)
    p.add_argument("--transfer-csv",type=Path);p.add_argument("--transfer-metadata",type=Path);p.add_argument("--frozen-ffe",type=Path)
    p.add_argument("--ideal-7bit-fullscale-Vpp",dest="ideal_7bit_fullscale_Vpp",type=float,default=None,help="Explicit numerical full scale only; step=FS/128, no physical ADC claim")
    p.add_argument("--quantized-frozen-ffe",type=Path,help="A separate fixed detector whose provenance declares exactly this ideal quantizer conditioning")
    p.add_argument("--time-csv",type=Path);p.add_argument("--time-metadata",type=Path);p.add_argument("--delta-ui",type=float,default=.5);p.add_argument("--preview-samples",type=int,default=4096)
    args=p.parse_args();response,info=select_response(args)
    if args.output.exists() and any(args.output.iterdir()):raise ValueError("output directory must be new or empty; historical artifacts are not overwritten")
    args.output.mkdir(parents=True,exist_ok=True)
    if args.time_csv:actual_time_preview(args,args.output,response,info)
    else:demo(args,args.output,response,info)


if __name__=="__main__":main()

"""Audit and rescore the four formal C0 payload cases from retained native PSF."""

import argparse
from bisect import bisect_left, bisect_right
from functools import partial
import hashlib
import math
import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parent
FORMAL = Path(os.environ.get('PAM4_C0_FORMAL_PACKAGE',
    ROOT.parent/'PAM4_PNSKEW_LP_GMTAP_C0_FORMAL_20261115')).resolve()
FORMAL_SHA = '3d9ebc0211077ef611dd17910412fa22388b0615163148357f7b68681b8f267e'
MANIFEST = ROOT/'SHA256SUMS.txt'
OUTPUT = 'c0_formal_payload_rescore.json'
ORIGINAL_SUMMARY = 'c0_formal_summary.json'
SCHEMA = 'pam4_c0_formal_payload_window_rescore_v1'
CUTOFF_S = 4.2e-9
EXPECTED_JOBS = [('zero',0,-1,'payload'), ('a',0,-1,'payload'),
                 ('b',0,-1,'payload'), ('b',60,-1,'payload')]

if hashlib.sha256((FORMAL/'SHA256SUMS.txt').read_bytes()).hexdigest() != FORMAL_SHA:
    raise ValueError('Original formal C0 manifest SHA differs')
sys.path.insert(0,str(FORMAL))
import c0_formal as formal
import c0_formal_score as formal_score


review = formal.original.review
common = formal.common


def window_metrics(ffe, predictions, labels, center_times, first_index):
    """Report signed decisions and amplitude error separately from error counts."""
    metrics = ffe.prediction_metrics(predictions,labels)
    decisions = [bisect_right(ffe.THRESHOLDS,prediction) for prediction in predictions]
    errors = [decision-actual for decision,actual in zip(decisions,labels,strict=True)]
    residuals = [value-ffe.TARGETS[label] for value,label in zip(predictions,labels,strict=True)]
    return {key:metrics[key] for key in ('sample_count','symbol_errors','SER','gray_bit_errors',
                'prediction_RMSE_in_target_symbol_units','confusion_rows_true_cols_decided')} | dict(
        higher_decisions=sum(error>0 for error in errors),
        lower_decisions=sum(error<0 for error in errors),
        one_level_higher=errors.count(1),
        one_level_lower=errors.count(-1),
        mean_signed_residual_symbol_units=math.fsum(residuals)/len(residuals),
        signed_residual_by_true_level=[
            None if not entry['count'] else entry['mean']-ffe.TARGETS[entry['symbol']]
            for entry in metrics['class_predictions_in_target_symbol_units']],
        first_center_read_s=center_times[0],
        last_center_read_s=center_times[-1],
        ffe_center_tx_indices=[first_index,first_index+len(predictions)],
        error_tx_indices=[first_index+i for i,error in enumerate(errors) if error],
    )


def score_plane(samples, labels, times, detectors, functions, original_plane):
    """Split the original decisions, then re-score the fixed all-late input window."""
    start, stop = formal_score.PAYLOAD
    late_start, late_stop = formal_score.VERIFY
    common.need(late_stop==stop and len(samples)==len(labels)==len(times)==stop-start
                and all(math.isfinite(t) for t in times)
                and all(a < b for a,b in zip(times,times[1:])), 'Missing or nonmonotonic payload reads')
    ffe = functions.opt.evaluate_frozen.__globals__['ffe']
    common.need(ffe.HALF==8, 'Expected the original 17-tap FFE')
    half = ffe.HALF
    fullscale = detectors['ADC_fullscale_differential_Vpp']
    quantized, clipping = functions.metrics.quantize_symmetric(samples,fullscale,7)
    predictions = ffe.predict_window(quantized,detectors['ADC_FFE'])
    center_times = times[half:-half]
    center_labels = labels[half:-half]
    boundary = bisect_left(center_times,CUTOFF_S)
    common.need(0 < boundary < len(predictions)==stop-start-2*half, 'Expected nonempty early and late windows')
    indices = start+half
    full = window_metrics(ffe,predictions,center_labels,center_times,indices)
    recorded = original_plane['ideal7bit_ADC_then_FFE']
    common.need(all(full[key]==recorded[key] for key in ('sample_count','symbol_errors',
                    'gray_bit_errors','confusion_rows_true_cols_decided'))
                and math.isclose(full['prediction_RMSE_in_target_symbol_units'],
                                 recorded['prediction_RMSE_in_target_symbol_units'],rel_tol=1e-12,abs_tol=1e-14)
                and original_plane['ADC_validation_input_clipped_count']==clipping
                and original_plane['validation_fitting_performed'] is False,
                'Recovered original payload decisions differ from the published report')
    early = window_metrics(ffe,predictions[:boundary],center_labels[:boundary],
                           center_times[:boundary],indices)
    late = window_metrics(ffe,predictions[boundary:],center_labels[boundary:],
                          center_times[boundary:],indices+boundary)
    offset = late_start-start
    late_times = times[offset:]
    common.need(late_times[0]>=CUTOFF_S and len(late_times)==192,
                'The fixed late window does not have 192 ADC reads after the cutoff')
    late_samples = samples[offset:]
    late_labels = labels[offset:]
    late_quantized, late_clipping = functions.metrics.quantize_symmetric(late_samples,fullscale,7)
    late_predictions = ffe.predict_window(late_quantized,detectors['ADC_FFE'])
    common.need(late_predictions==predictions[offset:] and len(late_predictions)==176,
                'Late score differs from the corresponding original frozen decisions')
    late_rescore = window_metrics(ffe,late_predictions,late_labels[half:-half],
                                  late_times[half:-half],late_start+half)
    late_rescore.update(adc_input_count=len(late_times), adc_input_clipped_count=late_clipping,
                        adc_tx_indices=[late_start,late_stop], first_ffe_input_read_s=late_times[0],
                        last_ffe_input_read_s=late_times[-1],validation_fitting_performed=False)
    crossings = [indices+i for i in range(len(predictions)) if times[i] < CUTOFF_S <= times[i+2*half]]
    return dict(full=full,early=early,late=late,late_rescore=late_rescore,diagnostic_only=True,
                crossing_support_centers=len(crossings),crossing_support_tx_indices=crossings,
                crossing_support_errors=len(set(crossings).intersection(full['error_tx_indices'])),
                full_adc_input_clipped_count=clipping)


def late_pairs(cases):
    available = {(case['condition'],case['code']):case['planes'] for case in cases.values()}
    pairs = {}
    for condition, code in (('a',0),('b',60)):
        before, after = available[condition,0],available[condition,code]
        points = {}
        for point in formal_score.aligned.PLANES:
            base, selected = before[point]['late_rescore'],after[point]['late_rescore']
            common.need(base['ffe_center_tx_indices']==selected['ffe_center_tx_indices']
                        and base['sample_count']==selected['sample_count'], 'Paired late centers differ')
            points[point] = dict(code0=base,selected=selected,
                delta_symbol_errors=selected['symbol_errors']-base['symbol_errors'],
                delta_SER=selected['SER']-base['SER'],
                delta_RMSE=selected['prediction_RMSE_in_target_symbol_units']-
                           base['prediction_RMSE_in_target_symbol_units'])
        pairs[condition] = dict(selected_code=code,shared_payload_run=code==0,planes=points)
    return pairs


def measure_case(root, job, calibration, pins, functions, required):
    _, expected = formal.deck.render(*job)
    directory = root/expected['case_id']
    common.need(directory.is_dir() and directory.resolve(strict=True)==directory,
                'Expected an existing case directory')
    with formal.original.lock_case(directory):
        prior, meta, prior_sha, status = formal.read_report(root,job,pins)
        live = common.raw_inventory(directory)
        common.need(common.matches_historical_inventory(status['raw_inventory'],live),
                    'Payload raw differs from the original execution inventory')
        native, = [r for r in live if r['path'] in ('raw/tranResponse.tran',review.RAW_NAME)]
        parser = partial(review.parse_selected,required=required)
        raw = review.safe_raw(directory,dict(status,raw_inventory=live),
                              native['path'].removeprefix('raw/'),parser=parser)
        common.need(raw.unit('time')=='s', 'Payload native time sweep must be in seconds')
        review.collect_r5.validate_raw(raw,meta['stop_s'])
        records, clock_audit = functions.r5.extract_records(raw,meta['clock_spec'])
        common.need(clock_audit==prior['clock_audit'] and raw.sha256==prior['tran_sha256'],
                    'Recovered clock audit or PSF SHA differs')
        symbols = formal.deck.symbols('payload')
        points = {}
        for plane in formal_score.aligned.PLANES:
            choice = calibration['selections'][plane]
            indexed = {row[0]:row for row in records[plane]}
            samples,labels,times = formal_score.aligned.capture(
                indexed,symbols,*formal_score.PAYLOAD,choice['lag'])
            window = prior['capture_window'][plane]
            common.need(window==dict(first_read_s=times[0],last_read_s=times[-1],lag=choice['lag']),
                        'Recovered observations differ from the frozen payload capture')
            points[plane] = score_plane(samples,labels,times,choice['detectors'],functions,prior['metrics'][plane])
        _, after = formal.execution(directory,meta,pins)
        common.need(after==prior['execution_files_sha256']
                    and common.sha(directory/formal.MEASURE)==prior_sha, 'Payload evidence changed during rescore')
    return meta['case_id'],dict(condition=meta['condition'],code=meta['code'],planes=points,
        original_measurement_sha256=prior_sha, original_execution_files_sha256=after,
        tran_sha256=raw.sha256, slurm_task_id=status['slurm_job_id'])


def rescore(root):
    common.need(formal.jobs(root,'payload')==EXPECTED_JOBS,
                'Expected the four original phase -1/8 UI and code 0/+60 payload cases')
    calibration,pins = formal.inputs(root,'payload')
    summary = common.owned_file(root,root/ORIGINAL_SUMMARY)[0]
    summary_sha = common.sha(summary)
    prior = common.read(summary)
    common.need(prior['status']=='formal_C0_endpoint_payload_complete' and prior['phase']==-1
                and prior['selection_files_sha256']==pins
                and prior['design_source_sha256']==FORMAL_SHA
                and prior['payload_symbol_sha256']==formal.symbol_window('payload')[2],
                'Original formal C0 summary differs from the frozen selection')
    functions = review.collect_r5.original_functions(review.R5/'source_dir')
    required = {'time',*review.save_names((review.R5/'quiet.scs').read_text('ascii'))}
    cases = dict(measure_case(root,job,calibration,pins,functions,required) for job in EXPECTED_JOBS)
    common.need(common.sha(summary)==summary_sha and formal.inputs(root,'payload')==(calibration,pins),
                'Original selection or summary changed during rescore')
    zero = next(case['planes'] for case in cases.values() if case['condition']=='zero')
    zero_window_change = {
        plane:dict(early_errors=metrics['early']['symbol_errors'],
                   early_count=metrics['early']['sample_count'],
                   late_center_errors=metrics['late']['symbol_errors'],
                   late_center_count=metrics['late']['sample_count'],
                   early_SER_higher=metrics['early']['SER']>metrics['late']['SER'],
                   errors_cleared_in_fixed_late_window=metrics['full']['symbol_errors']>0 and
                       metrics['late_rescore']['symbol_errors']==0)
        for plane,metrics in zero.items()
    }
    symbols = formal.deck.symbols('payload')
    low,high = formal_score.VERIFY
    return dict(schema=SCHEMA,status='retained_raw_window_diagnostic_complete',cutoff_s=CUTOFF_S,
        phase=-1,codes={'a':0,'b':60},original_formal_manifest_sha256=FORMAL_SHA,
        rescore_manifest_sha256=common.sha(MANIFEST),original_summary_sha256=summary_sha,
        selection_files_sha256=pins,original_payload_symbol_sha256=prior['payload_symbol_sha256'],
        late_payload_symbol_sha256=hashlib.sha256(bytes(symbols[low:high])).hexdigest(),
        late_adc_tx_indices=[low,high],late_ffe_center_tx_indices=[low+8,high-8],
        original_496_payload_score_reproduced=True,zero_skew_window_change=zero_window_change,
        time_dependence_causality='Error timing and signed detector residual diagnose window sensitivity; startup cause is unverified.',
        cases=cases,late_pairs=late_pairs(cases))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('verify','rescore'))
    parser.add_argument('--root',type=Path)
    args = parser.parse_args()
    formal.align_package.check_manifest(ROOT)
    formal.verify()
    if args.mode=='verify':
        print('C0 payload rescore and original package SHA verified')
        return
    common.need(args.root is not None, 'Supply the original formal C0 campaign directory')
    root = args.root.absolute()
    common.need(root==root.resolve(strict=True) and root.is_dir(), 'Expected an existing campaign directory')
    result = rescore(root)
    path = root/OUTPUT
    if path.exists():
        owned = common.owned_file(root,path)[0]
        common.need(common.read(owned)==result, 'Existing rescore differs')
    else:
        formal.align_package.publish_new(path,result)
    print(path)


if __name__=='__main__':
    main()

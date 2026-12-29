"""Compare a complete PADISO or PADWIRE diagnostic to the same 72 measured RETX2 slots."""
import argparse
import history_metrics
import hashlib
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
PIN = ['856592', '1ed8f3da19cc4e71507e5903b59fa093bf0904356592e355269c067198750e32']
CONTROLS = {
    'first': ('852232', 'a95e3f713994360589dc727a52abbb1cec71b360f44df59f1767081553197db5'),
    'second': ('852260', '3a0cebd9f310b6aac952ceaa1f89038061d552164317d8d400c568b4ff909f5f')}
MODES = {'PADISO': 'first', 'PADWIRE': 'second'}
CONNECTION = {'PADISO': 'cross', 'PADWIRE': 'cross'}
TAPS = [1.039050448939695, -0.0996008282574347, -0.018720624733725696, 0.004504225460216966]
GAIN = .7893458881845794
def scale(mode):
    return 1. if mode=="RETX2" else 6/7
def coeff(mode):
    delta=1/64 if mode in MODES else 0.
    return [(a+b)*scale(mode) for a,b in zip(TAPS,(-delta,delta,0.,0.),strict=True)]
TARGETS = (64, 0, 127, 31, 96, 63, 65, 85, 42, 1, 126, 64)
HISTORY = ('plateau', 'alternate', 'multilevel')
LSB = .1 / 128
READ_PS = (143., 232.5, 298., 364.5, 440., 497.5, 552.)
COMPARE_PS = {'b5': 188.5, 'b4': 258., 'b2': 396., 'b0': 504.}
BASE_SHA = 'ae4c919f864c4ebab1313a7a0bab58baa7cdfbb23be14450980b5099a65aed4c'


def need(ok, message):
    if not ok:
        raise ValueError(message)


def pack(obj):
    return (json.dumps(obj, sort_keys=True, separators=(',', ':'), allow_nan=False)+'\n').encode()


def read(path, sha):
    need(path.is_file() and not path.is_symlink(), 'not a plain file')
    data = path.read_bytes()
    need(hashlib.sha256(data).hexdigest() == sha, 'digest mismatch')
    return json.loads(data)


def reference():
    checks = (HERE/'SHA256SUMS.txt').read_text('ascii').splitlines()
    need([s for s in checks if s.endswith('  bridge_direct.json')] ==
         [BASE_SHA+'  bridge_direct.json'], 'wrong RETX2 file pin')
    return read(HERE/'bridge_direct.json', BASE_SHA), BASE_SHA


def trims(mode):
    need(mode in MODES or mode == 'RETX2', 'mode')
    return {'b5': [1, 9], 'b1': [4, 6],
            'b2': [6, 4], 'b0': [8.3, 1.7]}


def measured_path(row, at):
    """Errors are relative to the desired input at the same slot, in input LSB."""
    out = {}

    def store(label, record):
        e = (record['diff_V']-row['target_diff_V'])/LSB
        cm = (record['cm_V']-.756855)*1000
        need(abs(e-record['target_error_lsb']) < 1e-8 and
             abs(cm-record.get('cm_error_mV', cm)) < 1e-8, 'path measurement')
        for suffix, x in (('_lsb',e),('_cm_mV',cm)):
            need(abs(out.setdefault(label+suffix,x)-x) < 1e-8, 'path witness disagreement')

    release = row['release_witness']
    for ps, label in ((38,'38'), (38.75,'38p75'), (41,'41')):
        sample = release['points'][str(ps)]
        need(at(sample['time_s'], ps), 'release time')
        off = ps >= 38.75
        need(sample['clock_low_both_endpoints'] is off and
             abs(sample['phi_V']-(0. if off else .45)) <= 1e-6, 'release clock phase')
        for role in ('hold','bus','cml_input','cml_output'):
            store(role+label, sample['nodes'][role])

    for ps, edge in ((38,'master'),(41,None),(55,'low'),(65,'main')):
        sample = row['sample_path'][edge] if edge else row['track_witness']['after_standard']
        need(at(sample['time_s'],ps), 'path time')
        for name in ('hold','cml_input','cml_output','handoff'):
            store(name+str(ps),sample['nodes'][name])
        if edge:
            store('hold'+str(ps),row['primary_hold_at_'+edge])
            store('bus'+str(ps),row['bus_at_'+edge])
            store('source'+str(ps),row['source_at_'+edge])
        if ps in (55,65):
            store('handoff'+str(ps),row['handoff_at_'+edge])

    for suffix in ('_lsb', '_cm_mV'):
        def delta(new,old):
            return out[new+suffix]-out[old+suffix]
        for ps in ('38', '38p75', '41', '55', '65'):
            need(abs(delta('cml_input'+ps,'hold'+ps)) <= (2e-6/LSB if suffix=='_lsb' else .001),
                 'gate voltage differs from hold')
            out['hold'+ps+'_minus_bus'+suffix] = delta('hold'+ps, 'bus'+ps)
        for ps in ('38', '41', '55', '65'):
            out['handoff'+ps+'_minus_hold'+suffix] = delta('handoff'+ps, 'hold'+ps)
        for name in ('hold','bus','cml_input','cml_output'):
            out[name+'_release'+suffix] = delta(name+'38p75',name+'38')
            out[name+'_off'+suffix] = delta(name+'41',name+'38p75')
            out[name+'_41_to_55'+suffix] = delta(name+'55',name+'41')
            out[name+'_55_to_65'+suffix] = delta(name+'65',name+'55')
            if suffix=='_lsb':
                d = release['deltas_lsb']
                need(abs(d['38.75_to_41'][name]-out[name+'_off_lsb']) < 1e-8 and
                     abs(d['38_to_41'][name]-delta(name+'41',name+'38')) < 1e-8, 'off drift')
    return out


def slot(row, raw, code, j):
    target, start = TARGETS[j], j/1.75e9
    def at(t, ps):
        return abs(t-start-ps*1e-12) < 1e-18
    need(row['conversion'] == raw['conversion'] == code['conversion'] == j and
         row['target_code'] == code['expected_code'] == target and
         row['target_diff_V'] == (target-63.5)*LSB, 'slot order or target')
    for k in ('intended_edges_s', 'measured_edges_s'):
        need(len(row[k]) == 3 and all(at(t, p) for t, p in zip(row[k], (38, 55, 65))), 'aperture')
    values = measured_path(row, at)
    for field, key, limit in [('diff', 'lsb', 1), ('cm', 'cm_mV', 10)]:
        need(row['handoff_'+field+'_pass'] is
             all(abs(values[f'handoff{p}_{key}']) <= limit for p in (55, 65)), 'handoff gate')
    bits, prefix = [], {}
    for b, ps in zip(range(6, -1, -1), READ_PS, strict=True):
        tag = f'b{b}'
        w = row['decision_witness'][tag]
        need(at(w['read']['time_s'], ps), 'read time')
        v = w['read']['voltage_V']
        p, n = v[f'q{b}p'], v[f'q{b}n']
        need(math.isfinite(p) and math.isfinite(n), 'nonfinite read')
        zero, one = min(.18-p, n-.72), min(p-.72, .18-n)
        if tag in COMPARE_PS:
            prefix[tag] = list(bits)
            values.update({tag+'_margin0_mV': zero*1e3, tag+'_margin1_mV': one*1e3,
                           tag+'_qp_mV': p*1e3, tag+'_qn_mV': n*1e3})
            for point, offset in (('compare', 0), ('plus5', 5)):
                x = w[point]
                u = x['voltage_V']
                sense = u['sensep'] - u['sensen']
                need(at(x['time_s'], COMPARE_PS[tag]+offset) and
                     abs(sense-x['sensep_minus_sensen_V']) < 1e-10, 'sense time or polarity')
                values[tag+'_sense_'+point+'_mV'] = 1e3*sense
        bits.append(0 if zero >= 0 else 1 if one >= 0 else None)
    need(raw['bits_msb_to_lsb'] == bits and all(math.isfinite(x) for x in values.values()), 'raw bit')
    comp = None if None in bits else sum(x << (6-i) for i, x in enumerate(bits))
    reg = code['registered_565_code']
    def err(x):
        return None if x is None else x-target
    agree = comp is not None and comp == reg
    need((reg is None or (type(reg) is int and 0 <= reg <= 127)) and
         comp == code['comparator_code'] and err(comp) == code['comparator_error'] and
         err(reg) == code['registered_error'] and agree is code['comparator_registered_agreement'],
         'inconsistent codes')
    return dict(bits=bits, prefix=prefix, values=values, **code)


def budget(c, slots):
    z = c['slice_counts']
    errs = [s['comparator_error'] for s in slots if s['comparator_error'] is not None]
    regs = [s['registered_error'] for s in slots if s['registered_error'] is not None]
    resolved = sum(x is not None for s in slots for x in s['bits'])
    agree = sum(s['comparator_registered_agreement'] for s in slots)
    wrong, reg_wrong = (sum(e != 0 for e in a) for a in (errs, regs))
    peak = max(map(abs, errs), default=None)
    counts = dict(conversions=12, expected_raw_trials=84, resolved_raw_trials=resolved,
        available_comparator_codes=len(errs), available_registered_codes=len(regs),
        comparator_registered_agreements=agree, wrong_comparator_codes=wrong,
        maximum_abs_comparator_code_error=peak)
    need(all(z[k] == v for k, v in counts.items()), 'native counts')
    gates = dict(all_original_raw_bits_resolved=resolved == 84,
        all_comparator_registered_codes_agree=agree == 12,
        maximum_abs_code_error_at_most_1=len(errs) == 12 and peak <= 1,
        wrong_code_limit=len(errs) == 12 and wrong <= 6,
        all_original_physical_read_windows_valid=z['valid_physical_read_windows'] == 12,
        all_active_and_readout_common_modes_within_10mV=z['valid_common_mode_frames'] == 12)
    front = {k: all(r[k] is True for r in c['rows']) for k in
             ('edges_pass', 'source_target_pass', 'handoff_diff_pass', 'handoff_cm_pass')}
    front.update(primary_clock_train=c['clock_train']['actual_clock_train_pass'],
                 original_slice_code_gates=all(gates.values()))
    need(c['slice_gate']['checks'] == gates and c['checks'] == front and
         c['stage_case_pass'] is all(front.values()), 'native gates')
    return dict(**counts, original_checks=front, original_slice_checks=gates,
                wrong_registered_codes=reg_wrong, maximum_abs_registered_code_error=max(map(abs,regs), default=None),
                comparator_budget_left=6-wrong if len(errs) == 12 else None,
                registered_budget_left=6-reg_wrong if len(regs) == 12 else None,
                stage_case_pass=c['stage_case_pass'])


def extract(report, mode):
    need(mode in MODES or mode == 'RETX2', 'mode')
    account = MODES.get(mode, 'second')
    job = report['accepted_arrays']['A']
    need(report['stage'] == report['study_stage'] == 'A' and report['execution_account'] == account
         and report['status'] == 'complete' and report['diagnostic_only'] is True
         and job.isdecimal() and report['accepted_arrays'] == {'A': job}
         and (job == PIN[0] if mode == 'RETX2' else job not in {PIN[0], '858001','858007', '857597','857603', '857403','857409', '857234','857240', '857037','857044', '856798', '856804', '856586', '856102', '856287', '856293', '856171', '856177', '856094', '856046', '856040', '855954', '855931', '852232', '852260'})
         and (report['control_array'], report['control_report_sha256']) == CONTROLS[account]
         and report['completed_cases'] == report['planned_cases'] == len(report['cases']) == 6
         and report['stage_frontend_pass'] is report['full_112gs_adc_pass'] is None, 'study')
    result = []
    for i, c in enumerate(report['cases']):
        s = c['design']
        need(c['case_index'] == s['index'] == i and c['array_id'] == job and c['state'] == 'measured'
             and s['study_mode'] == mode and s['study_account'] == c['execution_account'] == account
             and s['hold_fF'] == (2.5 if i < 3 else 5) and s['stimulus'] == HISTORY[i%3]
             and s['reference_array'] == s['control_array'] == CONTROLS[account][0]
             and s['source_ohm'] == 1 and s['intervention_bank'] == 0 and s['open_delay_ps'] == 1.5
             and s['hold_dummy_nmos_gate'] == 'clock' and s['delayed_bank'] == 4
             and all(type(s[k]) is int and s[k] == 2 for k in
                     ('hold_dummy_nmos_units','active_bank_clocked_pmos_units','active_bank_pmos_replica_units'))
             and s['active_bank_parked_nmos_units'] == s['active_bank_replica_units'] == 0
             and s['active_bank_clocked_tg_units'] == s['active_bank_parked_tg_units'] == 0
             and s['unchanged_banks'] == list(range(1,8)) and s['primary_tg_parallel'] == s['cross_replica_units'] == 3
             and s['track_assist_ohm'] is None and s['shunt_ohm']==(None if mode=='RETX2' else 6400.) and s['control_reference_span_scale'] == 1.02
             and s['hold_dummy_nmos_width_nm'] == 1500 and s['reference_span_scale'] == 1.02
             and s['differential_scale'] == s['buffer_differential_gain'] == (GAIN/scale(mode) if mode=='RETX2' else 1.) and s['fir_base_array'] == '855931'
             and s['fir_taps'] == coeff(mode) and abs(s['fir_ui_s']-1/112e9) < 1e-24
             and s['decision_base_array'] == '855954' and s['trim_bits'] == [5, 2, 1, 0]
             and s['center_base_array'] == '856046' and s['input_unilateral'] is False
             and s['unilateral_bank'] is s['unilateral_gain'] is s['drive_limit_mV'] is None
             and s['coarse_base_array'] == '856102' and s['single_base_array'] == '856171'
             and type(s.get('fir_scale')) in (int,float) and s['fir_scale'] == scale(mode)
             and type(s.get('extra_hold_fF')) in (int,float) and s['extra_hold_fF'] == 0.
             and ((mode == 'RETX2' and all(k not in s for k in
                   ('retx2_base_array','bridge_fF','bridge_connection')))
                  or (mode in MODES and s.get('b0_cross_p_units_per_side')==1
                      and s.get('tapshift_base_array')=='857240'
                      and s.get('b4_nor_source')=='decode' and s.get('b0_xy_equalizer_units')==0
                      and s.get('b0_nor_source')=='decode' and s.get('output_isolated') is (mode=='PADISO') and s.get('bitfork_base_array')=='858007' and s.get('shunt_location')=='bank0_differential_drains'
                      and s.get('localreset_base_array')=='857603' and s.get('b0_buffer_p_nm')==240 and s.get('b0_buffer_n_nm')==240
                      and s.get('retx2_base_array') == PIN[0] and
                      type(s.get('bridge_fF')) is float and s['bridge_fF'] == 4.4 and
                      s.get('bridge_connection') == CONNECTION[mode]))
             and s['trim_pq_aF'] == trims(mode), 'case or intervention')
        need(len(c['rows']) == len(c['raw_decisions']) == len(c['codes']) == 12, 'missing slots')
        slots = [slot(c['rows'][j], c['raw_decisions'][j], c['codes'][j], j) for j in range(12)]
        result.append(dict(case_index=i, stimulus=s['stimulus'], hold_fF=s['hold_fF'],
                           budget=budget(c, slots), slots=slots))
    return result


def compare(report, base):
    need(hashlib.sha256(pack(base)).hexdigest() == BASE_SHA and base['pins'] == {'RETX2': PIN},
         'changed baseline')
    need(len(report['cases']) == 6, 'incomplete study')
    mode = report['cases'][0]['design']['study_mode']
    need(mode in MODES, 'unexpected intervention')
    cases = []
    for trial, old in zip(extract(report, mode), base['cases'], strict=True):
        slots = []
        for a, b in zip(trial['slots'], old['slots'], strict=True):
            same = {k: None not in a['prefix'][k] and a['prefix'][k] == b['prefix'][k] for k in COMPARE_PS}
            diff = {k: v-b['values'][k] for k, v in a['values'].items()}
            slots.append(dict(conversion=a['conversion'], target_code=a['expected_code'],
                              same_resolved_prefix=same, trial=a, retx2=b, trial_minus_retx2=diff))
        cases.append(dict(case_index=trial['case_index'], stimulus=trial['stimulus'], hold_fF=trial['hold_fF'],
                          trial_budget=trial['budget'], retx2_budget=old['budget'], slots=slots))
    return dict(history_metrics=history_metrics.summarize(cases,TARGETS),mode=mode, single_base_array='856171', retx2_base_array=PIN[0], bridge_fF=4.4,
                bridge_connection=CONNECTION[mode], trial_array=report['accepted_arrays']['A'], reference_pins=base['pins'],
                matched_slots_per_reference=72, matched_apertures=144, original_case_pass=[c['stage_case_pass'] for c in report['cases']],
                stage_frontend_pass=None, full_112gs_adc_pass=None, cases=cases,
                interpretation='Acquisition at 38 ps. _release is 38.75 minus 38 ps. _off is 41 minus 38.75 ps with clock low. '
                    'Only 55 and 65 ps handoff samples are gated. Hold and earlier errors are descriptive. '
                    'Signed margins in mV are min(180-low,high-720) for each polarity. '
                    'Sense is P minus N at compare and +5 ps. Deltas use the same slot. '
                    'A changed or unresolved prefix confounds bit attribution. '
                    'Registered budget is descriptive only. Incomplete code sets have null budget. No new gate.')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--report', type=Path, required=True)
    p.add_argument('--trial-sha256', required=True)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    base, h = reference()
    result = compare(read(args.report, args.trial_sha256), base)
    result.update(trial_sha256=args.trial_sha256, reference_sha256=h)
    data = pack(result)
    need(args.output.resolve().parent != HERE and not args.output.is_symlink(), 'write outside package')
    if not args.output.exists():
        with args.output.open('xb') as f:
            f.write(data)
    need(args.output.read_bytes() == data, 'conflicting result')
    print(result['mode'], result['trial_array'], 72, hashlib.sha256(data).hexdigest())


if __name__ == '__main__':
    main()

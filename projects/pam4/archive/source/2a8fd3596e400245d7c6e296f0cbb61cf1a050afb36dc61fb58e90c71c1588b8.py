"""Causal source correction on HDCLK. Same-slot signed contrasts only. Run after native report and comparison."""
from pathlib import Path
import argparse, hashlib, json, math, statistics

HERE=Path(__file__).resolve().parent
LSB=.1/128
PS=1e-12
TARGETS=(64,0,127,31,96,63,65,85,42,1,126,64)
HIST=('plateau','alternate','multilevel')
PINS={
'TGONLY':('852232','a95e3f713994360589dc727a52abbb1cec71b360f44df59f1767081553197db5'),
'TGCROSS':('852260','3a0cebd9f310b6aac952ceaa1f89038061d552164317d8d400c568b4ff909f5f'),
'HDCLK':('855931','d4f8fc52edd660b3608fb2e59006994afbb52f0b0053daec08c06b5ad933a8b7')}
MATCHED=('HDCLK',)
MODES={'FIR2':('first','TGONLY',*MATCHED),'FIR4':('second','TGCROSS',*MATCHED)}
TAPS={'FIR2':(1.039050448939695,-0.11381722753094343),
      'FIR4':(1.039050448939695,-0.0996008282574347,-0.018720624733725696,0.004504225460216966)}
RELEASE=('37.5','38','38.25','38.5','38.75','39','39.5','40','41')
EDGES=('55','65')
DIFF_KEYS=tuple(node+t for node in ('source','bus','hold') for t in ('_master',*RELEASE,*EDGES))+('handoff55','handoff65')


def need(ok,msg):
    if not ok:
        raise ValueError(msg)


def read(p,h):
    need(p.is_file() and not p.is_symlink(),'bad file')
    b=p.read_bytes()
    need(hashlib.sha256(b).hexdigest()==h,'digest mismatch')
    return json.loads(b)


def reference():
    lines=(HERE/'SHA256SUMS.txt').read_text('ascii').splitlines()
    pin,=[line.split('  ')[0] for line in lines if line.endswith('  ff_direct.json')]
    base=read(HERE/'ff_direct.json',pin)
    _,ctrl,*refs=MODES[base['mode']]
    need(base['pins']=={k:list(PINS[k]) for k in (ctrl,*refs)} and
         set(base['rows'])==set(refs) and all(len(v)==72 for v in base['rows'].values()),'wrong reference')
    return base,pin


def gates(c):
    z=c['slice_counts']
    err=[x['comparator_error'] for x in c['codes'] if x['comparator_error'] is not None]
    checks=dict(all_original_raw_bits_resolved=z['resolved_raw_trials']==84,
        all_comparator_registered_codes_agree=z['comparator_registered_agreements']==12,
        maximum_abs_code_error_at_most_1=len(err)==12 and max(map(abs,err))<=1,
        wrong_code_limit=len(err)==12 and z['wrong_comparator_codes']<=6,
        all_original_physical_read_windows_valid=z['valid_physical_read_windows']==12,
        all_active_and_readout_common_modes_within_10mV=z['valid_common_mode_frames']==12)
    fields=('edges_pass','source_target_pass','handoff_diff_pass','handoff_cm_pass')
    front={k:all(r[k] is True for r in c['rows']) for k in fields}
    front.update(primary_clock_train=c['clock_train']['actual_clock_train_pass'],original_slice_code_gates=all(checks.values()))
    need(len(c['codes'])==z['conversions']==12 and z['expected_raw_trials']==84
         and c['slice_gate']['checks']==checks and c['checks']==front
         and c['stage_case_pass'] is all(front.values()),'gate mismatch')


def slot(r,n):
    code=TARGETS[n]
    target=(code-63.5)*LSB
    start=n/1.75e9
    need(r['conversion']==n and r['target_code']==code and r['target_diff_V']==target,'slot mismatch')
    for key in ('intended_edges_s','measured_edges_s'):
        need(len(r[key])==3 and all(abs(t-start-p*PS)<1e-18 for t,p in zip(r[key],(38,55,65))),'wrong aperture')
    def error(node):
        e=(node['diff_V']-target)/LSB
        need(abs(e-node['target_error_lsb'])<1e-8,'wrong signed sample')
        return e
    def cm(node):
        return 1000*(node['cm_V']-.756855)
    x={}
    for name,field in (('source','source'),('bus','bus'),('hold','primary_hold')):
        sample=r[field+'_at_master']
        x[name+'_master']=error(sample)
        x[name+'_cm_master']=cm(sample)
    x['bus_minus_source_master']=x['bus_master']-x['source_master']
    for t in RELEASE:
        pt=r['release_witness']['points'][t]
        need(abs(pt['time_s']-start-float(t)*PS)<1e-18,'wrong release witness')
        nodes=pt['nodes']
        x['hold'+t]=error(nodes['hold'])
        x['cm'+t]=cm(nodes['hold'])
        for name in ('source','bus'):
            x[name+t]=error(nodes[name])
            x[name+'_cm'+t]=cm(nodes[name])
        x['bus_minus_source'+t]=x['bus'+t]-x['source'+t]
        x['local'+t]=x['hold'+t]-x['bus'+t]
    for name in ('source','bus','hold'):
        cm38='cm38' if name=='hold' else name+'_cm38'
        need(abs(x[name+'_master']-x[name+'38'])<1e-6 and
             abs(x[name+'_cm_master']-x[cm38])<1e-6,'master witness disagrees')
    for t,edge in (('55','low'),('65','main')):
        h,u=r['primary_hold_at_'+edge],r['handoff_at_'+edge]
        x['hold'+t],x['handoff'+t]=error(h),error(u)
        x['cm'+t],x['handoff_cm'+t]=cm(h),cm(u)
        for name in ('source','bus'):
            node=r[name+'_at_'+edge]
            x[name+t]=error(node)
            x[name+'_cm'+t]=cm(node)
        x['bus_minus_source'+t]=x['bus'+t]-x['source'+t]
    need(r['handoff_diff_pass'] is (max(abs(x['handoff'+t]) for t in ('55','65'))<=1)
         and r['handoff_cm_pass'] is (max(abs(x['handoff_cm'+t]) for t in ('55','65'))<=10),'wrong handoff gate')
    x['hold38_to_41']=x['hold41']-x['hold38']
    for k in ('hold','cm','bus','source'):
        x[k+'41_to_55']=x[k+'55']-x[k+'41']
    for k in ('bus','hold','handoff','cm','source'):
        x[k+'55_to_65']=x[k+'65']-x[k+'55']
    need(all(math.isfinite(v) for v in x.values()),'nonfinite')
    return x


def extract(r,mode):
    trial=mode in MODES
    if trial:
        account,ctrl,*_=MODES[mode]
    else:
        need(mode in MATCHED,'unmatched mode')
        account,ctrl='second','TGCROSS'
    control,digest=PINS[ctrl]
    need((r['control_array'],r['control_report_sha256'])==(control,digest),'wrong control')
    job=r['accepted_arrays']['A']
    need(r['stage']==r['study_stage']=='A' and r['execution_account']==account and
         r['status']=='complete' and r['diagnostic_only'] is True and
         job.isdecimal() and r['accepted_arrays']=={'A':job} and
         (job not in {v[0] for v in PINS.values()} if trial else job==PINS[mode][0]) and
         r['planned_cases']==r['completed_cases']==len(r['cases'])==6 and
         r['stage_frontend_pass'] is r['full_112gs_adc_pass'] is None,'wrong study')
    data=[]
    for i,c in enumerate(r['cases']):
        s=c['design']
        need(c['case_index']==s['index']==i and c['state']=='measured' and c['array_id']==job
             and c['execution_account']==s['study_account']==account and s['study_mode']==mode
             and s['hold_fF']==(2.5 if i<3 else 5) and s['stimulus']==HIST[i%3] and s['intervention_bank']==0
             and s['source_ohm']==1 and s['open_delay_ps']==1.5 and s['track_assist_ohm'] is None
             and s['differential_scale']==.7893458881845794 and len(c['rows'])==12,'case mismatch')
        need(s['control_array']==s['reference_array']==control and
             s['active_bank_clocked_tg_units']==0 and s['active_bank_clocked_pmos_units']==1 and
             s['active_bank_pmos_replica_units']==1 and
             s['active_bank_replica_units']==s['active_bank_parked_tg_units']==0,'wrong intervention')
        need(s.get('active_bank_parked_nmos_units')==0 and
             s.get('hold_dummy_nmos_units')==1 and s.get('hold_dummy_nmos_width_nm')==1500 and
             s.get('hold_dummy_nmos_gate')=='clock','wrong dummy configuration')
        if trial:
            taps=s.get('fir_taps')
            ui=s.get('fir_ui_s')
            need(s.get('fir_base_array')==PINS['HDCLK'][0] and type(ui) is float and abs(ui-1/112e9)<1e-24 and
                 type(taps) is list and len(taps)==len(TAPS[mode]) and
                 all(type(v) is float and abs(v-w)<1e-12 for v,w in zip(taps,TAPS[mode],strict=True)),
                 'wrong FIR configuration')
        else:
            need(all(k not in s for k in ('fir_taps','fir_ui_s','fir_base_array')),'unexpected FIR reference')
        gates(c)
        data.extend(slot(x,n) for n,x in enumerate(c['rows']))
    return data


def history_spread(g):
    """At identical load, conversion and target, compare the three histories."""
    out={}
    for k in DIFF_KEYS:
        out[k]=[]
        for n,target in enumerate(TARGETS):
            values={name:g[n+12*i][k] for i,name in enumerate(HIST)}
            lo=min(values,key=values.get)
            hi=max(values,key=values.get)
            out[k].append(dict(conversion=n,target_code=target,by_history=values,
                spread=values[hi]-values[lo],min_history=lo,max_history=hi,
                alternate_minus_plateau=values['alternate']-values['plateau'],
                multilevel_minus_plateau=values['multilevel']-values['plateau']))
    return out


def describe(g,*,delta=False):
    need(len(g)==36,'missing slots')
    signed={}
    for k in g[0]:
        v=[r[k] for r in g]
        j=max(range(36),key=lambda i:abs(v[i]))
        signed[k]=dict(signed_peak=v[j],history=HIST[j//12],conversion=j%12,median=statistics.median(v))
    x=[c-63.5 for c in TARGETS]
    avg=statistics.mean(x)
    denom=sum((a-avg)**2 for a in x)
    # A slope of zero for signed target error means unity transfer. In a contrast
    # the target cancels, so this same slope is already the change of gain.
    slopes={k:sum((a-avg)*b[k] for a,b in zip(x,g[:12],strict=True))/denom for k in DIFF_KEYS}
    spread=history_spread(g)
    hand=('handoff55','handoff65')
    count={k:sum(r['spread']>2 for r in spread[k]) for k in hand}
    count['either']=sum(any(spread[k][i]['spread']>2 for k in hand) for i in range(12))
    absolute={k:sum(abs(r[k])>2 for r in g) for k in hand}
    absolute['either']=sum(any(abs(r[k])>2 for k in hand) for r in g)
    return dict(metrics=signed,plateau_hold41_gain_error=slopes['hold41'],
        plateau_gain={k:v+(0 if delta else 1) for k,v in slopes.items()},
        history_spread=spread,spread_gt2_lsb_count=count,abs_gt2_lsb_count=absolute,
        slot1={k:spread[k][1] for k in hand})


def alternate(g):
    a=g[12:24]
    return dict(same_sign_handoff=sum(r['handoff55']*r['handoff65']>0 for r in a),
                paired_peak_slots={k:dict(conversion=j,target=TARGETS[j],
                    signed_errors_lsb=[a[j]['handoff55'],a[j]['handoff65']])
                    for k in ('handoff55','handoff65') for j in [max(range(12),key=lambda i:abs(a[i][k]))]},
                target96_minus_85={k:11+a[4][k]-a[7][k] for k in
                    DIFF_KEYS})


def compare(report,base):
    mode=base['mode']
    _,_,*refs=MODES[mode]
    need(set(base['rows'])==set(refs) and all(len(v)==72 for v in base['rows'].values()),'missing matched rows')
    need(base['pins']=={k:list(PINS[k]) for k in MODES[mode][1:]},'invalid reference pins')
    trial=extract(report,mode)
    groups=[]
    for start in (0,36):
        new=trial[start:start+36]
        values={mode:new}
        contrasts={}
        for name in refs:
            old=base['rows'][name][start:start+36]
            values[name]=old
            need(len(old)==len(new)==36 and all(set(a)==set(b) and all(math.isfinite(v) for v in b.values())
                 for a,b in zip(new,old,strict=True)),'invalid matched rows')
            diff=[{k:a[k]-b[k] for k in a} for a,b in zip(new,old,strict=True)]
            contrasts[name]=describe(diff,delta=True)
            contrasts[name]['source_abs_delta_peak_lsb']=max(abs(d[k]) for d in diff
                for k in DIFF_KEYS if k.startswith('source'))
            contrasts[name]['alternate_4_minus_7_change_lsb']={k:diff[16][k]-diff[19][k] for k in DIFF_KEYS}
        groups.append(dict(hold_fF=2.5 if start==0 else 5,
                           levels={k:dict(**describe(v),alternate=alternate(v)) for k,v in values.items()},
                           trial_minus=contrasts))
    return dict(mode=mode,trial_array=report['accepted_arrays']['A'],reference_pins=base['pins'],
                matched_slots_per_reference=72,groups=groups,
                units='Signed error vs original target in LSB. Source is measured upstream of correction. '
                      'Bus is measured after the source resistance. At 55/65 ps the source may carry later '
                      'symbols. _master and 38 are separate measurements. local = hold minus bus. '
                      'Common mode in mV relative to nominal. plateau_gain is fitted voltage gain with '
                      'intercept for levels and change of gain in trial_minus. spread_gt2_lsb_count counts '
                      '12 slots per edge by history range, abs_gt2_lsb_count counts 36 samples by absolute '
                      'value. either counts the union over edges. '
                      'gain error is plateau hold error slope vs centered target with intercept. '
                      'Contrast is trial minus reference before aggregation. Alternate ordering uses '
                      'continuous code(96) minus code(85), slots 4 and 7. At each slot, history_spread gives '
                    'the range (max minus min) in LSB across plateau, alternate and multilevel with signed '
                    'contrasts relative to plateau. Slot 1 is target 0. For trial_minus the spread uses '
                    'signed trial minus reference within each history. 41_to_55 and 55_to_65 are later '
                    'minus earlier in the same slot. No new gate.',
                original_case_pass=[c['stage_case_pass'] for c in report['cases']],
                stage_frontend_pass=None,full_112gs_adc_pass=None)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--trial-sha256',required=True)
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    base,h=reference()
    result=compare(read(args.report,args.trial_sha256),base)
    result.update(trial_sha256=args.trial_sha256,reference_sha256=h)
    payload=(json.dumps(result,allow_nan=False,sort_keys=True,separators=(',',':'))+'\n').encode()
    need(args.output.resolve().parent!=HERE and not args.output.is_symlink(),'write outside package')
    if not args.output.exists():
        with args.output.open('xb') as f:
            f.write(payload)
    need(args.output.read_bytes()==payload,'conflicting result')
    print(result['mode'],result['trial_array'],72,hashlib.sha256(payload).hexdigest())


if __name__=='__main__':
    main()

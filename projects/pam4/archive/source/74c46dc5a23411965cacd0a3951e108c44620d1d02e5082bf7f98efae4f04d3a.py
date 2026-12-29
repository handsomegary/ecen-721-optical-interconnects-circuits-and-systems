"""Deterministic, bounded case29-derived physical candidates; no execution or I/O."""

import copy
import hashlib
import itertools
import math
import re

SOURCE_CASE29_SHA256 = 'db3c6692813786c5e508d1a8a2a8c476a67bd0a3e1f06f850dcfc5742dc07ecd'
SOURCE_CASE21_SHA256 = '532f9e8f79e9d4c9f668080a76a74b63b9681a01115f16703bc79e12754f70ec'
PERIOD_S = 1 / 1.75e9
STROBE_S = .25e-12
LOCAL_STOP_S = 5.71425e-9
FULL_STOP_S = 6.85075e-9
BITS = (6, 5, 4, 3, 2, 1, 0)
BASE_SCHEDULE = {
    6: (78.,108.,143.,145.), 5: (143.5,188.5,232.5,234.5),
    4: (233.,258.,298.,300.), 3: (298.5,324.5,364.5,366.5),
    2: (365.,396.,440.,442.), 1: (440.5,453.5,497.5,499.5), 0: (498.,504.,552.,554.),
}
FRONT_PAIRS = ((0,0),(0,2),(0,4),(2,0),(2,2),(4,0))
DRIVE_MASKS = ('none','b0','b1','both')
AXES = ('front_shift_ps','msb_extra_setup_ps','b1_compare_delay_ps',
        'b0_compare_delay_ps','b1_assist_offset_ps','drive_mask')
BASE_KEY = (0,0,0,0,10,'none')


def need(condition, message):
    if not condition: raise ValueError(message)


def _registry():
    keys = []
    # First five lanes start with distinct baseline/own-trial/clock/drive controls.
    priority = [BASE_KEY,(0,2,0,0,10,'none'),(0,0,2,0,10,'none'),
                (0,0,0,2,10,'none'),(0,0,0,0,10,'b0'),
                (0,0,0,0,12,'none'),(0,0,0,0,10,'b1'),(2,0,0,0,10,'none'),
                (0,0,0,4,10,'none'),(0,0,1,0,10,'none')]
    for key in priority:
        if key not in keys: keys.append(key)
    singles = []
    for front, extra in FRONT_PAIRS: singles.append((front,extra,0,0,10,'none'))
    for value in range(5): singles.append((0,0,value,0,10,'none'))
    for value in range(0,11,2): singles.append((0,0,0,value,10,'none'))
    for value in range(8,23,2): singles.append((0,0,0,0,value,'none'))
    for value in DRIVE_MASKS: singles.append((0,0,0,0,10,value))
    for key in singles:
        if key not in keys: keys.append(key)
    control_count = len(keys)
    cross = []
    for pair, b1, b0, assist, drive in itertools.product(FRONT_PAIRS,range(5),range(0,11,2),range(8,23,2),DRIVE_MASKS):
        key = (*pair,b1,b0,assist,drive)
        if key not in keys: cross.append(key)
    def rank(key):
        changed = sum(value != base for value,base in zip(key,BASE_KEY))
        distance = sum(abs(key[i]-BASE_KEY[i]) for i in range(5))
        return changed,distance,key
    keys.extend(sorted(cross,key=rank))
    need(len(keys)==len(set(keys))==5760,'Variant registry is not unique/exhaustive')
    anchors = priority + [(0,0,0,0,14,'none'),(0,0,0,6,10,'none'),
        (2,0,2,0,10,'none'),(2,0,0,4,10,'b0'),(0,0,2,4,12,'both')]
    need(len(anchors)==len(set(anchors))==15,'Wrong reserved bridge-probe anchors')
    probes=[(*anchor,trim)for anchor in anchors for trim in (-8,-4,4,8)]
    combined=[(*key,0)for key in keys[:control_count]]+probes+[(*key,0)for key in keys[control_count:]]
    need(len(combined)==len(set(combined))==5820,'Expanded registry is not unique')
    return tuple(combined),control_count,control_count+len(probes)


_KEYS, CONTROL_COUNT, BRIDGE_PROBE_END = _registry()


def variant_count(): return len(_KEYS)


def variant_spec(index):
    need(type(index) is int and 0<=index<len(_KEYS),'Variant index outside frozen registry')
    key = _KEYS[index]; spec = dict(zip((*AXES,'bridge_trim_percent'),key))
    spec.update(index=index,variant_key=f'v{index:04d}',lane=index%5,
        tier='baseline' if index==0 else 'targeted_control' if index<CONTROL_COUNT else 'bounded_bridge_probe' if index<BRIDGE_PROBE_END else 'bounded_cross',
        raw_read_b1_ps=497.5,raw_read_b0_ps=552.,readout_ps=565.,clock_off_ps=568.,
        physical_thresholds_unchanged=True,reference_tg_unchanged=True,
        static_weight_trim=key[-1]!=0,bridge_scale=1+key[-1]/100,automatic_full_validation=False)
    return spec


def _number(value): return format(value,'.16g')


def _pulse(name,on,off=568.):
    return (f'V_{name} ({name} 0) vsource type=pulse val0=0 val1=0.9'
            f' delay={_number(on*1e-12-.5e-12)} rise=1e-12 fall=1e-12'
            f' width={_number((off-on)*1e-12-1e-12)} period={_number(PERIOD_S)}')


def timing_schedule(spec):
    schedule = copy.deepcopy(BASE_SCHEDULE); front=spec['front_shift_ps']
    for bit in (6,5,4,3,2): schedule[bit]=tuple(v-front for v in BASE_SCHEDULE[bit])
    old=schedule[6];schedule[6]=(old[0]-spec['msb_extra_setup_ps'],*old[1:])
    schedule[1]=(440.5-front,453.5+spec['b1_compare_delay_ps'],497.5,499.5)
    schedule[0]=(498.,504.+spec['b0_compare_delay_ps'],552.,554.)
    need(schedule[6][0]>=74 and schedule[1][2:]==(497.5,499.5)
         and schedule[0][2:]==(552.,554.),'Unsafe sampling/read budget')
    for previous,current in zip(BITS,BITS[1:]):
        need(schedule[current][0]-.5>=schedule[previous][2], 'Trial edge begins before preceding raw read')
    need(all(launch<compare<read<release<565 for launch,compare,read,release in schedule.values()),'Invalid physical schedule')
    return schedule


def _cell(rows,name):
    starts=[i for i,row in enumerate(rows)if row.startswith('subckt '+name+' ')]
    ends=[i for i,row in enumerate(rows)if row=='ends '+name]
    need(len(starts)==len(ends)==1 and starts[0]<ends[0],'Wrong source cell: '+name)
    return starts[0],ends[0]


def _drive_patch(rows,spec):
    chosen=() if spec['drive_mask']=='none' else (0,1) if spec['drive_mask']=='both' else (int(spec['drive_mask'][-1]),)
    definitions=[]; replacements={}; audits=[]
    for bit in chosen:
        mapping={}
        for old,role in (('SAR_OAI21_X2','OAI'),('SAR_NOR3_P3','NOR'),('SAR_NDINV2','INV')):
            first,last=_cell(rows,old);new=f'SAR_CAMP_B{bit}_{role}_D2';mapping[old]=new
            body=rows[first+1:last]; need(body and all(re.match(r'^\S+\s+\([^)]*\)\s+\S+\s+',row) for row in body),'Unexpected non-MOS drive cell')
            copies=[]
            for row in body:
                label=row.split()[0];copies.extend((row,label+'_CAMP2'+row[len(label):]))
            definitions.extend((rows[first].replace('subckt '+old+' ','subckt '+new+' ',1),*copies,'ends '+new))
        names=[f'XND{kind}{side}{bit}' for side in 'pn' for kind in ('O','Z','IO','IZ')]+[f'XQOUT{bit}{side}' for side in 'pn']
        for name in names:
            matches=[row for row in rows if row.startswith(name+' ')]
            need(len(matches)==1,'Missing/duplicate target drive instance')
            row=matches[0];old=row.split()[-1];need(old in mapping,'Unexpected target drive cell')
            replacements[row]=row[:-len(old)]+mapping[old]
        audits.append(dict(bit=bit,scale=2,rewired_top_instances=10,cloned_logic_cells=3,
            original_complete_cdf_cards_replicated=True,first_qbuffer_inverter_unchanged=True,
            qdecode_input_load_and_second_qbuffer_drive_both_scaled=True))
    return [replacements.get(row,row) for row in rows]+definitions,audits


def _bridge_patch(rows,spec):
    if not spec['bridge_trim_percent']: return rows,[]
    expected={
        'Cbridgep':('mp','lp'),'Cbridgen':('mn','ln'),
        'Cbridge_mainp':('mp','0'),'Cbridge_mainn':('mn','0'),
        'Cbridge_lowp':('lp','0'),'Cbridge_lown':('ln','0'),
    }
    replacements={};audits=[];matched={}
    for name,ports in expected.items():
        matches=[row for row in rows if row.startswith(name+' ')];need(len(matches)==1,'Missing/duplicate symmetric bridge anchor')
        row=matches[0];terminals=re.match(r'^\S+\s+\(([^)]+)\)',row)
        need(terminals is not None and tuple(terminals[1].split())==ports,'Wrong bridge terminals')
        values=re.findall(r'\bc=(\S+)',row);need(len(values)==1,'Wrong scalar bridge capacitance')
        old=float(values[0]);need(math.isfinite(old)and old>0,'Invalid original bridge value')
        new=old*spec['bridge_scale'];replacements[row]=re.sub(r'\bc=\S+','c='+_number(new),row,count=1)
        matched[name]=old;audits.append(dict(name=name,original_F=old,new_F=new,scale=spec['bridge_scale']))
    for prefix in ('Cbridge','Cbridge_main','Cbridge_low'):
        need(matched[prefix+'p']==matched[prefix+'n'],'Original bridge arms are not matched')
    return [replacements.get(row,row)for row in rows],audits


def build(source_case29,wave_case29,index,full=False):
    spec=variant_spec(index);schedule=timing_schedule(spec)
    need(isinstance(source_case29,bytes) and source_case29.endswith(b'\n') and b'\r'not in source_case29,'Expected frozen LF case29 source')
    rows=source_case29.decode('ascii').splitlines()
    trans=[r for r in rows if r.startswith('tranResponse tran ')];need(len(trans)==1,'Wrong source transient')
    old_stop=re.findall(r'\bstop=(\S+)',trans[0]);need(len(old_stop)==1,'Wrong source stop')
    canonical=re.sub(r'\bstop=\S+','stop='+_number(LOCAL_STOP_S),trans[0],count=1)
    normalized=('\n'.join(canonical if r==trans[0] else r for r in rows)+'\n').encode('ascii')
    need(hashlib.sha256(normalized).hexdigest()==SOURCE_CASE29_SHA256,'Wrong actual case29 source bytes')
    wave=copy.deepcopy(wave_case29)
    need(wave['period_s']==PERIOD_S and wave['strobe_s']==STROBE_S,'Changed native period/strobe')
    need(len(wave['conversions'])>= (12 if full else 10),'Full mode requires original twelve-conversion metadata')
    wave['conversions']=wave['conversions'][:12 if full else 10]
    need([cv['index']for cv in wave['conversions']]==list(range(len(wave['conversions']))),'Changed original frame indices')
    for cv in wave['conversions']:
        origin=cv['index']*PERIOD_S
        need([t['bit']for t in cv['trials']]==list(BITS),'Changed original bit order')
        for trial in cv['trials']:
            launch,compare,read,release=schedule[trial['bit']]
            trial.update(launch_s=origin+launch*1e-12,compare_s=origin+compare*1e-12,
                pre_s=origin+(compare-.5)*1e-12,read_s=origin+read*1e-12,trial_release_s=origin+release*1e-12)
        need(abs(cv['end_s']-(origin+565e-12))<1e-21,'Changed original565ps endpoint')
    stop=FULL_STOP_S if full else LOCAL_STOP_S;wave['stop_s']=stop
    replacements={trans[0]:re.sub(r'\bstop=\S+','stop='+_number(stop),trans[0],count=1)}
    changed_sources=[]
    def replace_source(name,new):
        matches=[r for r in rows if r.startswith('V_'+name+' ')];need(len(matches)==1,'Missing/duplicate frozen timing source: '+name)
        if matches[0]!=new:replacements[matches[0]]=new;changed_sources.append(name)
    for bit in BITS:
        launch,compare,read,release=schedule[bit]
        # Do not normalize unchanged rows: baseline must stay byte-identical.
        if (launch,release)!=(BASE_SCHEDULE[bit][0],BASE_SCHEDULE[bit][3]):replace_source('trial'+str(bit),_pulse('trial'+str(bit),launch,release))
        if compare!=BASE_SCHEDULE[bit][1]:replace_source('clk'+str(bit),_pulse('clk'+str(bit),compare))
    assist=schedule[1][1]+spec['b1_assist_offset_ps']
    if assist!=463.5:replace_source('clk1_boost',_pulse('clk1_boost',assist))
    patched=[replacements.get(row,row)for row in rows];patched,drive=_drive_patch(patched,spec)
    patched,bridge=_bridge_patch(patched,spec)
    if bridge:
        caps=[]
        for row in patched:
            match=re.match(r'^(C\S+)\s+\(([^)]+)\).*\bc=(\S+)',row)
            if match:
                try: value=float(match[3])
                except ValueError: continue
                caps.append((match[1],tuple(match[2].split()),value))
        ratios=[]
        for side,main,low in (('p','mp','lp'),('n','mn','ln')):
            coupling=next(value for name,ports,value in caps if name=='Cbridge'+side)
            low_total=sum(value for name,ports,value in caps if low in ports and main not in ports)
            ratios.append(coupling/(coupling+low_total))
        need(abs(ratios[0]-ratios[1])<1e-15,'Trimmed bridge arm ratios differ')
        wave['nominal_low_to_main_unit_weight']=ratios[0]
    bench=('\n'.join(patched)+'\n').encode('ascii')
    return bench,dict(wave=wave,spec=spec,variant_index=index,variant_key=spec['variant_key'],
        schedule_ps={str(bit):list(times)for bit,times in schedule.items()},
        assist_midpoint_ps=assist,assist_offset_from_actual_b1_compare_ps=spec['b1_assist_offset_ps'],
        primary_readout_ps=565,raw_read_b1_ps=497.5,raw_read_b0_ps=552,
        source_case29_sha256=SOURCE_CASE29_SHA256,portable_sha256=hashlib.sha256(bench).hexdigest(),
        changed_timing_source_names=changed_sources,drive_changes=drive,bridge_changes=bridge,frame_count=len(wave['conversions']),
        full_original_twelve=bool(full),physical_thresholds_unchanged=True,
        bounds=dict(msb_trial_midpoint_not_before_ps=74,trial_edge_not_before_prior_raw_read=True,
            pre_main_track_closes_ps=65,original_sample_ps=67,conv_midpoint_ps=73),
        mechanism_limits='Bounded physical hypotheses, not predicted passes; delayed compare shortens regeneration, stronger gates increase qmid loading, and early front phases change acquisition history')

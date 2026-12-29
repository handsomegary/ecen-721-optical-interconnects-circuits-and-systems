"""One read-only, hash-pinned extraction of case23 conversion8 bit1 sense history.

CLI: case23_trace.py RAW_PATH NEW_OUTPUT_JSON
The existing source run must retain its original case/execution/measurement files
and root-level sar7_cml_drive2_summary.json. Output is an exclusive new JSON file.
This is a replay input source, not an ADC result or a new PSF simulation.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import math
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parent
SCHEMA='pam4_sar7_case23_input_history_v1'
CASE_ID='sar7_23_tt_175gs_cml_drive2'
JOB_ID='761986'
RAW_SHA='04d0f9ce086b8c49b9961f5dba00f2f95ad44c28b204f986bf02414843a1e9c9'
SUMMARY_SHA='6139242337932516bf32d938f7ed19fe176cbc1b116869641c66e461ce835bae'
PACKAGE_MANIFEST_SHA='f98875b1a3f79f86469668c8048730f0a32a12e7286d4a60cffef0c2db872381'
PORTABLE_DECK_SHA='ae60badd4499e1b572cfe3aada353a3f62b0ac78578a1142809f071f22b2518b'
STAGED_DECK_SHA='64d27c678191ba845ed0c6352920b2ee47eafe0ccaaea8601c20b130478abd63'
METADATA_SHA={
    'case.json':'6bc061ba17c67ac85a4f63d8bcad7b3807680f7e87fa8febb97c8910d2da21a8',
    'run_status.json':'d456cfacfa221dde227cbed3677c4eebac402ba9cf22a88ee2baebbd7345ba55',
    'measurements.json':'ecba3123a675f21caf60429295288ab40e545ff146d49bea12fa87a8540102ca',
    'execution_intent.json':'dca45bbd7ed7c41632a024ce81358374e4b7e98d2fb9a3c7f7f2f9905adef2db',
    'bench.scs':STAGED_DECK_SHA,
}
SELECTED=['time','sensep','sensen']
PS=1e-12
PERIOD=1/1.75e9
COMPARE_S=8*PERIOD+453.5*PS
LSB_V=.1/128
OFFSETS=tuple(-10+i*.25 for i in range(225))
DIFF_TOL_LSB=.01
CM_TOL_V=2e-5
MAX_RAW_BYTES=128*1024**2


def need(condition,message):
    if not condition:raise ValueError(message)


def sha(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for part in iter(lambda:stream.read(1024**2),b''):digest.update(part)
    return digest.hexdigest()


def dependencies():
    package=Path(os.environ.get('PAM4_SAR7_CASE23_PACKAGE',ROOT.parent/'PAM4_SAR7_CML_DRIVE2_LEASE_FIX_20261117')).absolute()
    need(package.resolve(strict=True)==package and package.is_dir(),'Case23 package must be an existing canonical directory')
    manifest=package/'SHA256SUMS.txt'
    need(sha(manifest)==PACKAGE_MANIFEST_SHA,'Wrong immutable source case23 package manifest')
    entries=[row.split('  ',1) for row in manifest.read_text(encoding='ascii').splitlines()]
    need(entries and len({name for digest,name in entries})==len(entries),'Source package manifest malformed')
    for digest,name in entries:
        item=package/name
        need(Path(name).name==name and item.resolve(strict=True).parent==package and sha(item)==digest,'Immutable source package changed')
    sys.path.insert(0,str(package))
    try:
        pilot=importlib.import_module('sar7_cml_drive2')
        need(Path(pilot.__file__).resolve().parent==package,'Another source module is already imported')
    finally:sys.path.pop(0)
    need(pilot.CASE_ID==CASE_ID and pilot.native.PERIOD==PERIOD,'Unexpected source case or period')
    return pilot


def source_receipt():
    return dict(case_id=CASE_ID,job_id=JOB_ID,raw_sha256=RAW_SHA,summary_sha256=SUMMARY_SHA,
        case_sha256=METADATA_SHA['case.json'],status_sha256=METADATA_SHA['run_status.json'],
        measurement_sha256=METADATA_SHA['measurements.json'],execution_intent_sha256=METADATA_SHA['execution_intent.json'],
        package_manifest_sha256=PACKAGE_MANIFEST_SHA,staged_deck_sha256=STAGED_DECK_SHA)


def timing_record():
    return dict(conversion=8,bit=1,compare_s=COMPARE_S,offset_start_ps=-10,offset_end_ps=46,step_ps=.25)


def validate_points(points):
    need(isinstance(points,list) and len(points)==len(OFFSETS),'Expected225 fixed-grid pair points')
    for expected,point in zip(OFFSETS,points,strict=True):
        need(isinstance(point,dict) and set(point)=={'offset_ps','p_V','n_V'},'Wrong history point shape')
        need(all(type(point[key]) in (int,float) and math.isfinite(point[key]) for key in point),'Nonfinite or nonscalar history value')
        need(point['offset_ps']==expected,'History offsets must be the exact quarter-ps grid')
        need(0<point['p_V']<.95 and 0<point['n_V']<.95,'Sense voltage outside source domain')
    get=lambda offset:points[int((offset+10)*4)]
    need(get(0)['p_V']<get(0)['n_V'],'Onset polarity does not match the measured negative case23 input')
    need(get(15)['p_V']>get(15)['n_V'],'Measured early-positive phase is missing')
    return points


def phase_references(summary):
    need(summary['case_id']==CASE_ID and str(summary['job_id'])==JOB_ID,'Wrong source summary case/job')
    need(summary['provenance']['tran_sha256']==RAW_SHA,'Source summary raw provenance differs')
    row=next((item for item in summary['timing'] if item['conversion']==8 and item['bit']==1),None)
    need(row is not None,'Missing conversion8 bit1 source timing')
    phases=[]
    snap=row['snapshots']['precompare']
    phases.append((-.5,snap['sense_diff_lsb'],snap['sense_common_mode_V']))
    by_offset={}
    for label,value in row['q_buffer']['reference_path']['phase_observations'].items():
        if label.startswith('compare_plus_') or label in ('read','release'):
            offset=value['ps_from_compare']
            rounded=round(offset*4)/4
            if -10<=rounded<=46:
                need(abs(offset-rounded)<1e-6,'Source phase is off the fixed replay grid')
                need(abs(value['at_s']-(COMPARE_S+rounded*PS))<1e-21,'Source phase time origin differs')
                by_offset[rounded]=(value['sense_lsb'],None)
    cmrow=next(item for item in summary['cml_diagnostic']['trial_phase_points'] if item['conversion']==8 and item['bit']==1)
    for label in ('precompare','compare','compare_plus_15ps','compare_plus_30ps','read'):
        value=cmrow['phases'][label];offset=round((value['at_s']-COMPARE_S)/PS*4)/4
        need(abs(value['at_s']-(COMPARE_S+offset*PS))<1e-21,'CML phase time origin differs')
        if -10<=offset<=46:by_offset[offset]=(value['sense_diff_lsb'],value['sense_common_mode_V'])
    for offset in (0.,5.,10.,15.,20.,30.,44.,46.):need(offset in by_offset,'Required measured phase missing')
    return sorted({offset:(diff,cm) for offset,diff,cm in phases+[(offset,*value) for offset,value in by_offset.items()]}.items())


def checked_phase_records(points,summary):
    result=[]
    for offset,(expected_diff,expected_cm) in phase_references(summary):
        point=points[int(round((offset+10)*4))]
        measured_diff=(point['p_V']-point['n_V'])/LSB_V;measured_cm=(point['p_V']+point['n_V'])/2
        valid=abs(measured_diff-expected_diff)<=DIFF_TOL_LSB and (expected_cm is None or abs(measured_cm-expected_cm)<=CM_TOL_V)
        need(valid,'Extracted phase differs from the immutable measured summary')
        result.append(dict(offset_ps=offset,measured_diff_lsb=measured_diff,expected_diff_lsb=expected_diff,
            measured_cm_V=measured_cm,expected_cm_V=expected_cm,**{'pass':True}))
    return result


def snapshot_sources(pilot,case_dir,summary_path):
    hashes={}
    for name,expected in METADATA_SHA.items():
        path,_=pilot.common.owned_file(case_dir,case_dir/name);actual=sha(path)
        need(actual==expected,'Case23 source execution metadata/deck changed')
        hashes[name]=actual
    path,_=pilot.common.owned_file(case_dir.parent,summary_path)
    need(sha(path)==SUMMARY_SHA,'Wrong immutable measured source summary')
    hashes['summary']=SUMMARY_SHA
    return hashes


def extract_history(raw_path,output_path):
    output=Path(output_path).absolute()
    need(not output.exists() and not output.is_symlink(),'Output already exists; never overwrite a source or result')
    need(output.parent.is_dir() and output.parent.resolve(strict=True)==output.parent,'Output parent must already exist without redirection')
    pilot=dependencies();raw=Path(raw_path).absolute()
    need(raw.name=='tranResponse.tran.tran' and raw.parent.name=='raw','Expected retained native case23 transient path')
    case_dir=raw.parent.parent
    need(case_dir.name==CASE_ID and case_dir.resolve(strict=True)==case_dir,'Wrong or redirected source case directory')
    need(case_dir.parent.name.startswith('pam4_sar7_cml_drive2_lease_fix_20261117.'),'Wrong source run-root family')
    need(case_dir not in output.parents and case_dir.parent not in output.parents,'Write output only in a separate new audit root')
    pilot.common.owned_file(case_dir,raw)
    summary_path=case_dir.parent/'sar7_cml_drive2_summary.json'
    before=snapshot_sources(pilot,case_dir,summary_path)
    metadata=json.loads((case_dir/'case.json').read_text(encoding='utf-8'))
    status=json.loads((case_dir/'run_status.json').read_text(encoding='utf-8'))
    measured=json.loads((case_dir/'measurements.json').read_text(encoding='utf-8'))
    summary=json.loads(summary_path.read_text(encoding='utf-8'))
    need(metadata['case']['case_id']==CASE_ID and metadata['portable_sha256']==PORTABLE_DECK_SHA,'Source case metadata differs')
    need(metadata['bench_sha256']==STAGED_DECK_SHA and metadata['schedule_ps']['1']==[440.5,453.5,497.5,499.5],'Source bit1 schedule differs')
    need(status['slurm_job_id']==JOB_ID and status['exit_code']==0 and status['solver_completion_errors']==0,'Source solver not complete/accepted')
    need(status['cpus_allocated']==status['requested_threads']==1 and status['solver_mode']=='classic','Source solver mode differs')
    need(status['input_deck_sha256_before']==status['input_deck_sha256_after']==STAGED_DECK_SHA,'Source input changed')
    need(str(measured['slurm_task_id'])==JOB_ID and measured['tran_sha256']==RAW_SHA,'Source measurements raw/job differs')
    need(summary['provenance']['measurements_sha256']==METADATA_SHA['measurements.json'],'Source summary measurement proof differs')
    need(summary['provenance']['execution_files_sha256']==measured['execution_files_sha256'],'Source report evidence hashes disagree')
    wave=metadata['wave'];trial=next(t for t in wave['conversions'][8]['trials'] if t['bit']==1)
    need(abs(trial['compare_s']-COMPARE_S)<1e-21 and wave['lsb_V']==LSB_V,'Source timing or voltage units differ')
    live=pilot.common.raw_inventory(case_dir)
    need(pilot.common.matches_historical_inventory(status['raw_inventory'],live),'Retained source raw inventory differs')
    matches=[item for item in live if item['path']=='raw/tranResponse.tran.tran']
    need(len(matches)==1 and matches[0]['sha256']==RAW_SHA and matches[0]['bytes']==118288663,'Wrong retained case23 raw hash/size')
    parse_count=0
    def selected(path):
        nonlocal parse_count
        parse_count+=1;need(parse_count==1,'Only one retained-PSF parse is allowed')
        return pilot.base.review.parse_selected(path,required=set(SELECTED),max_bytes=MAX_RAW_BYTES)
    parsed=pilot.base.review.safe_raw(case_dir,dict(status,raw_inventory=live),raw.name,parser=selected,max_bytes=MAX_RAW_BYTES)
    need(parse_count==1 and parsed.sha256==RAW_SHA and parsed.sweep_names==['time'],'Wrong selected PSF metadata')
    need(parsed.unit('time')=='s' and parsed.unit('sensep')==parsed.unit('sensen')=='V','Wrong PSF time/voltage units')
    values=parsed.values
    need(set(values)==set(SELECTED),'Unexpected selected trace set')
    time=pilot.score.validate_trace_arrays(values,set(SELECTED),wave['stop_s'],wave['strobe_s'])
    need(time[0]<=COMPARE_S-10*PS and time[-1]>=COMPARE_S+46*PS,'Source time coverage insufficient')
    points=[dict(offset_ps=offset,p_V=pilot.score.interpolate(time,values['sensep'],COMPARE_S+offset*PS),
        n_V=pilot.score.interpolate(time,values['sensen'],COMPARE_S+offset*PS)) for offset in OFFSETS]
    validate_points(points);checks=checked_phase_records(points,summary)
    after=snapshot_sources(pilot,case_dir,summary_path)
    need(after==before and pilot.common.raw_inventory(case_dir)==live,'Source evidence/raw changed during extraction')
    result=dict(schema=SCHEMA,source=source_receipt(),timing=timing_record(),units=dict(offset='ps',voltage='V'),
        points=points,phase_checks=checks,proof=dict(psf_parse_count=1,source_unchanged=True,selected_nodes=SELECTED))
    serialized=(json.dumps(result,indent=2,allow_nan=False)+'\n').encode('utf-8')
    with output.open('xb') as stream:
        stream.write(serialized);stream.flush();os.fsync(stream.fileno())
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('raw_path',type=Path);parser.add_argument('output_path',type=Path)
    args=parser.parse_args();result=extract_history(args.raw_path,args.output_path)
    print(json.dumps(dict(schema=SCHEMA,points=len(result['points']),psf_parse_count=result['proof']['psf_parse_count'],sha256=sha(args.output_path))))


if __name__=='__main__':main()

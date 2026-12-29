"""Create compact records from archived PAM4 simulation reports."""
import argparse
import hashlib
import json
from pathlib import Path
import re

REPORT_KEYS = (
    'schema','stage','experiment_stage','study_stage','diagnostic_only','status',
    'planned_cases','completed_cases','skipped_cases','requested_cases',
    'completed_mirror_pairs','completed_predecessor','stage_frontend_pass','full_112gs_adc_pass',
)
CASE_KEYS = (
    'case_index','local_index','design','state','stage_case_pass','diagnostic_only',
    'control_local_index','control_global_index','control_case_index','timing_sensitivity_only',
    'timing_eligible','checks','worst_by_node','slice_counts','slice_gate',
)
GROUP_KEYS = (
    'hardware_group','histories','complete','stage_group_pass','diagnostic_only',
    'timing_sensitivity_only','timing_eligible',
)
DIAGNOSTIC_KEYS = (
    'schema','mode','case_index','diagnostic_only','original_status','official_recovery',
    'adc_screen_applicable','adc_screen_pass','stage_frontend_pass','full_112gs_adc_pass',
    'decision_rail_levels_V','original_read_codes_reproduced','summary','limits','audit',
)
EXCLUDED_KEYS = {
    'hash','sha256','job_id','array_id','raw','psf','srf','trace','traces','waveform','waveforms',
    'samples','phase_receipt','receipt','cwd','environment','host','account','username','user',
    'reference_file','source_file','model','model_name','netlist','deck','license',
}
SAFE_KEY = re.compile(r'[A-Za-z0-9_.:-]{1,100}\Z')
SAFE_LABEL = re.compile(r'[A-Za-z0-9_.:+-]{1,96}\Z')
OMIT = object()

def compact_value(value, depth=0):
    if depth>5:
        return OMIT
    if value is None or isinstance(value,(bool,int,float)):
        return value
    if isinstance(value,str):
        return value if SAFE_LABEL.fullmatch(value) else OMIT
    if isinstance(value,list):
        if len(value)>24:
            return OMIT
        compact=[compact_value(x,depth+1) for x in value]
        return compact if all(x is not OMIT for x in compact) else OMIT
    if isinstance(value,dict):
        result={}
        for key,content in value.items():
            normalized=key.lower()
            if not SAFE_KEY.fullmatch(key) or normalized in EXCLUDED_KEYS or normalized.endswith(('_path','_root','_sha256','_log','_file')):
                continue
            item=compact_value(content,depth+1)
            if item is not OMIT:
                result[key]=item
        return result
    return OMIT

def select(data, keys):
    return compact_value({key:data[key] for key in keys if key in data})

def reduce_report(report):
    result=select(report,REPORT_KEYS)
    if isinstance(report.get('cases'),list):
        cases=report['cases']
        if not all(isinstance(case,dict) for case in cases):
            raise ValueError('Unsupported case shape')
        result['cases']=[select(case,CASE_KEYS) for case in cases]
        result['observed_case_rows']=len(cases)
    groups=report.get('hardware_groups')
    if isinstance(groups,list) and all(isinstance(group,dict) for group in groups):
        result['hardware_groups']=[select(group,GROUP_KEYS) for group in groups]
        result['observed_hardware_group_rows']=len(groups)
    for key in ('passing_hardware_groups','diagnostic_groups_meeting_original_gates'):
        values=report.get(key)
        if isinstance(values,list):
            result[key+'_count']=len(values)
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inputs', required=True, type=Path, help='Root of the available source reports')
    parser.add_argument('--mapping', required=True, type=Path, help='Version-to-report mapping')
    parser.add_argument('--output', required=True, type=Path, help='Directory for compact records and their index')
    args=parser.parse_args()
    roots=args.inputs.resolve()
    args.output.mkdir(parents=True,exist_ok=False)
    mapping=json.loads(args.mapping.read_bytes())
    records={}
    for version,row in mapping.items():
        if not SAFE_LABEL.fullmatch(version):
            raise ValueError('Unsupported version ID')
        output={'format':1,'version':version,'archive_status':row['archive_status'],'reports':[]}
        for report in row['reports']:
            source=(roots/report['input']).resolve()
            if not source.is_relative_to(roots):
                raise ValueError('Report path is outside the input root')
            body=source.read_bytes()
            data=json.loads(body)
            reduced=reduce_report(data) if report['kind']=='case_report' else select(data,DIAGNOSTIC_KEYS)
            output['reports'].append({'role':report['role'],'source_report':source.name,
                                      'source_sha256':hashlib.sha256(body).hexdigest(),'metrics':reduced})
        filename=version.lower()+'.json'
        payload=(json.dumps(output,ensure_ascii=False,separators=(',',':'))+'\n').encode('utf-8')
        (args.output/filename).write_bytes(payload)
        records[version]={'ref':f'records/{filename}','sha256':hashlib.sha256(payload).hexdigest(),'bytes':len(payload)}
    (args.output/'record_delta.json').write_text(json.dumps(records,indent=2)+'\n',encoding='utf-8')

if __name__=='__main__':
    main()

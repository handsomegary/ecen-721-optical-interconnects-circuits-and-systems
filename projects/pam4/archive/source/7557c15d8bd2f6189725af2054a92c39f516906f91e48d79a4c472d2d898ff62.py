"""Verify recovered diagnostic evidence and select the physical transplant cases."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
DUMMY = 'PAM4_TI112_SECONDARY_DUMMY_ACCT2_TT_20261207'
TRANSPLANT = 'PAM4_TI112_DUMMY_TRANSPLANT_ACCT2_TT_20261207'
RETRY = 'PAM4_TI112_SECONDARY_DUMMY_TIMEOUT_ACCT2_TT_20261207'
DUMMY_SEAL = '222359b2cc64a9dc54ef1eedacac3c367ca2c3c799d0a042d02dca48e045ae26'
CHILD_SEAL = '60407521c50630d693947c9201a3a5ef665f963227550b465b58633876d5d954'
NATIVE_APPROVAL = 'cc22979e96019e7fc64f2c0ba7e682227cea9ed8ee131eb6ca294d53a6715312'
NATIVE_TICKET = 'c499f5af3ccb1e65921b3baa13a0d5fa3034f4eb6bf51e5a1dc651cb24e74588'
STRONG_REPORT = 'e362433f4c3fedd220ed8f34cae72aa5308c31ca3306b5b6a67bd8a8b8137058'
CHECKS = {'edges_pass', 'source_target_pass', 'handoff_diff_pass', 'handoff_cm_pass', 'primary_clock_train', 'original_slice_code_gates'}
MODES = ('STRONG','PARK','ANTI','SYNC')
HISTORIES = ('plateau','alternate','multilevel')
ARTIFACTS = ('study_report.json','paired_comparison.json','acquisition_summary.json')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def valid_pin(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) is not None


def verify_manifest(directory, pin):
    seal = (directory/'SHA256SUMS.txt').read_bytes()
    require(valid_pin(pin) and digest(seal) == pin, 'Unexpected package seal: '+directory.name)
    names = set()
    for line in seal.decode('ascii').splitlines():
        match = re.fullmatch(r'([0-9a-f]{64}) [ *]([A-Za-z0-9_.-]+)',line)
        require(match is not None, 'Invalid package inventory')
        expected, name = match.groups()
        path = directory/name
        require(name not in names and path.resolve(strict=True).parent == directory.resolve() and
                not path.is_symlink() and digest(path.read_bytes()) == expected, 'Changed package member: '+name)
        names.add(name)
    require('AUTHORIZATION.json' in names, 'Missing authorization')
    return read(directory/'AUTHORIZATION.json')


def verified_designs(outputs):
    dummy = verify_manifest(outputs/DUMMY,DUMMY_SEAL)
    child = verify_manifest(outputs/TRANSPLANT,CHILD_SEAL)
    require(child['predecessor_approval_sha256'] == NATIVE_APPROVAL and
            child['predecessor_submission_sha256'] == NATIVE_TICKET and child['parent_array_id']=='828138',
            'Unrecognized retired child lineage')
    require(dummy['control_report_sha256']==STRONG_REPORT and len(set(dummy['portable_sha256'].values()))==72,
            'Wrong diagnostic design')
    rc = (outputs/'PAM4_TI112_RC_DEGEN_TT_20261128_RESULTS'/'rc_report.json').read_bytes()
    require(digest(rc)==child['control_report_sha256'],'Wrong physical controls')
    base = {c['case_index']:c for c in json.loads(rc)['cases']}
    families = {}
    for i in range(72):
        native = base[child['controls'][str(i)]['control_case_index']]
        require(native['state']=='measured' and native['portable_sha256']==child['controls'][str(i)]['control_sha256'],
                'Wrong physical case mapping')
        family = native['design']['hardware_group']
        families.setdefault(family, {})[i]=child['portable_sha256'][str(i)]
    require(len(families)==8 and all(len(x)==9 for x in families.values()), 'Wrong physical family grid')
    return dummy, families


def classify(summary, families):
    require(summary['control_array']=='827610' and summary['control_sha256']==STRONG_REPORT and
            summary['unique_control_slots']==288 and summary['trial_to_control_slots']==864 and
            summary['diagnostic_only'] is True and summary['stage_frontend_pass'] is None and
            summary['full_112gs_adc_pass'] is None and not summary['passing_hardware_groups'] and
            summary['invalid_slot_count']==0 and not summary['invalid_slots'], 'Incomplete or invalid joint evidence')
    verdicts = {}
    for mode in MODES:
        records = summary['original_gate_counts'][mode]['cases_detail']
        indexed = {}
        for row in records:
            key=(row['family'],row['history'])
            checks=row['checks']
            require(key not in indexed and set(checks)==CHECKS and all(type(x) is bool for x in checks.values())
                    and row['stage_case_pass'] is all(checks.values()) and
                    checks['original_slice_code_gates'] is row['slice_gate']['passed'], 'Unverified original gates')
            indexed[key]=row['stage_case_pass']
        require(len(indexed)==24,'Need all three histories in eight families')
        verdicts[mode]=indexed
    eligible = {}
    evidence = {}
    for base, child in sorted(families.items()):
        family=base+'_R0_TARGET_BOTH_ACQ_STRONG'
        measurement=summary['by_family'][family]
        counts = {}
        require(measurement['joint_eligible']==36, 'Family measurement coverage is incomplete')
        for mode in MODES:
            stats=measurement['arms'][mode]
            register=stats['registered']
            require(stats['conversions']==register['available']==36,'Missing registered codes')
            errors=register['outside_one']
            cm=stats['outside_native_common_mode_gate']
            require(type(errors) is int and type(cm) is int and 0<=errors<=36 and 0<=cm<=36,
                    'Invalid code or common-mode error count')
            counts[mode]={'passed':sum(verdicts[mode][family,h] for h in HISTORIES),'outside_one':errors,'outside_cm':cm}
        reference=counts['STRONG']
        anti=counts['ANTI']
        select=(anti['passed']==3 and all(counts[m]['passed']<3 for m in ('STRONG','PARK','SYNC'))
                and reference['outside_one']>0 and reference['outside_cm']>0
                and anti['outside_one']==anti['outside_cm']==0)
        evidence[base]=dict(eligible=select, observations=counts)
        if select:
            eligible.update(child)
    return {'disposition':'prepare_fresh_admission' if eligible else 'close_without_solver',
            'eligible_indices':sorted(eligible),'eligible_portable_sha256':{str(k):eligible[k] for k in sorted(eligible)},
            'eligible_families':[f for f,v in evidence.items() if v['eligible']], 'evidence':evidence}


def check_sources(merge, report, design):
    arrays=merge['accepted_arrays']
    require(merge['schema']=='ti112_secondary_dummy_recovery_merge_v1' and merge['status']=='complete'
            and merge['old_parent_array']=='828138' and bool(arrays)
            and set(arrays)<= {'original','pilot','retry'} and len(set(arrays.values()))==len(arrays)
            and all(re.fullmatch(r'[1-9][0-9]*', str(v)) and isinstance(v,str) for v in arrays.values())
            and all((role=='original')==(jid=='828138') and jid!='828500' for role,jid in arrays.items()),
            'Invalid recovery run identity')
    require(report['schema']==RETRY.lower() and report['status']=='complete' and report['completed_cases']==72
            and report['planned_cases']==72 and report['accepted_arrays']==arrays and report['diagnostic_only'] is True
            and report['stage_frontend_pass'] is None and report['full_112gs_adc_pass'] is None and
            not report['passing_hardware_groups'] and report['execution_account']=='second' and report['study_stage']=='A'
            and report['control_report_sha256']==STRONG_REPORT and report['control_array']=='827610',
            'Incomplete recovered diagnostic parent')
    sources=merge['case_sources']
    require(sources==report['case_sources'] and set(sources)=={str(i) for i in range(72)},'Missing case lineage')
    seen=set()
    by_source={}
    for row in report['cases']:
        i=row['case_index']
        require(type(i) is int and 0<=i<72 and i not in seen and row['state']=='measured','Invalid recovered index')
        seen.add(i)
        src=sources[str(i)]
        role=src['source']
        require(src['array_id']==row['array_id']==arrays[role] and src['job_id']==row['job_id']
                and re.fullmatch('[1-9][0-9]*',row['job_id']), 'Unbound individual job')
        require(src['portable_sha256']==design['portable_sha256'][str(i)]
                and all(src[k]==row[k] and valid_pin(src[k]) for k in
                        ('portable_sha256','phase_sha256','measurements_sha256','retirement_sha256')),
                'Mismatched case output pins')
        pair=src['approval_sha256'],src['submission_sha256']
        require(all(valid_pin(h) for h in pair) and (role!='original' or pair==(NATIVE_APPROVAL,NATIVE_TICKET)),
                'Wrong native authorization')
        require(by_source.setdefault(role,pair)==pair,'Conflicting native receipts for source')
    require(len(seen)==72 and len({s['job_id'] for s in sources.values()})==72 and set(by_source)==set(arrays),
            'Missing or repeated measured source')
    require(merge['source_receipts']=={
        role:{'approval.json':approval,'submission.json':ticket} for role,(approval,ticket) in by_source.items()
    },'Native receipts disagree with selected cases')
    last=next(role for role in ('retry','pilot','original') if role in arrays)
    require(report['last_array_id']==arrays[last] and by_source[last]==(report['approval_sha256'],report['submission_sha256']),
            'Final source receipt mismatch')
    return sources


def inspect(outputs, root, merge_pin, recovery_seal):
    design, families=verified_designs(outputs)
    verify_manifest(outputs/RETRY,recovery_seal)
    blob=(root/'merge_receipt.json').read_bytes()
    require(valid_pin(merge_pin) and digest(blob)==merge_pin, 'Unverified native merge receipt')
    merge=json.loads(blob)
    require(merge['package_manifest_sha256']==recovery_seal and
            merge['authorization_sha256']==digest((outputs/RETRY/'AUTHORIZATION.json').read_bytes()),
            'Merge belongs to another recovery package')
    artifacts={}
    for name in ARTIFACTS:
        data=(root/name).read_bytes()
        require(digest(data)==merge['artifacts'][name], 'Changed '+name)
        artifacts[name]=json.loads(data)
    report,paired,summary=[artifacts[k] for k in ARTIFACTS]
    sources=check_sources(merge,report,design)
    require(paired['array_id']==summary['array_id']==report['last_array_id'] and
            paired['measured_trial_report_sha256']==summary['trial_sha256']==merge['artifacts']['study_report.json'] and
            paired['native_report_sha256']==STRONG_REPORT,'Unbound paired evidence')
    for row in report['cases']:
        i=row['case_index']; src=sources[str(i)]; folder=root/f'case-{i}'
        outputs_by_name={}
        for name,key in [('phase_receipt.json','phase_sha256'),('measurements.json','measurements_sha256'),
                         ('retirement_receipt.json','retirement_sha256')]:
            data=(folder/name).read_bytes()
            require(digest(data)==src[key], 'Changed case %d %s'%(i,name))
            outputs_by_name[name]=json.loads(data)
        phase=outputs_by_name['phase_receipt.json']
        measures=outputs_by_name['measurements.json']
        retirement=outputs_by_name['retirement_receipt.json']
        receipt=retirement['output_sha256']
        require(receipt['phase_receipt.json']==src['phase_sha256'] and receipt['measurements.json']==src['measurements_sha256'],
                'Retirement receipt belongs to different measurements')
        for name in ('case.json','run_status.json'):
            data=(folder/name).read_bytes()
            require(digest(data)==receipt[name],'Changed solver evidence in case %d'%i)
            outputs_by_name[name]=json.loads(data)
        native=outputs_by_name['case.json']
        status=outputs_by_name['run_status.json']
        cleanup=read(folder/'raw_cleanup_complete.json')
        require(cleanup['retirement_sha256']==src['retirement_sha256'] and cleanup['bytes_retired']>0 and
                cleanup['bytes_retired']==sum(x['bytes'] for x in retirement['inventory']),'Wrong raw retirement receipt')
        require(native['case_index']==native['array_task_id']==i and native['slurm_job_id']==status['slurm_job_id']==src['job_id']
                and all(native[k]==src[k] for k in ('array_id','portable_sha256','approval_sha256','submission_sha256'))
                and status['status']=='spectre_completed' and status['exit_code']==0,'Wrong actual solver case')
        require(phase['case_index']==i and phase['array_id']==src['array_id'] and phase['job_id']==src['job_id'] and
                all(phase[k]==src[k] for k in ('portable_sha256','approval_sha256','submission_sha256','measurements_sha256'))
                and phase['stage_case_pass'] is row['stage_case_pass'] is measures['stage_case_pass']
                and row['checks']==measures['checks'],'Case evidence differs from native attribution')
    # Replay the original diagnostic aggregation directly on the verified paired slots.
    cmd="import acquisition_summary as a,json,sys; print(json.dumps(a.build_summary(json.load(open(sys.argv[1],encoding='utf8'))),allow_nan=False))"
    replay=subprocess.run([sys.executable,'-B','-c',cmd,str((root/ARTIFACTS[1]).resolve())],
                          cwd=outputs/DUMMY,check=True,stdout=subprocess.PIPE).stdout
    rebuilt=json.loads(replay)
    require(all(summary.get(k)==v for k,v in rebuilt.items()),'Recovery summary differs from original aggregation')
    decision=classify(rebuilt,families)
    return dict(schema='ti112_recovered_transplant_decision_v1',original_child='828500',original_parent='828138',
                accepted_arrays=merge['accepted_arrays'],case_sources=sources,merge_sha256=merge_pin,
                recovery_manifest_sha256=recovery_seal,artifacts=merge['artifacts'],solver_runs=0,
                submissions=0,stage_frontend_pass=None,full_112gs_adc_pass=None,**decision)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('verify','approval-template','evaluate'))
    parser.add_argument('--outputs',type=Path,default=HERE.parent)
    parser.add_argument('--collection',type=Path)
    parser.add_argument('--merge-sha256')
    parser.add_argument('--recovery-manifest-sha256')
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    outputs=args.outputs.resolve()
    if args.action!='evaluate':
        verified_designs(outputs)
        print(json.dumps(read(HERE/'AUTHORIZATION.json') if args.action=='approval-template' else {'verified':True,'solver_runs':0}))
        return
    require(args.collection and args.output and args.merge_sha256 and args.recovery_manifest_sha256,
            'Missing native export or trusted receipt fingerprint')
    result=inspect(outputs,args.collection.resolve(strict=True),args.merge_sha256,args.recovery_manifest_sha256)
    data=(json.dumps(result,indent=2,sort_keys=True,ensure_ascii=True,allow_nan=False)+'\n').encode()
    target=args.output.resolve()
    if target.exists():
        require(target.read_bytes()==data,'Conflicting prior release analysis')
        return
    with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as f:
        f.write(data); temp=Path(f.name)
    try:
        try:
            if os.name=='nt':
                temp.rename(target)
            else:
                os.link(temp,target)
        except FileExistsError:
            require(target.read_bytes()==data,'Conflicting concurrent release analysis')
    finally:
        temp.unlink(missing_ok=True)


if __name__=='__main__':
    main()


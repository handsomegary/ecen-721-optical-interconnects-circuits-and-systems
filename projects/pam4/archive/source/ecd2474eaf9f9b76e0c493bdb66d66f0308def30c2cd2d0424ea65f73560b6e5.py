from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import json
import unittest
import release


class RecoveryGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.design, cls.families = release.verified_designs(release.HERE.parent)
        cls.pin = sha256(b'synthetic').hexdigest()

    def diagnostic(self, winners=1):
        summary=dict(control_array='827610',control_sha256=release.STRONG_REPORT,unique_control_slots=288,
                     trial_to_control_slots=864,diagnostic_only=True,stage_frontend_pass=None,full_112gs_adc_pass=None,
                     passing_hardware_groups=[],invalid_slot_count=0,invalid_slots=[],original_gate_counts={m:{'cases_detail':[]} for m in release.MODES},by_family={})
        for i,fam in enumerate(sorted(self.families)):
            key=fam+'_R0_TARGET_BOTH_ACQ_STRONG'
            arms={}
            for m in release.MODES:
                wins=(i<winners and m=='ANTI')
                arms[m]=dict(conversions=36,registered={'available':36,'outside_one':0 if wins else 2},outside_native_common_mode_gate=0 if wins else 6)
                for h in release.HISTORIES:
                    checks={k:True for k in release.CHECKS}
                    checks['original_slice_code_gates']=wins
                    summary['original_gate_counts'][m]['cases_detail'].append(dict(family=key,history=h,checks=checks,
                        stage_case_pass=wins,slice_gate={'passed':wins}))
            summary['by_family'][key]=dict(joint_eligible=36,arms=arms)
        return summary

    def source_fixture(self,roles=('original','pilot','retry')):
        ids={'original':'828138','pilot':'901001','retry':'901002'}
        arrays={r:ids[r] for r in roles}
        rows=[];sources={}
        for i in range(72):
            role=roles[i%len(roles)]
            source={'source':role,'array_id':ids[role],'job_id':str(902000+i),'approval_sha256':release.NATIVE_APPROVAL if role=='original' else self.pin,
                    'submission_sha256':release.NATIVE_TICKET if role=='original' else self.pin,
                    'portable_sha256':self.design['portable_sha256'][str(i)],'phase_sha256':self.pin,'measurements_sha256':self.pin,
                    'retirement_sha256':self.pin}
            sources[str(i)]=source
            rows.append(dict(source,case_index=i,state='measured'))
        last=roles[-1]
        report=dict(schema=release.RETRY.lower(),status='complete',completed_cases=72,planned_cases=72,
                    stage_frontend_pass=None,full_112gs_adc_pass=None,diagnostic_only=True,passing_hardware_groups=[],
                    execution_account='second',study_stage='A',control_report_sha256=release.STRONG_REPORT,control_array='827610',
                    case_sources=sources,accepted_arrays=arrays,cases=rows,last_array_id=ids[last],
                    approval_sha256=sources[str(len(roles)-1)]['approval_sha256'],
                    submission_sha256=sources[str(len(roles)-1)]['submission_sha256'])
        merge=dict(schema='ti112_secondary_dummy_recovery_merge_v1',status='complete',old_parent_array='828138',
                   accepted_arrays=arrays,case_sources=sources)
        merge['source_receipts']={s['source']:{'approval.json':s['approval_sha256'],'submission.json':s['submission_sha256']}
                                  for s in sources.values()}
        return report, merge

    def test_candidate_masks(self):
        for n in (0,1,8):
            decision=release.classify(self.diagnostic(n),self.families)
            self.assertEqual(len(decision['eligible_indices']),n*9)
            self.assertEqual(decision['disposition'],'prepare_fresh_admission' if n else 'close_without_solver')

    def test_dominance_and_validity(self):
        s=self.diagnostic(1)
        use=next(iter(sorted(s['by_family'])))
        for r in s['original_gate_counts']['SYNC']['cases_detail']:
            if r['family']==use:r['checks']['original_slice_code_gates']=r['stage_case_pass']=r['slice_gate']['passed']=True
        self.assertEqual(release.classify(s,self.families)['eligible_indices'],[])
        s['invalid_slot_count']=1
        with self.assertRaises(ValueError):release.classify(s,self.families)

    def test_single_and_mixed_receipts(self):
        for roles in [('original',),('retry',),('pilot','retry'),('original','pilot','retry')]:
            r,m=self.source_fixture(roles)
            self.assertEqual(len(release.check_sources(m,r,self.design)),72)

    def test_reject_incomplete_duplicate_or_stale(self):
        r,m=self.source_fixture()
        r['cases'].pop()
        with self.assertRaises(ValueError):release.check_sources(m,r,self.design)
        r,m=self.source_fixture();r['cases'][4]=r['cases'][0]
        with self.assertRaises(ValueError):release.check_sources(m,r,self.design)
        r,m=self.source_fixture()
        m['case_sources']['0']['approval_sha256']=self.pin
        with self.assertRaises(ValueError):release.check_sources(m,r,self.design)
        r,m=self.source_fixture()
        r['cases'][1]['array_id']='828138'
        with self.assertRaises(ValueError):release.check_sources(m,r,self.design)


if __name__=='__main__':
    unittest.main()


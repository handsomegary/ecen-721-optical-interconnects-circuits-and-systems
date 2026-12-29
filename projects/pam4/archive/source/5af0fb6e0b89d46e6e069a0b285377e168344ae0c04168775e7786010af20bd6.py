#!/usr/bin/env python3
"""Bind the user's already-authorized Olympus six-CPU pilot after admission.

Does not submit a job or expand approval to the remaining characterization.
"""
import argparse
from pathlib import Path
import admit


def pilot_approval(plan, authorization, plan_sha256, admission_sha256):
    admit.require(authorization.get('pilot_authorized_by_user') is True and
                  authorization.get('submission_actor') == 'Claude' and
                  authorization.get('platform') == 'Olympus' and
                  authorization.get('approved_plan_sha256') == plan_sha256,
                  'Missing exact user-authorized pilot scope')
    case = plan['cases'][0]
    admit.require(case['case_id'] == 'quiet_delta_zero' and case['kind'] == 'pam4_noiseless' and
                  case['delta_ui'] == 0 and authorization['approved_case_ids'] == ['quiet_delta_zero'],
                  'User authorized only the zero-skew pilot')
    admit.require(plan['resources']['cpus_per_case'] == 6 and
                  plan['resources']['slurm_time_hours'] == 4 and
                  authorization.get('spectre_flags') == ['+aps', '+mt=6'] and
                  authorization.get('allow_existing_VM_deletion') is False,
                  'Pilot resources/options differ from user instruction')
    admit.require(admit.is_sha(admission_sha256), 'Admitted source hash required')
    return {'format': 'pn_skew_execution_approval_v1', 'approved': True, 'platform': 'Olympus',
            'approved_plan_sha256': plan_sha256, 'approved_admission_sha256': admission_sha256,
            'approved_case_ids': ['quiet_delta_zero'], 'allow_new_run_raw_retirement': True,
            'allow_existing_VM_deletion': False, 'user_review_required': False,
            'authorization_source': 'User messages recorded in protocol/user_authorization_20261111.json',
            'authorization_expiry_utc': '2027-01-01T06:00:00Z',
            'remaining_cases_approved': False, 'engineering_numeric_gates_approved': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('admission', 'plan', 'authorization', 'output'):
        parser.add_argument('--' + name, required=True, type=Path)
    args = parser.parse_args()
    admit.read_admission(args.admission, verify=True)
    result = pilot_approval(admit.read_json(args.plan), admit.read_json(args.authorization),
                            admit.sha256_file(args.plan), admit.sha256_file(args.admission))
    admit.write_new_json(args.output, result)
    print('Already-authorized pilot bound to admitted inputs; no job submitted.')

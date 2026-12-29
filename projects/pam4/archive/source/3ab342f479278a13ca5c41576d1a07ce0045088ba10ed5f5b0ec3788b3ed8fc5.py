import copy
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'native'))
import authorize_pilot as A


class PilotAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.plan = {'cases': [{'case_id': 'quiet_delta_zero', 'kind': 'pam4_noiseless', 'delta_ui': 0}],
                     'resources': {'cpus_per_case': 6, 'slurm_time_hours': 4}}
        self.record = {'pilot_authorized_by_user': True, 'submission_actor': 'Claude', 'platform': 'Olympus',
                       'approved_plan_sha256': 'a'*64, 'approved_case_ids': ['quiet_delta_zero'],
                       'spectre_flags': ['+aps', '+mt=6'], 'allow_existing_VM_deletion': False}

    def test_only_zero_skew_pilot_is_bound_no_remaining_cases(self):
        result = A.pilot_approval(self.plan, self.record, 'a'*64, 'b'*64)
        self.assertEqual(result['approved_case_ids'], ['quiet_delta_zero'])
        self.assertFalse(result['remaining_cases_approved'])
        self.assertFalse(result['engineering_numeric_gates_approved'])

    def test_expanded_scope_or_changed_plan_refused(self):
        record = copy.deepcopy(self.record); record['approved_case_ids'].append('quiet_delta_p500')
        with self.assertRaises(ValueError): A.pilot_approval(self.plan, record, 'a'*64, 'b'*64)
        with self.assertRaises(ValueError): A.pilot_approval(self.plan, self.record, 'c'*64, 'b'*64)

    def test_changed_cpu_request_refused(self):
        self.plan['resources']['cpus_per_case'] = 1
        with self.assertRaises(ValueError): A.pilot_approval(self.plan, self.record, 'a'*64, 'b'*64)

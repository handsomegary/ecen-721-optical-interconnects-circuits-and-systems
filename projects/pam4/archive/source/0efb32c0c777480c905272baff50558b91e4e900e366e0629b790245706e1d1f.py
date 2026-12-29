"""Read-only verification of this handoff's payload hashes and unapproved status."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import zipfile


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verify(root, archive=None):
    manifest = json.loads((root / 'DELIVERY_MANIFEST.json').read_text(encoding='utf-8'))
    expected = {}
    for item in manifest['files']:
        name = item['path']
        relative = PurePosixPath(name)
        if relative.is_absolute() or '..' in relative.parts or name in expected:
            raise ValueError('Invalid/duplicate payload path')
        path = root.joinpath(*relative.parts)
        if path.is_symlink():
            raise ValueError('Symlink is not a payload')
        data = path.read_bytes()
        if len(data) != item['bytes'] or digest(data) != item['sha256']:
            raise ValueError('Payload changed: ' + name)
        expected[name] = data
    approval = json.loads(expected['protocol/approval_TEMPLATE.json'].decode('utf-8'))
    plan = json.loads(expected['protocol/phase_A_plan.json'].decode('utf-8'))
    acceptance = json.loads(expected['protocol/acceptance_proposal.json'].decode('utf-8'))
    authorization = json.loads(expected['protocol/user_authorization_20261111.json'].decode('utf-8'))
    assert approval['approved'] is False and approval['approved_case_ids'] == []
    assert approval['approved_admission_sha256'] is None
    assert approval['approved_plan_sha256'] == digest(expected['protocol/phase_A_plan.json'])
    assert plan['submitted'] is False and len(plan['cases']) == 105
    assert len({c['case_id'] for c in plan['cases']}) == 105
    assert plan['resources']['cpus_per_case'] == authorization['cpus_per_job'] == 6
    assert authorization['pilot_authorized_by_user'] is True
    assert authorization['approved_case_ids'] == ['quiet_delta_zero']
    assert authorization['spectre_flags'] == ['+aps', '+mt=6']
    assert authorization['approved_plan_sha256'] == digest(expected['protocol/phase_A_plan.json'])
    assert authorization['remaining_cases_approved'] is False
    assert acceptance['acceptance_evaluated'] is False and acceptance['overall_pass'] is None
    assert all(g['pass_result'] is None and g['evaluation_status'] == 'NOT_RUN'
               for g in acceptance['proposed_numeric_gates'])
    checksums = (root / 'SHA256SUMS.txt').read_text(encoding='utf-8').splitlines()
    expected['DELIVERY_MANIFEST.json'] = (root / 'DELIVERY_MANIFEST.json').read_bytes()
    assert checksums == [digest(expected[n]) + '  ' + n for n in sorted(expected)]
    expected['SHA256SUMS.txt'] = (root / 'SHA256SUMS.txt').read_bytes()
    if archive:
        with zipfile.ZipFile(str(archive), 'r') as bundle:
            assert len(bundle.namelist()) == len(set(bundle.namelist()))
            assert set(bundle.namelist()) == set(expected)
            for name, content in expected.items():
                assert bundle.read(name) == content, 'Archive differs: ' + name
            assert bundle.testzip() is None
    return {'payload_files': len(manifest['files']), 'payload_bytes': sum(x['bytes'] for x in manifest['files']),
            'all_hashes_verified': True, 'pilot_authorized': True, 'runnable_admission_bound': False,
            'remaining_cases_approved': False,
            'native_simulations_run': 0, 'archive_verified': bool(archive)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', default=str(Path(__file__).resolve().parent), type=Path)
    parser.add_argument('--archive', type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.root, args.archive), indent=2))

"""Build this local handoff ZIP; runs Python tests only, never native jobs."""
import ast
import datetime
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import zipfile
from html.parser import HTMLParser

import verify_delivery


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')


class LocalImages(HTMLParser):
    def __init__(self):
        super().__init__(); self.images = []

    def handle_starttag(self, tag, attrs):
        if tag == 'img':
            self.images.append(dict(attrs)['src'])


def main():
    root = Path(__file__).resolve().parent
    assert root.name == 'PAM4_PN_SKEW_HANDOFF_20261111'
    command = [sys.executable, '-B', '-m', 'unittest', 'discover', '-s', str(root / 'tests'), '-v']
    tested = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            cwd=str(root), encoding='utf-8', errors='replace')
    (root / 'tests' / 'verification_20261111.txt').write_text(tested.stdout, encoding='utf-8')
    if tested.returncode:
        raise RuntimeError(tested.stdout)
    native = sorted((root / 'native').glob('*.py'))
    for path in native:
        ast.parse(path.read_text(encoding='utf-8'), filename=path.name, feature_version=(3, 6))
    html = LocalImages()
    html.feed((root / 'portfolio_report_draft.html').read_text(encoding='utf-8'))
    assert html.images and all((root / p).is_file() for p in html.images)
    qa = {'unit_test_result': 'PASS', 'test_command': 'python -B -m unittest discover -s tests -v',
          'test_count': int(tested.stdout.split('Ran ')[-1].split(' tests')[0]),
          'native_Python_3_6_grammar_files': [p.name for p in native],
          'native_Python_3_6_runtime_tested': False,
          'html_local_images_checked': html.images,
          'scientific_figures_visually_reviewed': True,
          'bash_syntax_tool_available': False,
          'Spectre_or_Slurm_executed': False, 'PDK_or_license_copied': False,
          'existing_VM_files_deleted': False,
          'limitation': 'Native code is synthetic-tested and source-audited; actual Olympus admission and pilot remain NOT_RUN.'}
    write_json(root / 'tests' / 'verification_summary.json', qa)
    payload = []
    for path in sorted(root.rglob('*')):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if '__pycache__' in rel.parts or any(p.startswith('verified_demo_') for p in rel.parts):
            continue
        if rel.as_posix() in ('DELIVERY_MANIFEST.json', 'SHA256SUMS.txt'):
            continue
        assert not path.is_symlink()
        assert path.suffix.lower() not in ('.scs', '.oa', '.gds', '.vmdk', '.psf', '.lic', '.lib', '.pdb', '.phdb')
        payload.append({'path': rel.as_posix(), 'bytes': path.stat().st_size, 'sha256': sha(path)})
    manifest = {'format': 'pn_skew_handoff_delivery_v1',
                'sealed_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
                'project': 'ECEN 721 Final Project #6 differential PN skew',
                'status': 'OFFLINE_MODEL_COMPLETE_NATIVE_NOT_RUN_PILOT_AUTHORIZED_CLAUDE_HANDOFF',
                'local_VM_Spectre_jobs_started': 0, 'Olympus_jobs_submitted': 0,
                'physical_compensation_designed': False, 'physical_ADC_complete': False,
                'authorized_execution_scope': 'Claude submits only quiet_delta_zero on Olympus;6CPU;+aps+mt=6;4h. Remaining104cases and engineering numeric gates pending approval.',
                'models_or_PDK_or_license_payload_included': False,
                'native_deck_delivery': 'Exact admitted existing r5 deck plus deterministic pn_stage.py overlay; no unverified copied deck.',
                'private_source_gaps': ['Original r5 frozen bytes require Olympus admission.',
                                       'User-reported PAM4 416-case replay manifest not locally corroborated.'],
                'test_result': qa, 'file_count': len(payload), 'files': payload,
                'excluded': ['__pycache__', 'model/verified_demo_* development selftests'],
                'manifest_hash_rule': 'This manifest excludes itself and SHA256SUMS; SHA256SUMS covers every payload file and this manifest.'}
    write_json(root / 'DELIVERY_MANIFEST.json', manifest)
    sums = {x['path']: x['sha256'] for x in payload}
    sums['DELIVERY_MANIFEST.json'] = sha(root / 'DELIVERY_MANIFEST.json')
    (root / 'SHA256SUMS.txt').write_text(''.join(sums[n] + '  ' + n + '\n' for n in sorted(sums)), encoding='utf-8')
    archive = root.parent / (root.name + '.zip')
    with zipfile.ZipFile(str(archive), 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
        for name in sorted(list(sums) + ['SHA256SUMS.txt']):
            bundle.write(str(root / name), arcname=name)
    result = verify_delivery.verify(root, archive)
    result.update(archive=str(archive), archive_bytes=archive.stat().st_size, archive_sha256=sha(archive),
                  tests_passed=qa['test_count'])
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

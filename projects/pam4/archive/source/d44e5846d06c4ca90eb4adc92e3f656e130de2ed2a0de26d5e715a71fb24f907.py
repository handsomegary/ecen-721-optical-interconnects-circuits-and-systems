#!/usr/bin/env python3
"""One explicitly approved NEW Olympus case; not executed by package creation."""
import argparse
import datetime
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

import admit
import pn_stage


def utc():
    return datetime.datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ')


def write_status(path, data):
    temporary = path.with_suffix('.json.tmp')
    temporary.write_text(json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + '\n', encoding='utf-8')
    temporary.replace(path)


def approval_guard(approval_path, plan_path, admission_path, case_index, now=None):
    approval, plan = pn_stage.load(approval_path), pn_stage.load(plan_path)
    admit.require(approval.get('approved') is True and approval.get('platform') == 'Olympus', 'Explicit user approval required')
    admit.require(approval.get('approved_plan_sha256') == admit.sha256_file(plan_path) and
                  approval.get('approved_admission_sha256') == admit.sha256_file(admission_path), 'Approval does not bind this exact plan/admission')
    admit.require(approval.get('allow_existing_VM_deletion') is False, 'Existing VM deletion is outside this package')
    admit.require(type(case_index) is int and 0 <= case_index < len(plan['cases']), 'Invalid case index')
    case = plan['cases'][case_index]
    admit.require(case['case_id'] in approval.get('approved_case_ids', []), 'This case was not approved')
    resources = plan['resources']
    admit.require(resources['cpus_per_case'] <= 6 and resources['slurm_time_hours'] <= 12,
                  'User CPU/wall limits exceeded')
    expiry = datetime.datetime.strptime(approval['authorization_expiry_utc'], '%Y-%m-%dT%H:%M:%SZ')
    user_expiry = datetime.datetime(2027, 1, 1, 6)
    admit.require(expiry <= user_expiry and (now or datetime.datetime.utcnow()) +
                  datetime.timedelta(hours=resources['slurm_time_hours']) <= expiry,
                  'Job would exceed authorization through2026-12-31 America/Chicago')
    return plan, case, approval


def raw_inventory(root):
    result = []
    raw = root / 'raw'
    admit.require(raw.is_dir() and not raw.is_symlink(), 'Native raw directory missing')
    for base, dirs, files in os.walk(str(raw), followlinks=False):
        admit.require(all(not (Path(base) / n).is_symlink() for n in dirs), 'Raw symlink not admitted')
        for name in files:
            p = admit.regular_file(Path(base) / name)
            st = p.stat()
            result.append({'path': p.relative_to(root).as_posix(), 'sha256': admit.sha256_file(p),
                           'bytes': st.st_size, 'mtime_ns': st.st_mtime_ns, 'inode': st.st_ino, 'device': st.st_dev})
    admit.require(result, 'Empty raw result')
    return result


def run(args):
    plan, case, approval = approval_guard(args.approval, args.plan, args.admission, args.case_index)
    admit.require(os.name == 'posix' and bool(os.environ.get('SLURM_JOB_ID')), 'Run only inside an approved Olympus Slurm allocation')
    cpus = int(os.environ.get('SLURM_CPUS_PER_TASK', '0'))
    admit.require(cpus == plan['resources']['cpus_per_case'] == 6, 'User requested6CPU on Olympus with+aps+mt=6')
    base = Path(args.run_root).resolve()
    allowed = Path.home() / 'ecen720_28nm' / 'runs'
    admit.require(admit.inside(base, allowed) and base != allowed, 'New campaign must be inside Olympus ~/ecen720_28nm/runs')
    admit.require(base.is_dir() and shutil.disk_usage(str(base)).free >= 4 * 2**30,
                  'At least4GiB filesystem free required; operator must separately check user quota')
    admission = admit.read_admission(args.admission, verify=True)
    env = dict(os.environ)
    env['SPECTRE_DEFAULTS'] = '-E'
    spectre = shutil.which('spectre')
    admit.require(bool(spectre), 'Load the approved Spectre23.1 environment in the Slurm job')
    version = subprocess.run([spectre, '-W'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, timeout=30)
    expected = '23.1.0.722.isr15'
    admit.require(version.returncode == 0 and expected in version.stdout.decode('utf-8', errors='replace'),
                  'Unadmitted Spectre build; rebaseline explicitly instead of silently changing engines')
    directory = base / case['case_id']
    profile = pn_stage.prepare(args.admission, args.plan, args.case_index, directory)
    admit.write_new_json(directory / 'case.json', case)
    argv = [spectre, '-64', '+aps', '+mt=6', 'bench.scs', '-format', 'psfascii', '-raw', 'raw', '+log', 'spectre.log', '+lqtimeout', '30']
    status = {'format': 'pn_skew_native_run_v1', 'status': 'running', 'case_id': case['case_id'],
              'input_deck_sha256_before': profile['staged_deck_sha256'],
              'admission_sha256': profile['admission_sha256'], 'plan_sha256': profile['plan_sha256'],
              'approval_sha256': admit.sha256_file(args.approval), 'started_utc': utc(),
              'simulator_build': expected, 'actual_argv': argv, 'cpus_allocated': cpus,
              'SPECTRE_DEFAULTS': '-E', 'slurm_job_id': os.environ['SLURM_JOB_ID'],
              'engine': 'APS;+mt=6; user-authorized Olympus pilot; not assumed numerically identical to historical classic',
              'fresh_exclusive_case_directory': True}
    status_path = directory / 'run_status.json'
    write_status(status_path, status)
    started = time.monotonic()
    with (directory / 'runner_stdout.log').open('wb') as log:
        process = subprocess.Popen(argv, cwd=str(directory), env=env, stdout=log, stderr=subprocess.STDOUT,
                                   start_new_session=True)
        status['created_child_pid'] = process.pid
        write_status(status_path, status)
        try:
            code = process.wait(timeout=plan['resources']['spectre_timeout_seconds'])
        except subprocess.TimeoutExpired:
            # Only the new session created just above; never search/kill by name.
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            status.update(status='own_case_timeout', exit_code=124, finished_utc=utc())
            write_status(status_path, status)
            raise RuntimeError('Own approved case timed out; raw retained; no automatic retry')
    status.update(exit_code=code, finished_utc=utc(), spectre_wall_seconds=time.monotonic()-started,
                  input_deck_sha256_after=admit.sha256_file(directory / 'bench.scs'))
    admit.require(status['input_deck_sha256_after'] == status['input_deck_sha256_before'], 'Staged input changed while running')
    if code != 0:
        status['status'] = 'spectre_failed'
        write_status(status_path, status)
        raise RuntimeError('Native case failed; raw retained; no automatic retry')
    pn_stage.verify_stage(args.admission, directory)
    status.update(status='spectre_completed', raw_inventory=raw_inventory(directory))
    write_status(status_path, status)  # Immutable after this point: collectors bind its hash.
    collector = 'collect_tone.py' if case['kind'].startswith('tone_') else 'collect_r5.py'
    command = [sys.executable, str(Path(__file__).parent / collector), '--admission', str(Path(args.admission).resolve()),
               '--run-dir', str(directory), '--output', str(directory / 'measurements.json')]
    if collector == 'collect_r5.py':
        command += ['--case-json', str(directory / 'case.json')]
    subprocess.run(command, check=True)
    completion = {'measurement_complete': True, 'measurement_sha256': admit.sha256_file(directory / 'measurements.json'),
                  'finished_utc': utc(), 'new_Olympus_case_only': True, 'no_next_case_or_design_dispatched': True}
    admit.write_new_json(directory / 'completion.json', completion)
    if approval.get('allow_new_run_raw_retirement') is True:
        subprocess.run([sys.executable, str(Path(__file__).parent / 'retire_raw.py'), '--admission', str(Path(args.admission).resolve()),
                        '--run-dir', str(directory), '--approval', str(Path(args.approval).resolve())], check=True)
    return directory


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('admission', 'plan', 'approval', 'run-root'):
        p.add_argument('--' + name, required=True)
    p.add_argument('--case-index', required=True, type=int)
    a = p.parse_args()
    print(json.dumps({'completed_case_directory': str(run(a))}))

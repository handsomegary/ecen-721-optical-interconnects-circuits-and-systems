"""Admit one baseline and six dependent physical SAR7 TT cases on the second account."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import importlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess


HERE = Path(__file__).resolve().parent
PRIOR = Path(os.environ.get('PAM4_SAR7_NEAR_PACKAGE',
    HERE.parent/'PAM4_SAR7_NEAR_PASS_FULL_TT_20261121')).resolve()
ENDS = '2026-11-24T21:00:00Z'
PREVIOUS = '769634'
SCHEMA = 'pam4_sar7_transfer_submission_20261121'
PREFIX = 'pam4_sar7_transfer_tt_'
QOS = 'olympus-academic'


def need(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    need(path.is_file() and path == path.resolve(strict=True), 'Missing or redirected file: ' + path.name)
    return sha256(path.read_bytes()).hexdigest()


def shared_helpers():
    path = PRIOR/'near_submit.py'
    need(digest(path) == '18437c21e0213d03ff0c68c1e67f2c17634d4134a8b25a887bc6c797fc41539a',
         'Unexpected reviewed queue and durable-receipt dependency')
    spec = importlib.util.spec_from_file_location('_sar7_transfer_submit_common', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


common = shared_helpers()


def environment():
    return {key: value for key, value in common.environment().items() if not key.startswith('SACCT_')}


def accounting(output, owner):
    expected = {f'{PREVIOUS}_{i}' for i in range(6)}
    seen = set()
    for line in output.splitlines():
        fields = [field.strip() for field in line.split('|')]
        need(len(fields) == 4, 'Unexpected predecessor accounting format')
        job, state, code, user = fields
        need((job in expected or job == PREVIOUS) and job not in seen and user == owner
             and state == 'COMPLETED' and code == '0:0', 'Predecessor has a different owner or incomplete work')
        seen.add(job)
    need(expected <= seen, 'Missing one or more of the six pool completion records')


class Submitter:
    def __init__(self, core, root, *, runner=subprocess.run, identity=common.local_identity, clock=common.now):
        self.core = core
        self.root = Path(root).absolute()
        self.runner, self.clock = runner, clock
        self.owner, home = identity()
        self.home = Path(home).resolve(strict=True)
        self.guard = self.home/'ECEN721'/'.sar7_transfer_20261121'
        self.registry = self.guard/'submission.json'
        self.receipt = self.root/'submission.json'
        self.commands = []
        self.approval = self.validate()
        self.approval_sha = digest(self.root/'approval.json')

    def validate(self):
        need(self.root.is_dir() and self.root.resolve(strict=True) == self.root
             and self.root.parent == self.home/'ecen720_28nm'/'runs' and self.root.name.startswith(PREFIX),
             'Use the dedicated executing-account root')
        need(Path(self.core.__file__).resolve().parent == HERE, 'Wrong transfer runner')
        digest(HERE/'transfer.sbatch')
        value = self.core.verify_approval(self.root)
        source_account = value.get('source_account_fingerprint')
        second_account = sha256(str(self.home).encode('utf-8')).hexdigest()
        need(value.get('approved') is True and value.get('root') == str(self.root)
             and value.get('max_concurrent_cpus') == 6 and value.get('batch_ends_utc') == ENDS
             and value.get('second_account_fingerprint') == second_account
             and isinstance(source_account, str) and re.fullmatch('[a-f0-9]{64}', source_account)
             and source_account != second_account, 'Wrong executing-account identity, CPU limit or batch window')
        pins = value.get('portable_sha256')
        need(isinstance(pins, dict) and set(pins) == {str(i) for i in range(7)}
             and all(re.fullmatch('[a-f0-9]{64}', h) for h in pins.values()) and len(set(pins.values())) == 7,
             'Approval differs from the seven distinct physical cases')
        need(value['manifest_sha256'] == digest(HERE/'SHA256SUMS.txt')
             and value['authorization_sha256'] == digest(HERE/'AUTHORIZATION.json')
             and value['history_audit_sha256'] == digest(self.root/'history_audit.json')
             and common.read(self.root/'approval.json') == value, 'Package, approval or historical audit differs')
        return value

    command = common.Submitter.command

    def queue(self, allowed_control=None):
        reply = self.command(['squeue', '--array', '--all', '--local', '--noheader', '--states=all',
                              '--user', self.owner, '--format=%i|%j|%T|%C|%u|%q'], environment())
        need(reply['returncode'] == 0 and not reply['stderr'].strip(), 'Cannot obtain a fresh account queue')
        records, qos = [], {}
        for line in reply['stdout'].splitlines():
            fields = [s.strip() for s in line.split('|')]
            need(len(fields) == 6 and fields[-1], 'Malformed QoS queue record')
            qos[fields[0]] = fields[-1]
            records.append('|'.join(fields[:-1]))
        rows = common.queue('\n'.join(records), self.owner)
        for row in rows:
            if 'sar7' in row['name'].lower() or row['job_id'].split('_')[0] == PREVIOUS:
                need(row['job_id'] == allowed_control and row['cpus'] == 1,
                     'Existing SAR7 work occupies the second account')
        return sum(qos[row['job_id']] == QOS for row in rows)

    def unchanged(self):
        need(self.approval == self.validate() and digest(self.root/'approval.json') == self.approval_sha,
             'Admission inputs changed')
        now = datetime.fromisoformat(self.clock()).astimezone(timezone.utc)
        need((datetime.fromisoformat(ENDS.replace('Z', '+00:00')) - now).total_seconds() >= 30*60,
             'The finite batch window cannot accommodate this allocation')
        return self.core.winner(self.root, self.approval)

    def save(self, packet):
        packet['commands'] = self.commands
        common.atomic(self.registry, packet)
        common.atomic(self.receipt, packet)

    def submit(self):
        with common.locked(self.guard):
            need(not any(path.exists() or path.is_symlink() for path in (self.registry, self.receipt)),
                 'Prior packet intent found; inspect its receipt before any further action')
            if self.unchanged():
                return dict(status='stopped_verified_winner')
            used = self.queue()
            if used + 7 > 10:
                return dict(status='deferred_qos_capacity', active_academic_elements=used, required=7)
            reply = self.command(['sacct', '--noheader', '--parsable2', '--allocations', '--jobs='+PREVIOUS,
                                  '--format=JobID%40,State%30,ExitCode,User%64'], environment())
            need(reply['returncode'] == 0 and not reply['stderr'].strip(), 'Predecessor accounting unavailable')
            accounting(reply['stdout'], self.owner)
            packet = dict(schema=SCHEMA, root=str(self.root), approval_sha256=self.approval_sha,
                          manifest_sha256=self.approval['manifest_sha256'],
                          second_account_fingerprint=self.approval['second_account_fingerprint'],
                          history_audit_sha256=self.approval['history_audit_sha256'],
                          prior_completed_array=PREVIOUS, phase='prepared', created_utc=self.clock(),
                          jobs={'control':dict(state='planned'), 'variants':dict(state='planned')})
            self.save(packet)
            control = None
            for phase in ('control', 'variants'):
                job = packet['jobs'][phase]
                try:
                    if self.unchanged():
                        job.update(state='stopped', reason='verified_tt_winner')
                        packet['phase'] = 'stopped_verified_winner'
                        self.save(packet)
                        return dict(status=packet['phase'], control_job_id=control)
                    used = self.queue(control)
                    need(used + (1 if phase == 'control' else 6) <= 10,
                         'New academic work appeared; preserve the partial admission for reconciliation')
                    argv = ['sbatch', '--parsable', '--nodes=1', '--ntasks=1', '--cpus-per-task=1',
                            '--mem=6G', '--time=00:30:00', '--partition=adademic', '--qos='+QOS, '--account=all',
                            '--no-requeue', '--export=ALL', '--deadline='+ENDS.rstrip('Z'),
                            '--job-name=pam4-sar7-transfer-'+phase, '--comment=transfer:'+self.approval_sha+':'+phase,
                            '--output='+str(self.root/(phase+'-%A_%a.out')),
                            '--error='+str(self.root/(phase+'-%A_%a.err'))]
                    dependency = 'afterok:'+control if control is not None else None
                    if dependency:
                        argv.extend(['--array=1-6%6', '--dependency='+dependency, '--kill-on-invalid-dep=yes'])
                    argv.append(str(HERE/'transfer.sbatch'))
                    job.update(state='submitting', dependency=dependency, intent_utc=self.clock())
                    packet['phase'] = 'submitting'
                    self.save(packet)
                    env = dict(environment(), PAM4_TRANSFER_PACKAGE=str(HERE), PAM4_TRANSFER_ROOT=str(self.root),
                               PAM4_TRANSFER_PHASE=phase)
                    reply = self.command(argv, env)
                    match = re.fullmatch(r'([0-9]+)(?:;[a-zA-Z0-9_.-]+)?\n?', reply['stdout'])
                    need(reply['returncode'] == 0 and not reply['stderr'].strip() and match,
                         'Ambiguous sbatch response; reconcile the intent before any retry')
                    job_id = match[1]
                    need(job_id not in (control, PREVIOUS, '769627', '769628', '763388'), 'Unexpected reused job ID')
                    job.update(state='accepted', job_id=job_id, accepted_utc=self.clock())
                    if phase == 'control':
                        control = job_id
                    packet['phase'] = 'partial' if phase == 'control' else 'complete'
                    self.save(packet)
                except Exception as exc:
                    if job['state'] != 'accepted':
                        job['state'] = 'ambiguous' if job['state'] == 'submitting' else 'blocked'
                    job.update(error_type=type(exc).__name__, error=str(exc))
                    packet['phase'] = 'review_required'
                    self.save(packet)
                    raise
            return dict(status='accepted', control_job_id=control, variants_array_id=packet['jobs']['variants']['job_id'],
                        dependency='afterok:'+control)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(Submitter(importlib.import_module('transfer'), args.root).submit(), sort_keys=True))


if __name__ == '__main__':
    main()

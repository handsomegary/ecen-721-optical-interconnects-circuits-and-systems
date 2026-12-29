"""Submit the second-account positive reference, then one dependent full array.

This file never contacts or mutates the source account. The reference's nonzero
exit blocks the full array; each full runner independently validates the exact
durable reference proof. A partial/ambiguous submission is never retried here.
"""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import subprocess
import uuid

HERE = Path(__file__).resolve().parent
ROOT_PREFIX = 'pam4_sar7_near_full_tt_'
SCHEMA = 'pam4_near_second_account_submission_v1'
TERMINAL = frozenset({'COMPLETED', 'FAILED', 'CANCELLED', 'TIMEOUT', 'OUT_OF_MEMORY',
                      'NODE_FAIL', 'PREEMPTED', 'BOOT_FAIL', 'DEADLINE', 'REVOKED'})
EXPORTS = ('PAM4_NEAR_PACKAGE', 'PAM4_NEAR_ROOT', 'PAM4_NEAR_PHASE')


def need(ok, message):
    if not ok:
        raise ValueError(message)


def now():
    return datetime.now(timezone.utc).isoformat()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def fingerprint(home):
    return hashlib.sha256(Path(home).resolve(strict=True).as_posix().encode('utf-8')).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def encoded(value):
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=True) + '\n').encode('ascii')


def atomic(path, value):
    path = Path(path)
    need(not path.is_symlink(), 'Refuse a symlink receipt')
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with temporary.open('xb') as stream:
            stream.write(encoded(value)); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
        if os.name == 'posix':
            descriptor = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
    finally:
        if temporary.exists(): temporary.unlink()


def local_identity():
    need(os.name == 'posix', 'Submission is allowed only on the reviewed second-account POSIX host')
    import pwd
    identity = pwd.getpwuid(os.geteuid())
    home = Path(identity.pw_dir).resolve(strict=True)
    need(Path.home().resolve(strict=True) == home, 'HOME differs from the effective account home')
    return identity.pw_name, home


def environment():
    # Inherited selectors must not hide queue records or silently create arrays.
    return dict({key: value for key, value in os.environ.items()
                 if not key.startswith(('SQUEUE_', 'SBATCH_')) and key != 'SLURM_CLUSTERS'},
                LC_ALL='C', TZ='UTC', SLURM_TIME_FORMAT='standard')


@contextmanager
def locked(guard):
    guard.mkdir(parents=True, exist_ok=True)
    need(guard.resolve() == guard and not guard.is_symlink(), 'Use the real second-home shared guard')
    path = guard / 'submit.lock'
    token = encoded(dict(created_utc=now(), pid=os.getpid(), nonce=uuid.uuid4().hex))
    with path.open('xb') as stream:
        stream.write(token); stream.flush(); os.fsync(stream.fileno())
    try:
        yield
    finally:
        need(path.is_file() and not path.is_symlink() and path.read_bytes() == token,
             'Submission lock changed; do not remove it')
        path.unlink()


def queue(output, owner):
    result, seen = [], set()
    for line in output.splitlines():
        fields = [field.strip() for field in line.split('|')]
        need(len(fields) == 5, 'Malformed second-account queue record')
        job, name, state, cpus, user = fields
        need(re.fullmatch(r'[0-9]+(?:_[0-9]+)?', job) and job not in seen and name and user == owner
             and re.fullmatch(r'[A-Z_]+', state) and re.fullmatch(r'[0-9]+', cpus)
             and (int(cpus) >= 1 or state in TERMINAL),
             'Unexpanded array, duplicate, wrong owner or invalid queue record')
        seen.add(job)
        if state not in TERMINAL:
            result.append(dict(job_id=job, name=name, state=state, cpus=int(cpus)))
    return result


class Submitter:
    def __init__(self, core, root, *, runner=subprocess.run, identity=local_identity, clock=now):
        self.core = core
        self.root = Path(root).absolute()
        self.owner, self.home = identity()
        self.home = Path(self.home).resolve(strict=True)
        self.guard = self.home / 'ECEN721' / '.sar7_near_submit_guard'
        self.registry_path = self.guard / 'registry.json'
        self.receipt_path = self.root / 'near_submission.json'
        self.runner, self.clock = runner, clock
        self.commands = []
        self.binding = self.validate()
        self.packet_id = hashlib.sha256(encoded(self.binding)).hexdigest()

    def validate(self):
        runs = self.home / 'ecen720_28nm' / 'runs'
        need(runs.resolve(strict=True) == runs and self.root.resolve(strict=True) == self.root
             and self.root.parent == runs and self.root.is_dir() and self.root.name.startswith(ROOT_PREFIX),
             'Use a real canonical run root directly under the verified second home')
        package = Path(self.core.__file__).resolve().parent
        need(package == HERE and (HERE / 'near.sbatch').is_file() and not (HERE / 'near.sbatch').is_symlink(),
             'Use the reviewed near-pass package and batch')
        approval = self.core.verify_approval(self.root)
        need(type(approval) is dict and approval.get('reference_id') == 0,
             'Expected the exact approved positive reference ID zero')
        ids = approval.get('selected_ids')
        need(type(ids) is list and 1 <= len(ids) <= 5 and len(set(ids)) == len(ids)
             and all(type(item) is int and item >= 0 for item in ids),
             'Expected one through five unique nonnegative full candidate IDs')
        actual_home = fingerprint(self.home)
        source = approval.get('source_account_fingerprint')
        need(isinstance(source, str) and re.fullmatch(r'[0-9a-f]{64}', source)
             and approval.get('second_account_fingerprint') == actual_home and source != actual_home,
             'Second-account identity is not distinct from the frozen source account')
        manifest = sha(HERE / 'SHA256SUMS.txt')
        need(approval.get('bundle_manifest_sha256') == manifest,
             'Approval does not bind this exact reviewed package inventory')
        approval_path = self.root / 'approval.json'
        need(approval_path.is_file() and approval_path.resolve(strict=True) == approval_path
             and read(approval_path) == approval, 'Normal approval bytes differ from verified approval')
        return dict(schema=SCHEMA, owner=self.owner, second_account_fingerprint=actual_home,
                    source_account_fingerprint=source, root=str(self.root), package=str(package),
                    bundle_manifest_sha256=manifest, authorization_sha256=sha(HERE / 'AUTHORIZATION.json'),
                    approval_sha256=sha(approval_path), selected_ids=ids, reference_id=0,
                    exported_environment=list(EXPORTS), reference_cpus=1, candidate_cpus=1,
                    max_full_candidates=5, dependency='afterok', wall='00:20:00')

    def command(self, argv, env):
        event = dict(argv=argv, started_utc=self.clock())
        self.commands.append(event)
        try:
            reply = self.runner(argv, env=env, capture_output=True, text=False, timeout=15, check=False)
            decode = lambda value: value.decode('utf-8') if isinstance(value, bytes) else value
            event.update(returncode=reply.returncode, stdout=decode(reply.stdout), stderr=decode(reply.stderr),
                         ended_utc=self.clock())
            return event
        except Exception as error:
            event.update(exception=type(error).__name__, error=str(error), ended_utc=self.clock())
            raise

    def registry(self):
        if not self.registry_path.exists():
            return dict(schema=SCHEMA, second_account_fingerprint=fingerprint(self.home), packets={}, case_index={})
        need(not self.registry_path.is_symlink(), 'Refuse a symlink second-account registry')
        value = read(self.registry_path)
        need(value.get('schema') == SCHEMA and value.get('second_account_fingerprint') == fingerprint(self.home)
             and type(value.get('packets')) is dict and type(value.get('case_index')) is dict,
             'Unknown shared second-account registry')
        for packet in value['packets'].values():
            need(packet.get('binding', {}).get('second_account_fingerprint') == fingerprint(self.home),
                 'Wrong account in prior submission record')
            need(packet.get('phase') not in ('SUBMITTING', 'PARTIAL', 'REVIEW_REQUIRED', 'PREPARED'),
                 'Earlier submission is partial or ambiguous; reconcile it before any new batch')
        return value

    def snapshot(self, allowed=()):
        event = self.command(['squeue', '--array', '--all', '--local', '--noheader', '--states=all',
                              '--user', self.owner, '--format=%i|%j|%T|%C|%u'], environment())
        need(event['returncode'] == 0 and not event['stderr'].strip(), 'Fresh complete second-account queue read failed')
        rows = queue(event['stdout'], self.owner)
        package_rows = [row for row in rows if row['job_id'] in allowed
                        or row['name'].startswith('pam4-sar7-near')]
        need(all(row['job_id'] in allowed and row['cpus'] == 1 for row in package_rows),
             'An existing near-pass package job blocks duplicate admission; do not modify it')
        # Unrelated jobs are never changed or reserved by this package. The site
        # scheduler enforces the second account's own QoS allocation limit.
        return dict(package_jobs=package_rows, unrelated_jobs=[row for row in rows if row not in package_rows])

    def save(self, registry, packet):
        registry['packets'][self.packet_id] = packet
        atomic(self.registry_path, registry)
        atomic(self.receipt_path, dict(schema=SCHEMA, packet_id=self.packet_id, packet=packet, commands=self.commands))

    def submit(self):
        with locked(self.guard):
            registry = self.registry()
            # Candidate identity survives a new run root or a re-sealed package.
            prefix = self.binding['source_account_fingerprint'] + ':' + self.binding['authorization_sha256'] + ':'
            keys = [prefix + 'reference:0', *[prefix + 'full:' + str(item) for item in self.binding['selected_ids']]]
            need(self.packet_id not in registry['packets'] and not self.receipt_path.exists()
                 and not any(key in registry['case_index'] for key in keys),
                 'This batch/reference/candidate already has a durable intent; do not resubmit')
            self.snapshot()
            packet = dict(binding=self.binding, created_utc=self.clock(), phase='PREPARED',
                          jobs={'reference':dict(state='PLANNED'), 'full':dict(state='PLANNED')})
            for key in keys: registry['case_index'][key] = self.packet_id
            self.save(registry, packet)
            reference = None
            for phase in ('reference', 'full'):
                item = packet['jobs'][phase]
                try:
                    need(self.validate() == self.binding, 'Approval or package changed before submission')
                    packet['latest_queue'] = self.snapshot(() if reference is None else (reference,))
                    packet['phase'] = 'SUBMITTING'
                    item.update(state='SUBMITTING', intent_utc=self.clock())
                    self.save(registry, packet)
                    command = ['sbatch', '--parsable', '--nodes=1', '--ntasks=1', '--cpus-per-task=1',
                               '--mem=6G', '--time=00:20:00', '--no-requeue', '--export=ALL',
                               '--job-name=pam4-sar7-near-' + phase,
                               '--comment=near:' + self.packet_id + ':' + phase,
                               '--output=' + str(self.root / ('near-' + phase + '-%A_%a.out')),
                               '--error=' + str(self.root / ('near-' + phase + '-%A_%a.err'))]
                    if phase == 'full':
                        command.extend(['--array=0-' + str(len(self.binding['selected_ids']) - 1) + '%5',
                                        '--dependency=afterok:' + reference, '--kill-on-invalid-dep=yes'])
                    command.append(str(HERE / 'near.sbatch'))
                    env = dict(environment(), PAM4_NEAR_PACKAGE=str(HERE), PAM4_NEAR_ROOT=str(self.root), PAM4_NEAR_PHASE=phase)
                    event = self.command(command, env)
                    match = re.fullmatch(r'([0-9]+)(?:;[A-Za-z0-9_.-]+)?\n?', event['stdout'])
                    need(event['returncode'] == 0 and not event['stderr'].strip() and match,
                         'Ambiguous/unsupported sbatch response; preserve intent and do not retry')
                    job = match[1]
                    need(not any(job == old.get('job_id') for p in registry['packets'].values()
                                 for old in p.get('jobs', {}).values()), 'Duplicate accepted job ID')
                    item.update(state='ACCEPTED', job_id=job, accepted_utc=self.clock(),
                                dependency=None if phase == 'reference' else 'afterok:' + reference)
                    if phase == 'reference': reference = job
                    packet['phase'] = 'PARTIAL'
                    self.save(registry, packet)
                except Exception as error:
                    item.update(state='AMBIGUOUS' if item['state'] == 'SUBMITTING' else 'BLOCKED',
                                error_type=type(error).__name__, error=str(error))
                    packet['phase'] = 'REVIEW_REQUIRED'
                    self.save(registry, packet)
                    raise
            packet.update(phase='COMPLETE', completed_utc=self.clock())
            self.save(registry, packet)
            return dict(receipt=str(self.receipt_path), reference_job_id=reference,
                        full_array_job_id=packet['jobs']['full']['job_id'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(Submitter(importlib.import_module('near_campaign'), args.root).submit(), sort_keys=True))


if __name__ == '__main__': main()

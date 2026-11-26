"""Admit the five fixed-total b0 load cases as one second-account array."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess


HERE = Path(__file__).resolve().parent
PREFIX = 'pam4_sar7_b0_balanced_tt_'
CONTROL, VARIANTS = '769722', '769723'
QOS = 'olympus-academic'


def need(ok, message):
    if not ok:
        raise ValueError(message)


def previous_scheduler():
    package = Path(os.environ.get('PAM4_SAR7_TRANSFER_PACKAGE',
                                  HERE.parent / 'PAM4_SAR7_TRANSFER_DIAGNOSTIC_TT_20261121'))
    path = package.resolve(strict=True) / 'submit.py'
    need(sha256(path.read_bytes()).hexdigest() ==
         'c315f2ced7121956ccb7ddfd3b18226c3af983d7b1965770c49c5fa6e954cf0a',
         'Changed upstream scheduler helper')
    spec = importlib.util.spec_from_file_location('_sar7_b0_fine_previous_submit', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


previous = previous_scheduler()
common = previous.common


def accounting(output, owner):
    """Accept the control plus all six transfer array elements, including optional array summary."""
    expected = {CONTROL, *(f'{VARIANTS}_{i}' for i in range(1, 7))}
    seen = set()
    for line in output.splitlines():
        fields = [field.strip() for field in line.split('|')]
        need(len(fields) == 4, 'Unexpected transfer accounting format')
        job, state, code, user = fields
        need(job in expected | {VARIANTS} and job not in seen and user == owner
             and state == 'COMPLETED' and code == '0:0', 'Incomplete, repeated, or wrong-owner transfer record')
        seen.add(job)
    need(expected <= seen, 'Missing completed transfer control or array element')


class Submitter:
    def __init__(self, core, root, *, runner=subprocess.run, identity=common.local_identity, clock=common.now):
        self.core = core
        self.root = Path(root).resolve(strict=True)
        self.owner, home = identity()
        self.home = Path(home).resolve(strict=True)
        self.guard = self.home / 'ECEN721' / '.sar7_b0_balanced_20261121'
        self.registry = self.guard / 'submission.json'
        self.receipt = self.root / 'submission.json'
        self.runner, self.clock = runner, clock
        self.commands = []

    command = common.Submitter.command

    def approved(self):
        need(self.root.is_dir() and self.root.parent == self.home / 'ecen720_28nm' / 'runs'
             and self.root.name.startswith(PREFIX), 'Use the dedicated second-account fine run root')
        need(Path(self.core.__file__).resolve().parent == HERE, 'Unexpected fine runner package')
        approval = self.core.verify_approval(self.root)
        home_pin = sha256(str(self.home).encode('utf-8')).hexdigest()
        source = approval.get('source_account_fingerprint', '')
        need(approval['approved'] is True and approval['root'] == str(self.root)
             and approval['second_account_fingerprint'] == home_pin
             and re.fullmatch(r'[0-9a-f]{64}', source) and source != home_pin, 'Wrong second-account identity')
        pins = approval['portable_sha256']
        need(set(pins) == {str(i) for i in range(5)} and len(set(pins.values())) == 5
             and all(re.fullmatch(r'[0-9a-f]{64}', v) for v in pins.values()), 'Wrong set of five distinct designs')
        need(approval['manifest_sha256'] == self.core.digest(HERE / 'SHA256SUMS.txt')
             and approval['authorization_sha256'] == self.core.digest(HERE / 'AUTHORIZATION.json')
             and approval['batch_ends_utc'] == common.read(HERE / 'AUTHORIZATION.json')['batch_ends_utc']
             and approval == common.read(self.root / 'approval.json'), 'Approval or package evidence changed')
        deadline = datetime.fromisoformat(approval['batch_ends_utc'].replace('Z', '+00:00'))
        now = datetime.fromisoformat(self.clock()).astimezone(timezone.utc)
        need((deadline - now).total_seconds() >= 1800, 'Insufficient authorized time for a full allocation')
        return approval

    def accounting(self):
        event = self.command(['sacct', '--noheader', '--parsable2', '--allocations', '--jobs='+CONTROL+','+VARIANTS,
                              '--format=JobID%40,State%30,ExitCode,User%64'], previous.environment())
        need(event['returncode'] == 0 and not event['stderr'].strip(), 'Transfer accounting unavailable')
        accounting(event['stdout'], self.owner)

    def capacity(self):
        event = self.command(['squeue', '--all', '--local', '--array', '--noheader', '--states=all',
                              '--user', self.owner, '--format=%i|%j|%T|%C|%u|%q'], previous.environment())
        need(event['returncode'] == 0 and not event['stderr'].strip(), 'Second-account queue unavailable')
        rows, qos = [], {}
        for line in event['stdout'].splitlines():
            fields = [f.strip() for f in line.split('|')]
            need(len(fields) == 6 and fields[-1], 'Missing QoS in account queue')
            rows.append('|'.join(fields[:-1]))
            qos[fields[0]] = fields[-1]
        live = common.queue('\n'.join(rows), self.owner)
        sar = [r['job_id'] for r in live if 'sar7' in r['name'].lower()
               or r['job_id'].split('_')[0] in (CONTROL, VARIANTS)]
        academic = sum(qos[r['job_id']] == QOS for r in live)
        if sar or academic + 5 > 10:
            return dict(status='deferred_capacity', existing_sar7=sar, active_academic_elements=academic)
        return None

    def save(self, packet):
        packet['commands'] = self.commands
        common.atomic(self.registry, packet)
        common.atomic(self.receipt, packet)

    def submit(self):
        with common.locked(self.guard):
            approval = self.approved()
            approval_pin = self.core.digest(self.root / 'approval.json')
            if any(p.exists() or p.is_symlink() for p in (self.receipt, self.registry)):
                if self.registry.is_file() and self.receipt.is_file() and not any(
                        p.is_symlink() for p in (self.registry, self.receipt)):
                    previous_packet = common.read(self.registry)
                    if (previous_packet == common.read(self.receipt) and previous_packet['state'] == 'accepted'
                            and previous_packet['approval_sha256'] == approval_pin
                            and previous_packet['root'] == str(self.root)):
                        return dict(status='already_accepted', job_id=previous_packet['job_id'])
                raise ValueError('An existing submission intent requires reconciliation before any further admission')
            if self.core.winner(self.root, approval):
                return dict(status='stopped_verified_winner')
            self.accounting()
            deferred = self.capacity()
            if deferred:
                return deferred
            need(approval == self.approved() and self.core.digest(self.root / 'approval.json') == approval_pin,
                 'Admission inputs changed before submission')
            if self.core.winner(self.root, approval):
                return dict(status='stopped_verified_winner')
            deadline = approval['batch_ends_utc']
            argv = ['sbatch', '--parsable', '--array=0-4%5', '--nodes=1', '--ntasks=1', '--cpus-per-task=1',
                    '--mem=6G', '--time=00:30:00', '--partition=adademic', '--qos='+QOS, '--account=all',
                    '--no-requeue', '--export=ALL', '--deadline='+deadline.rstrip('Z'),
                    '--job-name=pam4-sar7-b0-balanced', '--comment=b0-balanced:'+approval_pin,
                    '--output='+str(self.root / 'fine-%A_%a.out'), '--error='+str(self.root / 'fine-%A_%a.err'),
                    str(HERE / 'fine.sbatch')]
            env = dict(previous.environment(), PAM4_FINE_PACKAGE=str(HERE), PAM4_FINE_ROOT=str(self.root),
                       PAM4_FINE_BATCH_END_UTC=deadline)
            packet = dict(schema='sar7_b0_balanced_tt_submission_20261121', state='submitting', root=str(self.root),
                          approval_sha256=approval_pin, manifest_sha256=approval['manifest_sha256'],
                          predecessor=[CONTROL, VARIANTS], array='0-4%5', intent_utc=self.clock())
            self.save(packet)
            try:
                event = self.command(argv, env)
                match = re.fullmatch(r'([1-9][0-9]*)(?:;[A-Za-z0-9_.-]+)?\n?', event['stdout'])
                need(event['returncode'] == 0 and not event['stderr'].strip() and match
                     and match[1] not in (CONTROL, VARIANTS, '769634', '763388'),
                     'Ambiguous sbatch response; reconcile the saved intent')
            except Exception as error:
                packet.update(state='ambiguous', error_type=type(error).__name__, error=str(error))
                self.save(packet)
                raise
            packet.update(state='accepted', job_id=match[1], accepted_utc=self.clock())
            self.save(packet)
            return dict(status='accepted', job_id=packet['job_id'])


if __name__ == '__main__':
    import fine_run
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--root', type=Path, required=True)
    args = cli.parse_args()
    print(json.dumps(Submitter(fine_run, args.root).submit(), sort_keys=True))

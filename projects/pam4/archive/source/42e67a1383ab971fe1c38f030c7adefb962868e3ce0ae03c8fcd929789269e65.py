"""Admit one six-lane continuation on the approved second account."""

import argparse
from datetime import datetime, timezone
import hashlib
import importlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess


HERE = Path(__file__).resolve().parent
PRIOR = Path(os.environ.get('PAM4_SAR7_NEAR_PACKAGE',
             HERE.parent / 'PAM4_SAR7_NEAR_PASS_FULL_TT_20261121')).resolve()
PILOT = '769628'
PILOT_IDS = {0, 77, 2901, 10, 66}
PILOT_SELECTION = '89ef1699eb10c79cf9f79f2da468520463a5fd99f12347f1896b612afe8689a1'
END = '2026-11-23T21:00:00Z'
PREFIX = 'pam4_sar7_near_pool_tt_'
NAME = 'pam4-sar7-near-pool'
SCHEMA = 'pam4_sar7_near_pool_submit_v1'


def need(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    need(path.is_file() and path.resolve(strict=True) == path, 'Redirected or missing file: ' + path.name)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def legacy_helpers():
    path = PRIOR/'near_submit.py'
    need(digest(path) == '18437c21e0213d03ff0c68c1e67f2c17634d4134a8b25a887bc6c797fc41539a',
         'Wrong shared receipt/queue implementation in the near-pass dependency')
    spec = importlib.util.spec_from_file_location('_original_near_submit', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


common = legacy_helpers()


def environment():
    return {k: v for k, v in common.environment().items()
            if not k.startswith(('SACCT_', 'SCONTROL_'))}


def confirm_terminal_accounting(text, owner):
    """Check each allocation's own exit status, including cancellations/OOM."""
    expected = {f'{PILOT}_{i}' for i in range(5)}
    seen = set()
    for line in text.splitlines():
        fields = [s.strip() for s in line.split('|')]
        need(len(fields) == 4, 'Unexpected accounting row')
        job, state, exit_code, user = fields
        need(user == owner and (job in expected or job == PILOT) and job not in seen,
             'Wrong owner, duplicate, or unexpected pilot accounting record')
        need(state == 'COMPLETED' and exit_code == '0:0', 'Pilot accounting shows a failed or unfinished job')
        seen.add(job)
    need(expected <= seen, 'Accounting does not attest all five pilot elements')


class Submitter:
    def __init__(self, core, root, *, runner=subprocess.run, identity=common.local_identity, clock=common.now):
        self.core = core
        self.root = Path(root).absolute()
        self.owner, home = identity()
        self.home = home.resolve(strict=True)
        self.guard = self.home/'ECEN721'/'.sar7_near_pool_20261121'
        self.registry_path = self.guard/'submission.json'
        self.receipt_path = self.root/'pool_submission.json'
        self.runner, self.clock = runner, clock
        self.commands = []
        self.binding = self.validate()
        self.packet_id = hashlib.sha256(common.encoded(self.binding)).hexdigest()

    def check_winner(self):
        approval = self.core.verify_approval(self.root)
        need(not self.core.winner(self.root, approval), 'A verified TT pass has already ended the search')

    def validate(self):
        need(self.root.is_dir() and self.root.resolve(strict=True) == self.root
             and self.root.parent == self.home/'ecen720_28nm'/'runs' and self.root.name.startswith(PREFIX),
             'Use the canonical dedicated second-account pool run root')
        need(Path(self.core.__file__).resolve().parent == HERE, 'Wrong pool runner')
        digest(HERE/'pool.sbatch')
        approved = self.core.verify_approval(self.root)
        ids = approved.get('selected_ids')
        source_home = approved.get('source_account_fingerprint')
        current_home = hashlib.sha256(str(self.home).encode('utf-8')).hexdigest()
        need(approved.get('approved') is True and approved.get('account_role') == 'second'
             and approved.get('lanes') == 6 and approved.get('ends_utc') == END
             and approved.get('previous_set_sha256') == PILOT_SELECTION
             and isinstance(source_home, str) and re.fullmatch('[a-f0-9]{64}', source_home)
             and approved.get('second_account_fingerprint') == current_home != source_home,
             'Approval must bind this second home, six lanes, the pilot selection, and the exact expiry')
        need(type(ids) is list and 1 <= len(ids) <= 364 and all(type(i) is int and i >= 0 for i in ids)
             and len(set(ids)) == len(ids) and not (set(ids) & PILOT_IDS), 'Wrong remaining candidate set')
        approval_path = self.root/'approval.json'
        approval_sha = digest(approval_path)
        need(common.read(approval_path) == approved and approved.get('bundle_manifest_sha256') == digest(HERE/'SHA256SUMS.txt')
             and approved.get('authorization_sha256') == digest(HERE/'AUTHORIZATION.json'),
             'Normal approval, immutable package or authorization differs')
        need(isinstance(approved.get('selection_manifest_sha256'), str)
             and re.fullmatch('[a-f0-9]{64}', approved['selection_manifest_sha256']), 'Missing finite pool transfer pin')
        return dict(schema=SCHEMA, root=str(self.root), approved_home_sha256=current_home,
                    approval_sha256=approval_sha, bundle_manifest_sha256=approved['bundle_manifest_sha256'],
                    authorization_sha256=approved['authorization_sha256'], selection_manifest_sha256=approved['selection_manifest_sha256'],
                    previous_set_sha256=PILOT_SELECTION, selected_ids=ids, account_role='second', lanes=6,
                    max_cpus=6, cpus_per_task=1, segments=1, ends_utc=END, predecessor=PILOT)

    command = common.Submitter.command

    def snapshot(self):
        event = self.command(['squeue', '--array', '--all', '--local', '--noheader', '--states=all',
                              '--user', self.owner, '--format=%i|%j|%T|%C|%u'], environment())
        need(event['returncode'] == 0 and not event['stderr'].strip(), 'Fresh full local-account queue read failed')
        rows = common.queue(event['stdout'], self.owner)
        for row in rows:
            name = row['name'].lower()
            if 'sar7' in name:
                need((row['job_id'] == '769627' or re.fullmatch(r'769628_[0-4]', row['job_id']))
                     and row['cpus'] == 1, 'Another SAR7 job would overlap this continuation')
        return rows

    def dependency(self, pilot, rows):
        if pilot['state'] == 'waiting' or any(r['job_id'].split('_')[0] == PILOT for r in rows):
            return 'afterok:' + PILOT
        # Slurm can drop finished jobs from slurmctld after MinJobAge. Decide
        # before the first sbatch RPC, never by retrying an ambiguous submission.
        control = self.command(['scontrol', 'show', 'job', PILOT, '--oneliner'], environment())
        if control['returncode'] == 0:
            need(not control['stderr'].strip() and
                 re.search(r'\b(?:JobId|ArrayJobId)=769628\b', control['stdout']),
                 'Controller did not identify the pilot array')
            return 'afterok:' + PILOT
        need(not control['stdout'].strip() and
             re.fullmatch(r'(?:slurm_load_jobs error:\s*)?Invalid job id specified\.?',
                          control['stderr'].strip(), re.IGNORECASE),
             'Controller lookup failed without evidence that the pilot has expired')
        completed = self.command(['sacct', '--noheader', '--parsable2', '--allocations', '--jobs=' + PILOT,
                                  '--format=JobID%40,State%30,ExitCode,User%64'], environment())
        need(completed['returncode'] == 0 and not completed['stderr'].strip(), 'Pilot accounting read failed')
        confirm_terminal_accounting(completed['stdout'], self.owner)
        return None

    def save(self, packet):
        value = dict(schema=SCHEMA, packet_id=self.packet_id, packet=packet, commands=self.commands)
        common.atomic(self.registry_path, value)
        common.atomic(self.receipt_path, value)

    def submit(self):
        with common.locked(self.guard):
            need(not self.registry_path.exists() and not self.registry_path.is_symlink()
                 and not self.receipt_path.exists() and not self.receipt_path.is_symlink(),
                 'Continuation has an existing durable intent; reconcile its job ID before any further action')
            self.check_winner()
            pilot = self.core.pilot_state(self.root)
            need(pilot['state'] in ('waiting', 'all_failed'), 'Pilot passed or needs review; keep the pool stopped')
            rows = self.snapshot()
            pilot_elements = sum(row['job_id'] == '769627' or row['job_id'].split('_')[0] == PILOT
                                 for row in rows)
            if pilot_elements + self.binding['lanes'] > 10:
                # Pending afterok elements can count toward the site submission cap.
                # No intent has been written: the same root can retry after slots free up.
                return dict(status='deferred_pilot_capacity', existing_pilot_elements=pilot_elements,
                            new_elements=self.binding['lanes'])
            dependency = self.dependency(pilot, rows)
            need(self.validate() == self.binding, 'Approval changed before admission')
            latest = self.core.pilot_state(self.root)
            need(latest['state'] in ('waiting', 'all_failed') and (dependency or latest['state'] == 'all_failed'),
                 'Pilot state no longer authorizes a conditional continuation')
            self.check_winner()
            now = datetime.fromisoformat(self.clock()).astimezone(timezone.utc)
            end = datetime.fromisoformat(END.replace('Z', '+00:00'))
            remaining = int((end - now).total_seconds()) // 60
            need(remaining >= 12, 'Insufficient time remaining in the authorization window')
            minutes = min(12 * 60, remaining)
            name = 'segment_0'
            item = dict(state='SUBMITTING', dependency=dependency, predecessor=PILOT,
                        predecessor_condition='afterok' if dependency else 'all_five_verified_completed_in_accounting',
                        array='0-5%6', cpus_per_element=1, requested_minutes=minutes, intent_utc=self.clock())
            packet = dict(binding=self.binding, phase='SUBMITTING', jobs={name: item}, initial_queue=rows,
                          pilot_state_at_intent=latest['state'])
            self.save(packet)
            try:
                command = ['sbatch', '--parsable', '--array=0-5%6', '--nodes=1', '--ntasks=1', '--cpus-per-task=1',
                           '--mem=6G', '--time=' + str(minutes), '--no-requeue',
                           '--account=all', '--qos=olympus-academic', '--partition=adademic', '--export=ALL',
                           '--deadline=2026-11-23T21:00:00', '--job-name=' + NAME,
                           '--comment=pool:' + self.packet_id + ':segment_0',
                           '--output=' + str(self.root/'pool-%A_%a.out'), '--error=' + str(self.root/'pool-%A_%a.err')]
                if dependency:
                    command.extend(['--dependency=' + dependency, '--kill-on-invalid-dep=yes'])
                command.append(str(HERE/'pool.sbatch'))
                env = dict(environment(), PAM4_POOL_PACKAGE=str(HERE), PAM4_POOL_ROOT=str(self.root))
                reply = self.command(command, env)
                match = re.fullmatch(r'([0-9]+)(?:;[a-zA-Z0-9_.-]+)?\n?', reply['stdout'])
                need(reply['returncode'] == 0 and not reply['stderr'].strip() and match,
                     'Uncertain sbatch response; preserve intent and reconcile before any resubmission')
                job_id = match[1]
                need(job_id not in {PILOT, '769627', '763388'}, 'Returned job ID collides with a predecessor')
                item.update(state='ACCEPTED', job_id=job_id, accepted_utc=self.clock())
                packet['phase'] = 'COMPLETE'
                self.save(packet)
                return dict(receipt=str(self.receipt_path), array_job_id=job_id, dependency=dependency)
            except Exception as error:
                item.update(state='AMBIGUOUS', error=str(error), error_type=type(error).__name__)
                packet['phase'] = 'REVIEW_REQUIRED'
                self.save(packet)
                raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(Submitter(importlib.import_module('pool_campaign'), args.root).submit(), sort_keys=True))


if __name__ == '__main__':
    main()

"""Queue one approved six-segment SAR7 campaign, without C2 changes or retries.

Six arrays of five one-CPU lanes are chained by afterok. A whole array must
finish successfully before its successor can run. The shared registry schema
and exclusive lock are compatible with the previous SAR7 admission guard.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
import argparse
import getpass
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import subprocess
import uuid

HERE = Path(__file__).resolve().parent
PROJECT = Path.home() / 'ECEN721'
RUNSPACE = Path.home() / 'ecen720_28nm' / 'runs'
GUARD = PROJECT / '.sar7_submission_guard'
SCHEMA = 'pam4_sar7_parallel_admission_v1'
ROOT_PREFIX = 'pam4_sar7_three_day_tt_'
EXTERNAL_IDS = frozenset(str(i) for i in range(756899, 756914))
EXTERNAL_NAME = 'cdr4-exact-A-crashsafe'
TERMINAL = frozenset({'COMPLETED', 'FAILED', 'CANCELLED', 'TIMEOUT', 'OUT_OF_MEMORY',
                      'NODE_FAIL', 'PREEMPTED', 'BOOT_FAIL', 'DEADLINE', 'REVOKED'})


def need(ok, message):
    if not ok:
        raise ValueError(message)


def utc():
    return datetime.now(timezone.utc).isoformat()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def data(value):
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=True) + '\n').encode('ascii')


def write(path, value):
    path = Path(path)
    need(not path.is_symlink(), 'Refuse a symlink state file')
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with temporary.open('xb') as stream:
            stream.write(data(value)); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
        if os.name == 'posix':
            descriptor = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
    finally:
        if temporary.exists(): temporary.unlink()


def environment():
    return dict({key: value for key, value in os.environ.items()
                 if not key.startswith(('SQUEUE_', 'SACCT_', 'SBATCH_')) and key != 'SLURM_CLUSTERS'},
                LC_ALL='C', TZ='UTC', SLURM_TIME_FORMAT='standard')


def username():
    if os.name == 'posix':
        import pwd
        return pwd.getpwuid(os.geteuid()).pw_name
    return getpass.getuser()


@contextmanager
def locked(folder):
    folder.mkdir(parents=True, exist_ok=True)
    need(folder.resolve() == folder and not folder.is_symlink(), 'Use the real shared guard')
    path = folder / 'submit.lock'
    token = data(dict(pid=os.getpid(), created_utc=utc(), nonce=uuid.uuid4().hex))
    with path.open('xb') as stream:
        stream.write(token); stream.flush(); os.fsync(stream.fileno())
    try:
        yield
    finally:
        need(path.is_file() and not path.is_symlink() and path.read_bytes() == token,
             'Shared lock changed; do not remove it')
        path.unlink()


def queue_rows(output, owner):
    rows, seen = [], set()
    for line in output.splitlines():
        fields = [field.strip() for field in line.split('|')]
        need(len(fields) == 6, 'Malformed queue row')
        job, name, state, cpus, user, comment = fields
        need(re.fullmatch(r'[0-9]+(?:_[0-9]+)?', job) and job not in seen and user == owner
             and name and re.fullmatch(r'[A-Z_]+', state) and re.fullmatch(r'[0-9]+', cpus)
             and (int(cpus) >= 1 or state in TERMINAL),
             'Unexpanded, duplicate, wrong-owner or malformed queue row')
        seen.add(job)
        if state not in TERMINAL:
            rows.append(dict(job_id=job, name=name, state=state, cpus=int(cpus), owner=user, comment=comment))
    return rows


class CampaignSubmitter:
    def __init__(self, core, root, *, project=PROJECT, runspace=RUNSPACE, guard=GUARD,
                 runner=subprocess.run, owner=None, clock=utc):
        self.core, self.root = core, Path(root).absolute()
        self.project, self.runspace, self.guard = map(lambda p: Path(p).absolute(), (project, runspace, guard))
        self.runner, self.owner, self.clock = runner, owner or username(), clock
        self.commands = []
        self.receipt = self.root / 'campaign_submission.json'
        self.registry_path = self.guard / 'registry.json'
        self.binding = self.validate()
        self.packet_id = hashlib.sha256(data(self.binding)).hexdigest()
        self.case_key = 'sar7_three_day_tt:' + self.binding['manifest_sha256']

    def validate(self):
        need(self.project.resolve(strict=True) == self.project and self.runspace.resolve(strict=True) == self.runspace
             and self.root.resolve(strict=True) == self.root and self.root.is_dir()
             and self.root.parent == self.runspace and self.root.name.startswith(ROOT_PREFIX),
             'Use the canonical approved runspace and dedicated campaign root')
        need(self.guard == self.project / '.sar7_submission_guard', 'Use the existing shared SAR7 guard')
        package = Path(self.core.__file__).resolve().parent
        need(package == HERE and (package / 'sar7_campaign.sbatch').is_file(), 'Use this exact reviewed package')
        self.core.verify_approval(self.root)
        return dict(owner=self.owner, root=str(self.root), package=str(package),
                    manifest_sha256=sha(package / 'SHA256SUMS.txt'),
                    authorization_sha256=sha(package / 'AUTHORIZATION.json'),
                    approval_sha256=sha(self.root / 'approval.json'),
                    segments=6, lanes=5, cpus_per_lane=1, wall_per_segment='12:00:00', dependency='afterok')

    def command(self, argv, env=None):
        event = dict(argv=argv, started_utc=self.clock())
        self.commands.append(event)
        try:
            reply = self.runner(argv, env=env or environment(), capture_output=True, text=False,
                                timeout=15, check=False)
            decode = lambda x: x.decode('utf-8') if isinstance(x, bytes) else x
            event.update(returncode=reply.returncode, stdout=decode(reply.stdout), stderr=decode(reply.stderr),
                         ended_utc=self.clock())
            return event
        except Exception as error:
            event.update(exception=type(error).__name__, error=str(error), ended_utc=self.clock())
            raise

    def registry(self):
        if not self.registry_path.exists():
            return dict(schema=SCHEMA, owner=self.owner, packets={}, case_index={})
        need(not self.registry_path.is_symlink(), 'Refuse a symlink registry')
        value = read(self.registry_path)
        need(value.get('schema') == SCHEMA and value.get('owner') == self.owner
             and type(value.get('packets')) is dict and type(value.get('case_index')) is dict,
             'Unrecognized shared registry')
        return value

    def previous_jobs_finished(self, registry):
        accepted = {}
        for packet in registry['packets'].values():
            need(packet.get('binding', {}).get('owner') == self.owner, 'Wrong registry owner')
            for item in packet.get('variants', {}).values():
                need(item.get('state') not in ('SUBMITTING', 'AMBIGUOUS'), 'Unresolved earlier submission; reconcile first')
                if item.get('job_id'):
                    job = item['job_id']
                    need(re.fullmatch(r'[0-9]+', job) and job not in accepted, 'Invalid previous accepted job record')
                    accepted[job] = item['intent_utc']
        if not accepted: return
        event = self.command(['sacct', '--noheader', '--parsable2', '--allocations',
                              '--jobs', ','.join(sorted(accepted)),
                              '--starttime', min(accepted.values())[:19],
                              '--format=JobIDRaw,State,ExitCode,User,Submit,End'])
        need(event['returncode'] == 0 and not event['stderr'].strip(), 'Previous-job accounting read failed')
        proved = set()
        for line in event['stdout'].splitlines():
            fields = line.split('|')
            need(len(fields) == 6, 'Malformed previous-job accounting')
            job, state, code, owner, start, end = fields
            need(job in accepted and job not in proved and owner == self.owner and state in TERMINAL
                 and re.fullmatch(r'\d+:\d+', code), 'Previous accepted job is not uniquely terminal')
            need(all(re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d', x) for x in (start, end)),
                 'Previous job lacks exact UTC submission/end times')
            started = datetime.fromisoformat(start).replace(tzinfo=timezone.utc)
            ended = datetime.fromisoformat(end).replace(tzinfo=timezone.utc)
            need(int(started.timestamp()) >= int(datetime.fromisoformat(accepted[job]).timestamp())
                 and started <= ended <= datetime.fromisoformat(self.clock()), 'Previous job identity/time mismatch')
            proved.add(job)
        need(proved == set(accepted), 'Missing terminal proof for previously accepted jobs')

    def snapshot(self, packet=None):
        event = self.command(['squeue', '--array', '--all', '--local', '--noheader', '--states=all',
                              '--user', self.owner, '--format=%i|%j|%T|%C|%u|%k'])
        need(event['returncode'] == 0 and not event['stderr'].strip(), 'Fresh full own-queue read failed')
        rows = queue_rows(event['stdout'], self.owner)
        accepted = {} if packet is None else {item['job_id']: name for name, item in packet['variants'].items()
                                               if item.get('job_id')}
        external, current = [], []
        for row in rows:
            job = row['job_id']
            is_external = (job in EXTERNAL_IDS and row['name'] == EXTERNAL_NAME and row['cpus'] == 1
                           and not row['comment'].startswith(('sar7guard:', 'sar7campaign:')))
            if is_external:
                external.append(row)
                continue
            match = re.fullmatch(r'([0-9]+)_([0-4])', job)
            need(match is not None and match[1] in accepted
                 and row['name'] == 'pam4-sar7-three-day'
                 and row['comment'] == 'sar7campaign:' + self.packet_id + ':' + accepted[match[1]]
                 and row['cpus'] == 1,
                 'Existing SAR7 or unknown own job blocks campaign admission; do not modify it')
            current.append(row)
        running_states = {'RUNNING', 'CONFIGURING', 'COMPLETING', 'SUSPENDED', 'RESIZING', 'SIGNALING', 'STAGE_OUT'}
        external_active = [row for row in external if row['state'] in running_states]
        current_active = [row for row in current if row['state'] in running_states]
        need(len(external_active) <= 1 and len(current_active) <= 5,
             'External serial chain or campaign concurrency no longer fits the approved capacity')
        # Reserve one CPU for the explicitly approved serial external chain even
        # if its next head is momentarily pending. It is never queried/updated directly.
        need(len(current_active) + int(bool(external)) <= 6, 'Account six-CPU capacity exceeded')
        return dict(queue=rows, confirmed_external_chain_ids=[r['job_id'] for r in external],
                    campaign_running=len(current_active), external_cpu_reservation=int(bool(external)))

    def save(self, registry, packet):
        registry['packets'][self.packet_id] = packet
        write(self.registry_path, registry)
        write(self.receipt, dict(schema=SCHEMA, packet_id=self.packet_id, packet=packet, commands=self.commands))

    def submit(self):
        with locked(self.guard):
            registry = self.registry()
            need(self.packet_id not in registry['packets'] and self.case_key not in registry['case_index']
                 and not self.receipt.exists(), 'Campaign intent already exists; never automatically resubmit')
            initial = self.snapshot()
            self.previous_jobs_finished(registry)
            packet = dict(binding=self.binding, phase='PREPARED', created_utc=self.clock(), initial_snapshot=initial,
                          variants={'segment_' + str(i): dict(state='PLANNED') for i in range(6)})
            registry['case_index'][self.case_key] = self.packet_id
            self.save(registry, packet)
            predecessor = None
            for segment in range(6):
                name = 'segment_' + str(segment)
                item = packet['variants'][name]
                try:
                    need(self.validate() == self.binding, 'Approval or reviewed payload changed')
                    packet['latest_snapshot'] = self.snapshot(packet)
                    item.update(state='SUBMITTING', intent_utc=self.clock())
                    packet['phase'] = 'SUBMITTING'
                    self.save(registry, packet)
                    command = ['sbatch', '--parsable', '--array=0-4%5', '--nodes=1', '--ntasks=1',
                               '--cpus-per-task=1', '--mem=6G', '--time=12:00:00', '--no-requeue',
                               '--job-name=pam4-sar7-three-day',
                               '--comment=sar7campaign:' + self.packet_id + ':' + name,
                               '--output=' + str(self.root / 'slurm-%A_%a.out'),
                               '--error=' + str(self.root / 'slurm-%A_%a.err')]
                    if predecessor: command.append('--dependency=afterok:' + predecessor)
                    command.append(str(HERE / 'sar7_campaign.sbatch'))
                    env = dict(environment(), PAM4_SAR7_CAMPAIGN_PACKAGE=str(HERE),
                               PAM4_SAR7_CAMPAIGN_ROOT=str(self.root), PAM4_SAR7_CAMPAIGN_SEGMENT=str(segment))
                    result = self.command(command, env)
                    match = re.fullmatch(r'([0-9]+)(?:;[A-Za-z0-9_.-]+)?\n?', result['stdout'])
                    need(result['returncode'] == 0 and not result['stderr'].strip() and match,
                         'Ambiguous sbatch outcome: preserve intent and reconcile; do not retry')
                    job = match[1]
                    need(job not in {x.get('job_id') for p in registry['packets'].values() for x in p['variants'].values()},
                         'Duplicate accepted array ID')
                    item.update(state='ACCEPTED', job_id=job, accepted_utc=self.clock(), predecessor=predecessor)
                    predecessor = job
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
            return dict(receipt=str(self.receipt), array_job_ids=[packet['variants']['segment_' + str(i)]['job_id'] for i in range(6)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    args = parser.parse_args()
    result = CampaignSubmitter(importlib.import_module('campaign'), args.root).submit()
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()

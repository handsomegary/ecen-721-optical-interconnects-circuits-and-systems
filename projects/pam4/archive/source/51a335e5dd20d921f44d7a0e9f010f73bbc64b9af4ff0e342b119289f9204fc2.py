"""Admit two discrete, approved SAR7 jobs under one shared, fail-closed guard.

No C2 command is present. Queue reads cover every own array element. The
confirmed unrelated CDR4 allocation IDs are excluded from the SAR7 cap.
Unidentified allocations reserve capacity. An intent, partial submission, or
ambiguous sbatch response is never retried.
"""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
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
ROOT_PREFIX = 'pam4_sar7_b1_parallel_'
CORE_MODULE = 'sar7_b1_parallel'
BATCH = HERE / 'sar7_b1_parallel.sbatch'
LIMIT = 5
TRACKED = frozenset({'763313'})
CDR4_CHAIN_NAME = 'cdr4-exact-A-crashsafe'
CDR4_CHAIN_IDS = frozenset(str(job_id) for job_id in range(756899, 756914))
TERMINAL = frozenset({'COMPLETED', 'FAILED', 'CANCELLED', 'TIMEOUT', 'OUT_OF_MEMORY',
                      'NODE_FAIL', 'PREEMPTED', 'BOOT_FAIL', 'DEADLINE', 'REVOKED'})


def need(ok, text):
    if not ok:
        raise ValueError(text)


def now():
    return datetime.now(timezone.utc).isoformat()


def scheduler_environment():
    # Inherited selectors can silently hide queue rows or create an array.
    return dict({key: value for key, value in os.environ.items()
                 if not key.startswith(('SQUEUE_', 'SACCT_', 'SBATCH_'))
                 and key != 'SLURM_CLUSTERS'}, LC_ALL='C', TZ='UTC', SLURM_TIME_FORMAT='standard')


def current_owner():
    if os.name == 'posix':
        import pwd
        return pwd.getpwuid(os.geteuid()).pw_name
    return getpass.getuser()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def encoded(value):
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=True) + '\n').encode('ascii')


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def atomic_json(path, value):
    path = Path(path)
    need(not path.is_symlink(), 'Refuse a symlink state file')
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with temporary.open('xb') as stream:
            stream.write(encoded(value))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        if os.name == 'posix':
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        if temporary.exists():
            temporary.unlink()


@contextmanager
def exclusive_guard(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    need(folder.resolve() == folder and not folder.is_symlink(), 'Use the real shared project guard')
    path = folder / 'submit.lock'
    token = encoded(dict(pid=os.getpid(), created_utc=now(), nonce=uuid.uuid4().hex))
    # A stale or unknown lock must be reconciled explicitly, never stolen.
    with path.open('xb') as stream:
        stream.write(token)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        yield
    finally:
        need(path.is_file() and not path.is_symlink() and path.read_bytes() == token,
             'Shared lock changed; do not remove it')
        path.unlink()


def parse_queue(output, owner):
    rows = []
    seen = set()
    for line in output.splitlines():
        need(bool(line), 'Unexpected blank queue record')
        fields = line.split('|')
        need(len(fields) == 6, 'Malformed queue record')
        job, name, state, cpu, user, comment = (field.strip() for field in fields)
        need(re.fullmatch(r'[0-9]+(?:_[0-9]+)?', job) is not None,
             'Queue must expand every array element; ranges/heterogeneous IDs need review')
        need(job not in seen and user == owner and bool(name)
             and re.fullmatch(r'[A-Z_]+', state) is not None
             and re.fullmatch(r'[0-9]+', cpu) is not None
             and (int(cpu) >= 1 or state in TERMINAL),
             'Duplicate, wrong-owner or malformed queue record')
        seen.add(job)
        rows.append(dict(job_id=job, name=name, state=state, cpus=int(cpu), owner=user, comment=comment))
    return rows


def terminal_accounting(output, requested, owner, not_before, checked):
    """Only unique exact allocation rows with finite ended identity free a slot."""
    result = {}
    for line in output.splitlines():
        fields = line.split('|')
        need(len(fields) == 6, 'Malformed accounting record')
        job, state, exit_code, user, submitted, ended = fields
        need(job in requested and job not in result and user == owner,
             'Unknown, duplicate or wrong-owner accounting allocation')
        valid = False
        if state in TERMINAL and re.fullmatch(r'[0-9]+:[0-9]+', exit_code):
            try:
                need(re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d', submitted)
                     and re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d', ended),
                     'Accounting times must use the requested UTC standard format')
                start = datetime.fromisoformat(submitted).replace(tzinfo=timezone.utc)
                end = datetime.fromisoformat(ended).replace(tzinfo=timezone.utc)
                earliest = datetime.fromisoformat(not_before[job])
                # Slurm standard SubmitTime has integer-second precision.
                valid = int(start.timestamp()) >= int(earliest.timestamp()) and start <= end <= checked
            except (ValueError, TypeError):
                valid = False
        result[job] = valid
    return {job for job, valid in result.items() if valid}


class Submitter:
    def __init__(self, core, plan_path, *, project=PROJECT, runspace=RUNSPACE, guard=GUARD,
                 model_root=None, runner=subprocess.run, owner=None, clock=now):
        self.core = core
        self.plan_path = Path(plan_path).absolute()
        self.project = Path(project).absolute()
        self.runspace = Path(runspace).absolute()
        self.guard = Path(guard).absolute()
        model = model_root if model_root is not None else os.environ.get('PAM4_PDK_ROOT')
        need(model is not None, 'Set the existing approved private model root for byte-exact staged checks')
        self.model_root = Path(model)
        self.runner = runner
        self.owner = owner or current_owner()
        self.clock = clock
        self.commands = []
        self.entries, self.binding = self.validate()
        self.packet_id = hashlib.sha256(encoded(self.binding)).hexdigest()
        self.state_path = self.guard / 'registry.json'
        self.receipt_path = self.entries[0]['root'].parent / ('sar7_parallel_submit_' + self.packet_id + '.json')

    def validate(self, accepted_variants=()):
        need(self.plan_path.resolve(strict=True) == self.plan_path
             and self.project.resolve(strict=True) == self.project
             and self.runspace.resolve(strict=True) == self.runspace,
             'Use real canonical plan and project paths')
        rows = read_json(self.plan_path)
        need(type(rows) is list and len(rows) == 2, 'The packet requires exactly two discrete variants')
        need(isinstance(self.core.VARIANTS, dict) and len(self.core.VARIANTS) == 2, 'Unexpected frozen variant inventory')
        entries, bindings = [], []
        variants, roots, cases = set(), set(), set()
        package = Path(self.core.__file__).resolve().parent
        need(package == HERE and BATCH.is_file() and not BATCH.is_symlink(), 'Use this reviewed package and batch')
        for row in rows:
            need(type(row) is dict and set(row) == {'variant', 'root', 'approval'}, 'Unexpected plan fields')
            variant = row['variant']
            need(isinstance(variant, str) and re.fullmatch(r'[a-z0-9_]{1,48}', variant)
                 and variant in self.core.VARIANTS and variant not in variants, 'Unknown or duplicate variant')
            root, approval = Path(row['root']), Path(row['approval'])
            need(root.is_absolute() and root.resolve(strict=True) == root and root.is_dir()
                 and root.name.startswith(ROOT_PREFIX) and root.parent == self.runspace
                 and root not in roots and approval == root / 'approval.json'
                 and approval.resolve(strict=True) == approval and approval.is_file(),
                 'Use distinct real approved project roots and their approval.json')
            case, meta = self.core.verify_case(variant)
            need(isinstance(case, dict) and isinstance(case.get('case_id'), str) and case['case_id'] not in cases,
                 'Expected a unique frozen case ID')
            need(read_json(approval) == self.core.approval_record(root, variant, meta, True),
                 'Normal exact root/variant/manifest approval is required')
            directory = root / case['case_id']
            need(directory.is_dir() and directory.resolve(strict=True) == directory
                 and all((directory / name).is_file() and not (directory / name).is_symlink()
                         for name in ('bench.scs', 'case.json')), 'Stage each exact case before admission')
            if variant not in accepted_variants:
                need(not (root / 'submission_proof.json').exists()
                     and not any((directory / name).exists() for name in ('execution_intent.json', 'run_status.json', 'measurements.json')),
                     'A prior accepted/executed case exists; no second submission')
                self.core.existing_stage(root, case, self.model_root)
            entry = dict(variant=variant, root=root, approval=approval, case_id=case['case_id'],
                         meta=meta, job_name='pam4-sar7-b1-parallel-' + variant,
                         comment='sar7guard:' + case['case_id'])
            entries.append(entry)
            bindings.append(dict(variant=variant, root=str(root), approval=str(approval),
                                 approval_sha256=sha(approval), case_id=case['case_id'],
                                 portable_sha256=meta['portable_sha256']))
            variants.add(variant); roots.add(root); cases.add(case['case_id'])
        need(variants == set(self.core.VARIANTS), 'Plan must contain both frozen variants')
        return entries, dict(schema=SCHEMA, owner=self.owner, package=str(package),
                             manifest_sha256=sha(package / 'SHA256SUMS.txt'),
                             authorization_sha256=sha(package / 'AUTHORIZATION.json'),
                             plan_sha256=sha(self.plan_path), entries=bindings)

    def command(self, argv, env=None):
        event = dict(argv=argv, started_utc=self.clock())
        self.commands.append(event)
        try:
            result = self.runner(argv, env=env, capture_output=True, text=False, timeout=15, check=False)
        except Exception as exc:
            event.update(exception=type(exc).__name__, error=str(exc), ended_utc=self.clock())
            raise
        def decode(value):
            return value.decode('utf-8', errors='strict') if isinstance(value, bytes) else value
        event.update(returncode=result.returncode, stdout=decode(result.stdout), stderr=decode(result.stderr),
                     ended_utc=self.clock())
        return event

    def registry(self):
        if not self.state_path.exists():
            return dict(schema=SCHEMA, owner=self.owner, packets={}, case_index={})
        need(not self.state_path.is_symlink(), 'Refuse a symlink registry')
        state = read_json(self.state_path)
        need(state.get('schema') == SCHEMA and state.get('owner') == self.owner
             and type(state.get('packets')) is dict and type(state.get('case_index')) is dict,
             'Unknown shared registry; review explicitly')
        return state

    def snapshot(self, registry):
        event = self.command(['squeue', '--array', '--all', '--local', '--noheader', '--states=all', '--user', self.owner,
                              '--format=%i|%j|%T|%C|%u|%k'], env=scheduler_environment())
        need(event['returncode'] == 0 and not event['stderr'].strip(), 'Fresh complete own queue read failed')
        all_rows = parse_queue(event['stdout'], self.owner)
        rows = [row for row in all_rows if row['state'] not in TERMINAL]
        ids = {row['job_id'] for row in rows}
        accepted = {}
        for packet in registry['packets'].values():
            need(packet.get('binding', {}).get('owner') == self.owner, 'Wrong owner in shared packet record')
            for item in packet.get('variants', {}).values():
                need(item.get('state') not in ('SUBMITTING', 'AMBIGUOUS'),
                     'An earlier submission is ambiguous; reconcile it before any new admission')
                job = item.get('job_id')
                if job:
                    need(re.fullmatch(r'[0-9]+', job) and job not in accepted,
                         'Duplicate or invalid accepted job in shared ledger')
                    accepted[job] = item['intent_utc']
        counted, excluded_cdr4_ids = [], []
        for row in rows:
            known_sar = (row['job_id'] in TRACKED | accepted.keys()
                         or re.search(r'sar[-_]?7', row['name'], re.I)
                         or row['comment'].startswith('sar7guard:'))
            need(not known_sar or row['cpus'] == 1, 'Existing SAR7 job is not one CPU; review capacity')
            if (not known_sar and row['job_id'] in CDR4_CHAIN_IDS
                    and row['name'] == CDR4_CHAIN_NAME and row['cpus'] == 1):
                excluded_cdr4_ids.append(row['job_id'])
            else:
                counted.append(row)
        absent = set(accepted) - ids
        completed, accounting = set(), None
        if absent:
            env = scheduler_environment()
            accounting = self.command(['sacct', '--noheader', '--parsable2', '--allocations',
                                       '--jobs', ','.join(sorted(absent)),
                                       '--starttime', min(accepted[job] for job in absent)[:19],
                                       '--format=JobIDRaw,State,ExitCode,User,Submit,End'], env=env)
            # Failed or delayed accounting preserves reservations; it never frees them.
            if accounting['returncode'] == 0 and not accounting['stderr'].strip():
                completed = terminal_accounting(accounting['stdout'], absent, self.owner, accepted,
                                                datetime.fromisoformat(self.clock()))
        reserved = absent - completed
        return dict(queue=rows, accounting_terminal_ids=sorted(completed),
                    queue_terminal_ids_not_counted=[row['job_id'] for row in all_rows if row['state'] in TERMINAL],
                    excluded_confirmed_cdr4_ids=sorted(excluded_cdr4_ids),
                    accepted_not_proven_terminal=sorted(reserved),
                    conservative_slots=sum(row['cpus'] for row in counted) + len(reserved),
                    accounting_read_failed=accounting is not None and
                        (accounting['returncode'] != 0 or bool(accounting['stderr'].strip())))

    def save(self, registry, packet):
        registry['packets'][self.packet_id] = packet
        atomic_json(self.state_path, registry)
        atomic_json(self.receipt_path, dict(schema=SCHEMA, packet_id=self.packet_id,
                                           packet=packet, commands=self.commands))

    def submit(self):
        need(self.guard.parent == self.project and self.guard.name == '.sar7_submission_guard',
             'All packets must use the fixed shared project guard')
        with exclusive_guard(self.guard):
            registry = self.registry()
            need(self.packet_id not in registry['packets'],
                 'Intent already exists: inspect receipt; never automatically retry partial or ambiguous submission')
            need(not any(entry['case_id'] in registry['case_index'] for entry in self.entries),
                 'This case already has a durable submission intent')
            snapshot = self.snapshot(registry)
            for entry in self.entries:
                need(not any(row['comment'] == entry['comment'] or row['name'] == entry['job_name']
                             for row in snapshot['queue']), 'Matching case already exists in the live queue')
            need(snapshot['conservative_slots'] + len(self.entries) <= LIMIT,
                 'Insufficient safe capacity for both discrete jobs; nothing submitted')
            packet = dict(binding=self.binding, phase='PREPARED', created_utc=self.clock(),
                          snapshot=snapshot, variants={entry['variant']: dict(state='PLANNED')
                                                       for entry in self.entries})
            for entry in self.entries:
                registry['case_index'][entry['case_id']] = self.packet_id
            self.save(registry, packet)
            for entry in self.entries:
                item = packet['variants'][entry['variant']]
                try:
                    _, fresh = self.validate({name for name, item in packet['variants'].items()
                                               if item['state'] == 'ACCEPTED'})
                    need(fresh == self.binding, 'Package, plan or approval changed before submission')
                    # Refresh before each sbatch; reservations include any first accepted job.
                    fresh_queue = self.snapshot(registry)
                    remaining = sum(row['state'] == 'PLANNED' for row in packet['variants'].values())
                    need(fresh_queue['conservative_slots'] + remaining <= LIMIT,
                         'Capacity changed after intent; stop without retry')
                    packet['phase'] = 'SUBMITTING'
                    item.update(state='SUBMITTING', intent_utc=self.clock())
                    self.save(registry, packet)
                    env = dict(scheduler_environment(), PAM4_SAR7_B1_PARALLEL_PACKAGE=str(HERE),
                               PAM4_SAR7_B1_PARALLEL_ROOT=str(entry['root']),
                               PAM4_SAR7_B1_PARALLEL_APPROVAL=str(entry['approval']),
                               PAM4_SAR7_B1_PARALLEL_VARIANT=entry['variant'])
                    command = ['sbatch', '--parsable', '--nodes=1', '--ntasks=1', '--cpus-per-task=1',
                               '--mem=6G', '--time=00:12:00', '--no-requeue',
                               '--job-name=' + entry['job_name'], '--comment=' + entry['comment'],
                               '--output=' + str(entry['root'] / 'slurm-%j.out'), str(BATCH)]
                    result = self.command(command, env=env)
                    match = re.fullmatch(r'([0-9]+)(?:;[A-Za-z0-9_.-]+)?\n?', result['stdout'])
                    need(result['returncode'] == 0 and not result['stderr'].strip() and match is not None,
                         'Ambiguous sbatch outcome: reconcile exact intent; never resubmit automatically')
                    job = match[1]
                    need(job not in {v.get('job_id') for p in registry['packets'].values()
                                     for v in p['variants'].values()}, 'Duplicate accepted Slurm job ID')
                    item.update(state='ACCEPTED', job_id=job, accepted_utc=self.clock())
                    packet['phase'] = 'PARTIAL'
                    self.save(registry, packet)
                except Exception as exc:
                    item.update(state='AMBIGUOUS' if item['state'] == 'SUBMITTING' else 'BLOCKED',
                                error_type=type(exc).__name__, error=str(exc))
                    packet['phase'] = 'REVIEW_REQUIRED'
                    self.save(registry, packet)
                    raise
            packet['phase'] = 'COMPLETE'
            packet['completed_utc'] = self.clock()
            self.save(registry, packet)
            return dict(receipt=str(self.receipt_path), packet_id=self.packet_id,
                        job_ids=[packet['variants'][entry['variant']]['job_id'] for entry in self.entries])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', type=Path, required=True,
                        help='Exactly two {variant,root,approval} rows; roots must already be approved and staged')
    args = parser.parse_args()
    core = importlib.import_module(CORE_MODULE)
    result = Submitter(core, args.plan).submit()
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()

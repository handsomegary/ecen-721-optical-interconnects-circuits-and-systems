#!/usr/bin/env python3
"""Retire only this approved NEW Olympus run's measured raw outputs.

Never connects to or deletes from the VM. Failure leaves raw data in place.
Inputs, private models, original studies and compact measurement evidence stay.
"""
import argparse
import datetime
try:
    import fcntl
except ImportError:
    fcntl = None  # Inspection/help is portable; retirement itself requires Linux.
import hashlib
import json
import os
from pathlib import Path
import stat
import admit
import pn_stage
import readback_guard


def own_uid_open_files(identities):
    result = []
    for pid in os.listdir('/proc'):
        if not pid.isdigit() or int(pid) == os.getpid():
            continue
        proc = Path('/proc') / pid
        try:
            if proc.stat().st_uid != os.getuid():
                continue
            for fd in (proc / 'fd').iterdir():
                try:
                    s = fd.stat()
                    if (s.st_dev, s.st_ino) in identities:
                        result.append({'pid': int(pid), 'fd': fd.name})
                except (OSError, IOError):
                    continue
        except (OSError, IOError):
            continue
    return result


def retire(admission_path, run_dir, approval_path):
    root = Path(run_dir).resolve()
    allowed = Path.home() / 'ecen720_28nm' / 'runs'
    admit.require(os.name == 'posix' and bool(os.environ.get('SLURM_JOB_ID')) and
                  admit.inside(root, allowed), 'Retirement is limited to a new Olympus Slurm case')
    admit.require((root / '.pn_skew_owned').read_text().strip() == 'new_Olympus_case_only', 'New-case ownership marker missing')
    approval = admit.read_json(approval_path)
    expiry = datetime.datetime.strptime(approval['authorization_expiry_utc'], '%Y-%m-%dT%H:%M:%SZ')
    admit.require(datetime.datetime.utcnow() < expiry <= datetime.datetime(2027, 1, 1, 6),
                  'Output-retirement authorization has expired or exceeds the user deadline')
    profile = pn_stage.verify_stage(admission_path, root)
    admit.require(approval.get('approved') is True and approval.get('platform') == 'Olympus' and
                  approval.get('allow_new_run_raw_retirement') is True and
                  approval.get('allow_existing_VM_deletion') is False and
                  approval.get('approved_plan_sha256') == profile['plan_sha256'] and
                  approval.get('approved_admission_sha256') == profile['admission_sha256'] and
                  profile['case']['case_id'] in approval.get('approved_case_ids', []), 'Exact output-retirement scope was not approved')
    measurement = root / 'measurements.json'
    completed = admit.read_json(root / 'completion.json')
    result = readback_guard.verify_run(root, admission_path=admission_path, require_raw=True)
    admit.require(completed.get('measurement_complete') is True and result.get('measurement_complete') is True and
                  completed['measurement_sha256'] == admit.sha256_file(measurement), 'Measurement readback is incomplete')
    keep = {str(p): admit.sha256_file(p) for p in (root / 'bench.scs', root / 'profile.json', root / 'case.json',
                                                  root / 'run_status.json', root / 'spectre.log', root / 'completion.json', measurement)}
    held = result.get('held_sample_csv')
    admit.require(not profile['case']['kind'].startswith('pam4_') or isinstance(held, dict),
                  'Both complete PAM4 held slices must be retained before raw retirement')
    if held:
        csv = Path(held['path']).resolve()
        admit.require(admit.inside(csv, root) and admit.sha256_file(csv) == held['sha256'] and held['rows'] == 4096,
                      'Retained primary/secondary held measurements changed')
        keep[str(csv)] = held['sha256']
    clip = result.get('short_waveform_csv')
    admit.require(isinstance(clip, dict) and clip.get('rows', 0) > 0, 'Required fixed-window short waveform is missing')
    csv = Path(clip['path']).resolve()
    admit.require(admit.inside(csv, root) and admit.sha256_file(csv) == clip['sha256'], 'Retained short waveform changed')
    keep[str(csv)] = clip['sha256']
    status = admit.read_json(root / 'run_status.json')
    admit.require(status.get('status') == 'spectre_completed' and status.get('exit_code') == 0,
                  'Native run incomplete')
    rows = status['raw_inventory']
    paths = []
    for row in rows:
        rel = Path(row['path'])
        admit.require(not rel.is_absolute() and '..' not in rel.parts and rel.parts and rel.parts[0] == 'raw', 'Non-output path in raw inventory')
        p = root / rel
        admit.require(str(p) not in keep, 'Refuse to retire a retained keeper')
        admit.require(p.resolve() == p and admit.inside(p, root / 'raw') and not p.is_symlink(), 'Unsafe raw path')
        for parent in p.parents:
            admit.require(not parent.is_symlink(), 'Symlink ancestor')
            if parent == root:
                break
        s = p.stat()
        admit.require(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and s.st_dev == root.stat().st_dev and
                      (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns) ==
                      (row['device'], row['inode'], row['bytes'], row['mtime_ns']) and
                      admit.sha256_file(p) == row['sha256'], 'Raw identity/hash changed')
        paths.append((p, row))
    identities = {(row['device'], row['inode']) for p, row in paths}
    admit.require(not own_uid_open_files(identities), 'A process still has these outputs open; preserve them')
    receipt = root / 'raw_retirement.json'
    admit.require(not receipt.exists(), 'Retirement receipt already exists')
    journal = root / 'raw_retirement.jsonl'
    removed = []
    with journal.open('x', encoding='utf-8') as log:
        for p, row in paths:
            admit.require(all(admit.sha256_file(Path(n)) == value for n, value in keep.items()), 'Retained evidence changed')
            fd = os.open(str(p), os.O_RDONLY | os.O_NOFOLLOW)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                s = os.fstat(fd)
                admit.require((s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns) ==
                              (row['device'], row['inode'], row['bytes'], row['mtime_ns']), 'Opened raw identity changed')
                digest = hashlib.sha256()
                while True:
                    data = os.read(fd, 1024 * 1024)
                    if not data:
                        break
                    digest.update(data)
                admit.require(digest.hexdigest() == row['sha256'] and not own_uid_open_files(identities), 'Raw modified or actively used')
                current = p.lstat()
                admit.require(p.resolve() == p and stat.S_ISREG(current.st_mode) and current.st_nlink == 1 and
                              (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns) ==
                              (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns), 'Raw path swapped before unlink')
                os.unlink(str(p))
            finally:
                os.close(fd)
            event = dict(row, removed_utc=datetime.datetime.utcnow().isoformat()+'Z',
                         reason='Only newly generated case output; complete admitted measurements and inputs retained',
                         retained_measurement_sha256=keep[str(measurement)])
            log.write(json.dumps(event, sort_keys=True)+'\n'); log.flush(); os.fsync(log.fileno())
            removed.append(event)
    admit.require(all(admit.sha256_file(Path(n)) == value for n, value in keep.items()), 'Post-retirement retained evidence changed')
    admit.write_new_json(receipt, {'status': 'completed', 'removed': removed,
                                  'removed_logical_bytes': sum(r['bytes'] for r in removed),
                                  'retained': keep, 'VM_or_original_study_deletion': False,
                                  'rebuild': 'Use retained bench.scs/profile/case/admission with the unchanged admitted private model tree and simulator build.'})
    return receipt


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--admission', required=True); p.add_argument('--run-dir', required=True); p.add_argument('--approval', required=True)
    a = p.parse_args(); print(str(retire(a.admission, a.run_dir, a.approval)))

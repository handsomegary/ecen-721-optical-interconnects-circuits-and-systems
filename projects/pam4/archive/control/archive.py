"""Browse, verify and restore the PAM4 iteration archive (offline, Python 3.9+).

  python control/archive.py list [--family TI112] [--question T4] [--kind design_or_experiment]
  python control/archive.py show <version>
  python control/archive.py timeline            # chronological reading path with canonical links
  python control/archive.py verify              # hashes, references, campaign links, orphans
  python control/archive.py materialize <version> <new-directory>
  python control/archive.py record <version>    # print the compact result record(s)
"""
import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]


def safe(text, allow_campaign=False):
    """Relative path inside the archive; object refs may also point into ../campaigns/."""
    if allow_campaign and text.startswith('../campaigns/'):
        safe(text[len('../'):])
        return PurePosixPath(text)
    path = PurePosixPath(text)
    if path.is_absolute() or not path.parts or '..' in path.parts or '\\' in text or ':' in text:
        raise ValueError(f'unsafe archive path: {text}')
    return path


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def load():
    index = json.loads((ROOT / 'versions.json').read_text(encoding='utf-8'))
    versions = {}
    for row in index['versions']:
        if row['id'] in versions:
            raise ValueError(f'duplicate version id {row["id"]}')
        versions[row['id']] = row
    return index, versions


def verify(index, versions):
    problems = []
    objects, records = {}, {}
    for v in versions.values():
        for key in ('canonical',):
            if v.get(key) not in versions:
                problems.append(f'{v["id"]}: unknown {key} {v.get(key)}')
        for key in ('canonical_also', 'linked_versions', 'referenced_versions'):
            for other in v.get(key, []) or []:
                if other not in versions:
                    problems.append(f'{v["id"]}: unknown {key} {other}')
        for name, variants in v['files'].items():
            safe(name)
            for obj in variants:
                ref = safe(obj['ref'], allow_campaign=True)
                if ref.parts[0] not in ('source', '..'):
                    problems.append(f'{v["id"]}: bad source root {ref}')
                if objects.setdefault(str(ref), obj['sha256']) != obj['sha256']:
                    problems.append(f'conflicting hash for {ref}')
        for rec in v.get('records', []):
            ref = safe(rec['ref'])
            if records.setdefault(str(ref), rec['sha256']) != rec['sha256']:
                problems.append(f'conflicting hash for {ref}')
        camp = v.get('repo_campaign')
        if camp and (ROOT / camp).resolve().parent.name == 'campaigns' and not (ROOT / camp).is_dir():
            problems.append(f'{v["id"]}: missing campaign folder {camp}')
    for camp in index.get('repo_campaigns_without_inventory_version', []):
        if not (ROOT / camp).is_dir():
            problems.append(f'missing campaign folder {camp}')
    for ref, expected in list(objects.items()) + list(records.items()):
        path = ROOT / ref
        if not path.is_file():
            problems.append(f'missing {ref}')
        elif digest(path) != expected:
            problems.append(f'checksum mismatch {ref}')
    on_disk = {f'source/{p.name}' for p in (ROOT / 'source').iterdir()} | {f'records/{p.name}' for p in (ROOT / 'records').iterdir()}
    orphans = sorted(on_disk - set(objects) - set(records))
    in_repo = len({sha for ref, sha in objects.items() if ref.startswith('..')})
    unique_objects = len(set(objects.values()))
    if orphans:
        problems.append(f'{len(orphans)} unreferenced files, e.g. {orphans[:3]}')
    s = index['summary']
    if (s['versions'] != len(versions) or s['source_objects'] != unique_objects or s['records'] != len(records)
            or s.get('source_objects_indexed_in_repo', 0) != in_repo):
        problems.append('summary counts differ from the index')
    if problems:
        print('\n'.join(problems))
        print(f'FAILED: {len(problems)} problem(s)')
        return 1
    canon = len({v['canonical'] for v in versions.values()})
    print(f'OK: {len(versions)} versions ({canon} canonical), {unique_objects} distinct source objects '
          f'({unique_objects - in_repo} stored here, {in_repo} indexed in repo campaigns), {len(records)} records verified')
    return 0


def materialize(version, out):
    out.mkdir(parents=True, exist_ok=False)
    for name, variants in version['files'].items():
        dest = out / safe(name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        src = ROOT / safe(variants[0]['ref'], allow_campaign=True)
        if digest(src) != variants[0]['sha256']:
            raise ValueError(f'checksum mismatch {src}')
        shutil.copyfile(src, dest)
        for extra_number, extra in enumerate(variants[1:], 1):
            alt = dest.with_name(f'{dest.name}.variant{extra_number}')
            shutil.copyfile(ROOT / safe(extra['ref'], allow_campaign=True), alt)
    print(f'{len(version["files"])} files written to {out}')
    if version.get('private_prerequisites'):
        print('replay also needs: ' + '; '.join(version['private_prerequisites']))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='action', required=True)
    lst = sub.add_parser('list')
    lst.add_argument('--family'); lst.add_argument('--question'); lst.add_argument('--kind')
    sub.add_parser('timeline')
    sub.add_parser('verify')
    for name in ('show', 'record'):
        sub.add_parser(name).add_argument('version')
    mat = sub.add_parser('materialize')
    mat.add_argument('version'); mat.add_argument('output', type=Path)
    args = parser.parse_args()
    index, versions = load()
    if args.action == 'verify':
        sys.exit(verify(index, versions))
    if args.action in ('list', 'timeline'):
        rows = sorted(versions.values(), key=lambda v: (v['date'] or '', v['id']))
        for v in rows:
            if args.action == 'list' and ((args.family and v['family'] != args.family) or
                                          (args.question and not v['question'].startswith(args.question)) or
                                          (args.kind and v['kind'] != args.kind)):
                continue
            link = '' if v['canonical'] == v['id'] else f' -> {v["canonical"]}'
            print(f'{v["date"]}\t{v["family"]}\t{v["status"]}\t{v["id"]}{link}\t{len(v["files"])} files\t{len(v.get("records", []))} records')
        return
    if args.version not in versions:
        parser.error(f'unknown version {args.version}')
    v = versions[args.version]
    if args.action == 'show':
        print(json.dumps(v, indent=1, ensure_ascii=False))
    elif args.action == 'record':
        if not v.get('records'):
            print('no compact record; gaps: ' + '; '.join(v.get('evidence_gaps', [])))
        for rec in v.get('records', []):
            print((ROOT / safe(rec['ref'])).read_text(encoding='utf-8'))
    else:
        materialize(v, args.output)


if __name__ == '__main__':
    main()

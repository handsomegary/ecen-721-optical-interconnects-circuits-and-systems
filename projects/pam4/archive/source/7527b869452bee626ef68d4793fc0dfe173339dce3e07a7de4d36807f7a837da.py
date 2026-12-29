"""Hash-bound portable dependency inventory/staging; no solver or scheduler API.

Only the approved manifest payloads and listed original R5 assets are copied.
The source account's shell wrappers are parsed as DATA, never executed/copied.
The generated environment resolves canonical dependency names beside itself.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import shutil
import subprocess
import sys


SCHEMA = 'pam4_sar7_near_dependencies_v1'
# environment variable, canonical destination name, original manifest SHA256
PACKAGES = (
    ('PAM4_SAR7_THREE_DAY_PACKAGE', 'PAM4_SAR7_THREE_DAY_TT_20261118', '2cf0532f5960c5bfd19082fb72cd35778552814b2ce48f55cfc1bfe06912739b'),
    ('PAM4_SAR7_CASE29_PACKAGE', 'PAM4_SAR7_B1_DIAGNOSTIC_PARALLEL_RESEAL_20261118', '319b4068899ddde6792e32c5d5ebd7da509ee0da2eb7f80787a8b4692a1be8cc'),
    ('PAM4_SAR7_ACCEPT_GAP_PACKAGE', 'PAM4_SAR7_ACCEPT_GAP_PILOT_20261117', '40a490ab88adfb1bbc370e52f80ced9bfd7954f5be56e3adc93dfcb8f51d650b'),
    ('PAM4_SAR7_B2_LOCAL_DRIVE_PACKAGE', 'PAM4_SAR7_B2_LOCAL_DRIVE_PILOT_20261117', '2887bf0705fb20245f65d8745abdd01624debb53b2aa8bdf7c7c5564adad84e1'),
    ('PAM4_SAR7_COMPARE_WINDOW_PACKAGE', 'PAM4_SAR7_COMPARE_WINDOW_PILOT_20261117', '29234008ed5dcc04727ec9200c5a1e3b63c57fd8a589bec971b304eae319934d'),
    ('PAM4_SAR7_READ_OVERLAP_PACKAGE', 'PAM4_SAR7_READ_OVERLAP_PILOT_20261117', 'df3b60ef048c03175e2e07a0d02f5f971bd0840708b9ea85ac2235fff1e0079d'),
    ('PAM4_SAR7_QBUFFER_PACKAGE', 'PAM4_SAR7_QBUFFER_PILOT_20261116', '928590bc897d6755e208f2729f8c0c9882e15a42262032edddf9b491fa0188ca'),
    ('PAM4_SAR7_STRONG_DECODE_PACKAGE', 'PAM4_SAR7_STRONG_DECODE_PILOT_20261116', '43b93d73f5f5e08fc350a6b9a12ae6c54ec3c5eac280190be93a38b3fe4b8bd8'),
    ('PAM4_SAR7_NATIVE_DECODE_PACKAGE', 'PAM4_SAR7_NATIVE_DECODE_PILOT_20261116', '12e5745c9a28f26a5a1bbb8cc11030e1f41da59176d7fdca9b1b187c9763ae24'),
    ('PAM4_SAR7_FAST_PACKAGE', 'PAM4_SAR7_FAST_PILOT_20261116', 'e049fa8bda238eb15777db392ec377634807d7f630eae51caa7b062372bf98d0'),
    ('PAM4_SAR7_OFFSET_PACKAGE', 'PAM4_SAR7_OFFSET_PILOT_20261116', 'f04d9107421d0a9d826df1c00252b264987fc678f6139a4d018fc2fa42250e90'),
    ('PAM4_SAR7_CDAC_FIX_PACKAGE', 'PAM4_SAR7_CDAC_FIX_20261116', 'bb97b973466cc63a8d6c282b7ab142e35b4af911e107d01da0efa51ef3005153'),
    ('PAM4_SAR7_CML_RDEG_PACKAGE', 'PAM4_SAR7_CML_RDEG_20261115', 'bd6428e1f85aa5eaf1a8ee99c521b05ffef64c848eb0c53402ccb1be4f995ce3'),
    ('PAM4_SAR7_RELAXED_PACKAGE', 'PAM4_SAR7_RELAXED_PILOT_20261115', '7bb2bb49ccfa5f9498bcde4f8f5f7e92ef7729c4cc99bd7a733c94525ae71040'),
    ('PAM4_SAR7_PACKAGE', 'PAM4_R5_SAR7_SLICE_20261115', 'a6271a138e7a4b4c896323d6f4c56f30f9d661bfba902457d91fe39281f1250f'),
    ('PAM4_C0_ORIGINAL_PACKAGE', 'PAM4_PNSKEW_LP_GMTAP_C0_RUN_20261115', '35d3c9d50b1ef54cdcef09cc58b7aa361783eefb54692e635a8e233331aa59e0'),
    ('PAM4_C0_SWITCH_PACKAGE', 'PAM4_PNSKEW_LP_GMTAP_SWITCH64_ENDPOINT_COLLECT_FIX_20261115', '55d13973cf50c19cb281582bf9132e8cf7dea166895f30bb57659e186c1ed683'),
)
R5_NAME = 'PAM4_PNSKEW_COMP_20261113/r5_original'
R5_FILES = {
    'frozen.json': '4cda4c9ec967f2af4bf4f89eacdd1beae372668877c358cf6aa26092597482eb',
    'noise173.scs': '3109f222211963fe5fcadbbb96b6605f8c4c7a8d32aa35bae178678f1d927fa2',
    'provenance.json': '44787470dad795f5c0bb6ed8e6e46d4c4bca1af784c03c6b7b14fad30d2b2bc5',
    'quiet.scs': 'c9f576a9dbfb1afd6f8fdcb39a52039329231c3696bed01368c335c49b35e6d3',
    'source_dir/adc_backend_pam4_r5.py': '25f7168a47ea1a9b62b4548675534ac9c85c04d55d0a24414a9279f5c86e34f4',
    'source_dir/adc_comparator_probe.py': 'd66e31333aa75f2ec7c625c67aa143eff33e620aab8095fb15a302ca5e2b250c',
    'source_dir/adc_comparator_r5.py': 'bc27c27f162d14fb76daefa7618c5fc97b78fa0e958bac296bcf2796186261ef',
    'source_dir/adc_frontend_load_r5.py': '82b07d83b016e433861f783a19f45b41847512fbbeb46a7e2451136497f5d932',
    'source_dir/adc_isolation_r5.py': 'd6bb6db3425e573d8fd628d78a815d016575c72791e1b858d909cba784fa0821',
    'source_dir/native_geometry_r5.py': '76296ec7e958beed26e6058c2fc1009915c1366b2fb48a3ee4d010adb11b0697',
    'source_dir/optimize_pam4.py': '760ad363ebe89d31c4d1f7c0cd64bcb09b543e84a7d63b40d4946fb1a6aa1108',
    'source_dir/pam4_ffe_diagnostic.py': 'd52ff387dfa874f41432a079949953fa06b3cdfa95bcaa6fc1df88e9f8aed0ef',
    'source_dir/pam4_integration.py': 'c5c0a3478666e62e2798bf57aa7b47b8b4dfce6c67b806f924c946e9b273c936',
    'source_dir/pam4_metrics.py': '84e43e71e2add6c142cdee8ac74ec9297b04d88ebf984e88a6168ccf79a76371',
    'source_dir/psf_ascii.py': '8875a6b7c89ade6b419a196aa0d772b3798fa17af3cf4090a1807bce768db0e1',
}
PATH_VARIABLES = frozenset({row[0] for row in PACKAGES} | {'PAM4_C0_R5_ORIGINAL'})


def need(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def relative_name(name):
    need(isinstance(name, str) and '\\' not in name, 'Use relative POSIX dependency names')
    path = PurePosixPath(name)
    need(not path.is_absolute() and path.parts and all(part not in ('', '.', '..') for part in path.parts)
         and path.as_posix() == name and ':' not in name, 'Unsafe dependency payload name')
    return path


def owned(root, name):
    relative_name(name)
    path = root.joinpath(*PurePosixPath(name).parts)
    need(root.is_dir() and root.resolve(strict=True) == root and path.is_file()
         and not path.is_symlink() and path.resolve(strict=True) == path
         and root in path.parents, 'Missing or redirected dependency payload: ' + name)
    return path


def manifest_entries(root, expected):
    manifest = owned(root, 'SHA256SUMS.txt')
    need(sha(manifest) == expected, 'Dependency manifest differs: ' + root.name)
    rows = []
    for line in manifest.read_text(encoding='ascii').splitlines():
        match = re.fullmatch(r'([0-9a-f]{64})\s+\*?(.+)', line)
        need(match is not None, 'Malformed dependency manifest')
        digest, name = match.groups()
        relative_name(name)
        need(name != 'SHA256SUMS.txt' and name not in {row['name'] for row in rows},
             'Duplicate or recursive dependency manifest entry')
        path = owned(root, name)
        need(sha(path) == digest, 'Dependency payload hash differs: ' + root.name + '/' + name)
        rows.append(dict(name=name, sha256=digest, bytes=path.stat().st_size))
    need(0 < len(rows) < 1000, 'Unexpected dependency inventory size')
    rows.append(dict(name='SHA256SUMS.txt', sha256=expected, bytes=manifest.stat().st_size))
    return rows


def parse_environment(path, source_home=None):
    """Parse literal export/assignment/source records; NEVER source shell text.

    Only package-path variables are returned. Non-project CAD setup sources are
    ignored. Unknown expansion, command substitution or shell operators in a
    relevant path fail closed rather than being evaluated.
    """
    home = Path(source_home or Path.home()).resolve()
    environment, seen, receipts = {'HOME': str(home)}, set(), []

    def expand(value, base):
        need(not any(token in value for token in ('$(', '`', ';', '|', '&', '<', '>')),
             'Unsupported executable syntax in dependency path')
        def substitute(match):
            key = match.group(1) or match.group(2)
            need(key in environment, 'Unresolved static dependency variable: ' + key)
            return environment[key]
        value = re.sub(r'\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)', substitute, value)
        need('$' not in value, 'Unsupported shell expansion in dependency path')
        if value == '~' or value.startswith('~/'):
            value = str(home) + value[1:]
        result = Path(value)
        return (result if result.is_absolute() else base / result).resolve()

    def visit(wrapper, depth):
        need(depth <= 24, 'Dependency wrapper nesting too deep')
        wrapper = wrapper.absolute()
        need(wrapper.is_file() and not wrapper.is_symlink() and wrapper.resolve(strict=True) == wrapper
             and wrapper.stat().st_size <= 256 * 1024, 'Missing or redirected source dependency wrapper')
        if wrapper in seen:
            return
        seen.add(wrapper)
        receipts.append(dict(wrapper_index=len(receipts), sha256=sha(wrapper), bytes=wrapper.stat().st_size))
        text = wrapper.read_text(encoding='utf-8-sig').replace('\\\n', '')
        for line in text.splitlines():
            tokens = shlex.split(line, comments=True, posix=True)
            if not tokens:
                continue
            if tokens[0] in ('source', '.') and len(tokens) == 2:
                # CAD setup contains shell programs, not package mappings.
                if tokens[1].startswith('/opt/'):
                    continue
                visit(expand(tokens[1], wrapper.parent), depth + 1)
                continue
            assignments = tokens[1:] if tokens[0] == 'export' else tokens if len(tokens) == 1 else []
            for assignment in assignments:
                match = re.fullmatch(r'([A-Za-z_][A-Za-z0-9_]*)=(.*)', assignment)
                if match and (match[1] in PATH_VARIABLES or match[1].startswith('PAM4_')
                              or re.fullmatch(r'[A-Z_][A-Z0-9_]*', match[1])):
                    # Ordinary literal helper variables such as PKG may be
                    # referenced by a later export. PATH/library shell
                    # expansion is runtime setup, not a package dependency.
                    if match[1] in ('PATH', 'PYTHONPATH', 'LD_LIBRARY_PATH', 'LM_LICENSE_FILE'):
                        continue
                    environment[match[1]] = str(expand(match[2], wrapper.parent))
    visit(Path(path).resolve(), 0)
    return {key: Path(value) for key, value in environment.items() if key in PATH_VARIABLES}, receipts


def source_paths(source_siblings=None, source_env=None, source_home=None, mapping=None):
    siblings = Path(source_siblings or Path(__file__).resolve().parent.parent).resolve()
    mappings, wrappers = parse_environment(source_env, source_home) if source_env else (
        {key: Path(os.environ[key]).expanduser().resolve() for key in PATH_VARIABLES if key in os.environ}
        if source_siblings is None else {}, [])
    packages = {variable: mappings.get(variable, siblings / name) for variable, name, _ in PACKAGES}
    packages['PAM4_C0_R5_ORIGINAL'] = mappings.get('PAM4_C0_R5_ORIGINAL', siblings / R5_NAME)
    if mapping:
        record = json.loads(Path(mapping).read_text(encoding='utf-8-sig'))
        need(type(record) is dict and set(record) <= PATH_VARIABLES,
             'Mapping JSON must contain only reviewed dependency variable names')
        home = Path(source_home or Path.home()).resolve()
        for key, value in record.items():
            need(isinstance(value, str) and value and not any(token in value for token in ('$(', '`', '\n', '\r')),
                 'Mapping JSON paths must be literal strings')
            value = value.replace('${HOME}', str(home)).replace('$HOME', str(home))
            if value == '~' or value.startswith('~/'):
                value = str(home) + value[1:]
            need('$' not in value, 'Unsupported mapping JSON expansion')
            path = Path(value)
            packages[key] = (path if path.is_absolute() else siblings / path).resolve()
    return packages, wrappers


def inventory(paths, wrappers=()):
    packages = []
    for variable, name, expected in PACKAGES:
        root = paths[variable].resolve(strict=True)
        files = manifest_entries(root, expected)
        packages.append(dict(environment=variable, name=name, manifest_sha256=expected, files=files))
    root = paths['PAM4_C0_R5_ORIGINAL'].resolve(strict=True)
    assets = []
    for name, expected in R5_FILES.items():
        path = owned(root, name)
        need(sha(path) == expected, 'Original R5 asset hash differs: ' + name)
        assets.append(dict(name=name, sha256=expected, bytes=path.stat().st_size))
    return dict(schema=SCHEMA, packages=packages,
        auxiliary_assets=dict(environment='PAM4_C0_R5_ORIGINAL', name=R5_NAME, files=assets),
        parsed_source_wrappers=list(wrappers),
        counts=dict(packages=len(packages), payload_files=sum(len(row['files']) for row in packages) + len(assets),
                    bytes=sum(f['bytes'] for row in packages for f in row['files']) + sum(f['bytes'] for f in assets)))


def environment_text():
    lines = ['#!/bin/bash', '# Generated dependency paths only; no source-account paths or model data.',
        'NEAR_DEPENDENCY_ROOT="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"']
    lines.extend('export ' + variable + '="${NEAR_DEPENDENCY_ROOT}/' + name + '"'
                 for variable, name, _ in PACKAGES)
    lines.append('export PAM4_C0_R5_ORIGINAL="${NEAR_DEPENDENCY_ROOT}/' + R5_NAME + '"')
    lines.extend(['# Set PAM4_PDK_ROOT separately to the already verified private kit on THIS account.', ''])
    return '\n'.join(lines)


def stage(paths, destination, wrappers=()):
    result = inventory(paths, wrappers)
    destination = Path(destination).absolute()
    need(not destination.exists() and not destination.is_symlink()
         and destination.parent.resolve(strict=True) == destination.parent,
         'Use a new dependency bundle beneath a real existing parent')
    destination.mkdir()
    records = result['packages'] + [result['auxiliary_assets']]
    for record in records:
        source = paths[record['environment']].resolve(strict=True)
        target = destination.joinpath(*PurePosixPath(record['name']).parts)
        target.mkdir(parents=True)
        for item in record['files']:
            origin = owned(source, item['name'])
            output = target.joinpath(*PurePosixPath(item['name']).parts)
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open('xb') as stream, origin.open('rb') as content:
                shutil.copyfileobj(content, stream, 1024 * 1024)
            need(sha(output) == item['sha256'] and sha(origin) == item['sha256'],
                 'Dependency changed during copy: ' + item['name'])
    with (destination / 'DEPENDENCY_INVENTORY.json').open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(result, stream, indent=2, sort_keys=True)
        stream.write('\n')
    with (destination / 'env_near_dependencies.sh').open('x', encoding='ascii', newline='\n') as stream:
        stream.write(environment_text())
    verify(destination)
    return result


def verify(root, smoke=False):
    root = Path(root).absolute()
    need(root.is_dir() and root.resolve(strict=True) == root, 'Use a real dependency bundle root')
    paths = {variable: root / name for variable, name, _ in PACKAGES}
    paths['PAM4_C0_R5_ORIGINAL'] = root / R5_NAME
    measured = inventory(paths)
    saved = json.loads(owned(root, 'DEPENDENCY_INVENTORY.json').read_text(encoding='utf-8'))
    need({key: saved.get(key) for key in ('schema', 'packages', 'auxiliary_assets', 'counts')} ==
         {key: measured[key] for key in ('schema', 'packages', 'auxiliary_assets', 'counts')},
         'Dependency inventory receipt differs')
    need(owned(root, 'env_near_dependencies.sh').read_text(encoding='ascii') == environment_text(),
         'Generated dependency environment differs')
    if smoke:
        # Only the current Python interpreter is launched; no source shell,
        # model preflight, stage, solver, scheduler or network command runs.
        env = dict(os.environ, **{key: str(path) for key, path in paths.items()}, PYTHONDONTWRITEBYTECODE='1')
        code = ('import sys;sys.path.insert(0,sys.argv[1]);import campaign;'
                's,c=campaign.verify();p=campaign.parents(s,c);'
                'assert len(p["local"][1]["conversions"])==10;'
                'assert len(p["full"][1]["conversions"])==12;'
                'print("dependency_import_verify_parents_PASS")')
        check = subprocess.run([sys.executable, '-B', '-c', code, str(paths['PAM4_SAR7_THREE_DAY_PACKAGE'])],
                               env=env, capture_output=True, text=True, timeout=120, check=False)
        need(check.returncode == 0 and check.stdout.strip() == 'dependency_import_verify_parents_PASS',
             'Dependency Python import/verify/parents smoke check failed; inspect copied paths/pins')
    return measured


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='mode', required=True)
    for mode in ('inventory', 'stage'):
        item = sub.add_parser(mode)
        item.add_argument('--source-env', type=Path)
        item.add_argument('--source-home', type=Path)
        item.add_argument('--source-siblings', type=Path)
        item.add_argument('--mapping', type=Path, help='Optional JSON variable->literal/relative path overrides')
        if mode == 'stage':
            item.add_argument('--destination', type=Path, required=True)
        else:
            item.add_argument('--output', type=Path)
    item = sub.add_parser('verify')
    item.add_argument('--root', type=Path, required=True)
    item.add_argument('--smoke', action='store_true')
    args = parser.parse_args()
    if args.mode == 'verify':
        result = verify(args.root, args.smoke)
    else:
        paths, wrappers = source_paths(args.source_siblings, args.source_env, args.source_home, args.mapping)
        result = stage(paths, args.destination, wrappers) if args.mode == 'stage' else inventory(paths, wrappers)
        if args.mode == 'inventory' and args.output:
            with args.output.open('x', encoding='utf-8', newline='\n') as stream:
                json.dump(result, stream, indent=2, sort_keys=True)
                stream.write('\n')
    print(json.dumps(dict(schema=SCHEMA, mode=args.mode, counts=result['counts'],
                         source_shell_executed=False, simulations_started=0), sort_keys=True))


if __name__ == '__main__':
    main()

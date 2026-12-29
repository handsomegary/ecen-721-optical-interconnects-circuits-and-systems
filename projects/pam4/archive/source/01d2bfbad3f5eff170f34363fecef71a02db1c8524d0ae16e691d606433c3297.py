"""Freeze the untested remainder of the admitted 02:17 near-pass capture."""

import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
PILOT_PACKAGE = Path(os.environ.get('PAM4_SAR7_NEAR_PACKAGE',
    HERE.parent / 'PAM4_SAR7_NEAR_PASS_FULL_TT_20261121')).resolve()
PILOT_PACKAGE_SHA = 'b6b836179e1846942bb132dc2ef0e337d5f7dce64a8a01ef543b282fe68bab71'
PILOT_SELECTION_SHA = '89ef1699eb10c79cf9f79f2da468520463a5fd99f12347f1896b612afe8689a1'
PILOT_IDS = (0, 77, 2901, 10, 66)
ELIGIBLE_COUNT = 369
SCHEMA = 'pam4_sar7_near_pool_20261121'
TIMINGS = ('front_shift_ps', 'msb_extra_setup_ps', 'b1_compare_delay_ps',
           'b0_compare_delay_ps', 'b1_assist_offset_ps')
CATEGORIES = ('tier', 'drive_mask', 'bridge_trim_percent')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return sha256(data).hexdigest()


def dependencies():
    """Bind original Python modules before importing them from the pilot package."""
    manifest = (PILOT_PACKAGE/'SHA256SUMS.txt').read_bytes()
    require(digest(manifest) == PILOT_PACKAGE_SHA, 'Wrong pilot package manifest')
    pins = {name: value for value, name in
            (line.split('  ', 1) for line in manifest.decode('ascii').splitlines())}
    for name in ('near_selection.py', 'near_scoring.py'):
        file = PILOT_PACKAGE/name
        require(file.resolve(strict=True) == file and digest(file.read_bytes()) == pins[name],
                'Pilot dependency differs: ' + name)
    if str(PILOT_PACKAGE) not in sys.path:
        sys.path.insert(0, str(PILOT_PACKAGE))
    import near_scoring
    import near_selection
    for module in (near_selection, near_scoring):
        require(Path(module.__file__).resolve().parent == PILOT_PACKAGE, 'Conflicting pilot dependency')
    return near_selection


def pilot_evidence(directory):
    original = dependencies()
    directory = Path(directory).absolute()
    raw, _ = original._read_owned(directory, directory/'SHA256SUMS.txt')
    require(digest(raw) == PILOT_SELECTION_SHA, 'Expected the exact 769628 pilot selection manifest')
    selection = original.load_selection(directory)
    require(selection['bundle_manifest_sha256'] == PILOT_SELECTION_SHA
            and tuple(selection['selected_ids']) == PILOT_IDS
            and selection['eligible_candidate_count'] == ELIGIBLE_COUNT
            and original._timestamp(selection['source_cutoff_utc']) == original._timestamp(original.CUTOFF_UTC),
            'Original submission, finite count or cutoff differs')
    blob, _ = original._read_owned(directory, directory/'source-capture.json')
    require(digest(blob) == selection['capture_sha256'], 'Original capture changed')
    capture = json.loads(blob)
    admitted = set(capture['eligible_ids']) - set(PILOT_IDS)
    require(len(admitted) == ELIGIBLE_COUNT - len(PILOT_IDS) and
            all(type(index) is int and index >= 0 for index in admitted), 'Invalid remaining finite pool')
    return selection, {row['candidate_id']: row for row in capture['records'] if row['candidate_id'] in admitted}


def ordered(records, pilot_records):
    """Cover successive tier/drive/bridge combinations and well-separated timings."""
    axes = {}
    def group(row):
        return tuple(row['variant'][key] for key in CATEGORIES)
    def coords(row):
        return tuple(row['variant'][key] for key in TIMINGS)
    def distance(a, b):
        return sum(abs(x - y) for x, y in zip(a, b, strict=True))

    require(bool(pilot_records), 'Needs measured pilot variants to seed ordering')
    counts = Counter(group(row) for row in pilot_records)
    seeds = [coords(row) for row in pilot_records]
    for row in records:
        index = row['candidate_id']
        require(index not in axes, 'Duplicate candidate in remainder')
        point = coords(row)
        axes[index] = [group(row), point, min(distance(point, seed) for seed in seeds)]
    result = []
    while axes:
        index = min(axes, key=lambda key: (counts[axes[key][0]], -axes[key][2], key))
        category, selected, _ = axes.pop(index)
        counts[category] += 1
        result.append(index)
        for entry in axes.values():
            entry[2] = min(entry[2], distance(entry[1], selected))
    return result


def check_record(original, row, captured, raw, cutoff):
    index = row['candidate_id']
    require(type(index) is int and index == captured['candidate_id'] and row['variant']['index'] == index
            and row['phase_receipt_file'] == f'candidate-{index:05d}.json'
            and row['phase_receipt_sha256'] == captured['phase_receipt_sha256']
            and row['result_sha256'] == captured['result_sha256'], 'Candidate differs from historical capture')
    require(row['source_solver_completed'] is True and row['source_raw_retired'] is True
            and set(row['source_file_mtime_ns']) == set(original.SOURCE_FILES)
            and all(type(value) is int and value <= cutoff for value in
                    [*row['source_file_mtime_ns'].values(), row['result_mtime_ns']]),
            'Source completion or historical cutoff differs')
    require(row['result_proof'] == dict(candidate_id=index, variant=row['variant'],
            local_passed=False, full_passed=False, local_receipt_sha256=captured['phase_receipt_sha256'],
            full_receipt_sha256=None), 'Captured candidate has an inconsistent previous result')
    require(all(original._hash(row[key]) for key in ('local_portable_sha256', 'case_sha256',
            'status_sha256', 'execution_intent_sha256', 'retirement_receipt_sha256',
            'cleanup_receipt_sha256', 'staged_input_sha256', 'transient_sha256')), 'Incomplete source digests')
    if raw is not None:
        require(digest(raw) == captured['phase_receipt_sha256'], 'Local receipt bytes changed')
        receipt = json.loads(raw)
        require(receipt['tran_sha256'] == row['transient_sha256'], 'Original transient pin differs')
        original.validate_receipt(receipt, index, row['local_portable_sha256'])
        return receipt


def export_pool(source_root, pilot_selection, campaign_package, output):
    original = dependencies()
    root = Path(source_root).absolute()
    pilot_dir = Path(pilot_selection).absolute()
    output = Path(output).absolute()
    require(root == Path.home().resolve()/'ecen720_28nm'/'runs'/original.SOURCE_ROOT_BASENAME
            and root.resolve(strict=True) == root, 'Use the authorized first-account campaign')
    require(not output.exists() and not output.is_symlink() and output.parent.resolve(strict=True) == output.parent
            and root not in output.parents and pilot_dir not in output.parents, 'Use a new separate output directory')
    pilot, captured = pilot_evidence(pilot_dir)
    require(original.account_fingerprint() == pilot['source_account_fingerprint'], 'Wrong source account')
    campaign, baseline = original._campaign(campaign_package)
    approval, _ = original._read_owned(root, root/'approval.json')
    require(digest(approval) == pilot['source_approval_sha256'] and
            json.loads(approval) == campaign.approval_record(root, True), 'Changed source authorization')
    cutoff = int(original._timestamp(original.CUTOFF_UTC).timestamp() * 1_000_000_000)
    records = []
    contents = {}
    for index, bound in sorted(captured.items()):
        row, raw = original._attest_candidate(root, index, campaign, baseline)
        check_record(original, row, bound, raw, cutoff)
        records.append(row)
        contents[row['phase_receipt_file']] = raw
    ids = ordered(records, pilot['candidates'])
    by_id = {row['candidate_id']: row for row in records}
    meta = dict(schema=SCHEMA, pilot_selection_manifest_sha256=PILOT_SELECTION_SHA,
        pilot_selected_ids=list(PILOT_IDS), historical_capture_sha256=pilot['capture_sha256'],
        source_campaign_manifest_sha256=original.SOURCE_MANIFEST_SHA,
        source_account_fingerprint=pilot['source_account_fingerprint'], source_cutoff_utc=pilot['source_cutoff_utc'],
        eligible_candidate_count=ELIGIBLE_COUNT, selected_ids=ids, candidates=[by_id[i] for i in ids])
    original._privacy(meta)
    contents['pool.json'] = original._json_bytes(meta)
    # Keep the original seven source artifacts and their already-reported manifest byte-for-byte.
    pilot_manifest, _ = original._read_owned(pilot_dir, pilot_dir/'SHA256SUMS.txt')
    require(digest(pilot_manifest) == PILOT_SELECTION_SHA, 'Pilot changed during export')
    contents['pilot/SHA256SUMS.txt'] = pilot_manifest
    for line in pilot_manifest.decode('ascii').splitlines():
        pin, filename = line.split('  ', 1)
        value, _ = original._read_owned(pilot_dir, pilot_dir/filename)
        require(digest(value) == pin, 'Pilot file changed during export')
        contents['pilot/' + filename] = value
    output.mkdir()
    (output/'pilot').mkdir()
    for name, value in contents.items():
        with (output/name).open('xb') as handle:
            handle.write(value)
    manifest = ''.join(digest(value) + '  ' + name + '\n' for name, value in sorted(contents.items()))
    with (output/'SHA256SUMS.txt').open('xb') as handle:
        handle.write(manifest.encode('ascii'))
    return load_pool(output)


def load_pool(bundle_dir, *, candidate_ids=None, expected_sha=None):
    """Validate metadata and phase receipts. Default verifies every phase file.

    A lane may request a subset after the bundle has passed full transfer
    verification. Every candidate it uses is still checked against the exact
    historical source pin, numerical eligibility, and a rebuilt input in the runner.
    """
    original = dependencies()
    root = Path(bundle_dir).absolute()
    require(root.is_dir() and root == root.resolve(strict=True), 'Use a canonical evidence bundle')
    data, _ = original._read_owned(root, root/'SHA256SUMS.txt')
    manifest_sha = digest(data)
    require(expected_sha is None or manifest_sha == expected_sha, 'Approved pool manifest differs')
    require(b'\r' not in data, 'Invalid manifest encoding')
    lines = [row.split('  ', 1) for row in data.decode('ascii').splitlines()]
    pins = {name: pin for pin, name in lines}
    require(len(pins) == len(lines) and all(original._hash(pin) for pin in pins.values()), 'Duplicate or invalid pool pins')
    pilot, captured = pilot_evidence(root/'pilot')
    meta_data, _ = original._read_owned(root, root/'pool.json')
    require(pins.get('pool.json') == digest(meta_data), 'Pool summary hash differs')
    meta = json.loads(meta_data)
    original._privacy(meta)
    ids = meta['selected_ids']
    require(meta['schema'] == SCHEMA and meta['source_account_fingerprint'] == pilot['source_account_fingerprint']
            and meta['source_campaign_manifest_sha256'] == original.SOURCE_MANIFEST_SHA
            and meta['pilot_selection_manifest_sha256'] == PILOT_SELECTION_SHA
            and meta['pilot_selected_ids'] == list(PILOT_IDS) and meta['eligible_candidate_count'] == ELIGIBLE_COUNT
            and meta['historical_capture_sha256'] == pilot['capture_sha256']
            and meta['source_cutoff_utc'] == pilot['source_cutoff_utc'], 'Wrong source, pilot or cutoff')
    require(len(ids) == len(set(ids)) == len(captured) and set(ids) == set(captured)
            and ids == [row['candidate_id'] for row in meta['candidates']]
            and ids == ordered(meta['candidates'], pilot['candidates']), 'Changed pool ordering, membership or overlap')
    expected_files = {'pool.json', 'pilot/SHA256SUMS.txt', *(row['phase_receipt_file'] for row in meta['candidates'])}
    pm, _ = original._read_owned(root, root/'pilot'/'SHA256SUMS.txt')
    require(pins.get('pilot/SHA256SUMS.txt') == digest(pm) == PILOT_SELECTION_SHA, 'Pilot transfer manifest differs')
    for line in pm.decode('ascii').splitlines():
        pin, name = line.split('  ', 1)
        require(pins.get('pilot/' + name) == pin, 'Pool and pilot manifests disagree')
        expected_files.add('pilot/' + name)
    require(set(pins) == expected_files, 'Unexpected transfer inventory')
    require({p.name for p in root.iterdir()} ==
            {'SHA256SUMS.txt', 'pool.json', 'pilot', *(f'candidate-{i:05d}.json' for i in ids)}
            and {p.name for p in (root/'pilot').iterdir()} ==
            {name.split('/', 1)[1] for name in expected_files if name.startswith('pilot/')},
            'Unlisted transfer artifacts')
    requested = set(ids if candidate_ids is None else candidate_ids)
    require(requested <= set(ids), 'Candidate is outside the authorized remainder')
    cutoff = int(original._timestamp(original.CUTOFF_UTC).timestamp() * 1_000_000_000)
    receipts = {}
    for row in meta['candidates']:
        index = row['candidate_id']
        require(pins.get(row['phase_receipt_file']) == captured[index]['phase_receipt_sha256'],
                'Admitted local receipt hash differs')
        raw = original._read_owned(root, root/row['phase_receipt_file'])[0] if index in requested else None
        receipt = check_record(original, row, captured[index], raw, cutoff)
        if receipt is not None:
            receipts[index] = receipt
    return dict(meta, receipts=receipts, bundle_manifest_sha256=manifest_sha)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_subparsers(dest='mode', required=True)
    export = modes.add_parser('export')
    for name in ('source-root', 'pilot-selection', 'campaign-package', 'output'):
        export.add_argument('--' + name, type=Path, required=True)
    verify = modes.add_parser('verify')
    verify.add_argument('--bundle', type=Path, required=True)
    args = cli.parse_args()
    pool = (export_pool(args.source_root, args.pilot_selection, args.campaign_package, args.output)
            if args.mode == 'export' else load_pool(args.bundle))
    print(json.dumps(dict(remaining=len(pool['selected_ids']), first_12=pool['selected_ids'][:12],
                          pilot_selected_ids=pool['pilot_selected_ids'], manifest=pool['bundle_manifest_sha256'])))


if __name__ == '__main__':
    main()

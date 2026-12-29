"""Verify this local handoff bundle without executing either child runner."""
import hashlib
from pathlib import Path
import zipfile

root = Path(__file__).resolve().parent
rows = [row.split('  ', 1) for row in (root / 'SHA256SUMS.txt').read_text(encoding='ascii').splitlines()]
assert len({name for _, name in rows}) == len(rows)
assert {p.name for p in root.iterdir() if p.is_file()} == {name for _, name in rows} | {'SHA256SUMS.txt'}
for digest, name in rows:
    path = root / name
    assert path.resolve().parent == root and hashlib.sha256(path.read_bytes()).hexdigest() == digest, name
    if name.endswith('.zip'):
        assert (root / (name + '.sha256')).read_text(encoding='ascii').split() == [digest, name]
        with zipfile.ZipFile(path) as archive:
            manifests = [n for n in archive.namelist() if n.endswith('/SHA256SUMS.txt')]
            assert len(manifests) == 1
            manifest = manifests[0]
            prefix = manifest.rsplit('/', 1)[0] + '/'
            expected = {manifest}
            for row in archive.read(manifest).decode('ascii').splitlines():
                value, item = row.split('  ', 1)
                assert '/' not in item and '\\' not in item
                entry = prefix + item
                assert entry not in expected
                expected.add(entry)
                assert hashlib.sha256(archive.read(entry)).hexdigest() == value, entry
            assert set(archive.namelist()) == expected
print('PASS: bundle manifest, child manifests, inventories and sidecars')

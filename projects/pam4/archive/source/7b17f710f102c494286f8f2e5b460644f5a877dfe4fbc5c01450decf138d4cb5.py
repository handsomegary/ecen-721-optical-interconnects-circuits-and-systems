"""Dependency migration tests; only Python verify/build, never a simulation."""

from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import unittest
import uuid

import near_dependencies as dependencies


HERE = Path(__file__).resolve().parent


@contextmanager
def temporary_workspace():
    root = HERE / ('dependency_test_' + uuid.uuid4().hex)
    root.mkdir()
    try:
        yield root
    finally:
        if root.exists():
            if root.resolve(strict=True).parent != HERE:
                raise ValueError('Unexpected test cleanup path')
            shutil.rmtree(root)


class DependencyTests(unittest.TestCase):
    def test_shell_mapping_is_read_only_and_command_substitution_is_rejected(self):
        with temporary_workspace() as temporary:
            home = temporary.resolve()
            child = home / 'child.sh'
            child.write_text('export PAM4_SAR7_CASE29_PACKAGE="$HOME/reviewed_case29"\n', encoding='ascii')
            wrapper = home / 'env_three_day.sh'
            wrapper.write_text('PKG="$HOME/campaign"\nexport PAM4_SAR7_THREE_DAY_PACKAGE="$PKG"\n'
                               'source "$HOME/child.sh"\nsource /opt/cad/setup.sh\n', encoding='ascii')
            before = {p: dependencies.sha(p) for p in (child, wrapper)}
            mapping, records = dependencies.parse_environment(wrapper, home)
            self.assertEqual(mapping['PAM4_SAR7_THREE_DAY_PACKAGE'], home / 'campaign')
            self.assertEqual(mapping['PAM4_SAR7_CASE29_PACKAGE'], home / 'reviewed_case29')
            self.assertEqual(len(records), 2)
            self.assertTrue(all(dependencies.sha(path) == value for path, value in before.items()))
            malicious = home / 'reject.sh'
            malicious.write_text('export PAM4_SAR7_THREE_DAY_PACKAGE="$(touch NEVER)"\n', encoding='ascii')
            with self.assertRaises(ValueError):
                dependencies.parse_environment(malicious, home)
            self.assertFalse((home / 'NEVER').exists())

    def test_relative_json_mapping_and_manifest_path_guard(self):
        with temporary_workspace() as temporary:
            root = temporary.resolve()
            mapping = root / 'mapping.json'
            mapping.write_text(json.dumps({'PAM4_SAR7_THREE_DAY_PACKAGE': 'reviewed/campaign',
                'PAM4_C0_R5_ORIGINAL': '${HOME}/reviewed/r5'}), encoding='ascii')
            paths, _ = dependencies.source_paths(root, source_home=root, mapping=mapping)
            self.assertEqual(paths['PAM4_SAR7_THREE_DAY_PACKAGE'], root / 'reviewed' / 'campaign')
            self.assertEqual(paths['PAM4_C0_R5_ORIGINAL'], root / 'reviewed' / 'r5')
            manifest = root / 'SHA256SUMS.txt'
            manifest.write_text('a' * 64 + '  ../outside.py\n', encoding='ascii')
            with self.assertRaises(ValueError):
                dependencies.manifest_entries(root, dependencies.sha(manifest))
            for name in ('/absolute.py', 'a/../b.py', 'a\\b.py', 'a//b.py'):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    dependencies.relative_name(name)

    def test_actual_reviewed_payload_stage_verify_smoke_and_tamper_rejection(self):
        paths, wrappers = dependencies.source_paths()
        measured = dependencies.inventory(paths, wrappers)
        self.assertEqual(measured['counts']['packages'], 17)
        self.assertEqual(measured['counts']['payload_files'], 426)
        with temporary_workspace() as temporary:
            bundle = temporary.resolve() / 'bundle'
            result = dependencies.stage(paths, bundle)
            checked = dependencies.verify(bundle, smoke=True)
            self.assertTrue(result['packages'] == checked['packages'], 'Migrated reviewed payload inventory differs')
            env = (bundle / 'env_near_dependencies.sh').read_text(encoding='ascii')
            self.assertNotIn(str(Path.home()), env)
            self.assertIn('${BASH_SOURCE[0]}', env)
            victim = bundle / 'PAM4_SAR7_THREE_DAY_TT_20261118' / 'campaign_scoring.py'
            victim.write_bytes(victim.read_bytes() + b'\n# deliberate test tamper\n')
            with self.assertRaises(ValueError):
                dependencies.verify(bundle)


if __name__ == '__main__':
    unittest.main()

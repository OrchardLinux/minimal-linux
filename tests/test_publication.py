"""Minimal image publication uses immutable URLs and exact local receipts."""
import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest
import tomllib

from orchard.image.publish import publish
from orchard.manifests import validate

PROJECT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, PROJECT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build = load('minimal_build', 'build.py')
audit = load('minimal_audit', 'audit.py')


def release(source):
    """A fake release: the root image and its logo, nothing of orchard's."""
    for name in ('root.blocks.zst', 'root.map.json', 'logo.bin'):
        (source / name).write_bytes(name.encode())
    root = {**build.receipt(source / 'root.blocks.zst'), 'compression': 'zstd', 'format': 'blocks', 'expanded_bytes': 100,
            'members': 3, 'map': build.receipt(source / 'root.map.json')}
    return build.manifests(source, '0.1.0', root)


def armv7_release(source):
    """A fake 32-bit release: its root image."""
    for name in ('root.blocks.zst', 'root.map.json'):
        (source / name).write_bytes(b'armv7 ' + name.encode())
    root = {**build.receipt(source / 'root.blocks.zst'), 'compression': 'zstd', 'format': 'blocks', 'expanded_bytes': 100,
            'members': 3, 'map': build.receipt(source / 'root.map.json')}
    return build.manifests(source, '0.1.0', root, 'armv7')


class Publication(unittest.TestCase):
    def test_the_release_is_only_its_root_with_the_account(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            manifest = tomllib.loads(release(source).read_text())
            validate(manifest), validate(tomllib.loads((source / 'index.toml').read_text()))
            # base = "apk": the installer installs orchard's kernel as the root's package.
            self.assertEqual(manifest['install'], {
                'default_root': '/minimal', 'base': 'apk', 'ready': '/run/orchard-ready',
                'account': {'user': 'tablet', 'password': True, 'pin': False, 'passwordless_sudo': False}})
            self.assertEqual(manifest['architecture'], 'aarch64')
            self.assertEqual(manifest['logo']['file'], 'logo.bin')
            # Platforms, install tools, loaders and board data come from the orchard build the user chooses.
            self.assertFalse(audit.ORCHARDS & manifest.keys())

    def test_minimal_manifest_is_rewritten_and_rehashed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'release'
            source.mkdir()
            target = release(source)
            original = target.read_text()
            output = root / 'hosted'
            result = publish(source, 'v0.1.0', output, distro='minimal-linux')
            receipt = tomllib.loads(result.read_text())['release']
            self.assertEqual(receipt['url'], 'https://github.com/OrchardLinux/minimal-linux/releases/download/v0.1.0/release.toml')
            self.assertEqual(receipt['sha256'], hashlib.sha256((output / 'release.toml').read_bytes()).hexdigest())
            hosted = tomllib.loads((output / 'release.toml').read_text())
            for row in (hosted['root'], hosted['root']['map'], hosted['logo']):
                self.assertNotIn('file', row)
                self.assertIn('/releases/download/v0.1.0/', row['url'])
            self.assertEqual(sorted(path.name for path in output.iterdir()),
                             ['index.toml', 'logo.bin', 'release.toml', 'root.blocks.zst', 'root.map.json'])
            self.assertEqual(target.read_text(), original)
            with self.assertRaises(FileExistsError):
                publish(source, 'v0.1.0', output, distro='minimal-linux')

    def test_both_roots_publish_as_one_release(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            arm64, armv7 = root / 'release', root / 'release-armv7'
            arm64.mkdir(), armv7.mkdir()
            release(arm64), armv7_release(armv7)
            output = root / 'hosted'
            index = tomllib.loads(publish([arm64, armv7], 'v0.1.0', output, distro='minimal-linux').read_text())
            validate(index)
            base = 'https://github.com/OrchardLinux/minimal-linux/releases/download/v0.1.0/'
            self.assertEqual(index['release']['url'], base + 'release.toml')
            self.assertEqual(index['releases']['armv7']['url'], base + 'release-armv7.toml')
            hosted = tomllib.loads((output / 'release-armv7.toml').read_text())
            validate(hosted)
            self.assertEqual(hosted['root']['url'], base + 'root-armv7.blocks.zst')
            self.assertEqual((output / 'root-armv7.blocks.zst').read_bytes(), b'armv7 root.blocks.zst')
            self.assertEqual((output / 'root.blocks.zst').read_bytes(), b'root.blocks.zst')

    def test_repository_path_cannot_escape_the_distro_name(self):
        with self.assertRaisesRegex(ValueError, 'Invalid distro'):
            publish(Path('/unused'), 'v1.0.0', Path('/unused'), distro='../other')


if __name__ == '__main__':
    unittest.main()

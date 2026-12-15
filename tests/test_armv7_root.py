"""The armv7 root: built by arm64 tools only, released on its own beside the arm64 root. No builds."""
import gzip
import importlib.util
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import unittest

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
import snapshot  # noqa: E402
from orchard.manifests import validate  # noqa: E402  the release CI checks every manifest against the schema


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, PROJECT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build = load('minimal_build_armv7', 'build.py')
audit = load('minimal_audit_armv7', 'audit.py')
base = load('minimal_base_armv7', 'build_base.py')


def elf(arch):
    """The first bytes of an executable of ARCH."""
    header = bytearray(64)
    header[:4] = b'\x7fELF'
    header[4] = audit.ARCHITECTURES[arch]['class']
    header[5:7] = b'\x01\x01'
    struct.pack_into('<HH', header, 16, 2, audit.ARCHITECTURES[arch]['machine'])
    return bytes(header)


class Recipe(unittest.TestCase):
    def test_runs_no_armv7_code(self):
        """Packages are unpacked by the arm64 apk without their scripts; nothing chroots into the root."""
        recipe = (PROJECT / 'system/armv7/install-base').read_text()
        self.assertIn('--arch armv7', recipe)
        self.assertIn('--no-scripts', recipe)
        self.assertNotIn('chroot', recipe)
        self.assertNotIn('qemu', recipe.lower())
        self.assertNotIn('binfmt', recipe)
        containerfile = (PROJECT / 'system/armv7/Containerfile').read_text()
        self.assertEqual(containerfile.split('FROM ')[1].split()[0],
                         (PROJECT / 'system/Containerfile').read_text().split('FROM ')[1].split()[0],
                         'both roots come from the one pinned arm64 Alpine image')

    def test_same_services_as_the_arm64_root(self):
        """The armv7 root carries the arm64 root's packages, plus Alpine's dropbear and udhcpd."""
        def packages(path):
            text = (PROJECT / path).read_text().replace('\\\n', ' ')
            line = next(line for line in text.splitlines() if ' add ' in line and 'apk ' in line)
            return set(line.split(' add ', 1)[1].split()) - {'--no-cache'}
        arm64 = packages('system/install-base') - {'merge-usr'}
        self.assertLessEqual(arm64, packages('system/armv7/install-base'))
        self.assertLessEqual({'dropbear', 'busybox-extras'}, packages('system/armv7/install-base'))


    def test_both_roots_list_orchards_apk_repository(self):
        """The installed system keeps getting orchard's kernel package; the build itself uses only Alpine's."""
        line = 'echo ' + audit.REPOSITORY.decode() + ' >> '
        for path, target in (('system/install-base', '/etc/apk/repositories'),
                             ('system/armv7/install-base', '"$root/etc/apk/repositories"')):
            with self.subTest(recipe=path):
                recipe = (PROJECT / path).read_text()
                self.assertIn(line + target + '\n', recipe)
                # Added after the last package is installed: no build step reads Orchard's index.
                after = recipe.split(line, 1)[1]
                self.assertNotRegex(after, r'\bapk (add|update|upgrade|del)\b')

    def test_both_roots_trust_orchards_apk_key(self):
        """apk refuses an index whose key it does not trust (apk-tools 3.0.12 and later)."""
        key = build.overlay()[audit.REPOSITORY_KEY]
        self.assertTrue(key[0].startswith(b'-----BEGIN PUBLIC KEY-----\n'))
        self.assertEqual(key[1], 0o644)


class Selection(unittest.TestCase):
    def test_platform_descriptors_name_the_architecture(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / 'platforms').mkdir()
            for name, arch in (('apple-16k', 'arm64'), ('apple-armv7', 'arm')):
                (Path(directory) / 'platforms' / f'{name}.toml').write_text(f'[kernel]\narch = "{arch}"\n')
            self.assertEqual(snapshot.platforms(directory), {'apple-16k': 'aarch64', 'apple-armv7': 'armv7'})

    def test_base_receipt_records_the_architecture(self):
        self.assertEqual(base.ARCHITECTURES['armv7']['recipe'], 'system/armv7')
        self.assertEqual(base.ARCHITECTURES['armv7']['root'], '/armroot')

    def test_pinning_without_orchards_arm64_tools(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ('splash', 'logo', 'busybox'):
                (root / name).write_bytes(name.encode())
            command = [sys.executable, str(PROJECT / 'pin_components.py'), '--splash', root / 'splash',
                       '--logo', root / 'logo']
            result = subprocess.run([*map(str, command), '--output', str(root / 'out')], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(sorted(json.loads((root / 'out/inputs.json').read_text())['files']), ['logo', 'splash'])
            partial = subprocess.run([*map(str, command), '--busybox', str(root / 'busybox'),
                                      '--output', str(root / 'other')], capture_output=True, text=True)
            self.assertNotEqual(partial.returncode, 0, "orchard's tools come all together or not at all")


class Root(unittest.TestCase):
    def base(self, directory, arch='armv7'):
        path = directory / 'base.tar.gz'
        with gzip.open(path, 'wb') as raw, tarfile.open(fileobj=raw, mode='w') as archive:
            for name, data, mode in (('usr/bin/busybox-extras', elf('armv7'), 0o755), ('etc/apk/arch', b'armv7\n', 0o644),
                                     ('usr/bin/doas', elf('armv7'), 0o4755), ('usr/bin/passwd', elf('armv7'), 0o4755)):
                member = tarfile.TarInfo(name)
                member.size, member.mode = len(data), mode
                archive.addfile(member, io.BytesIO(data))
        receipt = directory / 'base.tar.gz.json'
        receipt.write_text(json.dumps({'bytes': path.stat().st_size, 'sha256': snapshot.sha(path),
                                       'architecture': arch}))
        return path, receipt

    def hardware(self, directory):
        script = directory / 'orchard/boot/initramfs/recovery/capture-adt'
        script.parent.mkdir(parents=True)
        script.write_text('#!/bin/sh\n')
        return directory / 'orchard'

    def test_armv7_root_has_alpines_tools_not_orchards(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            path, receipt = self.base(directory)
            components = {'splash': directory / 'base.tar.gz.json'}
            output = directory / 'release'
            output.mkdir()
            record = build.root_archive(path, receipt, components, output, '1', self.hardware(directory), 'armv7')
            self.assertEqual(record['architecture'], 'armv7')
            with tarfile.open(output / 'rootfs.tar.gz') as archive:
                names = archive.getnames()
                copied = archive.extractfile('usr/libexec/alpine/busybox').read()
            self.assertEqual(copied, elf('armv7'))
            self.assertNotIn('usr/sbin/dropbear', names, "orchard's arm64 dropbear stays out")
            # doas keeps its setuid bit, the user's way to root; every other one is removed.
            with tarfile.open(output / 'rootfs.tar.gz') as archive:
                self.assertEqual(archive.getmember('usr/bin/doas').mode, 0o4755)
                self.assertEqual(archive.getmember('usr/bin/passwd').mode, 0o755)
            self.assertEqual(record['removed_privileged_modes'], ['usr/bin/passwd'])
            self.assertEqual(build.overlay()['etc/doas.d/orchard.conf'], (b'permit persist :wheel\n', 0o644))
            # Wi-Fi on every boot: Alpine's iwd service (with dbus, which it needs) and iwd's own
            # network configuration.
            # Keyboards: BlueZ's service, and orchard's touch keyboard on the console.
            for service in ('dbus', 'iwd', 'bluetooth', 'orchard-keyboard'):
                self.assertIn('etc/runlevels/default/' + service, names)
            self.assertIn('etc/init.d/orchard-keyboard', names)
            # Drivers: Alpine's udev loads each device's module at boot and later.
            for service in ('udev', 'udev-trigger'):
                self.assertIn('etc/runlevels/sysinit/' + service, names)
            conf = build.overlay()['etc/iwd/main.conf'][0].decode().splitlines()
            self.assertIn('EnableNetworkConfiguration=true', conf)
            self.assertIn('NameResolvingService=resolvconf', conf)

    def test_an_arm64_base_is_refused_for_an_armv7_root(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            path, receipt = self.base(directory, arch='aarch64')
            with self.assertRaisesRegex(ValueError, 'not armv7'):
                build.root_archive(path, receipt, {}, directory, '1', self.hardware(directory), 'armv7')

    def test_elf_files_must_match_the_root(self):
        self.assertTrue(audit.check_elf_arch(elf('armv7'), 'armv7'))
        self.assertFalse(audit.check_elf_arch(b'#!/bin/sh\n', 'armv7'))
        with self.assertRaises(AssertionError):
            audit.check_elf_arch(elf('aarch64'), 'armv7')


class Manifest(unittest.TestCase):
    def test_the_32_bit_release_is_only_its_root(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            (source / 'root.blocks.zst').write_bytes(b'root.blocks.zst')
            (source / 'root.map.json').write_text(json.dumps({'format': 1, 'block_size': 4096, 'blocks': 100_000,
                                                              'restored_bytes': 200_000_000, 'ranges': []}))
            root = {**build.receipt(source / 'root.blocks.zst'), 'compression': 'zstd', 'format': 'blocks',
                    'expanded_bytes': 100, 'members': 3, 'map': build.receipt(source / 'root.map.json')}
            manifest = tomllib.loads(build.manifests(source, '1', root, 'armv7').read_text())
            self.assertEqual(manifest['architecture'], 'armv7')
            self.assertEqual(manifest['root']['file'], 'root.blocks.zst')
            # The installer takes the loaders, layers and install tools from the chosen orchard build;
            # m1n1 draws no logo on a 32-bit board.
            self.assertFalse(audit.ORCHARDS & manifest.keys())
            self.assertNotIn('logo', manifest)
            validate(manifest, schema=True)


if __name__ == '__main__':
    unittest.main()

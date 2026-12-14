"""Debian: its base recipe, root, release manifest and audit, from a fake base. No builds."""
import importlib.util
import inspect
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from orchard.image.publish import publish
from orchard.manifests import validate

PROJECT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, PROJECT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


debian = load('debian_build', 'build.py')
audit = load('debian_audit', 'audit.py')
base = load('debian_base', 'build_base.py')
ROOT_MAP = {'format': 1, 'block_size': 4096, 'blocks': 219_727, 'restored_bytes': 300_000_000, 'ranges': []}
STATUS = ''.join(f'Package: {name}\nStatus: install ok installed\n\n'
                 for name in ('systemd', 'openssh-server', 'python3', 'e2fsprogs', 'dosfstools', 'sudo'))
WANTS = 'etc/systemd/system/'


def fake_base(path):
    """A Debian base as build_base.py leaves it, with what the audit looks at."""
    files = {
        'etc/debian_version': b'13.8\n', 'etc/apt/sources.list.d/debian.sources': b'Suites: trixie trixie-updates\n',
        'usr/bin/dpkg': b'\x7fELF\x02\x01\x01' + bytes(11) + b'\xb7\x00', 'var/lib/dpkg/status': STATUS.encode(),
        'etc/shadow': b'root:*:20000:0:99999:7:::\ntablet:!:20000:0:99999:7:::\n',
        'etc/passwd': b'root:x:0:0:root:/root:/bin/bash\nnobody:x:65534:65534::/nonexistent:/usr/sbin/nologin\n'
                      b'tablet:x:1000:1000::/home/tablet:/bin/bash\n',
        'etc/group': b'root:x:0:\nsudo:x:27:tablet\ntablet:x:1000:\n', 'etc/machine-id': b'',
        'etc/hostname': b'builder\n',
        **{name: b'#!/bin/sh\n' for name in ('usr/sbin/resize2fs', 'usr/sbin/fsck.vfat', 'usr/sbin/chpasswd',
                                             'usr/bin/python3', 'usr/sbin/sshd')},
        **{'usr/bin/' + name: b'#!/bin/sh\n' for name in audit.BOOT_ENTRIES_COMMANDS if name != 'dpkg'},
    }
    links = {'lib': 'usr/lib', 'bin': 'usr/bin', 'sbin': 'usr/sbin', 'usr/sbin/init': '../lib/systemd/systemd',
             'usr/lib/ld-linux-aarch64.so.1': 'aarch64-linux-gnu/ld-linux-aarch64.so.1',
             WANTS + 'getty.target.wants/serial-getty@ttyGS0.service': '/usr/lib/systemd/system/serial-getty@.service',
             WANTS + 'multi-user.target.wants/ssh.service': '/usr/lib/systemd/system/ssh.service',
             WANTS + 'multi-user.target.wants/systemd-networkd.service':
                 '/usr/lib/systemd/system/systemd-networkd.service'}
    with tarfile.open(path, 'w:gz') as archive:
        def add(name, kind=tarfile.DIRTYPE, data=b'', link='', mode=0o755):
            member = tarfile.TarInfo(name)
            member.type, member.mode, member.size, member.linkname = kind, mode, len(data), link
            if name.startswith('home/tablet'):
                member.uid = member.gid = 1000
            archive.addfile(member, io.BytesIO(data) if kind == tarfile.REGTYPE else None)
        for directory in ('.', 'etc', 'etc/apt', 'etc/apt/sources.list.d', 'usr', 'usr/bin', 'usr/sbin', 'usr/lib',
                          'usr/lib/systemd', 'var', 'var/lib', 'var/lib/dpkg', 'etc/systemd', 'etc/systemd/system',
                          WANTS + 'getty.target.wants', WANTS + 'multi-user.target.wants', 'dev', 'proc', 'run',
                          'home', 'home/tablet', 'root'):
            add(directory)
        add('dev/null', tarfile.CHRTYPE)  # dropped: /dev arrives at boot
        for name, data in files.items():
            add(name, tarfile.REGTYPE, data, mode=0o640 if name == 'etc/shadow' else 0o644)
        for name, target in links.items():
            add(name, tarfile.SYMTYPE, link=target)
    receipt = path.with_name(path.name + '.json')
    receipt.write_text(json.dumps({'bytes': path.stat().st_size, 'sha256': debian.sha(path), 'architecture': 'aarch64',
                                   'system': 'debian'}))
    return receipt


def release(output, version='0.1.0'):
    """The release build.py writes, with a fake block image in place of orchard's."""
    receipt = fake_base(output / 'base.tar.gz')
    release = output / 'release'
    release.mkdir()
    record = debian.root_archive(output / 'base.tar.gz', receipt, release, version)
    (release / 'root.blocks.zst').write_bytes(b'blocks')
    (release / 'root.map.json').write_text(json.dumps(ROOT_MAP))
    root = {**debian.receipt(release / 'root.blocks.zst'), 'compression': 'zstd', 'format': 'blocks',
            'expanded_bytes': 100, 'members': 3, 'map': debian.receipt(release / 'root.map.json')}
    return release, record, debian.manifests(release, version, root)


def validate_dpkg(case, document):
    """orchard's schema, once it knows base = "dpkg" (orchard's Debian install support)."""
    schema = json.loads((Path(validate.__code__.co_filename).parents[2] / 'schemas/v2/install.schema.json').read_text())
    if 'dpkg' not in schema['properties']['install']['properties']['base']['enum']:
        case.skipTest('this orchard\'s schema has no install.base "dpkg" yet')
    validate(document)


class DebianRelease(unittest.TestCase):
    def test_the_root_is_debian_with_ssh_serial_and_the_orchard_repository(self):
        with tempfile.TemporaryDirectory() as directory:
            output, record, _ = release(Path(directory))
            with tarfile.open(output / 'rootfs.tar.gz') as archive:
                names = archive.getnames()
                read = lambda name: archive.extractfile(name).read()
                self.assertEqual(read('etc/apt/sources.list.d/orchard.sources').decode(),
                                 'Types: deb\nURIs: https://github.com/OrchardLinux/packages/releases/download/debian-arm64/\n'
                                 'Suites: ./\nSigned-By: /usr/share/keyrings/orchardlinux-packages.gpg\n')
                self.assertEqual(read('etc/hostname'), b'orchard-debian\n')
                self.assertEqual(archive.getmember(WANTS + 'multi-user.target.wants/orchard-ready.service').linkname,
                                 '/usr/lib/systemd/system/orchard-ready.service')
                self.assertEqual(read('usr/libexec/orchard-console'),
                                 (PROJECT / 'overlay/usr/libexec/orchard-console').read_bytes())
                self.assertTrue(archive.getmember('usr/libexec/orchard-ready').mode & 0o111)
            self.assertNotIn('dev/null', names)
            self.assertIn('usr/share/keyrings/orchardlinux-packages.gpg', names)
            self.assertEqual(audit.audit(output)['system'], 'debian')

    def test_the_audit_refuses_a_root_without_the_serial_console(self):
        with tempfile.TemporaryDirectory() as directory:
            output, _, _ = release(Path(directory))
            text = (output / 'rootfs.tar.gz')
            with tarfile.open(text) as archive:
                members = [(m, archive.extractfile(m).read() if m.isfile() else None) for m in archive
                           if 'serial-getty' not in m.name]
            with tarfile.open(text, 'w:gz') as archive:
                for member, data in members:
                    archive.addfile(member, io.BytesIO(data) if data is not None else None)
            record = json.loads((output / 'rootfs.json').read_text())
            record.update(bytes=text.stat().st_size, sha256=debian.sha(text), members=len(members))
            (output / 'rootfs.json').write_text(json.dumps(record))
            with self.assertRaises(KeyError):
                audit.audit(output)

    def test_the_manifest_installs_with_dpkg_and_the_account(self):
        with tempfile.TemporaryDirectory() as directory:
            output, _, path = release(Path(directory))
            manifest = tomllib.loads(path.read_text())
            self.assertEqual((manifest['distro'], manifest['name'], manifest['architecture']),
                             ('debian', 'Debian', 'aarch64'))
            self.assertEqual(manifest['install'], {
                'default_root': '/debian', 'base': 'dpkg', 'ready': '/run/orchard-ready',
                'minimum_bytes': 1_500_000_000, 'recommended_bytes': 4_000_000_000,
                'account': {'user': 'tablet', 'password': True, 'pin': False, 'passwordless_sudo': False}})
            self.assertNotIn('logo', manifest)
            self.assertFalse(audit.ORCHARDS & manifest.keys())
            validate_dpkg(self, manifest)
            if 'repository' not in inspect.signature(publish).parameters:
                self.skipTest("this orchard's publish has no --repository yet: its URLs would name "
                              'OrchardLinux/debian')
            hosted = tomllib.loads(publish(output, 'debian-v0.1.0', Path(directory) / 'hosted', distro='debian',
                                           repository='OrchardLinux/distributions').read_text())
            self.assertEqual(hosted['distro'], 'debian')
            self.assertEqual(hosted['release']['url'],
                             'https://github.com/OrchardLinux/distributions/releases/download/debian-v0.1.0/release.toml')


class DebianBase(unittest.TestCase):
    def test_the_recipe_builds_trixie_with_mmdebstrap_and_no_kernel(self):
        recipe = (PROJECT / 'base/install-base').read_text()
        self.assertIn('mmdebstrap --variant=minbase --mode=root', recipe)
        self.assertIn('trixie /debroot', recipe)
        # /proc is mounted fresh, never bind-mounted from the host (the shared Podman machine).
        self.assertIn('--skip=chroot/mount/proc,chroot/mount/sys', recipe)
        self.assertNotIn('rbind', recipe)
        included = next(line for line in recipe.splitlines() if '--include=' in line)
        for package in ('linux-image', 'initramfs-tools', 'wireless-regdb', 'firmware'):
            self.assertNotIn(package, included)
        self.assertIn('rm -f /debroot/etc/ssh/ssh_host_*', recipe)

    def test_native_debian_base_runs_the_recipe_and_returns_its_root(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            commands = []
            def run(command, **kwargs):
                commands.append(command)
                if command[0] == 'umoci':
                    (work / 'bundle/rootfs/etc').mkdir(parents=True)
            with patch.object(base.os, 'geteuid', return_value=0), \
                 patch.object(base.platform, 'system', return_value='Linux'), \
                 patch.object(base.platform, 'machine', return_value='aarch64'), \
                 patch.object(base.shutil, 'which', return_value='/tool'), \
                 patch.object(base.os, 'mknod', side_effect=lambda path, *_: Path(path).touch(), create=True), \
                 patch.object(base.subprocess, 'run', side_effect=run):
                root, image = base.native_root(work)
            self.assertEqual(root, work / 'bundle/rootfs/debroot')
            self.assertTrue(image.startswith('docker.io/library/debian@sha256:'))
            self.assertIn('mmdebstrap', commands[5][-1])

    def test_debian_has_no_armv7_base_yet(self):
        self.assertEqual(sorted(base.ARCHITECTURES), ['aarch64'])


if __name__ == '__main__':
    unittest.main()

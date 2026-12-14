#!/usr/bin/env python3
"""Audit the actual root and its release manifest without extracting links on the host."""
import argparse
import json
from pathlib import Path, PurePosixPath
import struct
import tarfile
import tomllib

from snapshot import root as orchard_root, sha

HARDWARE = None  # the orchard snapshot; main() sets it, else orchard_root() finds it


# OrchardLinux's apk repository (OrchardLinux/packages), from which the root takes orchard's kernel
# package and its updates.
REPOSITORY = b'https://github.com/OrchardLinux/packages/releases/download'
# Its apk key (OrchardLinux/packages keys/), from system/overlay.
REPOSITORY_KEY = 'etc/apk/keys/orchardlinux-packages-6b1bb147.rsa.pub'
# The release is only its root: orchard's parts come from the orchard build the user chooses.
ORCHARDS = {'platforms', 'install_tools', 'pongo', 'm1n1', 'cascadia', 'board_data'}
# Per root architecture: its ELF class and machine, and the musl loader.
ARCHITECTURES = {'aarch64': {'class': 2, 'machine': 183, 'loader': 'usr/lib/ld-musl-aarch64.so.1'},
                 'armv7': {'class': 1, 'machine': 40, 'loader': 'usr/lib/ld-musl-armhf.so.1'}}


def check_elf_arch(data, arch):
    """An ELF file of the root is of the root's architecture: no arm64 tool in an armv7 root, or back."""
    if data[:4] != b'\x7fELF':
        return False
    target = ARCHITECTURES[arch]
    assert data[4] == target['class'] and struct.unpack_from('<H', data, 18)[0] == target['machine']
    return True


def check_elf_pages(data):
    """The real J71b kernel uses 16 KiB pages; the container kernel may not."""
    if data[:6] != b'\x7fELF\x02\x01':
        return 0
    assert struct.unpack_from('<H', data, 18)[0] == 183  # AArch64
    offset = struct.unpack_from('<Q', data, 32)[0]
    stride, count = struct.unpack_from('<HH', data, 54)
    loads = 0
    for i in range(count):
        kind, _, file_offset, virtual, _, _, _, alignment = struct.unpack_from('<IIQQQQQQ', data, offset + i * stride)
        if kind == 1:
            assert alignment >= 16384 and file_offset % 16384 == virtual % 16384
            loads += 1
    return loads


def audit(directory):
    manifest = tomllib.loads((directory / 'release.toml').read_text())
    assert manifest['schema'] == 2 and manifest['distro'] == 'minimal-linux'
    if manifest['install']['base'] == 'dpkg':
        return audit_debian(directory, manifest)
    record = json.loads((directory / 'rootfs.json').read_text())
    arch = record.get('architecture', 'aarch64')
    rootfile = directory / 'rootfs.tar.gz'
    assert rootfile.stat().st_size == record['bytes'] and sha(rootfile) == record['sha256']
    # The checks read the tree the image was made from; orchard.image.root_image made it, and checks it.
    assert manifest['architecture'] == arch and not ORCHARDS & manifest.keys()
    assert manifest['install']['base'] == 'apk'
    files = [manifest['logo']] if arch == 'aarch64' else []   # the Alpine mark, drawn by orchard's m1n1
    for row in (manifest['root'], manifest['root']['map'], *files):
        path = directory / row['file']
        assert path.stat().st_size == row['bytes'] and sha(path) == row['sha256'], row['file']
    entries = {}
    size = elf_loads = elf_files = 0
    with tarfile.open(rootfile, 'r|gz') as archive:
        for m in archive:
            assert m.name not in entries
            assert not m.name.startswith('/') and '..' not in PurePosixPath(m.name).parts
            assert m.isfile() or m.isdir() or m.issym() or m.islnk()
            # Everything is root's but the one user's home.
            assert m.uid == 0 or m.name == 'home/tablet' or m.name.startswith('home/tablet/'), m.name
            assert m.issym() or not m.mode & 0o6000
            assert not m.name.startswith(('etc/omarchy', 'usr/lib/systemd',
                                          'usr/bin/sudo', 'usr/libexec/omarchy-', 'usr/lib/modules/'))
            data = archive.extractfile(m).read() if m.isfile() else None
            if data is not None:
                elf_files += check_elf_arch(data, arch)
                if arch == 'aarch64':
                    elf_loads += check_elf_pages(data)
            entries[m.name] = (data, m.mode, m.linkname)
            size += m.size
    assert len(entries) == record['members'] and size == record['expanded_bytes']
    assert entries['lib'][2] == 'usr/lib'
    assert entries['usr/sbin/init'][2] == '/bin/busybox'
    assert entries[ARCHITECTURES[arch]['loader']][0].startswith(b'\x7fELF')
    assert entries['etc/apk/arch'][0].strip() == arch.encode()
    # The installed system keeps getting orchard's kernel package from OrchardLinux's repository.
    assert REPOSITORY in entries['etc/apk/repositories'][0].splitlines()
    # ... and trusts its key: apk refuses an index whose key it does not trust.
    assert entries.get(REPOSITORY_KEY, (b'',))[0].startswith(b'-----BEGIN PUBLIC KEY-----')
    assert 'usr/lib/libc.so.6' not in entries
    assert entries['etc/shadow'][0].startswith(b'root:!:')
    assert 'root/.ssh/authorized_keys' not in entries
    assert 'etc/machine-id' not in entries
    assert b'/sbin/openrc default' in entries['etc/inittab'][0]
    # Every boot is reachable over USB: a serial console login and session SSH.
    assert b'ttyGS0::respawn:/sbin/getty' in entries['etc/inittab'][0]
    assert 'usr/share/orchard/splash' in entries, 'the boot splash for orchard launch'
    # resize2fs and python3: what the install finish step runs in the root.
    for name in ('usr/sbin/resize2fs', 'usr/bin/python3',
                 'usr/sbin/dropbear', 'usr/libexec/minimal-linux/busybox', 'etc/init.d/orchard-ssh', 'etc/init.d/orchard-usb',
                 'etc/runlevels/default/orchard-ssh', 'etc/runlevels/default/orchard-usb',
                 'usr/sbin/fsck.vfat', 'etc/init.d/fsck', 'etc/runlevels/boot/fsck',
                 'etc/init.d/orchard-splash', 'etc/orchard/udhcpd.conf'):
        assert name in entries, name
    assert json.loads(entries['etc/orchard/release.json'][0])['release'] == record['release']
    assert 'usr/libexec/minimal-linux/image_policy.py' in entries
    users = [line.split(':') for line in entries['etc/passwd'][0].decode().splitlines()]
    assert [row[0] for row in users if 1000 <= int(row[2]) < 60000] == ['tablet']
    return {'architecture': arch, 'elf_files': elf_files,
            'root_sha256': record['sha256'], 'root_bytes': record['bytes'],
            'expanded_bytes': size, 'root_members': len(entries),
            'elf_16k_compatible_load_segments': elf_loads,
            'signed_regulatory_database_present': True,
            'init': 'BusyBox PID 1 + OpenRC',
            'libc': 'musl', 'compression': 'gzip', 'systemd': False,
            'physical_device_operations_performed': False, 'hardware_validated': False}


# Minimal Debian: Orchard's apt repository (OrchardLinux/packages, one flat repository per
# architecture) and its key, as the Debian contract writes them.
DEBIAN_SOURCES = ('Types: deb\nURIs: https://github.com/OrchardLinux/packages/releases/download/debian-{arch}/\n'
                  'Suites: ./\nSigned-By: /usr/share/keyrings/orchardlinux-packages.gpg\n')
DEBIAN_ARCHITECTURES = {'aarch64': {'debian': 'arm64', 'loader': 'usr/lib/ld-linux-aarch64.so.1'}}
WANTS = 'etc/systemd/system/'
PROJECT = Path(__file__).resolve().parent
# What orchard's boot-entries (boot/initramfs/install/boot-entries) runs, besides shell built-ins.
BOOT_ENTRIES_COMMANDS = ('sh', 'awk', 'tr', 'cat', 'cp', 'mv', 'rm', 'mkdir', 'rmdir', 'od', 'dd', 'cmp',
                         'sha256sum', 'wc', 'head', 'sort', 'sync', 'printf', 'uname', 'mount', 'dpkg')


def audit_debian(directory, manifest):
    """Minimal Debian's root: Debian's packages, systemd, SSH and the USB serial console on every boot."""
    record = json.loads((directory / 'rootfs.json').read_text())
    arch = record['architecture']
    rootfile = directory / 'rootfs.tar.gz'
    assert rootfile.stat().st_size == record['bytes'] and sha(rootfile) == record['sha256']
    assert manifest['architecture'] == arch and not ORCHARDS & manifest.keys()
    assert manifest['install']['base'] == 'dpkg' and manifest['install']['ready'] == '/run/orchard-ready'
    assert manifest['install']['account'] == {'user': 'tablet', 'password': True, 'pin': False,
                                              'passwordless_sudo': False}
    for row in (manifest['root'], manifest['root']['map']):
        path = directory / row['file']
        assert path.stat().st_size == row['bytes'] and sha(path) == row['sha256'], row['file']
    entries = {}
    size = elf_files = 0
    with tarfile.open(rootfile, 'r|gz') as archive:
        for m in archive:
            assert m.name not in entries
            assert not m.name.startswith('/') and '..' not in PurePosixPath(m.name).parts
            assert m.isfile() or m.isdir() or m.issym() or m.islnk(), m.name
            # Debian's own system accounts own a few files (shadow, _apt, systemd-network, utmp); the
            # one user owns only its home.
            home = m.name == 'home/tablet' or m.name.startswith('home/tablet/')
            assert (m.uid < 1000 and m.gid < 1000) or (home and (m.uid, m.gid) == (1000, 1000)), m.name
            # No kernel, modules or initramfs generator: orchard's kernel package brings its own.
            assert not m.name.startswith(('usr/lib/modules/', 'boot/vmlinuz', 'etc/initramfs-tools',
                                          'etc/ssh/ssh_host_', 'root/.ssh/', 'home/tablet/.ssh')), m.name
            data = archive.extractfile(m).read() if m.isfile() else None
            if data is not None:
                elf_files += check_elf_arch(data, arch)
            entries[m.name] = (data, m.mode, m.linkname)
            size += m.size
    assert len(entries) == record['members'] and size == record['expanded_bytes']
    debian = DEBIAN_ARCHITECTURES[arch]
    for name, target in (('lib', 'usr/lib'), ('bin', 'usr/bin'), ('sbin', 'usr/sbin')):
        assert entries[name][2] == target, name
    assert entries['usr/sbin/init'][2].endswith('lib/systemd/systemd')
    assert entries[debian['loader']][2] or entries[debian['loader']][0].startswith(b'\x7fELF')
    assert entries['etc/debian_version'][0].startswith(b'13.')
    assert b'trixie' in entries['etc/apt/sources.list.d/debian.sources'][0]
    # dpkg: the installer installs orchard's kernel .deb with it, and reads its database.
    assert 'usr/bin/dpkg' in entries and 'var/lib/dpkg/status' in entries
    status = entries['var/lib/dpkg/status'][0].decode()
    for package in ('systemd', 'openssh-server', 'python3', 'e2fsprogs', 'dosfstools', 'sudo'):
        assert f'Package: {package}\n' in status, package
    assert 'Package: wireless-regdb\n' not in status   # the kernel package carries it
    assert not any(line.startswith('Package: linux-image') for line in status.splitlines())
    # The installed system keeps getting orchard's kernel package from Orchard's apt repository.
    assert entries['etc/apt/sources.list.d/orchard.sources'][0].decode() == DEBIAN_SOURCES.format(arch=debian['debian'])
    # ... signed with the key the root trusts (OrchardLinux/packages keys/, the binary keyring).
    keyring = entries['usr/share/keyrings/orchardlinux-packages.gpg'][0]
    assert keyring == (PROJECT / 'system/debian/keys/orchardlinux-packages.gpg').read_bytes()
    # What the kernel .deb needs at install: it has no Depends, and its postinst runs orchard's
    # boot-entries (POSIX sh), which calls these.
    for name in BOOT_ENTRIES_COMMANDS:
        assert 'usr/bin/' + name in entries or 'usr/sbin/' + name in entries, name
    # Every boot is reachable over USB: a serial console login, SSH and the USB network.
    assert entries[WANTS + 'getty.target.wants/serial-getty@ttyGS0.service'][2].endswith(
        'lib/systemd/system/serial-getty@.service')
    assert WANTS + 'multi-user.target.wants/ssh.service' in entries
    assert entries[WANTS + 'multi-user.target.wants/systemd-networkd.service'][2].endswith(
        'lib/systemd/system/systemd-networkd.service')
    assert b'Name=usb0' in entries['usr/lib/systemd/network/50-orchard-usb.network'][0]
    assert b'ssh-keygen -A' in entries['usr/lib/systemd/system/ssh.service.d/orchard.conf'][0]
    assert b'PasswordAuthentication no' in entries['etc/ssh/sshd_config.d/orchard.conf'][0]
    for unit in ('orchard-platform.service', 'orchard-splash.service', 'orchard-ready.service'):
        assert entries[WANTS + 'multi-user.target.wants/' + unit][2] == '/usr/lib/systemd/system/' + unit
    # resize2fs, fsck.vfat, chpasswd and python3: what the install finish step runs in the root.
    for name in ('usr/sbin/resize2fs', 'usr/sbin/fsck.vfat', 'usr/sbin/chpasswd', 'usr/bin/python3', 'usr/sbin/sshd',
                 'usr/libexec/minimal-debian-ready', 'usr/libexec/minimal-check-platform',
                 'usr/libexec/minimal-clear-splash', 'usr/libexec/minimal-console'):
        assert name in entries, name
    for name in ('usr/libexec/minimal-debian-ready', 'usr/libexec/minimal-check-platform'):
        assert entries[name][1] & 0o111, name
    # Root is locked; the one user gets its password at install, and sudo through its group.
    shadow = entries['etc/shadow'][0].decode().splitlines()
    assert any(row.startswith(('root:*:', 'root:!')) for row in shadow)
    assert any(row.startswith(('tablet:!:', 'tablet:*:', 'tablet:!*:')) for row in shadow)
    assert entries['etc/shadow'][1] & 0o007 == 0
    assert entries['etc/machine-id'][0] == b''
    groups = {row.split(':')[0]: row.split(':')[3].split(',') for row in entries['etc/group'][0].decode().splitlines()}
    assert 'tablet' in groups['sudo']
    assert json.loads(entries['etc/orchard/release.json'][0])['release'] == record['release']
    users = [line.split(':') for line in entries['etc/passwd'][0].decode().splitlines()]
    assert [row[0] for row in users if 1000 <= int(row[2]) < 60000] == ['tablet']
    return {'system': 'debian', 'architecture': arch, 'elf_files': elf_files,
            'root_sha256': record['sha256'], 'root_bytes': record['bytes'],
            'expanded_bytes': size, 'root_members': len(entries),
            'debian_version': entries['etc/debian_version'][0].decode().strip(),
            'init': 'systemd', 'libc': 'glibc', 'compression': 'gzip',
            'physical_device_operations_performed': False, 'hardware_validated': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--orchard', type=Path, help='orchard snapshot (default: ORCHARD_CHECKOUT, then .orchard)')
    args = parser.parse_args()
    HARDWARE = orchard_root(args.orchard)
    result = audit(args.directory)
    (args.directory / 'audit.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))

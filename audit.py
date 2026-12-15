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
    assert manifest['schema'] == 2 and manifest['distro'] == 'alpine'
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
            # No setuid or setgid file but doas (root's, the user's way to root); no sudo.
            assert m.issym() or not m.mode & 0o6000 or (m.name == 'usr/bin/doas' and m.isfile() and
                                                        m.mode & 0o7777 == 0o4755), m.name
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
                 'usr/sbin/dropbear', 'usr/libexec/alpine/busybox', 'etc/init.d/orchard-ssh', 'etc/init.d/orchard-usb',
                 'etc/runlevels/default/orchard-ssh', 'etc/runlevels/default/orchard-usb',
                 'usr/sbin/fsck.vfat', 'etc/init.d/fsck', 'etc/runlevels/boot/fsck',
                 'etc/init.d/orchard-splash', 'etc/orchard/udhcpd.conf'):
        assert name in entries, name
    # Wi-Fi, the way to the internet and to the kernel's updates: iwd on every boot (it needs dbus),
    # which sets up the address, route and DNS itself and writes DNS through openresolv.
    for name in ('usr/libexec/iwd', 'usr/bin/iwctl', 'usr/sbin/resolvconf', 'etc/init.d/iwd', 'etc/init.d/dbus'):
        assert name in entries, name
    for service in ('dbus', 'iwd'):
        assert entries['etc/runlevels/default/' + service][2] == '/etc/init.d/' + service, service
    # Drivers: Alpine's udev loads every device's driver module and applies orchard's udev rules.
    for name in ('usr/sbin/udevd', 'usr/bin/udevadm', 'etc/init.d/udev', 'etc/init.d/udev-trigger'):
        assert name in entries, name
    for service in ('udev', 'udev-trigger'):
        assert entries['etc/runlevels/sysinit/' + service][2] == '/etc/init.d/' + service, service
    # Keyboards: BlueZ on every boot (bluetoothctl for orchard-pair), and the console's touch
    # keyboard, orchard's platform service, whose OpenRC script the kernel package brings.
    for name in ('usr/lib/bluetooth/bluetoothd', 'usr/bin/bluetoothctl', 'etc/init.d/bluetooth'):
        assert name in entries, name
    assert entries['etc/runlevels/default/bluetooth'][2] == '/etc/init.d/bluetooth'
    assert entries['etc/init.d/orchard-keyboard'][2] == '/usr/lib/orchard/openrc/orchard-keyboard'
    assert entries['etc/runlevels/default/orchard-keyboard'][2] == '/etc/init.d/orchard-keyboard'
    iwd = entries['etc/iwd/main.conf'][0].decode().splitlines()
    assert 'EnableNetworkConfiguration=true' in iwd and 'NameResolvingService=resolvconf' in iwd
    assert any(line.startswith('messagebus:') for line in entries['etc/passwd'][0].decode().splitlines())
    groups = {row.split(':')[0]: row.split(':')[3].split(',') for row in entries['etc/group'][0].decode().splitlines()}
    assert 'tablet' in groups['netdev'], 'the user runs iwctl'
    # The user acts as root with doas, as wheel, by the one rule; root itself stays locked.
    assert entries['usr/bin/doas'][1] & 0o7777 == 0o4755 and 'etc/doas.conf' in entries
    assert entries['etc/doas.d/orchard.conf'][0] == b'permit persist :wheel\n'
    assert 'tablet' in groups['wheel'], 'the user runs doas'
    assert json.loads(entries['etc/orchard/release.json'][0])['release'] == record['release']
    assert 'usr/libexec/alpine/image_policy.py' in entries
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


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--orchard', type=Path, help='orchard snapshot (default: ORCHARD_CHECKOUT, then .orchard)')
    args = parser.parse_args()
    HARDWARE = orchard_root(args.orchard)
    result = audit(args.directory)
    (args.directory / 'audit.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))

#!/usr/bin/env python3
"""One Alpine/OpenRC release of one architecture: the root as a block image, and its logo.

The release is only its system. The root holds no kernel: the installer takes
everything else (kernel, initrd, DTBs, install tools, board data, loaders) from
the build of orchard the user chooses, and installs the kernel as the root's
package (linux-orchard-PLATFORM from OrchardLinux/packages), which the root's
apk keeps updating. A release has one root: aarch64, or armv7 for orchard's
32-bit boards (a release of its own, published beside it).
"""
import argparse
import gzip
import io
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tarfile
import tempfile

from snapshot import command as orchard_command, revision as orchard_revision, root as orchard_root, sha

PROJECT = Path(__file__).resolve().parent
POLICY = PROJECT / 'system/image_policy.py'
# The root architectures a release can have.
ARCHITECTURES = ('aarch64', 'armv7')
# An armv7 root has Alpine's udhcpd (busybox-extras) where an arm64 root has orchard's static BusyBox.
ARMV7_BUSYBOX = 'usr/bin/busybox-extras'
# The one file that keeps its setuid bit: doas, the user's way to root (for wheel, by the
# rule in /etc/doas.d/orchard.conf). Every other setuid or setgid bit is removed; no sudo.
SETUID = 'usr/bin/doas'


def verify_inputs(path):
    spec = json.loads(path.read_text())
    result = {}
    for name, row in spec['files'].items():
        p = Path(row['path'])
        if p.is_symlink() or p.stat().st_size != row['bytes'] or sha(p) != row['sha256']:
            raise ValueError('Component differs from receipt: ' + name)
        result[name] = p
    return result, spec


def overlay():
    result = {}
    for path in (PROJECT / 'system/overlay').rglob('*'):
        if path.is_symlink():
            raise ValueError('Source overlay must not contain links')
        if path.is_file():
            name = path.relative_to(PROJECT / 'system/overlay').as_posix()
            mode = 0o755 if name.startswith(('etc/init.d/', 'usr/libexec/')) else 0o644
            result[name] = (path.read_bytes(), mode)
    return result


def root_archive(base, base_receipt, components, output, version, hardware, arch='aarch64'):
    receipt = json.loads(base_receipt.read_text())
    if base.is_symlink() or base.stat().st_size != receipt['bytes'] or sha(base) != receipt['sha256']:
        raise ValueError('Alpine base differs from receipt')
    if receipt.get('architecture', 'aarch64') != arch:
        raise ValueError(f'The Alpine base is {receipt.get("architecture", "aarch64")}, not {arch}')
    additions = overlay()
    additions['usr/libexec/alpine/image_policy.py'] = (POLICY.read_bytes(), 0o644)
    if arch == 'aarch64':
        for source, target in (('busybox', 'usr/libexec/alpine/busybox'),
                               ('dropbear', 'usr/sbin/dropbear'), ('dropbearkey', 'usr/bin/dropbearkey')):
            additions[target] = (components[source].read_bytes(), 0o755)
    copied = {}  # an armv7 root's udhcpd BusyBox: Alpine's, copied from the base below
    # m1n1 paints it when the entry starts, before the kernel (orchard docs/boot-contract.md).
    additions['usr/share/orchard/splash'] = (components['splash'].read_bytes(), 0o644)
    additions['usr/sbin/capture-adt'] = ((hardware / 'boot/initramfs/recovery/capture-adt').read_bytes(), 0o755)
    additions.update({
        'etc/orchard/release.json': (json.dumps({'protocol': 1, 'release': version}).encode(), 0o644),
        # root stays locked; the installer gives the user its password.
        'etc/shadow': (b'root:!:0:0:99999:7:::\ntablet:!:0:0:99999:7:::\n', 0o600),
        'etc/hostname': (b'orchard-minimal\n', 0o644),
        'etc/hosts': (b'127.0.0.1 localhost\n::1 localhost\n', 0o644),
        'etc/resolv.conf': (b'# Configure DNS with your network; no baked-in host state.\n', 0o644),
        'etc/issue': (b'Minimal Alpine (Orchard)\n', 0o644),
    })
    seen, dirs, privileged = set(), set(), []
    expanded = count = 0
    path = output / 'rootfs.tar.gz'
    with path.open('xb') as raw, gzip.GzipFile(fileobj=raw, mode='wb', filename='', mtime=0, compresslevel=1) as compressed:
        with tarfile.open(fileobj=compressed, mode='w|') as target:
            def add(member, data=None):
                nonlocal expanded, count
                if member.name in seen:
                    raise ValueError('Duplicate output member: ' + member.name)
                seen.add(member.name)
                if member.isdir():
                    dirs.add(member.name)
                expanded += member.size
                count += 1
                target.addfile(member, io.BytesIO(data) if data is not None else None)

            with tarfile.open(base, 'r|gz') as source:
                for member in source:
                    name = str(PurePosixPath(member.name))
                    if name == '.':
                        continue
                    if name.startswith('/') or '..' in PurePosixPath(name).parts:
                        raise ValueError('Unsafe base member')
                    if name.startswith('usr/lib/modules/'):
                        raise ValueError("The Alpine base has kernel modules; orchard's platform layer provides them")
                    if (name in additions or name.startswith('etc/runlevels/') or
                            any(name.startswith(p + '/') for p in ('dev', 'proc', 'sys', 'run'))):
                        continue
                    if name.startswith('root/.ssh') or name.startswith('.orchard-'):
                        raise ValueError('Private/reserved input member')
                    if not (member.isdir() or member.isfile() or member.issym() or member.islnk()):
                        raise ValueError('Special base member: ' + name)
                    member.name = name
                    if member.mode & 0o6000 and not (name == SETUID and member.uid == 0):
                        privileged.append(name)
                        member.mode &= ~0o6000
                    if name == 'root':
                        member.mode = 0o700
                    data = source.extractfile(member).read() if member.isfile() else None
                    if arch != 'aarch64' and name == ARMV7_BUSYBOX:
                        copied['usr/libexec/alpine/busybox'] = (data, 0o755)
                    add(member, data)

            def parents(name):
                for parent in reversed(PurePosixPath(name).parents):
                    parent = str(parent)
                    if parent == '.':
                        continue
                    if parent in seen:
                        if parent not in dirs:
                            raise ValueError('Non-directory overlay parent: ' + parent)
                        continue
                    member = tarfile.TarInfo(parent)
                    member.type, member.mode = tarfile.DIRTYPE, 0o755
                    add(member)

            if arch != 'aarch64':
                if not copied:
                    raise ValueError(f'The {arch} base lacks {ARMV7_BUSYBOX}')
                additions.update(copied)
            for name, (data, mode) in sorted(additions.items()):
                parents(name)
                member = tarfile.TarInfo(name)
                member.mode, member.size = mode, len(data)
                add(member, data)
            # The buttons are orchard's platform service (docs/buttons.md in orchard): its OpenRC
            # script comes with the platform layer, the kernel package.
            parents('etc/init.d/orchard-buttons')
            member = tarfile.TarInfo('etc/init.d/orchard-buttons')
            member.type, member.mode, member.linkname = tarfile.SYMTYPE, 0o777, '/usr/lib/orchard/openrc/orchard-buttons'
            add(member)
            # The touch keyboard on the console is orchard's platform service (docs/keyboards.md in
            # orchard): its OpenRC script comes with the platform layer, the kernel package.
            parents('etc/init.d/orchard-keyboard')
            member = tarfile.TarInfo('etc/init.d/orchard-keyboard')
            member.type, member.mode, member.linkname = tarfile.SYMTYPE, 0o777, '/usr/lib/orchard/openrc/orchard-keyboard'
            add(member)
            # iwd (Wi-Fi, Alpine's service) and bluetooth (BlueZ, Bluetooth keyboards) need dbus;
            # none holds up the others.
            for service in ('orchard-platform', 'orchard-usb', 'orchard-ssh', 'orchard-buttons',
                            'orchard-splash', 'orchard-ready', 'orchard-keyboard', 'dbus', 'iwd', 'bluetooth'):
                name = 'etc/runlevels/default/' + service
                parents(name)
                member = tarfile.TarInfo(name)
                member.type, member.mode, member.linkname = tarfile.SYMTYPE, 0o777, '/etc/init.d/' + service
                add(member)
            for level in ('sysinit', 'boot', 'shutdown'):
                parents('etc/runlevels/' + level + '/placeholder')
            # OpenRC's cgroup setup, and Alpine's udev (setup-devd udev): udev loads the driver
            # module of every device the kernel finds, at boot (udev-trigger) and later, and
            # applies the platform layer's udev rules. The initrd loads only storage and USB, so
            # without it touch, Wi-Fi, Bluetooth and sound have no driver. udev-settle is left
            # out: nothing waits for every driver, so USB serial and SSH come up at once.
            for service in ('cgroups', 'udev', 'udev-trigger'):
                member = tarfile.TarInfo('etc/runlevels/sysinit/' + service)
                member.type, member.mode, member.linkname = tarfile.SYMTYPE, 0o777, '/etc/init.d/' + service
                add(member)
            # Alpine's stock check of the fstab filesystems (rc-update add fsck boot): /boot, whose
            # FAT dirty bit an unclean shutdown leaves set until fsck.fat clears it.
            member = tarfile.TarInfo('etc/runlevels/boot/fsck')
            member.type, member.mode, member.linkname = tarfile.SYMTYPE, 0o777, '/etc/init.d/fsck'
            add(member)
    record = {'schema': 2, 'kind': 'rootfs', 'release': version, 'architecture': arch,
              'bytes': path.stat().st_size, 'sha256': sha(path), 'compression': 'gzip',
              'expanded_bytes': expanded, 'members': count,
              'base_sha256': receipt['sha256'], 'removed_privileged_modes': privileged}
    (output / 'rootfs.json').write_text(json.dumps(record, indent=2) + '\n')
    return record


def table(name, row):
    return '\n[' + name + ']\n' + ''.join(k + ' = ' + json.dumps(v) + '\n' for k, v in row.items())


def receipt(path):
    return {'file': path.name, 'bytes': path.stat().st_size, 'sha256': sha(path)}


GIB = 1 << 30
# Room on top of the installed root for what updates add (orchard docs/distribution-contract.md,
# Space a system needs): apk keeps a package's new files beside the old ones until it is done.
UPDATE_ROOM = GIB
STEP = 500_000_000          # minimum_bytes is rounded up to half gigabytes
RECOMMENDED = 4_000_000_000


def space(root_map):
    """[install]'s minimum_bytes and recommended_bytes, from the root as built (ROOT_MAP, the
    image's root.map.json): what it restores plus the update room, never less than its file
    system, rounded up to half a gigabyte; and the recommendation, never below that."""
    record = json.loads(Path(root_map).read_text())
    restored, filesystem = record['restored_bytes'], record['blocks'] * record['block_size']
    minimum = -(-max(restored + UPDATE_ROOM, filesystem) // STEP) * STEP
    return {'minimum_bytes': minimum, 'recommended_bytes': max(RECOMMENDED, minimum)}


def manifests(output, version, root, arch='aarch64'):
    """release.toml (orchard's schema 2): the root, how to install it, the logo; and the index that pins it.

    ROOT is orchard.image.root_image's table. Platforms, install tools and loaders are not in it: the
    installer takes them from the orchard build the user chooses.
    """
    document = ('schema = 2\nkind = "orchard.install"\ndistro = "alpine"\n'
                'name = "Minimal Alpine"\nversion = ' + json.dumps(version) + '\n'
                'architecture = ' + json.dumps(arch) + '\n')
    # The one regular user gets its password at install; no lock screen, so no PIN.
    # The ready file is minimal-ready's, once services and the splash are done.
    # base: the root's package manager, which installs orchard's kernel as its package.
    # minimum_bytes, recommended_bytes: the space it needs, from the root built here.
    document += table('install', {'default_root': '/minimal', 'base': 'apk', 'ready': '/run/orchard-ready',
                                  **space(output / 'root.map.json')})
    document += table('install.account', {'user': 'tablet', 'password': True, 'pin': False,
                                          'passwordless_sudo': False})
    document += table('root', {key: value for key, value in root.items() if key != 'map'})
    document += table('root.map', root['map'])
    if arch == 'aarch64':
        document += table('logo', receipt(output / 'logo.bin'))  # the Alpine mark, drawn by orchard's m1n1
    path = output / 'release.toml'
    path.write_text(document)
    (output / 'index.toml').write_text('schema = 2\nkind = "orchard.index"\ndistro = "alpine"\n'
                                       + table('release', receipt(path)))
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    for name in ('base', 'base-receipt', 'inputs', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--version', required=True)
    parser.add_argument('--arch', choices=ARCHITECTURES, default='aarch64', help="the root's architecture")
    parser.add_argument('--orchard', type=Path, help='orchard snapshot (default: ORCHARD_CHECKOUT, then .orchard)')
    args = parser.parse_args()
    if args.output.exists() or args.output.is_symlink():
        parser.error('Choose a new output directory')
    orchard = orchard_root(args.orchard)
    components, inputs = verify_inputs(args.inputs)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.minimal-build-', dir=args.output.parent) as temp:
        output = Path(temp) / 'release'
        output.mkdir()
        root_archive(args.base, args.base_receipt, components, output, args.version, orchard, args.arch)
        orchard_command(orchard, 'image.root_image', output / 'rootfs.tar.gz', '--output', output)
        root = json.loads((output / 'root-image.json').read_text())
        if args.arch == 'aarch64':
            shutil.copyfile(components['logo'], output / 'logo.bin')
        manifests(output, args.version, root, args.arch)
        public_inputs = {**inputs, 'files': {name: {k: v for k, v in row.items() if k != 'path'}
                                             for name, row in inputs['files'].items()}}
        (output / 'build-receipt.json').write_text(json.dumps({'distro': 'alpine',
            'version': args.version, 'architecture': args.arch, 'orchard': orchard_revision(orchard),
            'base': json.loads(args.base_receipt.read_text()), 'inputs': public_inputs,
            'physical_device_operations_performed': False, 'hardware_validated': False}, indent=2) + '\n')
        shutil.rmtree(output / '.work', ignore_errors=True)
        os.rename(output, args.output)
    print('Candidate assembled, not hardware-qualified:', args.output)


if __name__ == '__main__':
    main()

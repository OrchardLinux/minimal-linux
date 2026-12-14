"""Alpine/OpenRC policy. No desktop or systemd dependencies."""
import json
import os
from pathlib import Path
import stat
import subprocess

SSH_EXECUTABLE = '/usr/sbin/dropbear'


INIT = '/sbin/init'
RECORD = Path('/run/alpine-ready.json')
BOOT_ID = Path('/proc/sys/kernel/random/boot_id')
PROC = Path('/proc')
CONFIG = Path('/etc/orchard/release.json')
STARTED = Path('/run/openrc/started')
SERVICES = ('orchard-platform', 'orchard-ssh', 'orchard-usb', 'orchard-buttons')
# Power, Home and the volume keys: orchard's platform button service, which the
# platform layer (the kernel package) brings with its OpenRC script.
BUTTONS = '/usr/lib/orchard/orchard-buttons'
BUTTONS_SCRIPT = '/usr/lib/orchard/openrc/orchard-buttons'


def process(pid, executable):
    path = PROC / str(int(pid))
    return path.stat().st_uid == 0 and str((path / 'exe').readlink()) == executable


def ready():
    try:
        info = RECORD.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            return False
        record = json.loads(RECORD.read_text())
        return (record['boot_id'] == BOOT_ID.read_text().strip() and
                record['release'] == json.loads(CONFIG.read_text())['release'] and
                all((STARTED / name).exists() for name in SERVICES) and
                process(1, '/usr/bin/busybox') and
                process(record['ssh_pid'], SSH_EXECUTABLE) and
                process(record['usb_pid'], '/usr/libexec/alpine/busybox') and
                process(record['buttons_pid'], BUTTONS))
    except (OSError, ValueError, KeyError, TypeError):
        return False


def validate_handoff(root):
    # /lib aliases /usr/lib using Alpine's officially supported merge-usr.
    if (root / 'lib').readlink().as_posix() != 'usr/lib':
        raise ValueError('Alpine image must use the supported merged-/usr layout')
    if (root / 'usr/sbin/init').readlink().as_posix() != '/bin/busybox':
        raise ValueError('Alpine PID 1 must be BusyBox init')
    for name in ('usr/bin/busybox', 'usr/bin/python3', 'usr/sbin/openrc',
                 'usr/sbin/openrc-run', 'usr/sbin/dropbear',
                 'usr/libexec/minimal-check-platform',
                 'usr/libexec/minimal-ready', 'usr/libexec/minimal-clear-splash',
                 'usr/libexec/minimal-console',
                 'usr/bin/bash',
                 'usr/libexec/alpine/busybox'):
        if not os.access(root / name, os.X_OK):
            raise ValueError('Missing Alpine handoff executable: ' + name)
    for name in (*SERVICES, 'orchard-splash', 'orchard-ready'):
        if name == 'orchard-buttons':
            # The layer's script, which the root links to; the layer comes with the kernel.
            if os.readlink(root / 'etc/init.d' / name) != BUTTONS_SCRIPT:
                raise ValueError('orchard-buttons must be the platform layer\'s OpenRC script')
        elif not os.access(root / 'etc/init.d' / name, os.X_OK):
            raise ValueError('Missing OpenRC service: ' + name)
    if (root / 'usr/lib/systemd/systemd').exists():
        raise ValueError('Minimal Alpine must not contain systemd')


def validate_root(root, release):
    validate_handoff(root)
    if json.loads((root / 'etc/orchard/release.json').read_text())['release'] != release['release']:
        raise ValueError('Root/recovery release mismatch')
    if not (root / 'etc/alpine-release').is_file():
        raise ValueError('Missing Alpine release identity')


def verify_privileges(root):
    """No setuid/setgid files and no sudo, but doas: root's setuid doas, the user's way to root."""
    for path in root.rglob('*'):
        info = path.lstat()
        if path == root / 'usr/bin/doas' and stat.S_ISREG(info.st_mode) and info.st_uid == 0 and \
                info.st_mode & 0o7777 == 0o4755:
            continue
        if not stat.S_ISLNK(info.st_mode) and info.st_mode & 0o6000:
            raise ValueError('Unexpected privileged mode in minimal image: ' + str(path))


def verify_session_access(root):
    # Root is locked; the tablet user signs in (console password, SSH keys).
    for name in ('root', 'etc/shadow'):
        path = root / name
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o077:
            raise ValueError('Private Alpine session path is not private: ' + name)
    shadow = (root / 'etc/shadow').read_text().splitlines()
    if not any(row.startswith(('root:!:', 'root:*:')) for row in shadow):
        raise ValueError('Root password must be locked')
    if (root / 'root/.ssh').exists() or (root / 'home/tablet/.ssh').exists() or (root / 'etc/dropbear').exists():
        raise ValueError('Public root must not contain credentials or host keys')


def diagnostics():
    logs = {}
    for name in ('alpine-ready.json', 'orchard-platform.log', 'orchard-splash.log'):
        path = Path('/run') / name
        try:
            if path.is_file() and not path.is_symlink():
                logs[name] = path.read_bytes()[-12000:].decode(errors='replace')
        except OSError:
            pass
    return logs

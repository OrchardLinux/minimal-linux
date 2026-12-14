#!/usr/bin/env python3
"""orchard build's entry (orchard.toml [release]): a system's base (and artwork), then its release.

orchard runs it as `tools/build.py --version VERSION --output DIRECTORY
[--platform NAME ... | --platform all] [--arch aarch64|armv7] [--system alpine|debian]` in this
checkout. The system is Minimal Alpine unless --system or MINIMAL_SYSTEM in the environment names another
(`MINIMAL_SYSTEM=debian orchard build`): Minimal Debian, Debian 13 built by mmdebstrap (build_debian.py),
aarch64 only for now. A release is only
its root, of one architecture: the selected platforms' (apple-armv7: armv7), else --arch, else
aarch64; the platforms choose nothing else. The installer takes the kernel, boards, loaders and
install tools from the orchard build the user chooses. The artwork and base land in
out/components/NAME/KEY/, keyed by the files they are made from, so a build redoes only what changed.
The one orchard part the root takes, orchard's static arm64 tools (BusyBox for udhcpd, Dropbear), comes
finished as --inputs FILE, the document orchard's orchard.inputs writes: orchard build gets the parts
orchard.toml declares and hands them over (out/releases/VERSION.inputs.json), and this script never
runs the orchard command. The release itself is always assembled anew.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
import snapshot  # noqa: E402  orchard's snapshot and commands; none of its Python
# What each component is made from, relative to this checkout.
INPUTS = {
    'base': ['build_base.py', 'system/Containerfile', 'system/install-base'],
    'base-armv7': ['build_base.py', 'system/armv7/Containerfile', 'system/armv7/install-base'],
    'base-debian': ['build_base.py', 'system/debian/Containerfile', 'system/debian/install-base'],
    'artwork': ['boot/build-artwork.py', 'boot/generate-logo.py', 'boot/splash.py', 'boot/artwork'],
}

# The systems this repository builds.
SYSTEMS = ('alpine', 'debian')


def python(*argv):
    print('+', sys.executable, ' '.join(map(str, argv)), flush=True)
    subprocess.run([sys.executable, *map(str, argv)], cwd=PROJECT, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--version', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--platform', action='append', default=[],
                        help="the platforms (repeat), or all; orchard passes the selection; they choose only the "
                        "root's architecture")
    parser.add_argument('--arch', choices=sorted(set(snapshot.ARCHITECTURES.values())),
                        help="the root's architecture (default: the selected platforms', else aarch64)")
    parser.add_argument('--system', choices=SYSTEMS, default=os.environ.get('MINIMAL_SYSTEM') or 'alpine',
                        help='the system to build (default: MINIMAL_SYSTEM from the environment, else alpine)')
    parser.add_argument('--orchard', type=Path, help='orchard snapshot (default: ORCHARD_CHECKOUT, then .orchard)')
    parser.add_argument('--inputs', type=Path, help="orchard's parts, as orchard.inputs writes them (orchard build "
                        'hands them over)')
    args = parser.parse_args()
    if args.system not in SYSTEMS:
        parser.error(f'unknown system {args.system}; this repository builds {", ".join(SYSTEMS)}')
    orchard = snapshot.root(args.orchard)
    if args.inputs is None or not args.inputs.is_file():
        parser.error("Give orchard's static tools as --inputs FILE: orchard build hands them over; by hand, write "
                     "it with PYTHONPATH=ORCHARD/src python3 -m orchard.inputs, from parts orchard's producers made "
                     '(orchard docs/distribution-contract.md)')
    if 'all' in args.platform and len(args.platform) > 1:
        parser.error('--platform all builds every platform and combines with no other')
    known = snapshot.platforms(orchard)
    named = [name for name in args.platform if name != 'all']
    unknown = sorted(set(named) - set(known))
    if unknown:
        parser.error(f'unknown platform {", ".join(unknown)}; orchard describes {", ".join(known)}')
    architectures = {known[name] for name in named} | ({args.arch} if args.arch else set())
    if len(architectures) > 1:
        parser.error('one release has one root: choose platforms of one architecture')
    arch = architectures.pop() if architectures else 'aarch64'
    # The handed parts are of this root's architecture.
    resolved = args.inputs.resolve()
    document = json.loads(resolved.read_text())
    if (document.get('architecture') == 'arm') != (arch == 'armv7'):
        parser.error(f'{resolved} holds the parts of another root architecture than {arch}')

    if args.system == 'debian':
        if arch != 'aarch64':
            # armhf needs its packages' scripts run on ARMv7 (emulation or an AArch32-capable
            # builder); Minimal Alpine's armv7 trick of running none of them does not carry over.
            parser.error(f'Minimal Debian is built for aarch64 only so far, not {arch}')
        base = snapshot.component('base-debian', INPUTS['base-debian'],
                                  lambda path, work: python('build_base.py', '--system', 'debian', '--output', path),
                                  artifact='base.tar.gz')
        python('build_debian.py', '--arch', arch, '--base', base, '--base-receipt', base.with_name(base.name + '.json'),
               '--orchard', orchard, '--version', args.version, '--output', args.output)
        python('audit.py', args.output, '--orchard', orchard)
        return
    if arch == 'aarch64':
        base = snapshot.component('base', INPUTS['base'],
                                  lambda path, work: python('build_base.py', '--output', path), artifact='base.tar.gz')
    else:
        base = snapshot.component(f'base-{arch}', INPUTS[f'base-{arch}'],
                                  lambda path, work: python('build_base.py', '--arch', arch, '--output', path),
                                  artifact='base.tar.gz')
    artwork = snapshot.component('artwork', INPUTS['artwork'],
                                 lambda path, work: python('boot/build-artwork.py', '--output', path),
                                 artifact='artwork')
    (PROJECT / 'out').mkdir(exist_ok=True)
    # What orchard supplies finished, handed over: its static arm64 tools.
    with tempfile.TemporaryDirectory(prefix='.inputs-', dir=PROJECT / 'out') as temporary:
        inputs = Path(temporary) / 'public'
        pinned = ['--splash', artwork / 'splash', '--logo', artwork / 'logo.bin']
        if arch == 'aarch64':
            # An armv7 root has Alpine's packages of them.
            tools = {name: Path(path) for name, path in document['shared']['tools'].items()}
            pinned += ['--busybox', tools['busybox'], '--dropbear', tools['dropbear'],
                       '--dropbearkey', tools['dropbearkey']]
        python('pin_components.py', *pinned, '--output', inputs)
        python('build.py', '--arch', arch, '--base', base, '--base-receipt', base.with_name(base.name + '.json'),
               '--inputs', inputs / 'inputs.json', '--orchard', orchard,
               '--version', args.version, '--output', args.output)
    python('audit.py', args.output, '--orchard', orchard)


if __name__ == '__main__':
    main()

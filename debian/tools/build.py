#!/usr/bin/env python3
"""orchard build's entry (orchard.toml [release]): Debian's base, then its release.

orchard runs it as `tools/build.py --version VERSION --output DIRECTORY --inputs FILE
[--platform NAME ... | --platform all] [--arch aarch64]` in this directory. A release is only its
root: Debian 13 "trixie" for arm64, built by mmdebstrap (build_base.py), with this directory's
additions (build.py). The platforms choose only the root's architecture, and Debian is built for
aarch64 only so far. The installer takes the kernel, boards, loaders and install tools from the
orchard build the user chooses, and installs the kernel as the root's .deb. The base lands in
out/components/base/KEY/, keyed by the files it is made from, so a build redoes it only when they
change. The release takes none of orchard's parts (orchard.toml inputs = []); orchard build still
hands over its inputs document (--inputs FILE), which says the architecture. This script never runs
the orchard command. The release itself is always assembled anew.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
import snapshot  # noqa: E402  orchard's snapshot and commands; none of its Python
# What each component is made from, relative to this directory.
INPUTS = {
    'base': ['build_base.py', 'base/Containerfile', 'base/install-base'],
}
# The root architectures Debian is built for so far: armhf needs its packages' scripts run on
# ARMv7 (emulation or an AArch32-capable builder).
ARCHITECTURES = ('aarch64',)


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
    parser.add_argument('--orchard', type=Path, help='orchard snapshot (default: ORCHARD_CHECKOUT, then .orchard)')
    parser.add_argument('--inputs', type=Path, help="orchard's inputs document, as orchard.inputs writes it "
                        '(orchard build hands it over)')
    args = parser.parse_args()
    orchard = snapshot.root(args.orchard)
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
    if arch not in ARCHITECTURES:
        parser.error(f'Debian is built for {", ".join(ARCHITECTURES)} only so far, not {arch}')
    if args.inputs is not None and args.inputs.is_file():
        document = json.loads(args.inputs.read_text())
        if document.get('architecture') == 'arm':
            parser.error(f'{args.inputs} is for another root architecture than {arch}')
    base = snapshot.component('base', INPUTS['base'],
                              lambda path, work: python('build_base.py', '--arch', arch, '--output', path),
                              artifact='base.tar.gz')
    python('build.py', '--arch', arch, '--base', base, '--base-receipt', base.with_name(base.name + '.json'),
           '--orchard', orchard, '--version', args.version, '--output', args.output)
    python('audit.py', args.output, '--orchard', orchard)


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
"""orchard build's entry (orchard.toml [release]): the loader and Alpine base, then the release.

orchard runs it as `tools/build.py --version VERSION --output DIRECTORY
[--platform NAME ... | --platform all] [--arch aarch64|armv7]` in this checkout. A release has one
root, of one architecture: the selected platforms' (apple-armv7: armv7), else --arch, else aarch64. The loader and base land in out/components/NAME/KEY/, keyed
by the files they are made from, so a build redoes only what changed.
orchard's parts (m1n1, Pongo, the static tools, every platform's kernel) come finished as
--inputs FILE, the document orchard's orchard.inputs writes: orchard build gets the parts orchard.toml
declares and hands them over (out/releases/VERSION.inputs.json, which also says how each was got), and
this script never runs the orchard command. The Alpine artwork is data for orchard's m1n1. The release
itself is always assembled anew.
"""
import argparse
import json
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
    'artwork': ['boot/build-artwork.py', 'boot/generate-logo.py', 'boot/splash.py', 'boot/artwork'],
}


def python(*argv):
    print('+', sys.executable, ' '.join(map(str, argv)), flush=True)
    subprocess.run([sys.executable, *map(str, argv)], cwd=PROJECT, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--version', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--platform', action='append', default=[],
                        help='build this platform (repeat), or all; orchard passes the selection')
    parser.add_argument('--arch', choices=sorted(set(snapshot.ARCHITECTURES.values())),
                        help="the root's architecture (default: the selected platforms', else aarch64)")
    parser.add_argument('--orchard', type=Path, help='orchard snapshot (default: ORCHARD_CHECKOUT, then .orchard)')
    parser.add_argument('--inputs', type=Path, help="orchard's parts, as orchard.inputs writes them (orchard build "
                        'hands them over)')
    args = parser.parse_args()
    orchard = snapshot.root(args.orchard)
    if args.inputs is None or not args.inputs.is_file():
        parser.error("Give orchard's parts as --inputs FILE: orchard build hands them over; by hand, write it with "
                     "PYTHONPATH=ORCHARD/src python3 -m orchard.inputs, from parts orchard's producers made "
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
    if not named and arch != 'aarch64':
        named = sorted(name for name, value in known.items() if value == arch)
    # The handed parts cover the platforms named (every arm64 one when none is), of this architecture.
    resolved = args.inputs.resolve()
    document = json.loads(resolved.read_text())
    if (document.get('architecture') == 'arm') != (arch == 'armv7'):
        parser.error(f'{resolved} holds the parts of another root architecture than {arch}')
    missing = sorted(set(named) - set(document.get('platforms', {})))
    if missing:
        parser.error(f'{resolved} has no parts for {", ".join(missing)}')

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
    # What orchard supplies finished, handed over: kernels, boards, m1n1, Pongo, tools.
    with tempfile.TemporaryDirectory(prefix='.inputs-', dir=PROJECT / 'out') as temporary:
        inputs = Path(temporary) / 'public'
        pinned = ['--splash', artwork / 'splash', '--logo', artwork / 'logo.bin']
        shared = document['shared']
        if arch == 'aarch64':
            # orchard's static arm64 tools; an armv7 root has Alpine's packages of them.
            tools = {name: Path(path) for name, path in shared['tools'].items()}
            pinned += ['--loader', shared['m1n1'], '--pongo', shared['pongo'],
                       '--busybox', tools['busybox'], '--dropbear', tools['dropbear'],
                       '--dropbearkey', tools['dropbearkey'], '--wpa-supplicant', tools['wpa_supplicant'],
                       '--wpa-cli', tools['wpa_cli'], '--iw', tools['iw']]
        python('pin_components.py', *pinned, '--output', inputs)
        python('build.py', '--arch', arch, '--base', base, '--base-receipt', base.with_name(base.name + '.json'),
               '--inputs', inputs / 'inputs.json', '--orchard-inputs', resolved, '--orchard', orchard,
               '--version', args.version, '--output', args.output)
    python('audit.py', args.output, '--orchard', orchard)
    # install.sh: tools' one distribution script (terminal: no installer window
    # here), stamped by tools' stamp.py from its latest release; it installs
    # orchard, then the index beside it.
    with tempfile.TemporaryDirectory(prefix='minimal-stamp-') as stamp:
        tools = 'https://github.com/OrchardLinux/tools/releases/latest/download'
        for name in ('stamp.py', 'install-template.sh'):
            subprocess.run(['curl', '-fsSL', '--retry', '3', '--max-time', '60', '-o', str(Path(stamp) / name),
                            f'{tools}/{name}'], check=True)
        subprocess.run([sys.executable, '-I', str(Path(stamp) / 'stamp.py'), '--script-only', '--out', str(args.output),
                        '--name', 'Minimal Linux', '--release', '', '--index', 'index.toml', '--url', 'install.sh'],
                       check=True)


if __name__ == '__main__':
    main()

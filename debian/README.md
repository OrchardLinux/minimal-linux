# Debian

Debian 13 "trixie" for Apple devices, built on
[orchard](https://github.com/OrchardLinux/orchard): Debian's own packages from
Debian's own mirrors, built with mmdebstrap (merged `/usr`, systemd), no fork. This
is its Base edition: a headless system, only its root, with just what Orchard needs
added (boot and USB services, SSH's settings, Orchard's apt repository).

The installer takes everything else (kernel, device trees, modules, install tools,
loaders) from the build of orchard you choose, and installs orchard's kernel as the
Debian package `linux-orchard-PLATFORM` with `dpkg -i` (release.toml `base = "dpkg"`);
the root lists Orchard's apt repository in `/etc/apt/sources.list.d/orchard.sources`,
so `apt` keeps the kernel updated. Every boot brings up a login on the USB serial
console (`serial-getty@ttyGS0`), Debian's OpenSSH (keys only) and the USB network
(systemd-networkd: 172.16.42.1, DHCP hands out .2). The one user is `tablet`, in the
`sudo` group; the installer sets its password. It installs to `/debian` by default.
64-bit devices only so far.

This directory holds all of it; nothing outside it is needed to build it.

| Path | What it is |
| --- | --- |
| `orchard.toml` | makes this directory an orchard distribution: its name (`debian`, the distro its releases record) and its build entry; it takes none of orchard's parts |
| `tools/build.py` | the entry `orchard build` runs: the base when its files changed, then the release and its audit |
| `base/` | the base: `Containerfile` (the digest-pinned Debian image) and `install-base` (the mmdebstrap recipe run in it) |
| `build_base.py` | builds the base, in a privileged Podman container locally or natively in CI |
| `overlay/` | the files the system adds to Debian: systemd units for the hardware check, splash clear and readiness, sshd's keys-only settings, the USB network |
| `keys/` | the public key of Orchard's apt repository |
| `build.py` | assembles the release: the root, its block image, `release.toml` and the index |
| `audit.py` | checks the release it built |
| `snapshot.py` | finds the orchard snapshot and runs its producers as commands |
| `ci/dependencies` | CI's orchard: its producers |
| `tests/` | the tests, run against orchard `main` |

## Build

With orchard's launcher on your PATH (see its
[README](https://github.com/OrchardLinux/orchard#develop)), in this directory:

```sh
orchard build        # the base if it changed, then a release in out/releases/dev-DATE-TIME
orchard install      # install the last build
orchard python -m unittest discover -s tests
```

The base needs a native ARM64 Podman environment that can run a privileged
container. `orchard build --explain` prints what a build ran. Building in a
container does not qualify a release on hardware.

## How it is made, step by step

The build imports none of orchard's Python: it runs orchard's producers as commands
from an orchard snapshot (orchard's
[distribution contract](https://github.com/OrchardLinux/orchard/blob/main/docs/distribution-contract.md)).
`orchard build` passes its own; by hand, take an orchard checkout or a release's
`orchard-source.tar.gz` unpacked as `ORCHARD`. This is what `tools/build.py` runs:

```sh
export ORCHARD=/path/to/orchard PYTHONPATH=/path/to/orchard/src
python3 build_base.py --output out/base/base.tar.gz
python3 build.py --base out/base/base.tar.gz --base-receipt out/base/base.tar.gz.json \
  --orchard "$ORCHARD" --version YOUR_NEW_VERSION --output out/releases/YOUR_NEW_VERSION
python3 audit.py out/releases/YOUR_NEW_VERSION --orchard "$ORCHARD"
python3 -m orchard.manifests --verify-local out/releases/YOUR_NEW_VERSION/index.toml
```

1. **Base.** `build_base.py` runs `base/install-base` in the digest-pinned Debian
   image of `base/Containerfile` (locally a privileged Podman container, in CI natively
   as root in a chroot): it installs mmdebstrap and builds Debian 13 "trixie" for arm64
   from Debian's signed mirrors into `/debroot`, with no kernel, initramfs or firmware,
   the user `tablet`, no SSH host keys and an empty machine ID. mmdebstrap mounts only a
   fresh `/proc` in that root, never a bind of the outside one. The base records
   package versions in `/etc/debian-packages.lock`.
2. **Release.** `build.py` adds `overlay/` and Orchard's apt source and key to the
   base in one gzip root, makes it the block image the installer writes
   (`orchard.image.root_image`), and writes `release.toml` (`base = "dpkg"`,
   `default_root = "/debian"`, the account, no logo) and the index that pins it. The
   root carries the apt repository's key, `keys/orchardlinux-packages.gpg`
   (OrchardLinux/packages `keys/`, fingerprint `D0B2F26BF9B185A82440FF51EA8237D68F89C064`),
   which the kernel package installs as well.
3. **Audit.** `audit.py` reads the root it built without extracting links on the
   host and checks what every boot and the install need: systemd, the USB serial
   console, SSH and the USB network, Orchard's apt source and key, the one user in
   `sudo`, no kernel, no private state. The kernel `.deb` has no Depends: its postinst
   runs orchard's `boot-entries`, and the audit checks the root has every command that
   script calls.

armhf is a next step: unlike Alpine's armv7 root, Debian's packages need their
scripts run, so it needs an ARMv7-capable builder or emulation.

## Releases (GitHub Actions)

`.github/workflows/tests.yml` runs `tests/` on pull requests and `main`.
`.github/workflows/debian.yml` builds a release for tags `debian-vX.Y.Z` and manual
dispatches, from this directory: the base natively on Linux ARM64 (`skopeo`/`umoci`
and a chroot, the same recipe as locally), then the release, its audit and
`orchard.image.publish`. Tags create **draft** releases titled Debian X.Y.Z, never
marked as the repository's latest release (that is Minimal Alpine's). Public builds
attest every asset and keep `debian-build.sigstore.jsonl` beside them.

## License

See [LICENSE](../LICENSE) and [NOTICE](../NOTICE). Debian is a registered trademark of
Software in the Public Interest, Inc.; no endorsement is implied.

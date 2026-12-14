# Build

## GitHub Actions

`.github/workflows/build.yml` runs unit tests on pull requests and `main`. Version tags (`v*`) and manual dispatches build the image: macOS renders the boot artwork, and Linux ARM64 extracts the digest-pinned Alpine OCI base with `skopeo`/`umoci` and runs `system/install-base` in a native chroot. This is the same install recipe used by the local Containerfile, without Podman or a container daemon. A second base job on the same runner builds the armv7 base (`build_base.py --arch armv7`, see [32-bit](#32-bit-armv7)), and assembly builds the armv7 root as a release of its own; `orchard.image.publish` then publishes both roots as one release, whose `index.toml` pins the aarch64 manifest as `[release]` and the armv7 one as `[releases.armv7]` (`release-armv7.toml`, `root-armv7.blocks.zst`, `rootfs-armv7.json`, `build-receipt-armv7.json`, `base-armv7.tar.gz`). The installer picks the root of the attached board's architecture.

A release is only its roots: no platform layers, install tools, board data, Pongo, m1n1 or Cascadia loaders. The installer takes those from the orchard build the user chooses, and installs the kernel as the root's apk package (`linux-orchard-PLATFORM`, from OrchardLinux/packages, which both roots list in `/etc/apk/repositories`). The build uses one orchard build (`hardware_tag` in a manual dispatch, else the newest dev build) for its producers and the static arm64 tools the arm64 root carries: `ci/dependencies` checks out that orchard (tests: `main`, or `ORCHARD_REF`) and verifies and unpacks its `tool-components.tar.gz`. The build receipt records the exact orchard commit.

Assembly runs the same producers, auditor and CLI resolution as below, then rewrites artifact references to immutable release URLs. Version tags create **draft** releases; manual runs only upload seven-day workflow artifacts. Assets include the base, root/build receipts, source archives and checksums for subsequent shared-launcher builds. Follow the [release order](https://github.com/OrchardLinux/orchard/blob/main/docs/ci.md); building is not physical-device qualification.

Public tag/manual builds attest every final asset, including `SHA256SUMS`, and retain `minimal-linux-build.sigstore.jsonl` alongside workflow/draft release assets. Private or unknown-visibility builds skip signing and bundle copying. Only final assembly has signing permissions; public signing failures block release creation. The bundle is not listed in the signed checksum manifest. Verify an asset with `gh attestation verify FILE --repo OrchardLinux/distributions`; attestation is not device qualification.

## With orchard

```sh
orchard build [--version VERSION]
```

builds a release into `out/releases/VERSION` (default `dev-DATE-TIME`) through
`tools/build.py`, the entry `orchard.toml` names: the artwork and base are kept in
`out/components/NAME/KEY/`, keyed by their files, and rebuilt only when they
change; the release is assembled and audited every time. `orchard install`
installs it, with the rest from the orchard build you choose. The platforms
(`--platform`, `--device`) choose only the root's architecture. The rest of this page is what that entry runs, step by step.

### 32-bit (armv7)

A local build has one root of one architecture (a tagged release carries both, see
above). `orchard build --platform apple-armv7`
(or `tools/build.py --arch armv7`) builds the armv7 root and its own release, for
orchard's 32-bit platforms: the same packages, services and configuration as the
arm64 root, with Alpine's dropbear and udhcpd (`busybox-extras`) in place of
orchard's static arm64 tools. `system/armv7/` builds it in the same pinned arm64
Alpine image: the native `apk --arch armv7` unpacks the signed ARMv7 packages into
`/armroot` without running their scripts, and the recipe does as files what those
scripts would (applet links, accounts, `/etc/shells`), then merges `/usr` with the
arm64 `merge-usr --root`. Nothing runs ARMv7 code, so no emulation is needed. Its
manifest says `architecture = "armv7"`; the installer takes the boards' loaders
and layer from the chosen orchard build.

### Minimal Debian

`MINIMAL_SYSTEM=debian orchard build` (or `tools/build.py --system debian`) builds Minimal
Debian's release instead: `build_base.py --system debian` runs `system/debian/install-base`
in the digest-pinned Debian image of `system/debian/Containerfile` (locally a privileged
Podman container, in CI natively as root in a chroot, as the Alpine base): it installs
mmdebstrap and builds Debian 13 "trixie" for arm64 from Debian's signed mirrors into
`/debroot`, with no kernel, initramfs or firmware, the user `tablet`, no SSH host keys and
an empty machine ID. mmdebstrap mounts only a fresh `/proc` in that root, never a bind of
the outside one. `build_debian.py` adds `system/debian/overlay` (the systemd units, sshd's
keys-only configuration, the USB network), Minimal Alpine's hardware check and console
helpers unchanged, and Orchard's apt source; makes the block image with
`orchard.image.root_image`; and writes `release.toml` (`base = "dpkg"`,
`default_root = "/debian"`, the account, no logo). `audit.py` checks it. The root
carries the apt repository's key, `system/debian/keys/orchardlinux-packages.gpg` (OrchardLinux/packages
`keys/`, fingerprint `D0B2F26BF9B185A82440FF51EA8237D68F89C064`), which the kernel package installs
as well. The kernel `.deb` has no Depends: its postinst runs orchard's `boot-entries`, and the
audit checks the root has every command that script calls. CI builds the Debian base in the `base` matrix and publishes its own
release in the `debian` job (draft `debian-TAG`, never marked latest). armhf is a next step:
unlike Alpine's armv7 root, Debian's packages need their scripts run, so it needs an ARMv7
capable builder or emulation.

## Local setup

Requires uv and a native ARM64 Podman environment. Run commands from this
repository. Build tools require no device access or host firmware cache.

```sh
orchard --version
```

`orchard` comes from orchard's launcher on your PATH and runs orchard's newest
dev build (`ORCHARD_VERSION` pins one); an orchard checkout's own `bin/orchard` runs
that checkout. Run this repository's producers with `orchard python ...`, which
uses that orchard's environment. Container package
downloads remain separate from the IPSW/device-firmware cache. Full Alpine image
assembly below is owned by this repository; it is not an `orchard build` special case.

## Without orchard's tool

The build imports none of orchard's Python: it runs orchard's producers as
commands from an orchard snapshot (orchard's
[distribution contract](https://github.com/OrchardLinux/orchard/blob/main/docs/distribution-contract.md)).
`orchard build` passes its own; by hand, take an orchard checkout or a
release's `orchard-source.tar.gz` unpacked as `ORCHARD`. `snapshot.py` holds
the few lines that find it and run its commands.

```sh
export ORCHARD=/path/to/orchard PYTHONPATH=/path/to/orchard/src
python3 boot/build-artwork.py --output out/artwork
python3 build_base.py --output out/base/base.tar.gz   # --arch armv7: the 32-bit root's base
# What orchard supplies finished: its static arm64 tools (an armv7 root takes none).
python3 -m orchard.inputs --output out/orchard-inputs.json --platform apple-16k
python3 pin_components.py --splash out/artwork/splash --logo out/artwork/logo.bin \
  --busybox … --dropbear … --dropbearkey … \
  --output out/public          # the tools: the paths orchard-inputs.json names under shared.tools
python3 build.py --base out/base/base.tar.gz --base-receipt out/base/base.tar.gz.json \
  --inputs out/public/inputs.json --orchard "$ORCHARD" \
  --version YOUR_NEW_VERSION --output out/releases/YOUR_NEW_VERSION
python3 audit.py out/releases/YOUR_NEW_VERSION --orchard "$ORCHARD"
python3 -m orchard.manifests --verify-local out/releases/YOUR_NEW_VERSION/index.toml
```

`orchard.inputs` takes the dev build's tools when they were built from the
snapshot's files, and builds them otherwise; CI takes them from orchard's
`tool-components.tar.gz` as they are. `pin_components.py` records the selected
inputs' hashes; it is not a signature or trust service.

Use fresh output paths; producers refuse overwriting. The official Alpine OCI digest is pinned in `system/Containerfile`; APK repositories retain signature checking. The base records package versions in `/etc/alpine-packages.lock`. Its archive hash and all selected hardware hashes are recorded separately from the install contract. The APK mirror is not an immutable snapshot: future base rebuilds may select newer signed package revisions and must get new receipts.

The producer composes Alpine-owned policy into one public gzip root of its architecture (no kernel or modules: the installer installs orchard's kernel package and writes the boot entry), makes it the block image the installer writes (`orchard.image.root_image`), and emits `release.toml` (root, install settings, the logo on arm64, nothing of orchard's) plus the index that pins it. The root lists OrchardLinux's apk repository (`https://github.com/OrchardLinux/packages/releases/download`) after Alpine's, so the kernel package keeps updating. That repository is unsigned until its signing is done (OrchardLinux/packages `docs/signing.md`); until then apk takes its packages only with `--allow-untrusted` (`apk upgrade --allow-untrusted`), and the key comes with signing. Public build receipts omit local machine paths. No private firmware, SSH keys, ADT or machine IDs are embedded.

## Native isolated checks

```sh
orchard python -m unittest discover -s tests -q
podman import out/releases/YOUR_NEW_VERSION/rootfs.tar.gz localhost/orchard-minimal-test:YOUR_NEW_VERSION
podman run --rm --init --network none --cap-add NET_ADMIN --cap-add NET_RAW --cap-add SYS_ADMIN \
  -v "$PWD/out/releases/YOUR_NEW_VERSION:/payload:ro" -v "$PWD/tests:/test:ro" \
  localhost/orchard-minimal-test:YOUR_NEW_VERSION /usr/bin/python3 /test/native-image.py
orchard python tests/native-init.py localhost/orchard-minimal-test:YOUR_NEW_VERSION
orchard python tests/native-recovery.py out/releases/YOUR_NEW_VERSION
```

These operate only in disposable containers. No device passthrough, source overlay, external network or physical storage installation. The full init test supplies only ephemeral keys, an inherited-style `/run` tmpfs and a dummy USB NIC. Hardware verification is real and must fail on the container kernel; readiness must remain false. Read-only container cgroup warnings do not establish a physical cgroup failure. Native service tests use a reaping init, not Python as an accidental unreaping PID 1.

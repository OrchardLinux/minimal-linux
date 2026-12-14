# Minimal Alpine

A small Alpine-based Linux system for Apple devices, built on
[orchard](https://github.com/OrchardLinux/orchard): Alpine's own signed packages,
OpenRC and BusyBox, no desktop and no systemd. The Orchard app offers it as
Minimal Linux (`orchard install minimal-linux`).

A release is only the system: one root image per architecture. The installer takes everything else (kernel, device trees, modules, install tools, loaders) from the build of orchard you choose, and installs the kernel as the Alpine package `linux-orchard-PLATFORM` from [OrchardLinux's package repository](https://github.com/OrchardLinux/packages), which the root lists in `/etc/apk/repositories`; the installed system keeps getting kernel updates from there. 64-bit devices take the arm64 root, Apple's 32-bit devices (apple-armv7) an armv7 root of the same system. How well a device works is orchard's device data, which the installer shows. Boot is tethered and requires a host computer. The installer sets the password of its one user, `tablet`; the console on tty1 and the USB serial console take it.

This directory holds all of it; nothing outside it is needed to build it.

| Path | What it is |
| --- | --- |
| `orchard.toml` | makes this directory an orchard distribution: its name (`minimal-linux`, which installed systems and releases record), its build entry and the orchard parts it takes |
| `tools/build.py` | the entry `orchard build` runs: the base and artwork when their files changed, then the release and its audit |
| `base/` | the base: `Containerfile` (the digest-pinned Alpine image) and `install-base` (the recipe run in it); `armv7/` the same for the 32-bit root |
| `build_base.py` | builds the base, in Podman locally or natively in CI |
| `overlay/` | the files the system adds to Alpine: OpenRC services, the USB network and SSH, the console and button helpers, the apk key of Orchard's repository |
| `image_policy.py` | the install policy the root carries (`/usr/libexec/minimal-linux/`) |
| `boot/` | the boot artwork: the Alpine mark as orchard's boot splash and m1n1 logo ([boot/README.md](boot/README.md)) |
| `pin_components.py` | records the files the root takes besides its base: the artwork and orchard's static arm64 tools |
| `build.py` | assembles the release: the root, its block image, `release.toml` and the index |
| `audit.py` | checks the release it built |
| `snapshot.py` | finds the orchard snapshot and runs its producers as commands |
| `recovery-armv7/` | the Alpine ARMv7 package base of the 32-bit RAM recovery ([recovery-armv7/README.md](recovery-armv7/README.md)) |
| `ci/dependencies` | CI's orchard: its producers, and the static tools the arm64 root carries |
| `tests/` | the tests, run against orchard `main` |

## Build

Put orchard's launcher on your PATH once (see its
[README](https://github.com/OrchardLinux/orchard#develop)); it runs orchard's newest
dev build, whose static tools this build then takes as they are. Then, in this directory:

```sh
orchard build        # the artwork and base if they changed, then a release in out/releases/dev-DATE-TIME
orchard build --platform apple-armv7   # the armv7 root, its own release
orchard run          # build, then start that release's recovery on the attached device, from RAM
orchard install      # install the last build
orchard python -m unittest discover -s tests
```

To build against your own orchard checkout, run that checkout's launcher
(`../../orchard-mine/bin/orchard build`). A gitignored `orchard.local.toml` may hold
`device = "j71b"` for your board. `orchard build --explain` prints what a build ran.

`orchard build [--version VERSION]` builds a release into `out/releases/VERSION`
(default `dev-DATE-TIME`) through `tools/build.py`, the entry `orchard.toml` names:
the artwork and base are kept in `out/components/NAME/KEY/`, keyed by their files,
and rebuilt only when they change; the release is assembled and audited every time.
The platforms (`--platform`, `--device`) choose only the root's architecture.
Building in a container does not qualify a release on hardware.

## How it is made, step by step

The build imports none of orchard's Python: it runs orchard's producers as
commands from an orchard snapshot (orchard's
[distribution contract](https://github.com/OrchardLinux/orchard/blob/main/docs/distribution-contract.md)).
`orchard build` passes its own; by hand, take an orchard checkout or a
release's `orchard-source.tar.gz` unpacked as `ORCHARD`. `snapshot.py` holds
the few lines that find it and run its commands. This is what `tools/build.py` runs:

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

1. **Artwork.** `boot/build-artwork.py` renders the Alpine mark as orchard's boot
   splash and m1n1's logo (needs `rsvg-convert` and ImageMagick).
2. **Base.** `build_base.py` builds `base/Containerfile`, the official Alpine OCI
   image pinned by digest, and runs `base/install-base` in it: Alpine's packages from
   its signed APK repositories, merged `/usr`. The base records package versions in
   `/etc/alpine-packages.lock`. The APK mirror is not an immutable snapshot: future
   base rebuilds may select newer signed package revisions and get new receipts.
3. **Pinned inputs.** `orchard.inputs` takes the dev build's static tools when they
   were built from the snapshot's files, and builds them otherwise (CI takes them from
   orchard's `tool-components.tar.gz` as they are). `pin_components.py` records the
   selected inputs' hashes; it is not a signature or trust service.
4. **Release.** `build.py` adds `overlay/` and the pinned files to the base in one
   public gzip root (no kernel or modules: the installer installs orchard's kernel
   package and writes the boot entry), makes it the block image the installer writes
   (`orchard.image.root_image`), and writes `release.toml` (root, install settings, the
   logo on arm64, nothing of orchard's) and the index that pins it. The root lists
   OrchardLinux's apk repository (`https://github.com/OrchardLinux/packages/releases/download`)
   after Alpine's and trusts its key, so the kernel package keeps updating.
5. **Audit.** `audit.py` reads the root it built without extracting links on the host
   and checks what every boot needs: OpenRC, the USB serial console and SSH, the
   repository and its key, the one user, 16 KiB-page ELF alignment, no private state.

Use fresh output paths; producers refuse overwriting. Public build receipts omit local machine paths. No private firmware, SSH keys, ADT or machine IDs are embedded.

### 32-bit (armv7)

A local build has one root of one architecture (a tagged release carries both, see
below). `orchard build --platform apple-armv7`
(or `tools/build.py --arch armv7`) builds the armv7 root and its own release, for
orchard's 32-bit platforms: the same packages, services and configuration as the
arm64 root, with Alpine's dropbear and udhcpd (`busybox-extras`) in place of
orchard's static arm64 tools. `base/armv7/` builds it in the same pinned arm64
Alpine image: the native `apk --arch armv7` unpacks the signed ARMv7 packages into
`/armroot` without running their scripts, and the recipe does as files what those
scripts would (applet links, accounts, `/etc/shells`), then merges `/usr` with the
arm64 `merge-usr --root`. Nothing runs ARMv7 code, so no emulation is needed. Its
manifest says `architecture = "armv7"`; the installer takes the boards' loaders
and layer from the chosen orchard build.

## Releases (GitHub Actions)

`.github/workflows/tests.yml` runs `tests/` on pull requests and `main`.
`.github/workflows/alpine.yml` builds a release for version tags (`v*`) and manual
dispatches, from this directory: macOS renders the boot artwork, and Linux ARM64
extracts the digest-pinned Alpine OCI base with `skopeo`/`umoci` and runs
`base/install-base` in a native chroot. This is the same install recipe used by the
local Containerfile, without Podman or a container daemon. A second base job on the
same runner builds the armv7 base (`build_base.py --arch armv7`), and assembly builds
the armv7 root as a release of its own; `orchard.image.publish` then publishes both
roots as one release, whose `index.toml` pins the aarch64 manifest as `[release]` and
the armv7 one as `[releases.armv7]` (`release-armv7.toml`, `root-armv7.blocks.zst`,
`rootfs-armv7.json`, `build-receipt-armv7.json`, `base-armv7.tar.gz`). The installer
picks the root of the attached board's architecture. Minimal Alpine's releases are the
repository's latest release, which the Orchard app installs as Minimal Linux.

The build uses one orchard build (`hardware_tag` in a manual dispatch, else the newest dev build) for its producers and the static arm64 tools the arm64 root carries: `ci/dependencies` checks out that orchard (tests: `main`, or `ORCHARD_REF`) and verifies and unpacks its `tool-components.tar.gz`. The build receipt records the exact orchard commit.

Assembly runs the same producers and auditor as above, then rewrites artifact references to immutable release URLs. Version tags create **draft** releases; manual runs only upload two-day workflow artifacts. Assets include the base, root/build receipts, the repository's source archive and checksums. Follow the [release order](https://github.com/OrchardLinux/orchard/blob/main/docs/ci.md); building is not physical-device qualification.

Public tag/manual builds attest every final asset, including `SHA256SUMS`, and retain `minimal-linux-build.sigstore.jsonl` alongside workflow/draft release assets. Private or unknown-visibility builds skip signing and bundle copying. Only final assembly has signing permissions; public signing failures block release creation. The bundle is not listed in the signed checksum manifest. Verify an asset with `gh attestation verify FILE --repo OrchardLinux/distributions`; attestation is not device qualification.

## Install

Back up the device first; storage changes can permanently erase data. With the
device in DFU mode, a published release installs with its `install.sh`, which
installs Orchard, the app of OrchardLinux/tools, and opens it with Minimal
Linux chosen (`sh -s -- --cli`: in the terminal, `orchard install minimal-linux`):

```sh
curl -fsSL https://github.com/OrchardLinux/distributions/releases/latest/download/install.sh | sh
```

Install a local build with the orchard command:

```sh
orchard install                                          # the last orchard build
orchard install out/releases/YOUR_NEW_VERSION/index.toml # or a particular one
```

The CLI asks before installation or formatting. Do not interrupt a confirmed storage operation.

`orchard launch` can start an installation only when the published shared launcher explicitly supports that build's root receipt and kernel/runtime inputs. An arbitrary local rebuild is not automatically supported by the public launcher.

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

## License

See [LICENSE](../LICENSE), [NOTICE](../NOTICE), and component notices. Alpine artwork and trademarks belong to their respective owners; no endorsement is implied.

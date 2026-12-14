# Distributions

The standard distributions of Orchard, each built from its upstream's own packages by a small recipe: Minimal Alpine and Minimal Debian. Omarchy A, the flagship, lives in [OrchardLinux/omarchy-a](https://github.com/OrchardLinux/omarchy-a).

## Minimal Alpine

A small Alpine-based Linux image for Apple devices, demonstrating the Orchard release format without a desktop or systemd requirement.

A release is only the system: one root image per architecture. The installer takes everything else (kernel, device trees, modules, install tools, loaders) from the build of orchard you choose, and installs the kernel as the Alpine package `linux-orchard-PLATFORM` from [OrchardLinux's package repository](https://github.com/OrchardLinux/packages), which the root lists in `/etc/apk/repositories`; the installed system keeps getting kernel updates from there. 64-bit devices take the arm64 root, Apple's 32-bit devices (apple-armv7) an armv7 root of the same system. How well a device works is orchard's device data, which the installer shows; today the iPad 6 Wi-Fi (`iPad7,5`, J71b) is supported, the others are experimental. Boot is tethered and requires a host computer. The installer sets the password of its one user, `tablet`; the console on tty1 and the USB serial console take it.

## Minimal Debian

The repository builds a second system beside it: Minimal Debian, Debian 13 "trixie" from
Debian's own packages and mirrors (built with mmdebstrap, merged `/usr`, systemd), no fork,
in the same role as Minimal Alpine: a headless base system, only its root. The installer
installs orchard's kernel as the Debian package `linux-orchard-PLATFORM` with `dpkg -i`
(release.toml `base = "dpkg"`); the root lists Orchard's apt repository in
`/etc/apt/sources.list.d/orchard.sources`, so `apt` keeps the kernel updated. Every boot
brings up a login on the USB serial console (`serial-getty@ttyGS0`), Debian's OpenSSH (keys
only) and the USB network (systemd-networkd: 172.16.42.1, DHCP hands out .2). The one user is
`tablet`, in the `sudo` group; the installer sets its password. It installs to `/debian` by
default and is published as its own release (`debian-vX.Y.Z`). 64-bit devices only so far.

```sh
MINIMAL_SYSTEM=debian orchard build   # or tools/build.py --system debian
```

## Local development

This repository is a distribution on top of
[orchard](https://github.com/OrchardLinux/orchard), which holds the hardware support
and the `orchard` tool. Put orchard's launcher on your PATH once (see its
[README](https://github.com/OrchardLinux/orchard#develop)); it runs orchard's newest
dev build, whose static tools this build then takes as they are.
To build against your own orchard checkout, run that checkout's launcher
(`../orchard-mine/bin/orchard build`). A gitignored `orchard.local.toml` may hold
`device = "j71b"` for your board. Run this repository's producers and tests in
that orchard's environment:

```sh
orchard build        # the artwork and base if they changed, then a release in out/releases/dev-DATE-TIME
orchard run          # build, then start that release's recovery on the attached device, from RAM
orchard install      # install the last build
orchard python -m unittest discover -s tests
```

`orchard.toml` (its `[release]` table) makes this checkout an orchard distribution; `orchard build` runs
`tools/build.py`, which keeps the artwork and base in `out/components/` and rebuilds
them only when their files change. orchard brings the static tools the arm64 root
carries (BusyBox for udhcpd, Dropbear); the installer brings the kernel and the rest.

RAM experiments and device bring-up happen in orchard itself, with its
[examples](https://github.com/OrchardLinux/orchard/tree/main/examples). This
repository builds the Alpine image; its assembly is documented below.

## Build and validate

Follow [BUILD.md](BUILD.md) to set up a repository-local environment, build public components, assemble a release and run isolated tests. [Boot presentation](boot/README.md) describes the Alpine artwork, data for orchard's m1n1.

Distro builds use the orchard checkout `orchard` runs and explicit component artifacts. Private firmware, calibration, device identity and diagnostic keys are not included in public images.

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

The CLI asks before installation or formatting. Do not interrupt a confirmed storage operation. Building or testing in a container does not qualify a release on hardware.

`orchard launch` can start an installation only when the published shared launcher explicitly supports that build's root receipt and kernel/runtime inputs. An arbitrary local rebuild is not automatically supported by the public launcher.

## License

See [LICENSE](LICENSE), [NOTICE](NOTICE), and component notices. Alpine artwork and trademarks belong to their respective owners; no endorsement is implied.

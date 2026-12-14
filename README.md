# Minimal Alpine

Minimal Alpine, a minimal Alpine Linux for Orchard, built from Alpine's own packages. Other distributions live in their own repositories: [OrchardLinux/debian](https://github.com/OrchardLinux/debian) and [OrchardLinux/omarchy-a](https://github.com/OrchardLinux/omarchy-a).

A small Alpine-based Linux image for Apple devices, demonstrating the Orchard release format without a desktop or systemd requirement.

A release is only the system: one root image per architecture. The installer takes everything else (kernel, device trees, modules, install tools, loaders) from the build of orchard you choose, and installs the kernel as the Alpine package `linux-orchard-PLATFORM` from [OrchardLinux's package repository](https://github.com/OrchardLinux/packages), which the root lists in `/etc/apk/repositories`; the installed system keeps getting kernel updates from there. 64-bit devices take the arm64 root, Apple's 32-bit devices (apple-armv7) an armv7 root of the same system. How well a device works is orchard's device data, which the installer shows; today the iPad 6 Wi-Fi (`iPad7,5`, J71b) is supported, the others are experimental. Boot is tethered and requires a host computer. The installer sets the password of its one user, `tablet`; the console on tty1 and the USB serial console take it.

## Connect to Wi-Fi

The USB network reaches only the computer (no route or DNS through it), so the system gets
online over Wi-Fi. iwd starts on every boot and sets up the address, route and DNS by itself
(`/etc/iwd/main.conf`); the Wi-Fi firmware comes with Orchard's kernel. Log in (USB serial or
SSH) as `tablet` and connect to your network:

```sh
iwctl station wlan0 connect "NETWORK NAME"   # asks for the passphrase
```

`wlan0` is the usual name; `iwctl station list` shows yours. iwd remembers the network and
connects again on every boot. Then update the system, with your password:

```sh
doas apk update && doas apk upgrade   # Alpine's updates and Orchard's kernel
```

Root stays locked: `tablet` acts as root with doas, Alpine's own tool, as a member of
`wheel` (`/etc/doas.d/orchard.conf`: `permit persist :wheel`).

## Keyboards

- **Touch keyboard**: on the console from boot, at the bottom of the screen; the console
  shrinks to fit above it and it turns with the screen. Its own hide key (the keyboard symbol at the end of
  its bottom row) leaves a small tab at the bottom edge; tap the tab to bring it back. The same
  on every device, no hardware button (`doas orchard-keyboard` does the same from a shell). It is
  Orchard's ([docs/keyboards.md](https://github.com/OrchardLinux/orchard/blob/main/docs/keyboards.md)),
  postmarketOS's buffyboard, and comes with the kernel package.
- **Bluetooth keyboard**: `doas orchard-pair` scans, lists the keyboards found, pairs the one
  you pick (type the code it shows on the keyboard, then Enter) and trusts it, so it connects
  again on every boot. BlueZ runs on every boot; `bluetoothctl` is there for anything else.
  Which boards' Bluetooth works: Orchard's device data, which the installer shows.
- **USB keyboard**: through Apple's Lightning to USB Camera Adapter (or a USB-C adapter), on
  boards whose USB host works. A plain USB-C-to-Lightning cable cannot power one.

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
Alpine chosen (`sh -s -- --cli`: in the terminal, `orchard install alpine`):

```sh
curl -fsSL https://github.com/OrchardLinux/alpine/releases/latest/download/install.sh | sh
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

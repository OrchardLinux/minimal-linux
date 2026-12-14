# Distributions

Standard distributions of Orchard, each built from its upstream's own packages by a
small recipe. Omarchy A, the touch desktop, lives in
[OrchardLinux/omarchy-a](https://github.com/OrchardLinux/omarchy-a).

An Orchard distribution is a directory with an `orchard.toml` and a build script.
[orchard](https://github.com/OrchardLinux/orchard) holds the hardware support
(kernel, boot chain, device data) and the producers; a distribution builds only its
root, by running orchard's producers as commands, and publishes it as a release the
installer reads. The installer brings everything else from the orchard build the user
chooses. What a distribution must provide is orchard's
[distribution contract](https://github.com/OrchardLinux/orchard/blob/main/docs/distribution-contract.md).

## The distributions here

Each directory is complete on its own: read one to understand how it is made.

| Directory | Distribution |
| --- | --- |
| [alpine/](alpine/README.md) | Minimal Alpine: Alpine's packages, OpenRC and BusyBox, headless; 64-bit and 32-bit devices. The app's Minimal Linux. |
| [debian/](debian/README.md) | Debian: Debian 13 "trixie" from Debian's mirrors by mmdebstrap, systemd; its headless Base edition, 64-bit devices. |

## Build one

Put orchard's launcher on your PATH once (see its
[README](https://github.com/OrchardLinux/orchard#develop)), then build in the
distribution's directory:

```sh
cd debian && orchard build    # a release in debian/out/releases/dev-DATE-TIME, audited
orchard install               # install it
```

Each distribution's README says what its build does, step by step, and how to run
its tests.

## Start your own

Copy the directory closest to what you want (`cp -r debian mydistro`), give its
`orchard.toml` a new `name`, and change its base recipe and overlay. Everything it
needs is inside it; nothing is shared between the directories here, on purpose.
Its release workflow is a copy of one in `.github/workflows/` with the directory
and tag prefix changed.

Releases: Minimal Alpine's are tagged `vX.Y.Z` and are this repository's latest
release; Debian's are tagged `debian-vX.Y.Z`.

## License

See [LICENSE](LICENSE) and [NOTICE](NOTICE).

# Notes for coding agents

## Read orchard's AGENTS.md first

Every agent working in any OrchardLinux repository reads OrchardLinux/orchard's
AGENTS.md before it starts, every session, whatever the task:
https://github.com/OrchardLinux/orchard/blob/main/AGENTS.md
(raw: https://raw.githubusercontent.com/OrchardLinux/orchard/main/AGENTS.md).
Fetch it even without a local orchard checkout. Its rules apply here too,
above all: every build goes through `orchard build`, never a producer or a
build script run by hand. Where this file says more, both apply.

In short: clean up what you made when you are done with it, check `df -h ~`
before large builds, don't delete what others made unless asked, and ring the DFU bell
when a person has to do something physical.

This repository holds one distribution per top-level directory (`alpine/`,
`debian/`), each complete on its own: its `orchard.toml`, build, base, overlay,
audit and tests. Build and test inside the directory (`cd debian && orchard
build`). Keep them independent: no shared module between directories; a little
duplication is preferred, so each reads as an example on its own. Each has its
own release workflow (`.github/workflows/alpine.yml`, `debian.yml`), and
`tests.yml` runs every directory's tests.

Each build runs orchard's producers as commands and imports none of orchard's
Python (`snapshot.py`, `tests/test_no_orchard_imports.py` in each directory).

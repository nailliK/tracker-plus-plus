# Tracker+ custom firmware

A custom firmware for the Polyend Tracker+. It's based on
[MT+](https://github.com/FatRodzianko/Modular-Trackular-Plus), which is based on
[Polyend's Community Edition](https://github.com/polyend/tracker-ce) (CE). It has 6 synth slots in
place of CE's 3 and 16 synth voices in place of CE's 8, and adds various other hand-picked improvements
from other sources.

Its mods, such as Arp Fill, [Acid Fill](docs/mods/acidfill.md) and
[Live mode](docs/mods/live.md) (patterns typed on a computer, played by the Tracker), are described in
`docs/mods/`.

## Set up

Needs a Mac or Linux, with `git`, `make`, `curl` and `python3`. Only tested on a Mac.

    git clone https://github.com/nailliK/tracker-plus-plus.git
    cd tracker-plus-plus
    ./setup.sh

It gets the Arm compiler into `toolchain/` and Python for the tests into `venv/`.

## Build

    ./build.sh

The synths, their voices and what a new project starts with are set in `my-settings.h`. As it comes, it has
Polyend's values: three synths, the 4th, 1st and 3rd engines in the Model list as Polyend's firmware picks
them, at one voice each, and 8 voices in all. A saved project
keeps its own. The build's last lines say
where the `.ptf` is.

`my-settings.h` also chooses the mods: each has a `MY_MOD_` line, 1 to have it in the firmware and 0 to leave it
out. As it comes, they're all in. Change a line and run `./build.sh` again. A project keeps the settings of a
mod that's left out.

To install it, copy it to `/Firmware` on the Tracker's card and flash it from the Tracker.

## Update

    ./update.sh --check    # only say what's new
    ./update.sh            # get it, merge it, build and test

- **CE and MT+** are merged in. If a merge, the build or a test fails, the code goes back
  to how it was.
- **LarkOS synths, JHNY effects and WR2** can't be merged. New versions go to `downloads/`, with a
  list of what changed.

Two of the tests need a Tracker project that has a Beat Slice instrument. Copy one to `test-project/`,
or they're skipped.

Commit any changes first, except `my-settings.h`. Neither script touches the card.

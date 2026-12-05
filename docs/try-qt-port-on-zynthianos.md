# Trying the Qt UI on ZynthianOS (Raspberry Pi)

`tools/zynthianos-try-qt.sh` switches a ZynthianOS install to the Qt Quick UI port
(https://github.com/hjanetzek/zynthian-ui). The port's tree runs **both UIs**: the Qt UI and
upstream's Tk UI, chosen with `ZYNTHIAN_UI=qt` or `tk` in zynthian's config. It is work in progress:
expect rough edges.

## Before you start

- **Make a copy of your SD card first: there is no undo.** An image of the card (Raspberry Pi
  Imager's or `dd`'s "read", Win32 Disk Imager) or a clone on a second card, plus webconf's Backup
  for your snapshots and presets. **To go back, write the copy back** to the card (or flash
  upstream's image and restore webconf's Backup). The script can't copy the card it runs from; it
  asks you to confirm the copy before it changes anything.
- **64-bit ZynthianOS only** (arm64, Debian trixie based; a Raspberry Pi 4, 5 or another 64-bit
  board). PySide6, the Qt for Python the UI is written with, has no 32-bit ARM builds: on a 32-bit
  image the script stops and changes nothing.
- **An up-to-date ZynthianOS**: update it first (webconf: Admin > Software > Update). The port is
  based on upstream's newest code (the `tomita`/`vangelis` branches). The script checks that
  zyncoder and zynthian-sys are current and stops otherwise (`--force` skips the check).
- **Snapshots you save with the port** (the last state too) use upstream's newest snapshot format.
  Upstream's stable release can be a format behind (2026-12: release `vangelis-2612.1` reads
  format 5, the port writes 6): such snapshots may not load in upstream's release until it
  catches up. The script warns at `switch`. Keep copies of snapshots that matter from before the
  switch.
- About 800 MB free on the card, a network connection, and time: on a Pi 4 the switch takes a few
  minutes (the PySide6 download is about 85 MB, the native libraries are rebuilt).

## Running it

On the zynthian, logged in as root over SSH (`ssh root@zynthian.local`, password `opensynth`
unless you changed it). Download it, read it, run it:

```sh
curl -fLO https://raw.githubusercontent.com/hjanetzek/zynthian-ui/testing/tools/zynthianos-try-qt.sh
less zynthianos-try-qt.sh
bash zynthianos-try-qt.sh status
bash zynthianos-try-qt.sh switch --dry-run     # the steps, nothing changed
bash zynthianos-try-qt.sh switch
```

The one-liner works too (it still asks for the backup confirmation on your terminal), but reading
a script before running it as root is the better habit:

```sh
curl -fsSL https://raw.githubusercontent.com/hjanetzek/zynthian-ui/testing/tools/zynthianos-try-qt.sh | bash -s switch
```

| Command | What it does |
|---|---|
| `status` | which code (upstream or the port, which branch), which UI, PySide6, the branch it switched from |
| `switch` | the port's `testing` branch (the newest work); `--stable` its `main` branch; `--ref REF` any branch, tag or commit of the fork |
| `ui qt` / `ui tk` | which UI the next start runs, with the same code; restarts zynthian |

Options: `--dry-run` prints the steps only; `--yes` skips the SD card copy question (scripted
use); `--no-restart`; `--force` (switch even if zyncoder or zynthian-sys lag behind upstream).
Everything it does goes to `/var/log/zynthian-try-qt.log`.

## What `switch` changes

1. Records, once (the first switch), zynthian-ui's branch and commit, for `status`
   (`/var/lib/zynthian-try-qt/state.env`).
2. `/zynthian/zynthian-ui`: fetches the branch from the fork (by URL, no git remote) and checks it
   out as the local branch `qtport` (no upstream tracking, see "webconf's update" below).
   Local changes in the tree stop the script (it tells you how to keep or drop them).
3. Rebuilds the native libraries (`zynlibs/*/build.sh`, as upstream's update does): the fork's
   Python modules need the matching `libzynseq`, `libzynmixer` ...
4. Installs the X11 libraries Qt needs that ZynthianOS lacks (`libxcb-cursor0` and a few other
   `libxcb-*`/`libxkbcommon-x11-0` packages, from Debian) and PySide6 (`pyside6-essentials` 6.12
   from PyPI, into `/zynthian/venv`). Also `websocket-server` (PyPI, into the venv) if it's
   missing: zynthian-ui's websocket API needs it, and upstream's update doesn't install it on
   every system (2026-12: a fresh 2610 image after webconf's update lacked it, and upstream's own
   Tk UI then stopped at the start with `No module named 'websocket_server'`).
5. Adds `/etc/systemd/system/zynthian.service.d/zynthian-try-qt.conf`: a second stop command for
   zynthian.service. Upstream's `zynthian_stop.sh` asks only the Tk UI (`zynthian_main.py`) to exit
   before X is stopped; without the drop-in the Qt UI dies with X and its last state is lost. The
   drop-in asks the Qt UI to exit (`send_osc 1370 /CUIA/EXIT_UI`, as `zynthian_stop.sh`) and waits
   up to 15 s for it.
6. Sets `ZYNTHIAN_UI="qt"` in `zynthian_envars.sh` (and `ZYNTHIAN_QT_THEME="v4"` on a 480x320
   display, if no theme is set), restarts zynthian.

Nothing else changes: zyncoder, zynthian-sys, zynthian-webconf, zynthian-data, the plugins, the
system services and your data stay upstream's. Running `switch` again updates to the branch's
newest state (the fork's history is rebased often; the local branch is simply reset to it).

## Tk and Qt with the same code

`bash zynthianos-try-qt.sh ui tk` starts upstream's Tk UI from the port's tree, `ui qt` the Qt UI
again. (By hand: `ZYNTHIAN_UI` in `zynthian_envars.sh`, then `systemctl restart zynthian`.) Both
use the same snapshots, config and engines; the Qt UI has a theme menu in Admin > Theme.

## webconf's update and branch settings

The script never updates anything by itself, and upstream's update doesn't know the port:

- **Software update on a stable system** (webconf's Update or `update_zynthian.sh` with
  `ZYNTHIAN_STABLE_TAG="last"`, the stable image's default): upstream's update moves every
  repository to its newest release tag (a branch like `vangelis-2612.1`, made by
  `set_last_stable_tag.sh`) and deletes the branch it was on, `qtport` too. Afterwards zynthian runs
  upstream's newest release with the Tk UI (`ZYNTHIAN_UI=qt` is ignored by upstream's launcher). Run
  `switch` again to get the port back (on top of the updated system).
- **Software update on a branch** (`ZYNTHIAN_STABLE_TAG` not `last`): the update pulls each
  repository's current branch; `qtport` has no upstream branch, so the pull does nothing, the port
  stays and its native libraries are rebuilt. Run `switch` again for the port's newest state.
- **Changing zynthian-ui's branch** in webconf (or resetting the repositories, which clones them
  again) moves the checkout back to upstream, as above.
- `status` tells you where zynthian-ui is and whether the port is still checked out.
- The fork is fetched by URL, not added as a git remote: upstream's update fetches the tags of
  every remote with `--prune-tags`, and a fork remote without upstream's newest release tags made it
  pick an old release for zynthian-ui.
- Upstream has no support for this: when you report a problem on the zynthian forum, say that you
  run the Qt port, or go back to your SD card copy first.

## Notes

- The Qt UI runs on ZynthianOS' X server (zynthian.service's session), full screen, with the
  bundled Qt's xcb platform plugin and the Pi's OpenGL (Mesa v3d).
- Small displays: the `v4` theme is made for 480x320; other themes are in Admin > Theme.
- Tested in a QEMU VM with the official ZynthianOS Pi image and on a Raspberry Pi 4 V4 kit (see
  "Tested" below), not yet on every kit.

## Tested

2026-12-01 in a QEMU VM with the official ZynthianOS Pi image (`zynthianos-last-stable`, vangelis
2610, aarch64, Debian trixie, glibc 2.41, Python 3.13) on QEMU's emulated Cortex-A72 (TCG, about
a slow Pi 4; zynwidgets' `tools/vm/zos_vm.sh`), Dummy sound card, 800x480, touch only. Times are
the emulated CPU's; a Pi 4 is several times faster.

| Step | Time | Result |
|---|---|---|
| `switch` on the unupdated 2610 image (`--force`) | 8.5 min (zynlibs 7 min, PySide6 45 s) | Qt UI up about 1 min after the restart; 003-FluidR3 GM loaded |
| `ui tk` | 10 s + Tk's start | Tk UI from the port's tree, the same last state |
| upstream update (webconf's Update) of the 2610 image | about 20 min | branches at upstream's newest commits |
| `switch` on the updated system | 6-9 min | Qt UI; parity-test snapshot (Dexed, MiniOPL3, Fabla) loaded; `ui tk` shows it in Tk; format warning on the release branch |
| `switch` again (idempotent) | 1 min | state kept, nothing rebuilt, PySide6 kept |
| `systemctl restart zynthian` with the Qt UI | stop 7 s | last state saved and restored |
| webconf's update with the port checked out | about 20 min | moved every repository to its release-tag branch (`vangelis-2612.1`, see above); `status` says so |

2026-12-02 on a Raspberry Pi 4 with the V4 kit (ZynScreen 3.5 v1, 480x320, MCP23017 encoders and
switches, HifiBerry DAC+ ADC Pro): a fresh ZynthianOS 2610 image, updated with webconf's update
(vangelis, 2026-12-02), then `switch`. Encoders, switches and chains work in the Qt UI.

| Step | Time | Result |
|---|---|---|
| `switch` again (installed: `websocket-server`, missing after the update; the new stop drop-in) | 19 s | Qt UI, the last state (12 LV2 engines) restored |
| `systemctl restart zynthian` with the Qt UI, 12 LV2 engines loaded (three times) | 6.3-7.2 s | last state saved within 1 s, EXIT 101, no stop timeout |

Found on the way and fixed: the Qt UI's process stays a zombie for a while after it ended, and the
first stop drop-in waited on it with `kill -0` until systemd's stop timeout (every restart took
20 s); it waits with `pgrep` now.

Found on the way and fixed: the Qt window kept 960x600 on the 800x480 X screen (no window manager
on ZynthianOS; the full-screen window now takes the screen's size), the lost last state (the stop
drop-in), the old release after an update (no fork remote).

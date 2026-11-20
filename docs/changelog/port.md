# Changelog: port, zynthian outside ZynthianOS

What strand port of `main` changes, newest entry first: zynthian-ui running on other systems
(desktop Linux, Nura/postmarketOS packages) with configurable directories and PipeWire. The strand
applies directly on origin/tomita. Marker `strand/port`; this file is the strand's last commit
(see [README.md](README.md)). The Nura packaging itself is in nura-builds.

## 2026-12-17: placed from dev: autoconnect pairs audio ports in registration order (PipeWire swapped L/R)

- `42a44b0e2` Autoconnect: pair audio ports in registration order (PipeWire swapped L/R)

## 2026-12-15: squashed: 53 commits into 4 chunks (the old commits are kept at tag orig/port-2026-12-15 in the backup repository; the hashes in the older entries name the chunk each commit went into); rebased onto tomita 1c11b55a4: one conflict, tests/unit/test_zynconf.py in the directories chunk (tomita's #633 tests and our wiring-profile tests, both kept); see rebase-onto-tomita-2026-12-15.md

- `0f654ad82` Port: configurable directories, desktop mode, data on other systems
- `983620ebd` Port: PipeWire and JACK server differences
- `ac68131b9` Port: desktop setup, install and launcher
- `8b8cdf743` OSC status query /STATUS/BUSY

## 2026-12-13: the first run as an entry point of its own (zynthian --setup-dirs), factory files copied only when missing, the V5 wiring profile from zynthian-sys

- `0f654ad82` zynthian_gui_config: the V5 wiring profile from zynthian-sys when the user has none
- `ac68131b9` setup_desktop.sh dirs: copy only the factory files the user hasn't
- `ac68131b9` desktop: the first run as an entry point of its own, with a lock (zynthian --setup-dirs)

## 2026-12-13: run_checkout.sh: --widgets checkout|package (the uniwidgets checkout next to this one by default)

- `ac68131b9` run_checkout.sh: --widgets checkout|package (the uniwidgets checkout next to this one by default)

## 2026-12-13: placed from dev: run_checkout.sh (a checkout on the packaged runtime), the launcher with a package, ZynAddSubFX on PipeWire, native_check

- `ac68131b9` desktop launcher: a package ignores a source checkout's venv and jalv in the user's data
- `983620ebd` ZynAddSubFX on PipeWire: its JACK client asks for the period it is started with
- `ac68131b9` desktop: run a checkout on the packaged runtime (run_checkout.sh)
- `ac68131b9` desktop: native_check finds calls through attributes (self.libseq.NAME)

## 2026-11-29: rebased onto tomita e5403431: one conflict in the directories commit (zynthian_headless.py's new upstream header next to the zynthian_paths import); see rebase-onto-tomita-2026-11-29.md

## 2026-11-29: ZynthianOS: zynthian.sh starts the Qt UI with ZYNTHIAN_UI=qt (the zynthian.sh part of the ZynthianOS Qt start; its Qt part in 07)

- `ac68131b9` ZynthianOS: zynthian.sh starts the Qt UI with ZYNTHIAN_UI=qt

## 2026-11-28: rebased onto tomita 046817e4: one conflict in the controller-driver folders commit (autoconnect's imports next to upstream's MainLoopLock); see rebase-onto-tomita-2026-11-28.md

## 2026-11-27: rebased onto tomita 26c42c46: conflicts in the directories, OSC status query and audio2midi engine commits (upstream 9f5a87c3's import and tests, the converter's two channels next to LIB_PATH); see rebase-onto-tomita-2026-11-27b.md

## 2026-11-27: rebased onto tomita 5b0b6966: conflicts in the directories commit (LV2 plugin info cache path) and desktop mode (aubionotes removed upstream), see rebase-onto-tomita-2026-11-27.md

## 2026-11-27: audio2midi (upstream e5ea8288): native library and help page through zynthian_paths; desktop install

- `ac68131b9` audio2midi engine: native library and help page through zynthian_paths; desktop install

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts; see rebase-onto-tomita-2026-11-26.md

## 2026-11-21: Launcher: the configuration sourced per start, so removed settings take effect

- `ac68131b9` desktop launcher: source the configuration only in each start's subshell

## 2026-11-20: rebased onto tomita 0c1098a68: the admin screen's VNC entry (1723a5ab: vncserver1) conflicted with the desktop-mode guard: kept under the guard; see rebase-onto-tomita-2026-11-20c.md

- `0f654ad82` Add desktop mode (ZYNTHIAN_DESKTOP=1)

## 2026-11-20: strand 01's start-failure fixes below: the desktop engine commit keeps only its comment on the failed processor's cleanup

- `0f654ad82` Desktop mode: hide engines whose program isn't installed; fix failed processor cleanup

## 2026-11-20: the strand when the changelog started

42 commits on strand 02, written 2026-11-02 to 2026-11-19.

- **Directories from the environment:** `zynthian_paths` and environment variables for every
  directory, native libraries from ZYNTHIAN_LIB_DIR, content packs beside a read-only
  zynthian-data (ZYNTHIAN_PACKS_DATA_DIR), ZynthianOS data paths in snapshots mapped to this
  system's (`0f654ad82`, `0f654ad82`, `ac68131b9`, `0f654ad82`).
- **Desktop mode** (ZYNTHIAN_DESKTOP=1): no Raspberry Pi hardware, no update_zynthian_sys.sh, no
  RBPi audio device, engines hidden whose program isn't installed, UI scale (ZYNTHIAN_UI_SCALE),
  optional help viewer, no systemctl where there is no systemd (`0f654ad82`, `0f654ad82`,
  `0f654ad82`, `0f654ad82`, `0f654ad82`, `0f654ad82`, `0f654ad82`, `0f654ad82`).
- **`desktop/`:** setup, launcher and install script, a uv venv with all Python packages, zynthian's
  jalv fork, websocket-server bundled, the Qt UI with ZYNTHIAN_UI=qt (Tk where the tree has none),
  no processes left after a session restart (`ac68131b9`, `ac68131b9`, `ac68131b9`, `ac68131b9`,
  `ac68131b9`, `ac68131b9`, `ac68131b9`, `ac68131b9`).
- **PipeWire:** port aliases kept locally when JACK refuses them, all physical audio ports without
  system ports, the main output setting with hardware outputs found by number (`983620ebd`,
  `983620ebd`, `983620ebd`).
- **Engines on read-only data:** Organelle abstractions and pd's system externals found, a writable
  copy of Aeolus' stops, jack_capture from PATH, plugin GUIs on demand with jalv.gtk3 -H
  (ZYNTHIAN_NATIVE_GUI) (`0f654ad82`, `0f654ad82`, `0f654ad82`, `983620ebd`, `0f654ad82`).
- **LV2 widgets:** the built-in widgets' directory from zynthian_paths, zynthian-ui's lv2 bundles on
  LV2_PATH, user and external widgets in $ZYNTHIAN_PLUGINS_DIR/lv2-widgets (`0f654ad82`,
  `ac68131b9`, `ac68131b9`). Docs: [zynthian-widgets.md](../zynthian-widgets.md).
- **OSC status query** /STATUS/BUSY: what zynthian is busy with, for tools (`8b8cdf743`,
  `8b8cdf743`). Docs: [osc-interface.md](../osc-interface.md).

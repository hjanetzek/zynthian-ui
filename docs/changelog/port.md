# Changelog: port, zynthian outside ZynthianOS

What strand port of `main` changes, newest entry first: zynthian-ui running on other systems
(desktop Linux, Nura/postmarketOS packages) with configurable directories and PipeWire. The strand
applies directly on origin/tomita. Marker `strand/port`; this file is the strand's last commit
(see [README.md](README.md)). The Nura packaging itself is in nura-builds.

## 2026-12-13: the first run as an entry point of its own (zynthian --setup-dirs), factory files copied only when missing, the V5 wiring profile from zynthian-sys

- `07c69a0c5` zynthian_gui_config: the V5 wiring profile from zynthian-sys when the user has none
- `07d60e64c` setup_desktop.sh dirs: copy only the factory files the user hasn't
- `43688ea9c` desktop: the first run as an entry point of its own, with a lock (zynthian --setup-dirs)

## 2026-12-13: run_checkout.sh: --widgets checkout|package (the uniwidgets checkout next to this one by default)

- `d3f59deba` run_checkout.sh: --widgets checkout|package (the uniwidgets checkout next to this one by default)

## 2026-12-13: placed from dev: run_checkout.sh (a checkout on the packaged runtime), the launcher with a package, ZynAddSubFX on PipeWire, native_check

- `520301793` desktop launcher: a package ignores a source checkout's venv and jalv in the user's data
- `7b3c3ea71` ZynAddSubFX on PipeWire: its JACK client asks for the period it is started with
- `8ed87c59a` desktop: run a checkout on the packaged runtime (run_checkout.sh)
- `e6dcfadd2` desktop: native_check finds calls through attributes (self.libseq.NAME)

## 2026-11-29: rebased onto tomita e5403431: one conflict in the directories commit (zynthian_headless.py's new upstream header next to the zynthian_paths import); see rebase-onto-tomita-2026-11-29.md

## 2026-11-29: ZynthianOS: zynthian.sh starts the Qt UI with ZYNTHIAN_UI=qt (the zynthian.sh part of the ZynthianOS Qt start; its Qt part in 07)

- `6fa6f44d7` ZynthianOS: zynthian.sh starts the Qt UI with ZYNTHIAN_UI=qt

## 2026-11-28: rebased onto tomita 046817e4: one conflict in the controller-driver folders commit (autoconnect's imports next to upstream's MainLoopLock); see rebase-onto-tomita-2026-11-28.md

## 2026-11-27: rebased onto tomita 26c42c46: conflicts in the directories, OSC status query and audio2midi engine commits (upstream 9f5a87c3's import and tests, the converter's two channels next to LIB_PATH); see rebase-onto-tomita-2026-11-27b.md

## 2026-11-27: rebased onto tomita 5b0b6966: conflicts in the directories commit (LV2 plugin info cache path) and desktop mode (aubionotes removed upstream), see rebase-onto-tomita-2026-11-27.md

## 2026-11-27: audio2midi (upstream e5ea8288): native library and help page through zynthian_paths; desktop install

- `11094c184` audio2midi engine: native library and help page through zynthian_paths; desktop install

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts; see rebase-onto-tomita-2026-11-26.md

## 2026-11-21: Launcher: the configuration sourced per start, so removed settings take effect

- `378462169` desktop launcher: source the configuration only in each start's subshell

## 2026-11-20: rebased onto tomita 0c1098a68: the admin screen's VNC entry (1723a5ab: vncserver1) conflicted with the desktop-mode guard: kept under the guard; see rebase-onto-tomita-2026-11-20c.md

- `50a845326` Add desktop mode (ZYNTHIAN_DESKTOP=1)

## 2026-11-20: strand 01's start-failure fixes below: the desktop engine commit keeps only its comment on the failed processor's cleanup

- `0bfb85400` Desktop mode: hide engines whose program isn't installed; fix failed processor cleanup

## 2026-11-20: the strand when the changelog started

42 commits on strand 02, written 2026-11-02 to 2026-11-19.

- **Directories from the environment:** `zynthian_paths` and environment variables for every
  directory, native libraries from ZYNTHIAN_LIB_DIR, content packs beside a read-only
  zynthian-data (ZYNTHIAN_PACKS_DATA_DIR), ZynthianOS data paths in snapshots mapped to this
  system's (`2abf69542`, `b2d57872d`, `cd57356a6`, `6a80caea9`).
- **Desktop mode** (ZYNTHIAN_DESKTOP=1): no Raspberry Pi hardware, no update_zynthian_sys.sh, no
  RBPi audio device, engines hidden whose program isn't installed, UI scale (ZYNTHIAN_UI_SCALE),
  optional help viewer, no systemctl where there is no systemd (`50a845326`, `cc37fc19f`,
  `76dcd653c`, `b00fb9386`, `0bfb85400`, `c25b673d5`, `6d4ea3cbc`, `bc850fefe`).
- **`desktop/`:** setup, launcher and install script, a uv venv with all Python packages, zynthian's
  jalv fork, websocket-server bundled, the Qt UI with ZYNTHIAN_UI=qt (Tk where the tree has none),
  no processes left after a session restart (`1ca72bab6`, `542082533`, `693c4d82d`, `46658ef96`,
  `ed478bbfe`, `7e0e200d9`, `52d38e587`, `701777014`).
- **PipeWire:** port aliases kept locally when JACK refuses them, all physical audio ports without
  system ports, the main output setting with hardware outputs found by number (`e65593b48`,
  `d1ff56694`, `f5ef80922`).
- **Engines on read-only data:** Organelle abstractions and pd's system externals found, a writable
  copy of Aeolus' stops, jack_capture from PATH, plugin GUIs on demand with jalv.gtk3 -H
  (ZYNTHIAN_NATIVE_GUI) (`540b8f0cf`, `baec528b9`, `0f13eae2a`, `46e3c981a`, `aa5237ce9`).
- **LV2 widgets:** the built-in widgets' directory from zynthian_paths, zynthian-ui's lv2 bundles on
  LV2_PATH, user and external widgets in $ZYNTHIAN_PLUGINS_DIR/lv2-widgets (`ff4489493`,
  `6fac907ed`, `8ea88b593`). Docs: [zynthian-widgets.md](../zynthian-widgets.md).
- **OSC status query** /STATUS/BUSY: what zynthian is busy with, for tools (`2f14596a0`,
  `5f758ee7c`). Docs: [osc-interface.md](../osc-interface.md).

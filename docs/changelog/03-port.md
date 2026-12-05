# Changelog: 03-port, zynthian outside ZynthianOS

What strand 03 of `main` changes, newest entry first: zynthian-ui running on other systems
(desktop Linux, Nura/postmarketOS packages) with configurable directories and PipeWire. The strand
applies directly on origin/tomita. Marker `strand/03-port`; this file is the strand's last commit
(see [README.md](README.md)). The Nura packaging itself is in nura-builds.

## 2026-11-29: rebased onto tomita e5403431: one conflict in the directories commit (zynthian_headless.py's new upstream header next to the zynthian_paths import); see rebase-onto-tomita-2026-11-29.md

## 2026-11-29: ZynthianOS: zynthian.sh starts the Qt UI with ZYNTHIAN_UI=qt (the zynthian.sh part of the ZynthianOS Qt start; its Qt part in 07)

- `f605f0a2b` ZynthianOS: zynthian.sh starts the Qt UI with ZYNTHIAN_UI=qt

## 2026-11-28: rebased onto tomita 046817e4: one conflict in the controller-driver folders commit (autoconnect's imports next to upstream's MainLoopLock); see rebase-onto-tomita-2026-11-28.md

## 2026-11-27: rebased onto tomita 26c42c46: conflicts in the directories, OSC status query and audio2midi engine commits (upstream 9f5a87c3's import and tests, the converter's two channels next to LIB_PATH); see rebase-onto-tomita-2026-11-27b.md

## 2026-11-27: rebased onto tomita 5b0b6966: conflicts in the directories commit (LV2 plugin info cache path) and desktop mode (aubionotes removed upstream), see rebase-onto-tomita-2026-11-27.md

## 2026-11-27: audio2midi (upstream e5ea8288): native library and help page through zynthian_paths; desktop install

- `a21a83458` audio2midi engine: native library and help page through zynthian_paths; desktop install

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts; see rebase-onto-tomita-2026-11-26.md

## 2026-11-21: Launcher: the configuration sourced per start, so removed settings take effect

- `92d05eed4` desktop launcher: source the configuration only in each start's subshell

## 2026-11-20: rebased onto tomita 0c1098a68: the admin screen's VNC entry (1723a5ab: vncserver1) conflicted with the desktop-mode guard: kept under the guard; see rebase-onto-tomita-2026-11-20c.md

- `5b7df9d8a` Add desktop mode (ZYNTHIAN_DESKTOP=1)

## 2026-11-20: strand 01's start-failure fixes below: the desktop engine commit keeps only its comment on the failed processor's cleanup

- `4df1ee8a2` Desktop mode: hide engines whose program isn't installed; fix failed processor cleanup

## 2026-11-20: the strand when the changelog started

42 commits on strand 02, written 2026-11-02 to 2026-11-19.

- **Directories from the environment:** `zynthian_paths` and environment variables for every
  directory, native libraries from ZYNTHIAN_LIB_DIR, content packs beside a read-only
  zynthian-data (ZYNTHIAN_PACKS_DATA_DIR), ZynthianOS data paths in snapshots mapped to this
  system's (`0f122223b`, `9fc6839f9`, `9ba830c9c`, `d40aae702`).
- **Desktop mode** (ZYNTHIAN_DESKTOP=1): no Raspberry Pi hardware, no update_zynthian_sys.sh, no
  RBPi audio device, engines hidden whose program isn't installed, UI scale (ZYNTHIAN_UI_SCALE),
  optional help viewer, no systemctl where there is no systemd (`5b7df9d8a`, `b4078a54c`,
  `aae387d2e`, `80a170158`, `4df1ee8a2`, `7726e714c`, `c95bbfe5c`, `f870ad12a`).
- **`desktop/`:** setup, launcher and install script, a uv venv with all Python packages, zynthian's
  jalv fork, websocket-server bundled, the Qt UI with ZYNTHIAN_UI=qt (Tk where the tree has none),
  no processes left after a session restart (`17d92159f`, `4f67820d1`, `7c3637e99`, `0b54a6662`,
  `004c9c959`, `8953b4aa3`, `59ad82c54`, `2997b409f`).
- **PipeWire:** port aliases kept locally when JACK refuses them, all physical audio ports without
  system ports, the main output setting with hardware outputs found by number (`2a9f1ecc8`,
  `d55d70144`, `9bfefcb60`).
- **Engines on read-only data:** Organelle abstractions and pd's system externals found, a writable
  copy of Aeolus' stops, jack_capture from PATH, plugin GUIs on demand with jalv.gtk3 -H
  (ZYNTHIAN_NATIVE_GUI) (`a7a724943`, `1c9dc6b07`, `001602abe`, `3d5bb98bc`, `70027dc2f`).
- **LV2 widgets:** the built-in widgets' directory from zynthian_paths, zynthian-ui's lv2 bundles on
  LV2_PATH, user and external widgets in $ZYNTHIAN_PLUGINS_DIR/lv2-widgets (`84f5182f3`,
  `81f1f104d`, `4d769ae31`). Docs: [zynthian-widgets.md](../zynthian-widgets.md).
- **OSC status query** /STATUS/BUSY: what zynthian is busy with, for tools (`7e89813a5`,
  `9bf0a5046`). Docs: [osc-interface.md](../osc-interface.md).

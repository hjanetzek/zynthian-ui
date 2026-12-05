# Changelog: 08-ctrldev, controller drivers

What strand 08 of `main` changes, newest entry first: where controller drivers come from and how
they connect (user driver folders, `ZYNTHIAN_CTRLDEV_PATH`, HID drivers), the DrivenByMoss (DBM)
drivers (adapter, base driver, controllers, settings, `docs/dbm/`), and their parts on zynthian's
chain control grid and the Qt UI: the host's parameter pages and the controller's views on
zynthian's screens. Without DrivenByMoss (the drivenbymoss package, or `DBM_PYTHON_DIR` /
`DBM_LIBRARY`) the DBM drivers don't load and their tests skip. Needs strands 03 (zynthian_paths),
05 (the chain controller pages, the control grid model) and 07 (PATTERN_EDITOR_WINDOW; guarded).
Marker `strand/08-ctrldev`; this file is the strand's last commit (see [README.md](README.md)).

## 2026-12-05: rebased onto tomita c615f57d6 (for testing): upstream 050b3e2e releases the autoconnect lock in finally as our commit did; it keeps the HID claims and the deferred connect for a missing zmip port, reworded "autoconnect: HID drivers keep their device's MIDI ports; a missing zmip port defers the connect", see rebase-onto-tomita-2026-12-05.md

## 2026-11-29: strands 04-ctrldev and 08-dbm merged into 08-ctrldev: 04's driver commits moved above 07, before the grid and view commits; no conflicts, the same tree; the two changelogs merged here (entries marked 04 / 08)

- `61f753b3f` ctrldev: load user drivers without a link in the code tree
- `29e0c8332` Controller drivers from other folders (ZYNTHIAN_CTRLDEV_PATH); PipeWire MIDI port uids
- `ed46e25c3` ctrldev manager: HID drivers, loaded without a MIDI port
- `108e7aa56` autoconnect: HID drivers keep their device's MIDI ports; a missing zmip port defers the connect
- `d84f012ca` DrivenByMoss drivers: the zynthian adapter, the base driver and the first controllers
- `f0c48583e` docs/dbm: the DrivenByMoss drivers' CPU profile
- `b7e8b1e12` DrivenByMoss drivers: Ableton Push 1, 2 and 3
- `cc5b492f6` DrivenByMoss drivers: settings for zynthian's UI (get_settings, set_setting, settings_revision)
- 05's controller settings read `ctrldev_manager.hid_drivers` through `getattr` (guarded), so
  they don't need the drivers below them.

## 2026-11-28 (08): DrivenByMoss drivers: zynthian's ZS3s as the host's snapshots (JAM snapshot view, model.zs3_snapshots); the page surface on Select + CONTROL

- `fa08bd0b4` dbm: zynthian's ZS3s as the host's snapshots (JAM snapshot view)
- `cea2b9921` dbm: snapshots: model.zs3_snapshots (dbm_host takes a DAW's snapshots as its own); JAM end-to-end test; Select + CONTROL for the page surface

## 2026-11-27 (04): rebased onto tomita 26c42c46: one conflict in the HID drivers commit (their states in the MIDI capture state next to upstream's converter routes); see rebase-onto-tomita-2026-11-27b.md

## 2026-11-26 (04, 08): rebased onto tomita e2f423d33: no conflicts (upstream's APC40 fix e2f423d3 merges); see rebase-onto-tomita-2026-11-26.md

## 2026-11-26 (08): the DrivenByMoss drivers' grid and view parts, moved from drivenbymoss-rust (2026-11-06..25; the drivers themselves were in strand 04)

- `94c388723` DrivenByMoss drivers: chain control's grid as the host's pages
- `189eb450c` DrivenByMoss drivers: the controller's views on zynthian's screens (ControllerView, ClipEditWindow)
- `375327eb7` docs: chain controller pages, control grid, controller settings and DrivenByMoss docs without branch names and local paths

## 2026-11-26 (04): the DrivenByMoss drivers, moved from drivenbymoss-rust (2026-11-06..25, 51 imported + 7 integration commits squashed; their grid and view parts in strand 08)

- `d84f012ca` DrivenByMoss drivers: the zynthian adapter, the base driver and the first controllers
- `f0c48583e` docs/dbm: the DrivenByMoss drivers' CPU profile
- `b7e8b1e12` DrivenByMoss drivers: Ableton Push 1, 2 and 3
- `cc5b492f6` DrivenByMoss drivers: settings for zynthian's UI (get_settings, set_setting, settings_revision)

## 2026-11-20 (04): rebased onto tomita 0c1098a68: no conflict; upstream's SysEx identity autoload (07793ae7) and CC feedback broker (d6d08865) merge with the driver folders and HID drivers (HID drivers have no zmip: no identity requests); see rebase-onto-tomita-2026-11-20c.md

## 2026-11-20 (04): the strand when the changelog started

4 commits on strand 03, written 2026-11-02 to 2026-11-08.

- **Driver folders:** user drivers load without a link in the code tree; drivers from other
  folders through ZYNTHIAN_CTRLDEV_PATH (used for DrivenByMoss); PipeWire MIDI port uids
  (`61f753b3f`, `29e0c8332`).
- **HID drivers:** loaded without a MIDI port, keeping their device's MIDI ports; the autoconnect
  lock is released when a connect raises (`ed46e25c3`, `108e7aa56`).

# Changelog: ctrldev, controller drivers

What strand ctrldev of `main` changes, newest entry first: where controller drivers come from and how
they connect (user driver folders, `ZYNTHIAN_CTRLDEV_PATH`, HID drivers), the DrivenByMoss (DBM)
drivers (adapter, base driver, controllers, settings, `docs/dbm/`), and their parts on zynthian's
chain control grid and the Qt UI: the host's parameter pages and the controller's views on
zynthian's screens. Without DrivenByMoss (the drivenbymoss package, or `DBM_PYTHON_DIR` /
`DBM_LIBRARY`) the DBM drivers don't load and their tests skip. Needs strands port (zynthian_paths),
tkabs (the chain controller pages, the control grid model) and qt (PATTERN_EDITOR_WINDOW; guarded).
Marker `strand/ctrldev`; this file is the strand's last commit (see [README.md](README.md)).

## 2026-12-18: rebased onto tomita 9c0ac5597: conflict in the user driver folders (upstream's 6c8346a86 registers zyngine.ctrldev_user itself: our setup_user_ctrldev_package() dropped, ctrldev_user_dpath from zynthian_paths; ZYNTHIAN_CTRLDEV_PATH folders kept); see rebase-onto-tomita-2026-12-18.md

## 2026-12-17: placed from dev: DrivenByMoss host pages in Grid mode, a press selects its cell, the JAM end-to-end test on both surfaces

- `a8615eb8b` DrivenByMoss host pages: Grid mode (the Grid layout's rows of 6)
- `f6518307a` tests/dbm: host page show lines for both bindings (HostPageShow.layout)
- `450ea27ee` DrivenByMoss host pages: docs on HostPageShow's layout field
- `50c85f616` DBM Grid mode: a press selects its cell on the screen, the screen's cell is the selected one
- `293553b52` tests/dbm: the JAM end-to-end test on both full surfaces (8 x 6 and the Grid layout)

## 2026-12-15: squashed: 13 commits into 2 chunks (the old commits are kept at tag orig/ctrldev-2026-12-15 in the backup repository; the hashes in the older entries name the chunk each commit went into); rebased onto tomita 1c11b55a4: no conflicts; see rebase-onto-tomita-2026-12-15.md

- `a680deec1` Controller drivers: user driver folders, ZYNTHIAN_CTRLDEV_PATH, HID
- `b0c2746b9` DrivenByMoss drivers: adapter, Push, host pages, views, snapshots

## 2026-12-05: rebased onto tomita c615f57d6 (for testing): upstream 050b3e2e releases the autoconnect lock in finally as our commit did; it keeps the HID claims and the deferred connect for a missing zmip port, reworded "autoconnect: HID drivers keep their device's MIDI ports; a missing zmip port defers the connect", see rebase-onto-tomita-2026-12-05.md

## 2026-11-29: strands 04-ctrldev and 08-dbm merged into 08-ctrldev: 04's driver commits moved above 07, before the grid and view commits; no conflicts, the same tree; the two changelogs merged here (entries marked 04 / 08)

- `a680deec1` ctrldev: load user drivers without a link in the code tree
- `a680deec1` Controller drivers from other folders (ZYNTHIAN_CTRLDEV_PATH); PipeWire MIDI port uids
- `a680deec1` ctrldev manager: HID drivers, loaded without a MIDI port
- `a680deec1` autoconnect: HID drivers keep their device's MIDI ports; a missing zmip port defers the connect
- `b0c2746b9` DrivenByMoss drivers: the zynthian adapter, the base driver and the first controllers
- `b0c2746b9` docs/dbm: the DrivenByMoss drivers' CPU profile
- `b0c2746b9` DrivenByMoss drivers: Ableton Push 1, 2 and 3
- `b0c2746b9` DrivenByMoss drivers: settings for zynthian's UI (get_settings, set_setting, settings_revision)
- 05's controller settings read `ctrldev_manager.hid_drivers` through `getattr` (guarded), so
  they don't need the drivers below them.

## 2026-11-28 (08): DrivenByMoss drivers: zynthian's ZS3s as the host's snapshots (JAM snapshot view, model.zs3_snapshots); the page surface on Select + CONTROL

- `b0c2746b9` dbm: zynthian's ZS3s as the host's snapshots (JAM snapshot view)
- `b0c2746b9` dbm: snapshots: model.zs3_snapshots (dbm_host takes a DAW's snapshots as its own); JAM end-to-end test; Select + CONTROL for the page surface

## 2026-11-27 (04): rebased onto tomita 26c42c46: one conflict in the HID drivers commit (their states in the MIDI capture state next to upstream's converter routes); see rebase-onto-tomita-2026-11-27b.md

## 2026-11-26 (04, 08): rebased onto tomita e2f423d33: no conflicts (upstream's APC40 fix e2f423d3 merges); see rebase-onto-tomita-2026-11-26.md

## 2026-11-26 (08): the DrivenByMoss drivers' grid and view parts, moved from drivenbymoss-rust (2026-11-06..25; the drivers themselves were in strand 04)

- `b0c2746b9` DrivenByMoss drivers: chain control's grid as the host's pages
- `b0c2746b9` DrivenByMoss drivers: the controller's views on zynthian's screens (ControllerView, ClipEditWindow)
- `b0c2746b9` docs: chain controller pages, control grid, controller settings and DrivenByMoss docs without branch names and local paths

## 2026-11-26 (04): the DrivenByMoss drivers, moved from drivenbymoss-rust (2026-11-06..25, 51 imported + 7 integration commits squashed; their grid and view parts in strand 08)

- `b0c2746b9` DrivenByMoss drivers: the zynthian adapter, the base driver and the first controllers
- `b0c2746b9` docs/dbm: the DrivenByMoss drivers' CPU profile
- `b0c2746b9` DrivenByMoss drivers: Ableton Push 1, 2 and 3
- `b0c2746b9` DrivenByMoss drivers: settings for zynthian's UI (get_settings, set_setting, settings_revision)

## 2026-11-20 (04): rebased onto tomita 0c1098a68: no conflict; upstream's SysEx identity autoload (07793ae7) and CC feedback broker (d6d08865) merge with the driver folders and HID drivers (HID drivers have no zmip: no identity requests); see rebase-onto-tomita-2026-11-20c.md

## 2026-11-20 (04): the strand when the changelog started

4 commits on strand 03, written 2026-11-02 to 2026-11-08.

- **Driver folders:** user drivers load without a link in the code tree; drivers from other
  folders through ZYNTHIAN_CTRLDEV_PATH (used for DrivenByMoss); PipeWire MIDI port uids
  (`a680deec1`, `a680deec1`).
- **HID drivers:** loaded without a MIDI port, keeping their device's MIDI ports; the autoconnect
  lock is released when a connect raises (`a680deec1`, `a680deec1`).

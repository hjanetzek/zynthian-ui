# Rebase of main onto origin/tomita c615f57d, for testing (2026-12-05)

`main` ab1f75669 (tomita 001ee44dc + 8 strands + 5 unplaced commits) rebased onto `origin/tomita`
c615f57d6: 8 upstream commits, 8 files, +324/−44 (docs/upstream-tomita-changes-2026-12-05.md).
Basis: docs/rebase-onto-tomita-2026-12-03.md. Procedure: docs/rebasing-onto-upstream.md, on the
branch `rebase-tomita-2026-12-05` in its own worktree (`zynthian-ui-rebase`). Backup tag:
`backup/main-pre-rebase-2026-12-05` = ab1f75669.

A rebase for testing: the 5 unplaced commits of main (the base VM tools and docs, the CI dispatch
to nura-builds) stay on top in their order, the follow-ups and these notes after them, unplaced
too.

## Steps

1. `main` was still ab1f75669. `packaged` (ebad56eb5, the old top of main, now strand 10's top
   inside main's history) would have been moved by `--update-refs`: kept as the tag
   `backup/packaged-ebad56eb5`, the branch deleted (to be restored by the main session).
   The other sessions' worktree branches (`electra-ui`, `electra-theme`, `enterprise-lcars`, the
   two `fix/*` PR branches) are checked out elsewhere: not moved.
2. `git -c rerere.enabled=false rebase --update-refs origin/tomita`: 627 commits, none dropped,
   five conflicts (below), the 8 markers moved.
3. One more rewrite: 06's "jalv: log the -B check's time and starts without a bundle list" no
   longer adds `monotonic` to the `sleep` import (upstream b7bf1201 imports it on its own line;
   ruff F811), amended in place.
4. Changelogs: `strand-changelog.sh` with entries for 01, 06 and 08 (it runs again now: only one
   upstream-candidates commit). The 08 commit reworded (below) kept its old hash (the remap
   matches the subject): set by hand in `08-ctrldev.md` (fixup of the changelog commit), then
   `strand-changelog.sh` again for the hashes above it. Unmapped and left as they were: the
   retired 02-tkfix commits (archived outside main), five hashes in upstream-candidates and one
   in 01-upstream.md that no commit of main has had for earlier rebases.

## Conflicts, by strand

Five, resolved by hand (no rerere).

| Strand | Commit | Conflict | Resolution |
|---|---|---|---|
| 01 | "jalv engine: a jalv that exits or hangs at start fails the engine start" | class attributes of `zynthian_engine_jalv_base`: upstream b7bf1201/c615f57d added `dyn_range_ctrls` / `dyn_range_labels`, ours `proc_start_timeout`; the imports (`from time import monotonic` next to our `Timer`) merged | both |
| 01 | "autoconnect: notes played through the UI zmip reach zynseq's pattern recording" | `_midi_autoconnect()`: upstream 050b3e2e added `port.aliases and` to the zynseq input exclusion loop, which our commit moves into `route_zynseq_record_inputs()` | ours, with upstream's guard in `route_zynseq_record_inputs()` (the lost-upstream check finds it there: "arrived") |
| 06 | "jalv engine: start jalv with the plugin's bundles only (jalv -B)" | the imports (`run`, `DEVNULL`) next to upstream's `monotonic` | both |
| 06 | "jalv engine: log how crashed or hung jalvs ended; no spinning on a dead jalv" | the imports (`TimeoutExpired`) | both |
| 08 | "autoconnect: the lock released when a connect raises; HID drivers keep their device's MIDI ports" | upstream 050b3e2e made the same lock change (`try`/`finally` around `_update_hw_midi_ports` / `_midi_autoconnect` / `_audio_autoconnect`) | upstream's version (its docstrings, comments, `return` without value); the commit keeps the HID claims (`get_port_dev_id`, `hid_claimed_midi_dev_ids`, the MIDI connect after a HID driver load) and the deferred connect for a missing zmip port, reworded "autoconnect: HID drivers keep their device's MIDI ports; a missing zmip port defers the connect" (author date kept) |

`zynthian_controller.py` (upstream b7bf1201, c615f57d, a8643374) merged cleanly with 01's
notAutomatic commit: `get_state()` skips triggers and engine-range controllers, then not-automatic
ones.

## Upstream changes lost in moved code

`refactor_report.py --lost-upstream 001ee44dc c615f57d6 <top>`: 0 lost, 0 partly lost, 0
reverted, 0 changed. Arrived 1 (050b3e2e's alias guard, in `route_zynseq_record_inputs()`, above),
kept 58 hunks, 10 format-only. Upstream's SysEx option (6f42cb24) sits in the Tk options code that
strand 05 left in `zynthian_gui_midi_config.py` (05 moved the device list, not the options): kept.

## Dynamic range controllers and the Qt UI

Upstream b7bf1201 / c615f57d: the jalv engine sets a controller's range, value and labels from the
plugin (`set_engine_range()` → `set_options()`, which sets `is_dirty`). Chain control's controller
slots (`zynqt/screens/control.py`) re-read everything from the controller on `is_dirty`: they
follow. The control grid's `ValueWatcher` (shared with Tk's grid, `zynthian_control_grid_data.py`)
compared only the value: follow-up below. Nothing in our strands reads the module global `world`
in the new code (`get_plugin_ports()` serves strand 06's lazy world). `-p` and our `-B` are both
inserted after the jalv binary; `set_command_bundles()` removes only `-B` and its value.

## Follow-ups (on top, unplaced)

| Commit | Strand (suggested) | What | Test |
|---|---|---|---|
| 01d05892e "Qt MIDI input devices: the "SysEx to chains" option (upstream 6f42cb24)" | 07 | the Qt device options offer the toggle after "MIDI Clock Source", with Tk's text; not for outputs | `tests/unit/test_qt_midi_device_sysex.py` |
| 2156e2e24 "Control grid: a cell changes with its controller's range and labels, not only its value" | 05 | `ValueWatcher` compares the value with range, labels, toggle and trigger flags | `test_watcher_sees_an_engine_range_change_at_the_same_value` (`tests/unit/test_control_grid_data.py`) |

## Dependencies (nura-builds)

- **zyncoder**: upstream 6f42cb24 calls `zmip_set_flag_sysex` / `zmip_get_flag_sysex` unguarded
  (snapshot save and load, MIDI input reset, the option): a libzyncore without zyncoder bb7271f
  raises AttributeError. Local zyncoder `nura` lacks it: rebase it onto zyncoder's tomita
  (its 4 commits cherry-pick cleanly onto ac366d1) and bump the zyncoder and zyncoder-hw packages.
- **zynthian-jalv**: dynamic range controllers need zynthian/jalv ade5ab3 (`-p` prints output
  changes, merge 7e372cb); hjanetzek/jalv `nura` 78bd4482 lacks it: without it `-p` prints
  nothing, those controllers stay nudges (jalv and jalv.gtk3 accept `-p`: no start failure).
- zynthian-ui itself: no recipe change (no new files or modules).

## Checks

- Markers: 01 92deff436, 03 db9293a94, 05 6250d945c, 06 bfe8c4358, 07 fd67320d3, 08 87ff2c1a6,
  09 3ade14cff, 10 a44de4332 (after the changelog updates; unchanged by the follow-ups and these
  notes, which sit above).
- `strand-check.sh origin/tomita strand/10-docs <markers>`: ok (01: 78 commits; 03: 46; 05: 56;
  06: 32; 07: 303; 08: 14; 09: 50; 10: 43). Above 10: the 5 unplaced commits, the 2 follow-ups,
  these notes.
- No Claude-Session lines in 01; 01 sits directly on tomita c615f57d (`strand/01-upstream~78`).
  01's CI commit (`ref: tomita` for zyncoder in tests.yml) applies unchanged.
- `ruff check --select F` (by file, rule and message) against main ab1f75669: 720 → 723 before the
  F811 fix, 722 after; the two remaining new ones are upstream 6f42cb24's own (F541, f-strings
  without placeholders for "SysEx to chains" in `zynthian_gui_midi_config.py`, as in tomita).
- The host had OpenGL (render node present).
- Tests in an overlay of the base VM (`/mnt/ssd860/qemu/rebase-1205`, `test_vm.sh -b`, SSH 2400,
  removed afterwards), with zyncoder's tomita (ac366d1, with bb7271f) plus the 4 commits of
  zyncoder `nura` synced as the VM's zyncoder (the local checkout lacks bb7271f). `run all` at the
  top (follow-ups; the changelog updates came after, docs only): default 1727 passed, 4 skipped,
  30 xfailed; gui 1731 passed, 30 xfailed; native 379 passed, 17 xfailed, among them upstream's 5
  `test_sysex_*` router tests (the failing CI test at 001ee44d). `run default` at the strand tops
  with conflicts: 01 1170 passed, 4 skipped, 30 xfailed; 06 1375 passed, 5 skipped, 30 xfailed;
  08 1724 passed, 4 skipped, 30 xfailed.
- Qt UI in an overlay pair of its own (`qemu_compare.sh -b -d /mnt/ssd860/qemu/rebase-1205-cmp`,
  SSH 2410/2411, removed afterwards), libzyncore rebuilt in the Qt VM from that zyncoder (the
  package's lacks the SysEx flag), the branch synced with `sync_ui.sh -V -R`: ready after 3.3 s;
  "900-Test/001-Parity Test" loads (Dexed, MiniOPL3, Fabla); Main menu, MIDI Input, "Midi
  Through": "☐ SysEx to chains" after "MIDI Clock Source", toggled on (shown ☒) and off again, no
  errors.

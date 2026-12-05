# Rebase of main onto origin/tomita 1132870f, for testing (2026-11-30)

`main` 2af85f292 (tomita 93399851b + 8 strands + 13 unplaced commits) rebased onto `origin/tomita`
1132870f6: 9 upstream commits, 12 files, +258/−59 (docs/upstream-tomita-changes-2026-11-30.md).
Basis: docs/rebase-onto-tomita-2026-11-29b.md. Procedure: docs/rebasing-onto-upstream.md, on the
branch `rebase-tomita-2026-11-30` in its own worktree (`zynthian-ui-rebase`). Backup tag:
`backup/main-pre-rebase-2026-11-30` = 2af85f292.

A rebase for testing: the 13 unplaced commits of main (the chain MIDI fix, its second "docs:
upstream candidates" commit, the 11 enterprise/LCARS and launcher commits) stay on top in their
order, the follow-ups and these notes after them, unplaced too; the user sorts them into strands.

## Steps

1. `packaged` (b2b4a3cba = `strand/10-docs`, inside the rebased range) set aside as tag
   `backup/packaged-b2b4a3cba` and the branch deleted, so `--update-refs` doesn't move it (to be
   restored by the main session). `enterprise-lcars` (2af85f292, checked out in the worktree
   `zynthian-ui-enterprise`) isn't moved by the rebase; its counterpart on the branch is 9698d6ae5.
2. `git -c rerere.enabled=false rebase --update-refs origin/tomita`: 603 commits, none dropped,
   two conflicts (below), the 8 markers moved.
3. The upstream commits' impact (docs/upstream-tomita-changes-2026-11-30.md), the lost-upstream
   check, the follow-ups on top.
4. Changelogs: not updated. `strand-changelog.sh -b origin/tomita -e "strand/05-tkabs=..."` stops
   at the second upstream-candidates commit (da7f2aeb0 "docs: upstream candidates: audio effects get
   the chain's MIDI without MIDI tools", a conflict with the remapped living commit, as expected
   until it is sorted): aborted, the branch unchanged. The changelogs' hashes are those of before
   the rebase; run it with 05's entry (the two conflicts) once the commits are placed.

## Conflicts, by strand

Two, both in 05, resolved by hand (no rerere).

| Strand | Commit | Conflict | Resolution |
|---|---|---|---|
| 05 | "Audio input list, ALSA input controls, MIDI device drivers as module functions" | `zynthian_gui_audio_in.py`: upstream 54c1acd3 replaced the channel lookup by `engine.get_io_ctrl_list([sel_chan], "input")` (with an error log) in the code the commit moves to `zynthian_audio_out_data.alsa_input_controls()` | the commit's side in the Tk file (upstream's only hunk in that file was the conflicting one); upstream's lookup and log ported into `alsa_input_controls()`, its now unused `from time import sleep` dropped |
| 05 | "MIDI learn: binding display, CC modes and note range learning as a shared module" | `zynthian_gui_control.py`, 3 hunks: upstream #1819 (2620c85d, 16dc9641) gave the CC mode entries, the unlearn entries and the CC mode list info texts and a help page, in the code the commit replaces by `cc_mode_label()`, `unlearn_label()` and `CC_MODES` | both: the module's helpers with upstream's `[param, info]` values (`info["cc_mode"]`, `info["cc_range"]`, the unlearn texts) and `help_fpath="midi_cc_relative_learn.html"` |

## Upstream changes lost in moved code

`refactor_report.py --lost-upstream 93399851b 1132870f6 <top>`: 0 lost, 0 partly lost, 0 reverted,
0 re-added; 6 hunks "changed", all the two resolutions above (2620c85d's CC mode entries now
through `cc_mode_label()`, "upstream's edit is there"; 54c1acd3's lookup in
`alsa_input_controls()`, the log naming the port instead of the list row); 44 kept at their place,
1 format-only.

## Follow-ups (on top, unplaced)

| Commit | Strand (suggested) | What | Test |
|---|---|---|---|
| 7dacc9acf "Control options: the info texts and help pages in the shared MIDI learn module" | 05 | #1819's texts (also the inline ones) as `CONTROL_OPTION_INFO`, the page names as `CONTROL_OPTIONS_HELP` / `CC_MODE_HELP` in `zynthian_midi_learn_data`; the Tk screen uses them, its options unchanged | `test_midi_learn_option_info.py` |
| b1731c6dc "qt: control options with zynthian_gui_control's info texts and help pages (upstream #1819)" | 07 | the Qt control options' entries with the texts and icons; `show_options(..., help_fpath)`, the option screen keeps it, `ZynUI._help_topic` puts it first (other menus: option.html, selector.html) | `test_qt_control_options_help.py`; `test_qt_zctrl_pages.py`'s UI stand-in takes `help_fpath` |
| 176742238 "qt: MIDI learn and unlearn of controllers without processor (upstream bff98251)" | 07 | `ChainControl._midi_cc` and the options' Unlearn: `clear_zctrl_midi_binding(zctrl)` | `test_qt_midi_learn_mode.py` (2 new) |
| 168da82d6 "qt: audio levels of a soundcard input start on their first page (upstream 54c1acd3)" | 07 | `_set_current_screen("alsa_mixer", params)`: `current_screen_index = 0` with a subset | `test_qt_alsa_mixer_subset.py` |
| 826db3b9d "qt: admin: Audio Levels when no switch shows them (upstream 1132870f)" | 07 | `Admin.audio_levels_entry()` in the AUDIO section | `test_qt_admin_audio_levels.py` |

Open (issues log): the Qt audio output list has no long press for the output levels (Tk's bold
press, now `get_io_ctrl_list(chans, "output")`); the zynthian-help pin in nura-builds predates
`control_options.html` and `midi_cc_relative_learn.html`.

## Checks

- Markers after the rebase: 01 5adba32c0, 03 ff13a41fc, 05 0ee1cdb13, 06 ed95f7d1c, 07 43b0b988a,
  08 5b2e408e1, 09 a96d76a07, 10 9a9ecca67 (unchanged by the follow-ups, which sit above).
- `strand-check.sh origin/tomita strand/10-docs <markers>`: ok (01: 73 commits; 03: 46; 05: 53;
  06: 31; 07: 286; 08: 14; 09: 47; 10: 40). Above 10: the 13 unplaced commits, the 5 follow-ups,
  these notes (strand-check over the whole branch complains about the second upstream-candidates
  commit until it is sorted).
- No Claude-Session lines in 01; 01 sits directly on tomita 1132870f (no conflict in it).
- `ruff check --select F` (by file, rule and message) against main 2af85f292: 722 → 719, nothing
  new (gone: upstream's own F401 in `zynthian_gui_audio_out.py` and two F541 in
  `zynthian_gui_control.py`).
- Outside `docs/`, the tree differs from 2af85f292 by the 9 upstream commits, the port into
  `alsa_input_controls()` and the 5 follow-ups.
- Tests in a test VM of its own (`/mnt/ssd860/qemu/rebase-1130-test`, port 2272, deleted
  afterwards): `run all` at the follow-ups' top: default 1638 passed, 42 skipped, 30 xfailed; gui
  1642 passed, 38 skipped, 30 xfailed; native 375 passed, 17 xfailed (the first run had 3 failures
  in `test_qt_zctrl_pages.py`: its UI stand-in's `show_options` without `help_fpath`, fixed in the
  Qt help commit). `run default` at the 05 top (the strand with the conflicts): 1289 passed,
  7 skipped, 30 xfailed.
- Qt UI in a compare pair of its own (`/mnt/ssd860/qemu/rebase-1130-compare`, 2276/2277, webconf
  8176/8177, deleted afterwards), the branch synced with `sync_ui.sh -V`, `ZYNTHIAN_QT_THEME=enterprise`:
  starts, the enterprise theme (Antonio, the LCARS frame) shown, "900-Test/001-Parity Test" loads
  (Dexed, MiniOPL3, Fabla); a bold press on Dexed's Cutoff opens the control options with their info
  texts and icons, HELP opens control_options.html (copied from zynthian-help tomita into the VM: the
  image's zynthian-help predates it). The admin menu has no Audio Levels entry there, correctly: the
  V5 wiring has SCREEN_ALSA_MIXER on a switch.

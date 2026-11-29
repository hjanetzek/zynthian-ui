# Rebase of main onto origin/tomita e5403431 (2026-11-29)

`main` cde3724a8 (tomita 046817e46 + 8 strands, nothing unplaced) rebased onto `origin/tomita`
e5403431f: 7 upstream commits, 117 files, +844/−109 (docs/upstream-tomita-changes-2026-11-29.md).
Basis: docs/rebase-onto-tomita-2026-11-28.md. Procedure: docs/rebasing-onto-upstream.md, on the
branch `rebase-tomita-2026-11-29` in its own worktree (`zynthian-ui-rebase`),
`git -c rerere.enabled=false rebase --update-refs origin/tomita` (the recorded resolutions were
not checked against this base). Backup tag: `backup/main-pre-rebase-2026-11-29` = cde3724a8.

## Impact analysis (before the rebase)

Files of each upstream commit that our series also changes (`git diff --name-only 046817e46
main`), the strands touching them and what the Qt UI needs.

| Upstream | Files we change too (our strands) | Expected | Qt UI / recipe |
|---|---|---|---|
| 8a24339c MIDI learn mode (#1855) | `zynthian_gui_control.py` (01, 03, 05) | clean (`toggle_midi_learn` was never moved; `zynthian_midi_learn_data.py` has the display part only) | the Qt `toggle_midi_learn` has the old engine-code check: follow up (`chain_id is None`) |
| 1461cbfe learn colour per control screen (#1856) | `zynthian_gui.py` (01, 03, 05, 06, 07), `zynthian_gui_control.py`, `zynthian_gui_controller.py` (05) | clean (05 changes the controller elsewhere) | no bug: the Qt colour comes from the screen's own mode, tempo maps to chain control |
| 17e9cca3 zynseq chance on x86-64 | none | clean | native: package rebuild only; check a factory snapshot's sequence in the Qt VM |
| e4ac1b64 TTS volume key | `zynthian_tts.py` (03) | clean | Qt has no TTS |
| 4fa0cd85 ZS3 cursor (#1857) | `zynthian_gui_zs3.py` (01) | conflict: 01's "zynthian_gui_zs3: reset the cursor before filling the list, not after" is the same change | the Qt ZS3 screen already resets before filling |
| a952f875 copyright headers | 44 of its 110 files (01, 03, 05, 06, 08 and others) | conflicts only where our commits change the first lines (imports right under a header that upstream adds); our shared modules carry no notice of the files their code came from | none |
| e5403431 deadlock (busy screen, `update_idletasks`) | `zynthian_gui.py`, `zynthian_gui_chain_manager.py` (01, 05), `zynthian_side_chain.py` (05) | clean (05 kept `busy_screen_update` and the canvas scrolling in the Tk files) | nothing to map: the Qt UI doesn't use `screen_lock`, its busy overlay is polled in the GUI thread, no Tk idle callbacks; no waits for the GUI thread from a lock holder (2026-11-28 notes, "Qt UI and the main-thread change") |

## Conflicts, by strand

Two, both resolved by hand (no rerere).

| Strand | Commit | Conflict | Resolution |
|---|---|---|---|
| 01 | zynthian_gui_zs3: reset the cursor before filling the list, not after | upstream 4fa0cd85 made the same change (the `self.index = 0` line moved up), ours adds a comment above it | upstream's line (no comment); the commit keeps only its test `tests/unit/test_gui_zs3.py`, its message says so. Committed with its original author date (a `git commit` in the stop had written a new one, which strand-changelog.sh can't map: fixed with an exec step) |
| 03 | Make all directories configurable through environment variables | `zynthian_headless.py`: a952f875's new header (the file had none) above our `zynthian_paths` import | header-only: both, upstream's header first |

Header-only conflicts: 1 (03). The other 43 files of a952f875 that our series changes merged
cleanly; every line a952f875 added is in the rebased tree at its place (checked per file:
`git show a952f8754 -- F` added lines against `HEAD:F`). No commit dropped (581 before and after).

## Upstream changes lost in moved code

`refactor_report.py --lost-upstream 046817e46 e5403431f <top>`: 0 lost, 0 partly lost, 0
changed, 0 reverted; 15 hunks kept at their place, 80 format-only hunks (a952f875's headers: 77,
e5403431's comments: 3). The format hunks are header lines: none is in code our series moved (the
headers stay in the Tk files; the shared modules have their own), and the per-file check above
found all of them. The moved-code question for headers is the copyright of the shared modules,
below.

## Copyright of the shared modules

a952f875 brings each upstream file's notice up to date (years 2026, addresses). Our modules with
code moved out of upstream files:

- `zyngui/zynthian_websocket.py` (05, from `zynthian_gui.py`): has the notice, equal to upstream's
  `zynthian_gui.py` line. Unchanged.
- The UI-independent modules of strand 05 had **no** copyright line, although their header names
  the upstream file their code came from. Added, as a plain copy of the origin file's notice in
  e5403431 (one line per author), in 05 "zyngui: shared modules: the copyright notice of the files
  their code came from":
  - `Copyright (C) 2015-2026 Fernando Moyano <jofemodo@zynthian.org>`: `zynthian_admin_settings.py`
    (admin), `zynthian_audio_file_data.py` (widget_audio_file), `zynthian_audio_out_data.py`
    (audio_out, audio_in), `zynthian_control_xy_data.py` (control_xy), `zynthian_file_data.py`
    (file_selector), `zynthian_launcher_data.py` (mixer), `zynthian_midi_config_data.py`
    (midi_config), `zynthian_midi_learn_data.py` (control, controller, midi_key_range),
    `zynthian_midi_recorder_data.py` (midi_recorder), `zynthian_pated_data.py` (pated_notes,
    pated_base), `zynthian_pated_smf.py` (pated_base), `zynthian_wiring.py` (zynthian_gui),
    `zyngine/zynthian_snapshot_files.py` (gui_snapshot);
  - `zynthian_chain_graph.py`: `Copyright (C) 2025-2026 Fernando Moyano` (chain_manager's line);
  - `zynthian_euclidseq_data.py`, `zynthian_organelle_data.py`: `Copyright (C) 2025 Ronald Summers
    <ronfsum@gmail.com>` (widget_euclidseq, widget_organelle);
  - `zynthian_sooperlooper_data.py`: `Copyright (C) 2022-2026 Brian Walton <riban@zynthian.org>`;
  - `zynthian_widget_data.py`: Fernando Moyano (control, envelope) and Ronald Summers (filter);
    `zynthian_widget_drawbar.py` has no notice.
- `zyngui/zynthian_help.py` (07, from `zynthian_gui.show_help` and `zynthian_gui_help.py`): the
  same, Fernando Moyano's line, in 07 "zynthian_help: the copyright notice of zynthian_gui /
  zynthian_gui_help".
- Not changed: our own new modules without moved code (`zynconf/zynthian_paths.py`,
  `zyngine/zynthian_pty_drain.py`, `zyngui/zynthian_control_grid_data.py`,
  `zyngui/zynthian_power_control.py`, `zyngui/zynthian_cuia_list.py`: a hand-kept list of
  zynthian_gui's CUIA names, not code) and those with our own notice (`zynthian_zctrl_pages.py`,
  `zynthian_ctrldev_settings_data.py`, `zynthian_pipewire_ports.py`, the DBM drivers). Proposal
  for later: a line of our own (`Copyright (C) 2026 Hannes Janetzek`) next to the copied ones in
  the modules that are mostly new code, and a notice for the five without any; left to the author.

## Fixes and follow-ups for upstream's changes

| Strand | Commit | Why |
|---|---|---|
| 05 | zyngui: shared modules: the copyright notice of the files their code came from | a952f875, above |
| 07 | zynthian_help: the copyright notice of zynthian_gui / zynthian_gui_help | a952f875, above |
| 07 | qt: MIDI learn: processors without a chain learn global bindings (upstream 8a24339c) | the Qt chain control started global learning only for MX / AM: tempo and the audio player learned in chain mode, showed "Chain MIDI learn" and bound nothing (`_midi_cc` needs the processor's chain). Now `chain_id is None`, as Tk; `tests/unit/test_qt_midi_learn_mode.py` (TP and AP fail without the fix). Not copied: Tk's new mode cycling when another controller is pressed while learning (the Qt screen keeps the mode) |
| 10 | docs: upstream candidates: 690001a5 taken upstream (4fa0cd85) | the row's status; its Qt note was stale (the Qt ZS3 screen resets before filling) |

Placed with `strand-place.sh -b origin/tomita` (05, 07) and a fixup of the living
upstream-candidates commit; hashes remapped with `strand-changelog.sh`, rebase entries in 01 and
03's changelogs.

## Static check: ruff F rules

`uvx -q ruff@0.8.4 check --select F --output-format concise` (the repository's ruff config),
compared by file + rule + message (no line numbers): old base 046817e46 648, new base e5403431f
648 (the same set), main before the rebase 722, the top 722: the same set as main, **nothing
new** from the conflict resolutions or the follow-ups.

## Checks

strand-check.sh over the whole range: ok (01: 71, 03: 46, 05: 53, 06: 31, 07: 284, 08: 14, 09:
47, 10: 38+ commits; nothing above `strand/10-docs`). Strand 01 has no Claude-Session lines and
sits directly on tomita e5403431.

Test VM (port 2264, `nura-builds-test`), the top before these notes: `run all` 0 failed: default
1596 passed, 42 skipped, 30 xfailed; gui 1600 passed, 38 skipped, 30 xfailed; native 375 passed,
17 xfailed (no FreewheelRunner or zynaudio2midi failure). `run default` at the tops of the
strands with conflicts:

| Tree | Result |
|---|---|
| 01 top | 1129 passed, 6 skipped, 30 xfailed |
| 03 top | 1137 passed, 6 skipped, 30 xfailed |

Qt UI: compare VM 2242 was in use by another session (since 2026-11-28 18:14: zynwidgets shim
deployed, an eDrumSynth chain loaded, no 900-Test bank, no theme backup), so it was left alone.
The second pair instead (`qemu_compare.sh -g -R 480x320 -d $ZYN_VM_BASE/nura-builds-compare2 -p
2246 -W 8104 start`; package of 2026-11-20): this tree's Python through its own `sync_ui.sh -V -R`,
the test VM's native libraries (all of `tests/native/build/*.so`, the zynseq fix included) into
`/usr/lib/zynthian`. It starts (only the known DBM driver errors of the old drivenbymoss
package), "900-Test/001-Parity Test" loads (Dexed, MiniOPL3, Fabla) and its sequence 0,1 plays
(Dexed −19 dBFS peak). The x86-64 zynseq case: factory "001-ThreeOnThree" (event chances stored
as 10000) loads, sequence 0,1 plays on Obxd (−11.5 dBFS peak): with the old conversion every
note was skipped on x86-64. (A before check with the package's old libzynseq isn't possible with
this tree's Python: its `zynseq.py` needs the new library.) Afterwards: the VM's libraries from a
tar backup, the package's files with `apk fix --reinstall zynthian-ui`, the UI restarted on them,
"001-Parity Test" loaded; both VMs of the pair stopped. 2242 and 2243 untouched (still running).

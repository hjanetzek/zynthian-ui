# Rebase onto origin/tomita 9c0ac559 and placement of the upstream strand's commits (2026-12-18)

`main` a0b32de09 (tomita af039ebc2) rebased onto `origin/tomita` 9c0ac5597: 18 upstream commits,
21 files, +407/−70 (docs/upstream-tomita-changes-2026-12-18.md). Then only the commits of dev
(0d865a2d5, 48 above main) that belong to strand upstream were placed, plus, on request, the jalv
commit for loadopt and the ZynthianOS VM tools for devtools. Not squashed: every commit stays a
commit. Work in a separate clone; the plan and the issues log are in zynthian-stuff
`results/2026-12-18-placement-upstream/`. Rules: rebasing-onto-upstream.md "Strands".

Backups (tags in the backup repository, not here): `backup/main-2026-12-18-pre-rebase` (a0b32de09),
`backup/dev-2026-12-18-pre-rebase` (0d865a2d5), `backup/devtools-2026-12-18-pre-rebase`
(3e6984628), `backup/docs-2026-12-18-pre-rebase` (211891bf3).

## The rebase

The recipe of rebasing-onto-upstream.md (a devtools snapshot on 9c0ac5597, the code strands onto it
with `--update-refs`, a docs snapshot). No commit of ours was taken upstream (none dropped).
Conflicts:

| Strand | Commit | Conflict | Resolution |
|---|---|---|---|
| upstream | zynthian_signal_manager: unregister_all() also covers the last signal and subsignal | upstream's copy on write for the callback lists (0988cce09) rewrote the loop | upstream's loop (under `register_lock`), with our `range(... + 1)` |
| port | Port: configurable directories, desktop mode, data on other systems | `show_widget()`: upstream's 26efa5fdc tries the processor's custom widget first | upstream's order, the generic widget's path through `zynthian_paths.ui_dir` |
| tkabs | zyngui: toolkit-independent data modules | spectr30 (b26f16792: only changed coordinates set) and the control options (b6f32d3bf: Restore default options) | `refresh_gui()` on our `spectrum_levels()` with upstream's `set_coords()` cache; the options with our `unlearn_label()` / info keys plus upstream's two Restore options, their texts as `restore_default` / `restore_all_defaults` in zynthian_midi_learn_data.py |
| qt | jalv synths: an "Engine channel" controller translates the chain's MIDI channel | `set_zmop()`: 7ba512c4b resets the drop flags of a reused zmop | our `apply_zmop_midi_chan()`, then upstream's `set_zmop_options()` |
| ctrldev | Controller drivers: user driver folders, ZYNTHIAN_CTRLDEV_PATH, HID | upstream's 6c8346a86 registers `zyngine.ctrldev_user` itself (issue 1887), as our commit did for read-only installs | upstream's `setup_user_package()`; our module-level registration and `user_ctrldev_dir` dropped; `ctrldev_user_dpath` from `zynthian_paths.my_data_dir`; our `ZYNTHIAN_CTRLDEV_PATH` folders kept in the loop |

Lost-upstream check (`refactor_report.py --lost-upstream af039ebc2 origin/tomita <code top>`,
`lostcheck.sh`): only these resolutions.

Dev's 48 commits rebased onto the new main without conflicts (main..dev unchanged).

## The placement

| Strand | New commits | What |
|---|---:|---|
| upstream | 6 | zynseq: the JSON getters race (every getter call returns its own string; PR #619 branch), the playing sequences changed only under the process thread's lock (a launcher pad press crashed in `Sequence::getGroup()`), the waiting children of a phrase that never starts are stopped; each after its test. Ordered by the age of the fixed upstream code: the phrase children (b89b30d54, 2025-11-25) after "Chain controllers: removing a processor ..." (2025-11-29); the JSON getters (fa5f8c3c8, 2025-11-09) after "zynseq: reset() and setState() clear the selected pattern" (same code); the lock (4761b7191, 2025-09-02) after "zynseq.h: drop declarations ..." |
| loadopt | 1 | jalv engine: log an unexpected clean exit of jalv too; drop the dead log_proc_exit() |
| qt | 1 | the Qt arranger's part of the JSON getters fix (`ZynseqBackend.state()` with `take_string()`), split by file from that commit |
| devtools | 7 (branch devtools, + its changelog commit) | the ZynthianOS VMs: versioned bases and overlays (`vm_base.sh` / `vm_new.sh --distro zynthianos`), `zynthianos_vm.sh --vm NAME`, zynctl.sh through webconf, KasmVNC, docs; folded into the new bottom snapshot |
| docs | 2 + 2 (branch docs) | the upstream-candidates rows of the zynseq fixes, a status commit naming the placed commits, the ZynthianOS check of strand upstream in rebasing-onto-upstream.md; this file and the upstream changes |

The "(cherry picked from commit ...)" lines of the two #619 commits were removed (not upstream
picks). One conflict while placing: the JSON getters fix against tkabs' song lines in
`refresh_state()` ("zynseq songs from MIDI files"): the fix without them, the tkabs commit adds them
after the new line.

Left on dev (32): the DrivenByMoss host page / Grid / Anton commits (the ctrldev follow-up after
anton is still a decision), the Qt daw layout and pattern editor work, and three docs commits
(upstream-candidates #636, upstream-relevance.md entries, upstream-relevance.md as a living doc).

## Follow-ups found by the tests

- Upstream's b6f32d3bf (default MIDI bindings): `zynthian_engine.get_controllers_dict()` now calls
  `chain_manager.add_default_midi_binding()` without the `AttributeError` guard of the old
  `add_midi_binding()` call. Test doubles without it failed (95 tests): "tests: the Anton engine's
  fake chain manager has add_default_midi_binding()" (anton) and "tests: the Engine channel tests'
  jalv engine has a chain manager for the default MIDI bindings" (qt).
- Upstream's 45b69a3e6 (`KEYBOARD_TEXT`): "zynthian_cuia_list: KEYBOARD_TEXT" (tkabs: the hand-kept
  CUIA list) and "Qt UI: KEYBOARD_TEXT types into the on-screen keyboard" (qt: `cuia_keyboard_text`,
  Keyboard.qml takes the text, tests/unit/test_qt_keyboard_text.py).
- Not done (Qt UI catching up with upstream, for later): the "Restore default" MIDI binding options
  (control, chain and processor options) and `CHAIN_CONTROL` with a chain from the mixer.

## Tests

Arch test VMs, 4 vCPUs. New main: default 2541 passed (5 skipped, 30 xfailed), gui 2545, native
407 (17 xfailed): all green after the follow-ups above (before them: 80 failed and 12 errors,
then 1). New dev: default 2599, gui 2603, native 410. Strand tops (default): upstream 1219 passed,
loadopt 1508. No test_ext_clock hang. Qt UI of the new dev in an Arch overlay (sync_ui.sh -R): up
on the mixer, no traceback.

ZynthianOS (an overlay of the ZynthianOS base 20261217: Debian trixie, jackd2, no PipeWire; the
new step in rebasing-onto-upstream.md), strand upstream's top: default 1219 passed (4 skipped, 30
xfailed), gui 1223, native 394 (17 xfailed): all green, nothing from our test infrastructure on
jackd2.

# Rebase onto origin/tomita 87fb8b09 and placement of dev's tools and upstream fixes (2026-12-22)

`main` 858917702 (tomita 9c0ac5597) rebased onto `origin/tomita` 87fb8b091 (36 upstream commits) in
two phases, in a separate clone (the rerere cache of every resolution is there): phase 1 the strands
devtools … loadopt (tested, pushed to the fork as `strand/next/*`), phase 2 the placement of dev's
devtools commits and upstream fixes into the strands up to loadopt (the user's scope: nothing into
qt, ctrldev, anton; features stay on dev), then qt, ctrldev and anton onto the new loadopt, a new
docs snapshot (the next main) and the rest of dev (D0 = 286089586) onto it. Not squashed. Notes and
issues logs: zynthian-stuff `results/2026-12-22-rebase-phase1/` and `…-phase2/`. Rules:
rebasing-onto-upstream.md "Strands".

Backups (tags in the backup repository): `backup/strands-2026-12-22-pre-phase1` (old loadopt
700c55c96), `backup/main-2026-12-22-pre-phase2` (858917702), `backup/dev-2026-12-22-pre-phase2`
(286089586).

## Phase 1: devtools … loadopt onto tomita 87fb8b091

A devtools snapshot on 87fb8b091 (the same patch as before), then `git rebase --update-refs --onto
<snapshot> strand/devtools strand/loadopt`; no recorded resolution applied, all conflicts new.

| Strand | Commit | Conflict | Resolution |
|---|---|---|---|
| upstream | zynthian_gui: the websocket worker thread and the wsled_state stream work without WS LEDs | upstream took it as 2c06efc93 (the same guards); our guard sat in the worker thread that upstream's 9db46e204 then removed | **dropped** |
| upstream | Update the (touch keypad) LEDs right after a screen change | `zynthian_wsleds_base.__init__`: 9db46e204 removed `wsled_state_changed` | only our `update_lock` kept; `refresh()` from show_screen ends in `cb_wsled_state()`, which only queues for the sender thread |
| upstream | Engine selector: don't fail on a type without available engines | 439b00560 added `fit_categories()` after the itemconfig | our `if self.engine_cats:` guard, then `fit_categories()` (copes with no categories) |
| upstream | Snapshot merge: map the chain controllers' processor ids | test_state_manager.py, both added next to 746984b51's ZS3 audio levels tests | both, upstream's first |
| port | OSC status query /STATUS/BUSY | test_state_manager.py, the same place | both |
| tkabs | zyngui: toolkit-independent data modules for the screens and widgets | `toggle_snapshot_mixer_settings` (746984b51's log texts); `set_midi_bind` (6367048de, issue-tracking 1866: all-channel bindings show only the CC, global ones in color_ml, chain ones in color_hl) | our call into `zynthian_admin_settings`, upstream's texts ported there; 6367048de ported into `zynthian_midi_learn_data.binding()` (channel ≥ 16 → "CC" for every kind) and the Tk controller (kind "chain" → color_hl), new test test_midi_learn_binding_text.py |
| tkabs | zyngui: CUIA list, websocket mixin and UI scale without the Tk UI | 4 conflicts in zynthian_gui.py, all websocket code the commit moves into zyngui/zynthian_websocket.py | our side, 9db46e204 ported into the mixin: no ZynWSWorker polling thread, `wsled_state_subscribed` + `wsled_state_sync()`, `cb_wsled_state()` queues for the sender thread, `serve_forever(server, 3600)`; the unused `import socketserver` dropped |
| tkabs | (new commit) zynthian_cuia_list: EDIT_PAD | upstream's new CUIA efbd05caa | added to the hand-kept CUIA list, before tkabs's changelog |
| loadopt | Engines: jalv with its bundles only (-B), faster and bounded stops | zynthian_engine_jalv.py imports | upstream 3c35bf307's `engine_prefs` and our `PROC_KILL_TIMEOUT` |
| loadopt | Start-up: lazy imports and LV2 world, engine output drained | imports; 3c35bf307 renamed `_find_plugin_zyngui_widget` → `_find_plugin_zyngui_widgets` | both imports; the new name with our `world = get_world()` (no function uses the dropped module global) |

Fixes after the first suite round, folded in: "Widgets without the controller column (SIDEBAR =
False)" (upstream): its test's bare control screen gets upstream edb6176c2's `widget_fullscreen`;
the websocket mixin chunk (tkabs): test_websocket_bind.py's fake server under `serve_forever`.

## Phase 2: the placement

From main..D0 (317 commits), only devtools commits and fixes of upstream code.

| Target | Commits | What |
|---|---:|---|
| branch devtools | 29 + a fix + its changelog | VM owners and purposes, `vm_new.sh --testing` / `--test-plugins` / `--factory-content`, `rescan_plugins.sh --vm`, `switch_ui.sh` on Arch, `dev-integrate.sh` (its tools part), `sync_ui.sh -h`, tools/README.md, the `.clangd` and Pyright config, the CI against the fork's zyncoder (ease for main and the strand PRs, testing for dev), `.gitignore`'s agent worktrees, `test_vm.sh`'s neighbours; folded into a new bottom snapshot |
| upstream | 29 | zynseq (Pattern::operator=, setStepsPerBeat, Active Sensing for skipped events, pattern edits and track walks under the lock, stutter, paste between steps per beat, unused variable, song select under its own lock, a note recorded into the playhead's step), zynsmf's tempo without BBT, ZS3 ids after clean all, chain import ids and orphan ZS3 chains, the Midi Through filter, the seven possibly-unbound fixes (MIDI port names, MPK mini, Launchpad Pro, ctrldev state, LV2 bundles without plugins, the CUIA thread, key bindings), controller drivers' JACK clients (`zynthian_jack_process`, midiproc tasks, the APC Key25 clock monitor) with the TestClient changes |
| loadopt | 3 | sfizz's stop lets sfizz_jack close its JACK client (+ test), a jalv state command ends only with its own `#STA>` reply |
| branch docs | 15 | the upstream-candidates rows of these fixes, upstream-relevance.md (now a living doc), the rebasing guide's dev-integrate.sh and zyncoder branch parts |

Upstream's order (by the age of the fixed upstream code, `git blame -w` at the commit's parent,
the newest upstream line it replaces): the drivers' JACK client fixes (2026-12-13) right on tomita;
"zynseq: a paste ..." and the MIDI port names (2026-11-04) after "Mixer: skip drawing strips built
without mixer widgets"; TestClient.close() after the freewheel test (its prerequisite), TestClient
with zynthian_jack_process and the drivers' test after "tests: no forked controller midiproc"; Active
Sensing (2026-08-07) after "zynseq: the JACK position's tick"; Launchpad Pro after its sends mode fix
(same code); LV2 bundles after "engines: standalone engines missing"; stutter and the unused variable
after "zynseq: read uint8_t results as unsigned" (same code); test_state_threads' jackd after the JSON
getters fix (its test); the ZS3 ids, chain import ids and orphan ZS3 chains after "Snapshot merge:
map the chain controllers' processor ids" (same code, tests appended to the same file); the pattern
edit / track walk locks and the song select after "zynseq: change the playing sequences only under
the process thread's lock" (they use its `lockSeq()`), then operator= and the recorded note (2025-05);
zynsmf after "addTrackToSequence() appends by default" (same date); Midi Through (2024-07) after "an
options list shown again"; MPK mini, ctrldev state, CUIA thread (2024-03 … 2023-11) after
"zynthian_gui_snapshot: deleting the current bank"; key bindings and steps per beat (2023, 2022) after
"start_midi_playback() without a file".

Moved: "CI: build the native router from zyncoder's tomita branch" (0d91c01c7) from strand upstream
to the branch devtools: dev's CI commits build on it, and the workflow is a devtools file.

### Left on dev (looked like candidates)

| Commit | Why |
|---|---|
| 46c80e715, a67e20f07 (snapshot merge: ZS3 routing references; load_zs3 sidechain outputs to removed processors) | their tests import tests/integration/test_synth_audio_input.py (FakeSynth, info), which the feature synth-audio-in adds |
| b4f28b10a (zynseq: read a pattern under the lock) | its patternHasNoteLanes / collectLanes parts are clip-lane code (3 conflicts on strand upstream) |
| 889d8856c (zynseq: copy a StepEvent by assignment) | `setNoteData()` copies the clip lanes' `m_nLanes`; its test's struct has the lanes field |
| 8214b2c74 (export a chain from a copy of the state) | its test is in test_modulation_chains.py (modulation chains) |
| e9d0de8e8 (no audio routes to LV2 CV ports) | part of zynmod phase 0 (jalv's `get_cv_port_names`), builds on port's autoconnect |
| 16c7bd71c, 8c6ac989a, 5a4560669 (autoconnect: ports vanishing while listed) | the fix runs through feature code (MPE keygrid, CV ports) and docs/architecture.md (docs) |
| 2be8940b7, 3b8981c2a (a new synth gets the chain's MI strip) | a behaviour change for the performance tool, not a fix of upstream code; docs/architecture.md |
| 6731972ec (overlapping notes of a pitch kept) | a behaviour change the clip lanes need |
| 346b6d990 (paste scales the lane curves) | clip lanes |
| tools/performance (ddb215fcf, d521e6879, e7ddfd9b6) | the tool uses zynqt.chain_edit, the modulation manager and per-note modulation |
| 002e94eb4 (desktop: Plugin GUI on desktops) | a port feature, not a fix |
| docs rows 88145a1e4, 92a77161f, e3d908eb2, 35e282000, c2bd55725 | rows of fixes or features that stay on dev |

### Conflicts

| Where | Commit | Conflict | Resolution |
|---|---|---|---|
| branch devtools | gitignore: agent worktrees in .claude/worktrees | dev's version ends after tomita's `zyngine/ctrldev_user` (6c8346a86); the branch's base doesn't have it | without that line; then a new commit moves the entry after the editor entries, so the snapshot merges with any tomita |
| branch devtools | CI: build the native libraries against the fork's zyncoder | builds on 0d91c01c7 | 0d91c01c7 moved to the branch first |
| upstream | the ZS3 id, chain import id and orphan ZS3 chain tests | test_state_manager.py: appended after other tests on dev | appended to strand upstream's file (each commit's own tests) |
| tkabs | Chain controller pages and the control grid model | test_state_manager.py: its tests appended where the new upstream tests are | both, the new upstream ones first |
| loadopt | jalv: a pending state command ends only with its own #STA> reply | the output reader's branch for "error: invalid command" next to dev's `bypass=` branch (zynmod phase 2) | the error branch dropped, `if line == self.command_prompt` (no bypass branch here) |
| upstream (after the first suite) | zynautoconnect: leave out the ALSA Midi Through ports | its test monkeypatches `get_mpe_keygrid_ports`, which only the feature easempe-input has | that line dropped (fixup) |
| qt | Qt UI: modulation and the Grid layout of chain control | zynthian_engine_jalv.py imports | upstream's `engine_prefs` and our `MODULATION_FB_HOLD` |
| ctrldev | DrivenByMoss drivers | tests/architecture/test_layering.py: upstream 87fb8b091 made `zyngine/ctrldev/` UI-side (`UI_SIDE_DIRS`) and dropped the ctrldev entries | our four DBM entries dropped too (covered) |
| qt (new commit) | Qt keypad LEDs: the wsled_state through cb_wsled_state while subscribed | not a git conflict: the Qt keypad LEDs still set `wsled_state_changed` for the polling worker that 9db46e204 removed, so the Qt UI sent no LED state | `KeypadLeds.update()` hands a changed state to `cb_wsled_state()` while `wsled_state_subscribed`, as the Tk LEDs do |
| tkabs (new commit) | websocket mixin: websocket_stop() ends the accept loop at once | not a git conflict: the mixin's accept loop polls every 3600 s (9db46e204, phase 1), `shutdown()` waits for it and closing the socket doesn't wake the poll: the Qt UI's exit (`websocket_stop()`) waited up to an hour, the Qt websocket test hit the suite's timeout | the listening socket shut down first (wakes the poll), then `shutdown_gracefully()`; test `test_websocket_stop_ends_the_accept_loop_at_once` |
| qt (new commit) | Qt UI: EDIT_PAD edits the selected pad | not a git conflict: upstream's new CUIA (efbd05caa, in the CUIA list since phase 1) had no Qt handler: test_cuia_list.py's Qt check failed at main | `cuia_edit_pad()`: the launcher's `edit_pad()`; test test_qt_edit_pad.py |
| dev | jalv engine: learn every control index at start | the output reader (the placed state command fix dropped the error branch) | dev's form after that fix: the comment, then the `bypass=` branch |

Rows in upstream-candidates.md during dev's rebase: the hashes in the file differ (remapped), so
each dev commit's own rows were applied to the current file (rows it changed matched with the
hashes normalised).

## Upstream changes lost in moved code

`refactor_report.py --lost-upstream 9c0ac5597 origin/tomita <next main>`: 1 lost, 3 changed, 9
arrived, the same as at loadopt in phase 1: 6367048de (the binding display, ported, above) and
2c06efc93 (the stream lambda, equivalent in the mixin); arrived: 746984b51's log texts, 9db46e204
(the mixin). Nothing in the Qt strands. The Qt UI shows `binding()`'s text with the colour by its
kind (`bindKind`): all-channel bindings now show only the CC there too.

## Tests

QEMU VMs (Arch base arch-zynthian-20261221-3, 4 vCPUs; the strands and main against zyncoder ease,
dev against zyncoder testing).

- Every new strand top up to loadopt (default, gui, native) and strand upstream on a ZynthianOS
  overlay: only test_midi_through_port.py failed (the keygrid line above); after the fixup its 13
  tests pass at every top and on ZynthianOS. Native: upstream/port 413 passed, loadopt/tkabs 419.
- Main (after the websocket and EDIT_PAD commits): default 2685 passed, 5 skipped, 29 xfailed; gui
  2689 passed, 1 skipped; native 426 passed, 16 xfailed.
- Dev: see the issues log (one load-sensitive zynmod JACK test, test_mpe_expander_to_a_device_port,
  failed once; it passed in the run before).
- Qt UI at dev (Arch overlay with arch-builds' testing packages and the test plugins, the
  worktree's own sync_ui.sh): starts without a traceback, factory snapshot 007-DronX7 loads (three
  Dexed chains), an AMYX Macro Oscillator chain shows its uniwidgets widget and controls, the
  websocket's wsled_state follows a screen change. Tk UI at main: starts, 007-DronX7 loads, Dexed's
  chain control.

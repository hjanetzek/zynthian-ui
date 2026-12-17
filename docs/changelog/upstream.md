# Changelog: upstream, fixes for upstream

What strand upstream of `main` changes, newest entry first. The strand holds self-contained fixes that
apply directly on origin/tomita; it is offered upstream as zynthian/zynthian-ui#617 (branch
`hjanetzek:upstream-fixes` = `strand/upstream`). Its commits carry no Claude-Session lines and
the strand has no changelog commit of its own (it would land in the pull request): this file is in
the branch `docs` (append-only since 2026-12-15: entries are new commits; on main in the docs
snapshot). See [README.md](README.md).

## 2026-12-17: tests: the bare jalv engines get the restart lock of upstream's crash restart (af039ebc2)

- `5f7c28020` tests: the bare jalv engines get the restart lock of upstream's crash restart

## 2026-12-17: placed from dev: touch keypad LEDs (3), the audio player's lost seek after load, late PipeWire ports, chain control's sidebar CUIAs, LV2 bank labels, widgets without the controller column

- `16d7019f2` Touch keypad LEDs: skip unchanged colors, cache recolored button images
- `8be4cab09` Touch keypad LEDs: draw on show() like the LED strip; ALT labels follow ALT mode
- `7589d1744` Update the (touch keypad) LEDs right after a screen change
- `001f60a81` zynaudioplayer: a seek right after load() is no longer lost
- `964d290d6` Autoconnect: route ports that appear late (PipeWire), snapshot load waits for them
- `3bf1264d7` chain control: SHOW/HIDE/TOGGLE_SIDEBAR reach the control subscreen
- `e9f5b0b9d` LV2: a bank found only through its presets keeps its rdfs:label
- `8293e12ae` Widgets without the controller column (SIDEBAR = False)

## 2026-12-17: rebased onto tomita af039ebc2: upstream's jalv restart after a crash (af039ebc2) took the fixes of d7fd4dea and e08257b9 (now tests only), conflict in d94738e9 (jalv start failure), see rebase-onto-tomita-2026-12-17.md

## 2026-12-15: rebased onto tomita 1c11b55a4 (on the devtools snapshot): no conflicts, none of these commits taken upstream; not squashed (one upstream PR per fix); the test harness fix below moved in from devtools, right after `7ce55b71b` (which adds test_exit.py); see rebase-onto-tomita-2026-12-15.md

- `a56812e40` tests: children of the private jackd keep LD_LIBRARY_PATH (Arch test VM)

## 2026-12-13: zynthian_lv2 first-run fixes: no engine config error, jalv/ made for the caches (placed by age: 2026-11-26)

- `d666d0220` zynthian_lv2: no "Loading engine config failed" on a first run
- `ecd29af7d` zynthian_lv2: make jalv/ when saving the plugin info and presets caches

## 2026-12-13: placed from dev: zynseq fixes for songs (JACK position tick, appending tracks, play position, timebase, tempo change), presets on external storage, standalone engines missing from the engine config; features: processors' own MIDI outputs, zynseq hold / loop / tempo factor

- `342d0cdc8` zynseq: the JACK position's tick moves within the beat, its bar counts on
- `1ccd1936d` zynseq: setSequencePlayPosition() positions the tracks within their patterns
- `50034b83c` zynseq: a sequence plays its timebase (tempo and time signature events)
- `59dba2999` zynseq: a sequenced tempo change takes effect at its tick
- `9ac4abc75` engines: standalone engines missing from the engine config are added
- `31fcec27b` Engines: external storage searched for presets to the bank list's depth, not entirely
- `af8edfac6` zynseq: addTrackToSequence() appends by default
- `0bd60545e` zynautoconnect: processors' own MIDI outputs to destinations
- `450870a6d` zynseq: hold and loop points of a playing sequence, a tempo factor

## 2026-12-05: rebased onto tomita c615f57d6 (for testing): conflicts in the jalv start commit (upstream b7bf1201's dynamic range class attributes and monotonic import, both kept) and in "notes played through the UI zmip reach zynseq's pattern recording" (upstream 050b3e2e's port alias guard ported into route_zynseq_record_inputs), see rebase-onto-tomita-2026-12-05.md

## 2026-12-03: CI builds the native router from zyncoder's tomita branch (its default branch vangelis got per-input SysEx to chains, bb7271f, which tomita's tests don't expect)

- `0b1237425` CI: build the native router from zyncoder's tomita branch

## 2026-12-03: Tk mixer strip label without bank and preset parts; no SyntaxWarning in any module (after the sfz fix it needs); main menu Snapshots, ZS3s and Tempo on kits without buttons; audio effects get the chain's MIDI without MIDI tools (after the rebuild_midi_graph fix it needs). Placed by the age of the fixed upstream code

- `9939f1d22` Tk mixer: the strip label when the description has no bank and preset parts
- `bea84b326` tests: no SyntaxWarning in any module; pytest no longer hides them
- `3dd65b515` Main menu: Snapshots, ZS3s and Tempo on kits without buttons for them
- `bac20585f` Chains: audio effects get the chain's MIDI also when there is no MIDI tool

## 2026-12-03: rebased onto tomita 001ee44d (2026-12-03, testing): upstream 001ee44d/066ba51f fixed the setbfree and config regexes, the escape sequence commit keeps only the sfz block (reworded); the jalv start-failure imports and the notAutomatic conditions next to upstream's trigger queue and trigger checks (4a774b18); see rebase-onto-tomita-2026-12-03.md

- `b0cc61e9e` zynthian_engine_sfz: no escape warning from the disabled opcode code
- `a7f5f6bb8` jalv engine: a jalv that exits or hangs at start fails the engine start
- `856a44528` LV2: controllers of pprops:notAutomatic ports aren't saved or restored

## 2026-12-03: rebased onto tomita 314e5a05 (2026-12-01, testing): upstream 25bc6c01/bae21ad5 rewrote FreewheelRunner.run(), the FreewheelRunner commit keeps only its test (reworded); the options list history fix reapplied inside upstream's screen_lock block (a785b571); see rebase-onto-tomita-2026-12-01.md

- `9d59b84c8` tests: a freewheel run right after activate() runs the whole time
- `ff8ba5e0f` zynthian_gui: an options list shown again doesn't end the screen history at an older one

## 2026-11-29: ordered by the age of the upstream code each fix touches, newest first; tests: no forked midiproc, jackd despite a broken metadata DB; pytest-timeout thread method; rebased onto tomita 93399851 without conflicts, see rebase-onto-tomita-2026-11-29b.md

- `0e68a61b6` tests: no forked controller midiproc in the hermetic tests; jackd starts despite a broken JACK metadata DB
- `165a17813` tests: pytest-timeout's thread method, so a test hanging in C ends the run

## 2026-11-29: rebased onto tomita e5403431: upstream took the code change of the ZS3 cursor fix (4fa0cd85, issue 1857), the commit keeps its test; see rebase-onto-tomita-2026-11-29.md

- `7f42fd649` zynthian_gui_zs3: reset the cursor before filling the list, not after

## 2026-11-29: tests: FreewheelRunner counts a run from the server's current cycle (the zynaudio2midi CI failures)

- `9d59b84c8` tests: FreewheelRunner counts a run from the server's current cycle

## 2026-11-29: from the retired 02-tkfix: Tk mixer strips without mixer widgets (with tests/unit/test_mixer_strip_widgets.py), engine selector with a type without engines, chain manager when a chain can't move, top bar with a CPU load above 100 %; LV2: controllers of notAutomatic ports aren't saved or restored

- `7d7b80fe4` Mixer: skip drawing strips built without mixer widgets
- `df0403180` Mixer: also skip toggle, mute and DPM drawing on strips without mixer widgets
- `90c421714` Engine selector: don't fail on a type without available engines
- `042e604e7` Chain manager: don't break when a chain can't be moved
- `7c65826e8` Top bar: don't fail on a CPU load above 100 %
- `856a44528` LV2: controllers of pprops:notAutomatic ports aren't saved or restored

## 2026-11-28: rebased onto tomita 046817e4: "tests: test_view_state: the keymap state from get_keymap_state()" dropped (upstream 511edda9 made the same change); see rebase-onto-tomita-2026-11-28.md

## 2026-11-28: zs3: SS_ZS3_LIST signal, change_zs3_id(), ZS3_DELETE CUIA

- `22544861b` zs3: SS_ZS3_LIST signal, change_zs3_id(), ZS3_DELETE CUIA

## 2026-11-27: rebased onto tomita 26c42c46: conflicts in the vanished-device and snapshot-merge commits (upstream's two-channel audio to MIDI converter, its router-output fix 9f5a87c3); the screen history test with an RLock as zynthian_gui (7b6fbaa2); see rebase-onto-tomita-2026-11-27b.md

## 2026-11-27: rebased onto tomita 5b0b6966: conflict in CHAIN_OPTIONS (upstream's audio2midi screen), the legacy snapshot import-cycle commit fixed for 876d5e2d's AUDIO2MIDI_UID; nothing dropped, see rebase-onto-tomita-2026-11-27.md

## 2026-11-27: test_view_state: the keymap state from get_keymap_state() (upstream f1c9be06)

- `603420a04` tests: test_view_state: the keymap state from get_keymap_state()

## 2026-11-26: Tk: an options list shown again keeps the screen history (BACK from Admin's settings)

- `ff8ba5e0f` zynthian_gui: an options list shown again doesn't end the screen history at an older one

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts, nothing dropped; the ENABLE_MIDI_LEARN_CC / MIDI_UNLEARN_NODE docstrings use "Params:" (upstream's test_cuia_docstrings.py, dd012ced); see rebase-onto-tomita-2026-11-26.md

- `861b03b48` zynthian_gui: ENABLE_MIDI_LEARN_CC and MIDI_UNLEARN_NODE find the controller by processor id and symbol

## 2026-11-26: chain controllers: the snapshot-merge and purge fixes; UI-zmip notes reach pattern recording; Tk "Record from MIDI" again

- `32e3ed071` Chain controllers: removing a processor no longer drops all of them
- `002cc38ff` Snapshot merge: map the chain controllers' processor ids
- `353bfb186` autoconnect: notes played through the UI zmip reach zynseq's pattern recording
- `45286b6aa` Tk pattern editor: "Record from MIDI" in the pattern options with touch navigation

## 2026-11-24: Organelle widget: V4 kits' select mode and AUX switches; the push of those switches no longer taken

- `080c33102` Organelle widget: the select mode and AUX switches on V4 kits
- `86e7e05ec` Organelle widget: don't take the push of the select mode and AUX switches

## 2026-11-21: rebased onto tomita 3dbab929d: no conflicts, nothing upstream took (pull requests #618, #619 still open); see rebase-onto-tomita-2026-11-21.md

## 2026-11-21: jalv's output decoded with errors="replace": an invalid UTF-8 byte no longer ends its reading

- `44e086b3c` jalv engine: an invalid UTF-8 byte in jalv's output doesn't stop its reading

## 2026-11-20: rebased onto tomita 0c1098a68: the APC40 mk2 end() and Behringer Motor reset_feedback() fixes (de6ea448, 6a360d91) dropped: upstream's CC feedback broker (d6d08865) rewrote both drivers and removed the code they fixed; the import-cycle fix's conflict with the broker import resolved; see rebase-onto-tomita-2026-11-20c.md

- `b6464c674` zyngine: break the state manager <-> chain manager / legacy snapshot import cycle

## 2026-11-20: An engine that fails to start (jalv exits or hangs before its prompt) fails the processor add cleanly: no hang, no empty chain

- `f1ef4e2fc` Chain manager: an engine that fails to start fails the processor add cleanly
- `a7f5f6bb8` jalv engine: a jalv that exits or hangs at start fails the engine start
- `846565bd7` GUI: a new chain whose processor fails to start isn't left empty
- `7ec89e843` jalv engine: the output thread stops when jalv ends
- `1dc409553` zynthian_lv2: test_lv2_plugin() returns when jalv ends before its prompt

## 2026-11-20: the strand when the changelog started

52 commits on tomita `6e0527a45`, written 2026-11-02 to 2026-11-20.

- **zynmixer:** no invalid free or stale buffers with solo, sends and period changes; no deadlock
  under pipewire-jack when a strip or send is removed; the Python binding calls the functions
  libzynmixer has (`7ce55b71b`, `d37658767`, `cda9f105f`).
- **zynseq bindings:** restypes for uint8_t, bool and int16_t results, the `offset` typo, the
  CHANNEL_CHARS comma, save_pattern, transport client ids, reset()/setState() clear the selected
  pattern, zynseq.h without undefined functions (`e7a5c910e`, `7a01feaed`, `44fe55d7b`,
  `23a3d6cfd`, `e9a82b3e6`, `91d539472`, `b86fedd5f`, `8c22dc48a`, `a5034b4dd`).
- **Native code:** printf formats for 64-bit sizes and 32-bit ARM (`918283a8a`, `439d86257`);
  invalid escape sequences in Python string literals (`b0cc61e9e`).
- **Snapshots:** the oldest legacy formats load (87 of 366 shared snapshots failed in the
  converter), LinuxSampler SFZ chains load with sfizz, a vanished MIDI device no longer fails a
  load, load progress in the state manager, bankless mode and bank deletion select the right bank,
  the state manager import cycle broken (`ceae1089a`, `ed7e0bfce`, `2b1a9bd1c`, `4aad7e846`,
  `2038bb8e5`, `2d3d02595`, `b6464c674`).
- **Engines:** interactive shells with TERM=dumb, Aeolus and setBfree end the busy state when their
  start fails, Aeolus opens its OSC server first, presets whose id is a list, the plugin UI type
  from lilv, the audio player's exit crash, ALSA mixer start-up (`b30ed2f03`, `01a41f928`,
  `b889f4904`, `849b54157`, `f8f1c5b2e`, `a642e85c5`, `903c516a9`, `fd400e0a8`).
- **Tk UI and CUIAs:** MIXER/ZYNPOT_ABS with string arguments, SELECT without index, MIDI learn
  CUIAs by processor id and symbol, CHAIN_OPTIONS, MENU on special processors, pattern editor and
  ZS3 cursors, MIDI recorder rows, randomize within min/max, the 4-column main menu's MIDI Output
  (`62d613d4c`, `c42dead86`, `861b03b48`, `4efce68a4`, `5a0efc7de`, `d7bc2448c`, `7f42fd649`,
  `c37c6093b`, `b6c0c9780`, `e833125f4`).
- **Controller drivers and widgets:** launchpad_pro_mk2 sends mode, the samplv1 widget's module
  path (`e1734a637`, `271881b26`); APC40 mk2 and Behringer Motor unregistered their handlers
  correctly (de6ea448, 6a360d91: dropped in the rebase onto tomita 0c1098a6, see the entry
  there).
- **Robustness and tests:** signal manager unregister_all(), the websocket worker without WS LEDs,
  rebuild_midi_graph() releases its lock, the websocket test skipped where the server is stubbed,
  strict-xfail markers of fixed defects dropped (`6bc250b9e`, `5e66e05e6`, `d3c4a09d2`,
  `3a0c4573e`). The per-fix status is in [upstream-candidates.md](../upstream-candidates.md).

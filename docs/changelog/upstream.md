# Changelog: upstream, fixes for upstream

What strand upstream of `main` changes, newest entry first. The strand holds self-contained fixes that
apply directly on origin/tomita; it is offered upstream as zynthian/zynthian-ui#617 (branch
`hjanetzek:upstream-fixes` = `strand/upstream`). Its commits carry no Claude-Session lines and
the strand has no changelog commit of its own (it would land in the pull request): this file is in
the branch `docs` (append-only since 2026-12-15: entries are new commits; on main in the docs
snapshot). See [README.md](README.md).

## 2026-12-18: placed from dev: zynseq's JSON getters race, the playing sequences lock, the waiting children of a phrase that never starts (each after its test)

- `bb9395b75` zynseq tests: the children of a phrase that never starts stay STARTING
- `527b743fb` zynseq: stop the waiting children of a phrase that never starts
- `81219eae2` zynseq tests: two threads get each other's JSON from getState()
- `368324ac4` zynseq: every JSON getter call returns its own string
- `357b8e786` zynseq tests: pad presses while the process thread drops stopped sequences
- `14d2e88e2` zynseq: change the playing sequences only under the process thread's lock

## 2026-12-18: rebased onto tomita 9c0ac5597: conflict in "zynthian_signal_manager: unregister_all() also covers the last signal and subsignal": upstream's copy-on-write loop (0988cce09) with our +1 ranges; none of these commits taken upstream; see rebase-onto-tomita-2026-12-18.md

## 2026-12-17: tests: the bare jalv engines get the restart lock of upstream's crash restart (af039ebc2)

- `515bdf376` tests: the bare jalv engines get the restart lock of upstream's crash restart

## 2026-12-17: placed from dev: touch keypad LEDs (3), the audio player's lost seek after load, late PipeWire ports, chain control's sidebar CUIAs, LV2 bank labels, widgets without the controller column

- `2c96adaec` Touch keypad LEDs: skip unchanged colors, cache recolored button images
- `cd0e11d7a` Touch keypad LEDs: draw on show() like the LED strip; ALT labels follow ALT mode
- `dfeab04d0` Update the (touch keypad) LEDs right after a screen change
- `100e604c5` zynaudioplayer: a seek right after load() is no longer lost
- `1e2ae2b01` Autoconnect: route ports that appear late (PipeWire), snapshot load waits for them
- `1e2cabf3d` chain control: SHOW/HIDE/TOGGLE_SIDEBAR reach the control subscreen
- `5cfb792e7` LV2: a bank found only through its presets keeps its rdfs:label
- `6e50c36af` Widgets without the controller column (SIDEBAR = False)

## 2026-12-17: rebased onto tomita af039ebc2: upstream's jalv restart after a crash (af039ebc2) took the fixes of d7fd4dea and e08257b9 (now tests only), conflict in d94738e9 (jalv start failure), see rebase-onto-tomita-2026-12-17.md

## 2026-12-15: rebased onto tomita 1c11b55a4 (on the devtools snapshot): no conflicts, none of these commits taken upstream; not squashed (one upstream PR per fix); the test harness fix below moved in from devtools, right after `48a5c9a74` (which adds test_exit.py); see rebase-onto-tomita-2026-12-15.md

- `7e9f33962` tests: children of the private jackd keep LD_LIBRARY_PATH (Arch test VM)

## 2026-12-13: zynthian_lv2 first-run fixes: no engine config error, jalv/ made for the caches (placed by age: 2026-11-26)

- `9faa64acc` zynthian_lv2: no "Loading engine config failed" on a first run
- `93dc05552` zynthian_lv2: make jalv/ when saving the plugin info and presets caches

## 2026-12-13: placed from dev: zynseq fixes for songs (JACK position tick, appending tracks, play position, timebase, tempo change), presets on external storage, standalone engines missing from the engine config; features: processors' own MIDI outputs, zynseq hold / loop / tempo factor

- `adb1a2536` zynseq: the JACK position's tick moves within the beat, its bar counts on
- `e9e49747b` zynseq: setSequencePlayPosition() positions the tracks within their patterns
- `6d2c489c2` zynseq: a sequence plays its timebase (tempo and time signature events)
- `2390cb6c8` zynseq: a sequenced tempo change takes effect at its tick
- `85b925ca3` engines: standalone engines missing from the engine config are added
- `a95769e5d` Engines: external storage searched for presets to the bank list's depth, not entirely
- `793c0d00d` zynseq: addTrackToSequence() appends by default
- `043288c09` zynautoconnect: processors' own MIDI outputs to destinations
- `a05aa16b2` zynseq: hold and loop points of a playing sequence, a tempo factor

## 2026-12-05: rebased onto tomita c615f57d6 (for testing): conflicts in the jalv start commit (upstream b7bf1201's dynamic range class attributes and monotonic import, both kept) and in "notes played through the UI zmip reach zynseq's pattern recording" (upstream 050b3e2e's port alias guard ported into route_zynseq_record_inputs), see rebase-onto-tomita-2026-12-05.md

## 2026-12-03: CI builds the native router from zyncoder's tomita branch (its default branch vangelis got per-input SysEx to chains, bb7271f, which tomita's tests don't expect)

- `c10933b8e` CI: build the native router from zyncoder's tomita branch

## 2026-12-03: Tk mixer strip label without bank and preset parts; no SyntaxWarning in any module (after the sfz fix it needs); main menu Snapshots, ZS3s and Tempo on kits without buttons; audio effects get the chain's MIDI without MIDI tools (after the rebuild_midi_graph fix it needs). Placed by the age of the fixed upstream code

- `20fcf9251` Tk mixer: the strip label when the description has no bank and preset parts
- `62ab6911e` tests: no SyntaxWarning in any module; pytest no longer hides them
- `1662a4354` Main menu: Snapshots, ZS3s and Tempo on kits without buttons for them
- `53b26838e` Chains: audio effects get the chain's MIDI also when there is no MIDI tool

## 2026-12-03: rebased onto tomita 001ee44d (2026-12-03, testing): upstream 001ee44d/066ba51f fixed the setbfree and config regexes, the escape sequence commit keeps only the sfz block (reworded); the jalv start-failure imports and the notAutomatic conditions next to upstream's trigger queue and trigger checks (4a774b18); see rebase-onto-tomita-2026-12-03.md

- `85c0d928c` zynthian_engine_sfz: no escape warning from the disabled opcode code
- `d58ee9de3` jalv engine: a jalv that exits or hangs at start fails the engine start
- `735882490` LV2: controllers of pprops:notAutomatic ports aren't saved or restored

## 2026-12-03: rebased onto tomita 314e5a05 (2026-12-01, testing): upstream 25bc6c01/bae21ad5 rewrote FreewheelRunner.run(), the FreewheelRunner commit keeps only its test (reworded); the options list history fix reapplied inside upstream's screen_lock block (a785b571); see rebase-onto-tomita-2026-12-01.md

- `0168d0e7b` tests: a freewheel run right after activate() runs the whole time
- `45a674248` zynthian_gui: an options list shown again doesn't end the screen history at an older one

## 2026-11-29: ordered by the age of the upstream code each fix touches, newest first; tests: no forked midiproc, jackd despite a broken metadata DB; pytest-timeout thread method; rebased onto tomita 93399851 without conflicts, see rebase-onto-tomita-2026-11-29b.md

- `2431f9e0b` tests: no forked controller midiproc in the hermetic tests; jackd starts despite a broken JACK metadata DB
- `a1e151dbf` tests: pytest-timeout's thread method, so a test hanging in C ends the run

## 2026-11-29: rebased onto tomita e5403431: upstream took the code change of the ZS3 cursor fix (4fa0cd85, issue 1857), the commit keeps its test; see rebase-onto-tomita-2026-11-29.md

- `7623d7c13` zynthian_gui_zs3: reset the cursor before filling the list, not after

## 2026-11-29: tests: FreewheelRunner counts a run from the server's current cycle (the zynaudio2midi CI failures)

- `0168d0e7b` tests: FreewheelRunner counts a run from the server's current cycle

## 2026-11-29: from the retired 02-tkfix: Tk mixer strips without mixer widgets (with tests/unit/test_mixer_strip_widgets.py), engine selector with a type without engines, chain manager when a chain can't move, top bar with a CPU load above 100 %; LV2: controllers of notAutomatic ports aren't saved or restored

- `8ee81c8c2` Mixer: skip drawing strips built without mixer widgets
- `357ac51be` Mixer: also skip toggle, mute and DPM drawing on strips without mixer widgets
- `ff7b03040` Engine selector: don't fail on a type without available engines
- `49bc28abe` Chain manager: don't break when a chain can't be moved
- `3bd0138fc` Top bar: don't fail on a CPU load above 100 %
- `735882490` LV2: controllers of pprops:notAutomatic ports aren't saved or restored

## 2026-11-28: rebased onto tomita 046817e4: "tests: test_view_state: the keymap state from get_keymap_state()" dropped (upstream 511edda9 made the same change); see rebase-onto-tomita-2026-11-28.md

## 2026-11-28: zs3: SS_ZS3_LIST signal, change_zs3_id(), ZS3_DELETE CUIA

- `eea25fd0f` zs3: SS_ZS3_LIST signal, change_zs3_id(), ZS3_DELETE CUIA

## 2026-11-27: rebased onto tomita 26c42c46: conflicts in the vanished-device and snapshot-merge commits (upstream's two-channel audio to MIDI converter, its router-output fix 9f5a87c3); the screen history test with an RLock as zynthian_gui (7b6fbaa2); see rebase-onto-tomita-2026-11-27b.md

## 2026-11-27: rebased onto tomita 5b0b6966: conflict in CHAIN_OPTIONS (upstream's audio2midi screen), the legacy snapshot import-cycle commit fixed for 876d5e2d's AUDIO2MIDI_UID; nothing dropped, see rebase-onto-tomita-2026-11-27.md

## 2026-11-27: test_view_state: the keymap state from get_keymap_state() (upstream f1c9be06)

- `603420a04` tests: test_view_state: the keymap state from get_keymap_state()

## 2026-11-26: Tk: an options list shown again keeps the screen history (BACK from Admin's settings)

- `45a674248` zynthian_gui: an options list shown again doesn't end the screen history at an older one

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts, nothing dropped; the ENABLE_MIDI_LEARN_CC / MIDI_UNLEARN_NODE docstrings use "Params:" (upstream's test_cuia_docstrings.py, dd012ced); see rebase-onto-tomita-2026-11-26.md

- `470c2ddc3` zynthian_gui: ENABLE_MIDI_LEARN_CC and MIDI_UNLEARN_NODE find the controller by processor id and symbol

## 2026-11-26: chain controllers: the snapshot-merge and purge fixes; UI-zmip notes reach pattern recording; Tk "Record from MIDI" again

- `e5f9e1740` Chain controllers: removing a processor no longer drops all of them
- `baeadf7e5` Snapshot merge: map the chain controllers' processor ids
- `fbab3a909` autoconnect: notes played through the UI zmip reach zynseq's pattern recording
- `cf50b0d34` Tk pattern editor: "Record from MIDI" in the pattern options with touch navigation

## 2026-11-24: Organelle widget: V4 kits' select mode and AUX switches; the push of those switches no longer taken

- `c70af9a7e` Organelle widget: the select mode and AUX switches on V4 kits
- `180d04abf` Organelle widget: don't take the push of the select mode and AUX switches

## 2026-11-21: rebased onto tomita 3dbab929d: no conflicts, nothing upstream took (pull requests #618, #619 still open); see rebase-onto-tomita-2026-11-21.md

## 2026-11-21: jalv's output decoded with errors="replace": an invalid UTF-8 byte no longer ends its reading

- `a32bd36b4` jalv engine: an invalid UTF-8 byte in jalv's output doesn't stop its reading

## 2026-11-20: rebased onto tomita 0c1098a68: the APC40 mk2 end() and Behringer Motor reset_feedback() fixes (de6ea448, 6a360d91) dropped: upstream's CC feedback broker (d6d08865) rewrote both drivers and removed the code they fixed; the import-cycle fix's conflict with the broker import resolved; see rebase-onto-tomita-2026-11-20c.md

- `864fe6c6f` zyngine: break the state manager <-> chain manager / legacy snapshot import cycle

## 2026-11-20: An engine that fails to start (jalv exits or hangs before its prompt) fails the processor add cleanly: no hang, no empty chain

- `6460a2de1` Chain manager: an engine that fails to start fails the processor add cleanly
- `d58ee9de3` jalv engine: a jalv that exits or hangs at start fails the engine start
- `cac9f55d3` GUI: a new chain whose processor fails to start isn't left empty
- `98500acbe` jalv engine: the output thread stops when jalv ends
- `0ed5bfc71` zynthian_lv2: test_lv2_plugin() returns when jalv ends before its prompt

## 2026-11-20: the strand when the changelog started

52 commits on tomita `6e0527a45`, written 2026-11-02 to 2026-11-20.

- **zynmixer:** no invalid free or stale buffers with solo, sends and period changes; no deadlock
  under pipewire-jack when a strip or send is removed; the Python binding calls the functions
  libzynmixer has (`48a5c9a74`, `65e746402`, `1878cb321`).
- **zynseq bindings:** restypes for uint8_t, bool and int16_t results, the `offset` typo, the
  CHANNEL_CHARS comma, save_pattern, transport client ids, reset()/setState() clear the selected
  pattern, zynseq.h without undefined functions (`d1a370a4e`, `09f721cde`, `ea284315a`,
  `281aee7dc`, `2d8f15dc6`, `f280091c4`, `57643a30b`, `a9dcca9cd`, `c7b7624d0`).
- **Native code:** printf formats for 64-bit sizes and 32-bit ARM (`5bc8f9195`, `b84f07334`);
  invalid escape sequences in Python string literals (`85c0d928c`).
- **Snapshots:** the oldest legacy formats load (87 of 366 shared snapshots failed in the
  converter), LinuxSampler SFZ chains load with sfizz, a vanished MIDI device no longer fails a
  load, load progress in the state manager, bankless mode and bank deletion select the right bank,
  the state manager import cycle broken (`53e4f164a`, `aa9d56d27`, `f44a5a1b6`, `b0c558385`,
  `01f4da83e`, `7b322ef28`, `864fe6c6f`).
- **Engines:** interactive shells with TERM=dumb, Aeolus and setBfree end the busy state when their
  start fails, Aeolus opens its OSC server first, presets whose id is a list, the plugin UI type
  from lilv, the audio player's exit crash, ALSA mixer start-up (`af54adb1a`, `a9531f8fb`,
  `3aa731a75`, `3565b1e5c`, `e24785dc3`, `eea45a18a`, `580d0c2ac`, `eb986088f`).
- **Tk UI and CUIAs:** MIXER/ZYNPOT_ABS with string arguments, SELECT without index, MIDI learn
  CUIAs by processor id and symbol, CHAIN_OPTIONS, MENU on special processors, pattern editor and
  ZS3 cursors, MIDI recorder rows, randomize within min/max, the 4-column main menu's MIDI Output
  (`001ea7eb9`, `3b55c840a`, `470c2ddc3`, `2ac32ae73`, `44454fb29`, `405be2804`, `7623d7c13`,
  `b0972d24d`, `017aa85f7`, `9a44ec4e4`).
- **Controller drivers and widgets:** launchpad_pro_mk2 sends mode, the samplv1 widget's module
  path (`ec342b4d7`, `84e7f5d1b`); APC40 mk2 and Behringer Motor unregistered their handlers
  correctly (de6ea448, 6a360d91: dropped in the rebase onto tomita 0c1098a6, see the entry
  there).
- **Robustness and tests:** signal manager unregister_all(), the websocket worker without WS LEDs,
  rebuild_midi_graph() releases its lock, the websocket test skipped where the server is stubbed,
  strict-xfail markers of fixed defects dropped (`e2a79090f`, `0a3c8d2fb`, `f791c3385`,
  `b80aa6c02`). The per-fix status is in [upstream-candidates.md](../upstream-candidates.md).

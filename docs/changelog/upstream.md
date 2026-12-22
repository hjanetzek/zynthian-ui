# Changelog: upstream, fixes for upstream

What strand upstream of `main` changes, newest entry first. The strand holds self-contained fixes that
apply directly on origin/tomita; it is offered upstream as zynthian/zynthian-ui#617 (branch
`hjanetzek:upstream-fixes` = `strand/upstream`). Its commits carry no Claude-Session lines and
the strand has no changelog commit of its own (it would land in the pull request): this file is in
the branch `docs` (append-only since 2026-12-15: entries are new commits; on main in the docs
snapshot). See [README.md](README.md).

## 2026-12-22: fixes from dev (phase 2 of the 2026-12-22 tomita rebase), placed by the age of the upstream code they fix: zynseq (pattern copy, steps per beat, Active Sensing, edits and track walks under the lock, stutter, paste, song select, recorded notes), zynsmf tempo without BBT, ZS3 ids after clean all, chain import ids and orphan ZS3 chains, the Midi Through filter, seven possibly-unbound fixes, controller drivers' JACK clients (zynthian_jack_process); 0d91c01c7 (CI: the native router from zyncoder tomita) moved to the devtools branch

- `58b013bc9` zyngine: zynthian_jack_process, stops a Python JACK process callback without cancelling its thread
- `e16ffbbbd` ctrldev: midiproc tasks close their JACK client when ended
- `b8c6c178c` APC Key25 mk2: the step sequencer's clock monitor no longer hangs when disabled
- `4da7861fb` zynseq: a paste between steps per beat keeps the notes' time in beats
- `54e36f0a4` autoconnect: a MIDI port name when its ALSA alias can't be parsed or naming fails
- `33af1009e` tests: TestClient.close() ends the process thread before jack_deactivate()
- `9a735f257` tests: TestClient uses zynthian_jack_process
- `1fa6d8043` tests: controller drivers' JACK clients end without a cancelled Python thread
- `fa67c891b` zynseq: skipped events don't go out as Active Sensing
- `fc4bc31d5` Launchpad Pro mk2: LED off for a pad without colour
- `669b2ea79` LV2: installing a bundle without plugins (e.g. presets)
- `576d8d351` zynseq: a stutter faster than one per clock retriggers every clock
- `4f14a2ca9` zynseq: Pattern::addEvent() without an unused variable
- `817a71186` zynseq tests: test_state_threads' child runs its own jackd
- `aa54448b8` state manager: a new ZS3 never takes zs3-0 or an id in use
- `dd1aeb267` zynthian_state_manager: chain import gives each imported chain its own id
- `fc1b9e793` snapshot merge: ignore ZS3 chains that aren't in the snapshot's chains
- `d1cf51b68` zynseq: edit a pattern under the process thread's lock
- `d4eb94555` zynseq: walk and change the sequences' tracks under the lock
- `30cf5fad6` zynseq: MIDI song select doesn't wait for the lock its callback holds
- `ebfb7c677` zynseq: Pattern::operator= copies the CC interpolation flags from 0
- `8c312e1ce` zynseq: a note recorded into the playhead's step doesn't play again in that pass
- `04c8acf5b` zynsmf: the transport's tempo only from a valid BBT position
- `3cf9257b8` zynautoconnect: leave out the ALSA Midi Through ports under every JACK backend
- `d1af30822` MPK mini mk3: note off of a note that isn't a pad's on the pads' channel
- `268bbe8a6` ctrldev manager: a driver whose device uid fails doesn't lose the state of all drivers
- `372656873` CUIA thread: survive an error raised before the event is read
- `5e40a9dcc` keybinding: an entry of modifiers only binds nothing
- `ac65a71ca` zynseq: changing the steps per beat moves the pattern's events

## 2026-12-22: rebased onto tomita 87fb8b091 (phase 1): "zynthian_gui: the websocket worker thread and the wsled_state stream work without WS LEDs" (`f06094196`) dropped, upstream took it as 2c06efc93; conflicts in "Update the (touch keypad) LEDs right after a screen change" (upstream 9db46e204 removed wsled_state_changed: our update_lock kept), "Engine selector: don't fail on a type without available engines" (our guard, then upstream's fit_categories()), "Snapshot merge: map the chain controllers' processor ids" (tests next to upstream's ZS3 audio levels tests: both); "Widgets without the controller column (SIDEBAR = False)": its test's bare screen gets upstream's widget_fullscreen; see rebase-onto-tomita-2026-12-22.md

## 2026-12-18: placed from dev: zynseq's JSON getters race, the playing sequences lock, the waiting children of a phrase that never starts (each after its test)

- `acb2264d8` zynseq tests: the children of a phrase that never starts stay STARTING
- `1215cca40` zynseq: stop the waiting children of a phrase that never starts
- `c8ee29178` zynseq tests: two threads get each other's JSON from getState()
- `155de12cf` zynseq: every JSON getter call returns its own string
- `fd8fa1808` zynseq tests: pad presses while the process thread drops stopped sequences
- `3c8fdfa95` zynseq: change the playing sequences only under the process thread's lock

## 2026-12-18: rebased onto tomita 9c0ac5597: conflict in "zynthian_signal_manager: unregister_all() also covers the last signal and subsignal": upstream's copy-on-write loop (0988cce09) with our +1 ranges; none of these commits taken upstream; see rebase-onto-tomita-2026-12-18.md

## 2026-12-17: tests: the bare jalv engines get the restart lock of upstream's crash restart (af039ebc2)

- `c4a28db97` tests: the bare jalv engines get the restart lock of upstream's crash restart

## 2026-12-17: placed from dev: touch keypad LEDs (3), the audio player's lost seek after load, late PipeWire ports, chain control's sidebar CUIAs, LV2 bank labels, widgets without the controller column

- `095249e5b` Touch keypad LEDs: skip unchanged colors, cache recolored button images
- `95a7c5ed3` Touch keypad LEDs: draw on show() like the LED strip; ALT labels follow ALT mode
- `87e040198` Update the (touch keypad) LEDs right after a screen change
- `c81707705` zynaudioplayer: a seek right after load() is no longer lost
- `18ea14134` Autoconnect: route ports that appear late (PipeWire), snapshot load waits for them
- `230d70cc6` chain control: SHOW/HIDE/TOGGLE_SIDEBAR reach the control subscreen
- `f531ad69b` LV2: a bank found only through its presets keeps its rdfs:label
- `87d62db6d` Widgets without the controller column (SIDEBAR = False)

## 2026-12-17: rebased onto tomita af039ebc2: upstream's jalv restart after a crash (af039ebc2) took the fixes of d7fd4dea and e08257b9 (now tests only), conflict in d94738e9 (jalv start failure), see rebase-onto-tomita-2026-12-17.md

## 2026-12-15: rebased onto tomita 1c11b55a4 (on the devtools snapshot): no conflicts, none of these commits taken upstream; not squashed (one upstream PR per fix); the test harness fix below moved in from devtools, right after `0f9e88a4a` (which adds test_exit.py); see rebase-onto-tomita-2026-12-15.md

- `53446c5a7` tests: children of the private jackd keep LD_LIBRARY_PATH (Arch test VM)

## 2026-12-13: zynthian_lv2 first-run fixes: no engine config error, jalv/ made for the caches (placed by age: 2026-11-26)

- `ad25df818` zynthian_lv2: no "Loading engine config failed" on a first run
- `28548b54e` zynthian_lv2: make jalv/ when saving the plugin info and presets caches

## 2026-12-13: placed from dev: zynseq fixes for songs (JACK position tick, appending tracks, play position, timebase, tempo change), presets on external storage, standalone engines missing from the engine config; features: processors' own MIDI outputs, zynseq hold / loop / tempo factor

- `6a3eeddb4` zynseq: the JACK position's tick moves within the beat, its bar counts on
- `9bfed7302` zynseq: setSequencePlayPosition() positions the tracks within their patterns
- `f8174f05a` zynseq: a sequence plays its timebase (tempo and time signature events)
- `765df553f` zynseq: a sequenced tempo change takes effect at its tick
- `85fe8e5c7` engines: standalone engines missing from the engine config are added
- `ed4120c19` Engines: external storage searched for presets to the bank list's depth, not entirely
- `1b05bc97a` zynseq: addTrackToSequence() appends by default
- `f3dcf0327` zynautoconnect: processors' own MIDI outputs to destinations
- `ad4480b4f` zynseq: hold and loop points of a playing sequence, a tempo factor

## 2026-12-05: rebased onto tomita c615f57d6 (for testing): conflicts in the jalv start commit (upstream b7bf1201's dynamic range class attributes and monotonic import, both kept) and in "notes played through the UI zmip reach zynseq's pattern recording" (upstream 050b3e2e's port alias guard ported into route_zynseq_record_inputs), see rebase-onto-tomita-2026-12-05.md

## 2026-12-03: CI builds the native router from zyncoder's tomita branch (its default branch vangelis got per-input SysEx to chains, bb7271f, which tomita's tests don't expect)

- `44086c2a3` CI: build the native router from zyncoder's tomita branch

## 2026-12-03: Tk mixer strip label without bank and preset parts; no SyntaxWarning in any module (after the sfz fix it needs); main menu Snapshots, ZS3s and Tempo on kits without buttons; audio effects get the chain's MIDI without MIDI tools (after the rebuild_midi_graph fix it needs). Placed by the age of the fixed upstream code

- `3519ad5f4` Tk mixer: the strip label when the description has no bank and preset parts
- `5ecfa468a` tests: no SyntaxWarning in any module; pytest no longer hides them
- `37d0b36f2` Main menu: Snapshots, ZS3s and Tempo on kits without buttons for them
- `50b5c9888` Chains: audio effects get the chain's MIDI also when there is no MIDI tool

## 2026-12-03: rebased onto tomita 001ee44d (2026-12-03, testing): upstream 001ee44d/066ba51f fixed the setbfree and config regexes, the escape sequence commit keeps only the sfz block (reworded); the jalv start-failure imports and the notAutomatic conditions next to upstream's trigger queue and trigger checks (4a774b18); see rebase-onto-tomita-2026-12-03.md

- `54e5467a2` zynthian_engine_sfz: no escape warning from the disabled opcode code
- `054e48b47` jalv engine: a jalv that exits or hangs at start fails the engine start
- `ccb59b4f8` LV2: controllers of pprops:notAutomatic ports aren't saved or restored

## 2026-12-03: rebased onto tomita 314e5a05 (2026-12-01, testing): upstream 25bc6c01/bae21ad5 rewrote FreewheelRunner.run(), the FreewheelRunner commit keeps only its test (reworded); the options list history fix reapplied inside upstream's screen_lock block (a785b571); see rebase-onto-tomita-2026-12-01.md

- `a991b2056` tests: a freewheel run right after activate() runs the whole time
- `e8aa878f0` zynthian_gui: an options list shown again doesn't end the screen history at an older one

## 2026-11-29: ordered by the age of the upstream code each fix touches, newest first; tests: no forked midiproc, jackd despite a broken metadata DB; pytest-timeout thread method; rebased onto tomita 93399851 without conflicts, see rebase-onto-tomita-2026-11-29b.md

- `7754b99b8` tests: no forked controller midiproc in the hermetic tests; jackd starts despite a broken JACK metadata DB
- `2142614fd` tests: pytest-timeout's thread method, so a test hanging in C ends the run

## 2026-11-29: rebased onto tomita e5403431: upstream took the code change of the ZS3 cursor fix (4fa0cd85, issue 1857), the commit keeps its test; see rebase-onto-tomita-2026-11-29.md

- `cf3b63d7c` zynthian_gui_zs3: reset the cursor before filling the list, not after

## 2026-11-29: tests: FreewheelRunner counts a run from the server's current cycle (the zynaudio2midi CI failures)

- `a991b2056` tests: FreewheelRunner counts a run from the server's current cycle

## 2026-11-29: from the retired 02-tkfix: Tk mixer strips without mixer widgets (with tests/unit/test_mixer_strip_widgets.py), engine selector with a type without engines, chain manager when a chain can't move, top bar with a CPU load above 100 %; LV2: controllers of notAutomatic ports aren't saved or restored

- `510407d0a` Mixer: skip drawing strips built without mixer widgets
- `5c0bff1eb` Mixer: also skip toggle, mute and DPM drawing on strips without mixer widgets
- `7e9ee8a03` Engine selector: don't fail on a type without available engines
- `f6474d5f9` Chain manager: don't break when a chain can't be moved
- `5a199c13a` Top bar: don't fail on a CPU load above 100 %
- `ccb59b4f8` LV2: controllers of pprops:notAutomatic ports aren't saved or restored

## 2026-11-28: rebased onto tomita 046817e4: "tests: test_view_state: the keymap state from get_keymap_state()" dropped (upstream 511edda9 made the same change); see rebase-onto-tomita-2026-11-28.md

## 2026-11-28: zs3: SS_ZS3_LIST signal, change_zs3_id(), ZS3_DELETE CUIA

- `44cbad726` zs3: SS_ZS3_LIST signal, change_zs3_id(), ZS3_DELETE CUIA

## 2026-11-27: rebased onto tomita 26c42c46: conflicts in the vanished-device and snapshot-merge commits (upstream's two-channel audio to MIDI converter, its router-output fix 9f5a87c3); the screen history test with an RLock as zynthian_gui (7b6fbaa2); see rebase-onto-tomita-2026-11-27b.md

## 2026-11-27: rebased onto tomita 5b0b6966: conflict in CHAIN_OPTIONS (upstream's audio2midi screen), the legacy snapshot import-cycle commit fixed for 876d5e2d's AUDIO2MIDI_UID; nothing dropped, see rebase-onto-tomita-2026-11-27.md

## 2026-11-27: test_view_state: the keymap state from get_keymap_state() (upstream f1c9be06)

- `603420a04` tests: test_view_state: the keymap state from get_keymap_state()

## 2026-11-26: Tk: an options list shown again keeps the screen history (BACK from Admin's settings)

- `e8aa878f0` zynthian_gui: an options list shown again doesn't end the screen history at an older one

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts, nothing dropped; the ENABLE_MIDI_LEARN_CC / MIDI_UNLEARN_NODE docstrings use "Params:" (upstream's test_cuia_docstrings.py, dd012ced); see rebase-onto-tomita-2026-11-26.md

- `dec370b9e` zynthian_gui: ENABLE_MIDI_LEARN_CC and MIDI_UNLEARN_NODE find the controller by processor id and symbol

## 2026-11-26: chain controllers: the snapshot-merge and purge fixes; UI-zmip notes reach pattern recording; Tk "Record from MIDI" again

- `c13ff5ee5` Chain controllers: removing a processor no longer drops all of them
- `bc1fe922d` Snapshot merge: map the chain controllers' processor ids
- `5f10b9733` autoconnect: notes played through the UI zmip reach zynseq's pattern recording
- `50d2d5374` Tk pattern editor: "Record from MIDI" in the pattern options with touch navigation

## 2026-11-24: Organelle widget: V4 kits' select mode and AUX switches; the push of those switches no longer taken

- `3c5d07919` Organelle widget: the select mode and AUX switches on V4 kits
- `aedf2cada` Organelle widget: don't take the push of the select mode and AUX switches

## 2026-11-21: rebased onto tomita 3dbab929d: no conflicts, nothing upstream took (pull requests #618, #619 still open); see rebase-onto-tomita-2026-11-21.md

## 2026-11-21: jalv's output decoded with errors="replace": an invalid UTF-8 byte no longer ends its reading

- `995724b33` jalv engine: an invalid UTF-8 byte in jalv's output doesn't stop its reading

## 2026-11-20: rebased onto tomita 0c1098a68: the APC40 mk2 end() and Behringer Motor reset_feedback() fixes (de6ea448, 6a360d91) dropped: upstream's CC feedback broker (d6d08865) rewrote both drivers and removed the code they fixed; the import-cycle fix's conflict with the broker import resolved; see rebase-onto-tomita-2026-11-20c.md

- `1d2e1fad4` zyngine: break the state manager <-> chain manager / legacy snapshot import cycle

## 2026-11-20: An engine that fails to start (jalv exits or hangs before its prompt) fails the processor add cleanly: no hang, no empty chain

- `076d2b826` Chain manager: an engine that fails to start fails the processor add cleanly
- `054e48b47` jalv engine: a jalv that exits or hangs at start fails the engine start
- `91bbe8b52` GUI: a new chain whose processor fails to start isn't left empty
- `b96bcb169` jalv engine: the output thread stops when jalv ends
- `faeec63e8` zynthian_lv2: test_lv2_plugin() returns when jalv ends before its prompt

## 2026-11-20: the strand when the changelog started

52 commits on tomita `6e0527a45`, written 2026-11-02 to 2026-11-20.

- **zynmixer:** no invalid free or stale buffers with solo, sends and period changes; no deadlock
  under pipewire-jack when a strip or send is removed; the Python binding calls the functions
  libzynmixer has (`0f9e88a4a`, `d5e7a8390`, `bc500e565`).
- **zynseq bindings:** restypes for uint8_t, bool and int16_t results, the `offset` typo, the
  CHANNEL_CHARS comma, save_pattern, transport client ids, reset()/setState() clear the selected
  pattern, zynseq.h without undefined functions (`9ed700942`, `254f92fc1`, `1b48bcf36`,
  `8bddfd639`, `f1581e06f`, `7e315ec73`, `a5aab9551`, `7b24f1f26`, `4cb2e0b9a`).
- **Native code:** printf formats for 64-bit sizes and 32-bit ARM (`cc8bad7fa`, `58eec15be`);
  invalid escape sequences in Python string literals (`54e5467a2`).
- **Snapshots:** the oldest legacy formats load (87 of 366 shared snapshots failed in the
  converter), LinuxSampler SFZ chains load with sfizz, a vanished MIDI device no longer fails a
  load, load progress in the state manager, bankless mode and bank deletion select the right bank,
  the state manager import cycle broken (`060e60e16`, `865aee40c`, `d9193aba5`, `a4fb08c68`,
  `d91ffbf51`, `0b1cb8659`, `1d2e1fad4`).
- **Engines:** interactive shells with TERM=dumb, Aeolus and setBfree end the busy state when their
  start fails, Aeolus opens its OSC server first, presets whose id is a list, the plugin UI type
  from lilv, the audio player's exit crash, ALSA mixer start-up (`69588d3be`, `d0ea00da8`,
  `73b4486de`, `7b73f21b7`, `d76470e8d`, `788f25ea7`, `80dd4802f`, `3ebe4ff2e`).
- **Tk UI and CUIAs:** MIXER/ZYNPOT_ABS with string arguments, SELECT without index, MIDI learn
  CUIAs by processor id and symbol, CHAIN_OPTIONS, MENU on special processors, pattern editor and
  ZS3 cursors, MIDI recorder rows, randomize within min/max, the 4-column main menu's MIDI Output
  (`06bd8e389`, `93c93d234`, `dec370b9e`, `bfed976e3`, `156e24475`, `f88d3b68c`, `cf3b63d7c`,
  `eb89dacc8`, `a5e6839b7`, `2a3ab7365`).
- **Controller drivers and widgets:** launchpad_pro_mk2 sends mode, the samplv1 widget's module
  path (`54ca56fcb`, `e311a46ed`); APC40 mk2 and Behringer Motor unregistered their handlers
  correctly (de6ea448, 6a360d91: dropped in the rebase onto tomita 0c1098a6, see the entry
  there).
- **Robustness and tests:** signal manager unregister_all(), the websocket worker without WS LEDs,
  rebuild_midi_graph() releases its lock, the websocket test skipped where the server is stubbed,
  strict-xfail markers of fixed defects dropped (`02d7da733`, `f06094196` (taken upstream as 2c06efc93, 2026-12-21), `80edb1e5e`,
  `d9d334baf`). The per-fix status is in [upstream-candidates.md](../upstream-candidates.md).

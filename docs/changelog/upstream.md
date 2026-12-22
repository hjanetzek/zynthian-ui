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
- `f0a257b9c` zynautoconnect: leave out the ALSA Midi Through ports under every JACK backend
- `4fc65191a` MPK mini mk3: note off of a note that isn't a pad's on the pads' channel
- `66c652c8b` ctrldev manager: a driver whose device uid fails doesn't lose the state of all drivers
- `dedfb6c0b` CUIA thread: survive an error raised before the event is read
- `071eb34c7` keybinding: an entry of modifiers only binds nothing
- `2361475ec` zynseq: changing the steps per beat moves the pattern's events

## 2026-12-22: rebased onto tomita 87fb8b091 (phase 1): "zynthian_gui: the websocket worker thread and the wsled_state stream work without WS LEDs" (`f06094196`) dropped, upstream took it as 2c06efc93; conflicts in "Update the (touch keypad) LEDs right after a screen change" (upstream 9db46e204 removed wsled_state_changed: our update_lock kept), "Engine selector: don't fail on a type without available engines" (our guard, then upstream's fit_categories()), "Snapshot merge: map the chain controllers' processor ids" (tests next to upstream's ZS3 audio levels tests: both); "Widgets without the controller column (SIDEBAR = False)": its test's bare screen gets upstream's widget_fullscreen; see rebase-onto-tomita-2026-12-22.md

## 2026-12-18: placed from dev: zynseq's JSON getters race, the playing sequences lock, the waiting children of a phrase that never starts (each after its test)

- `b88c44d1e` zynseq tests: the children of a phrase that never starts stay STARTING
- `a00ba4b2b` zynseq: stop the waiting children of a phrase that never starts
- `54dbcfbf4` zynseq tests: two threads get each other's JSON from getState()
- `ae7bd02cc` zynseq: every JSON getter call returns its own string
- `792c3ab97` zynseq tests: pad presses while the process thread drops stopped sequences
- `c25b23222` zynseq: change the playing sequences only under the process thread's lock

## 2026-12-18: rebased onto tomita 9c0ac5597: conflict in "zynthian_signal_manager: unregister_all() also covers the last signal and subsignal": upstream's copy-on-write loop (0988cce09) with our +1 ranges; none of these commits taken upstream; see rebase-onto-tomita-2026-12-18.md

## 2026-12-17: tests: the bare jalv engines get the restart lock of upstream's crash restart (af039ebc2)

- `302551b45` tests: the bare jalv engines get the restart lock of upstream's crash restart

## 2026-12-17: placed from dev: touch keypad LEDs (3), the audio player's lost seek after load, late PipeWire ports, chain control's sidebar CUIAs, LV2 bank labels, widgets without the controller column

- `7c8f3628c` Touch keypad LEDs: skip unchanged colors, cache recolored button images
- `1a8162f35` Touch keypad LEDs: draw on show() like the LED strip; ALT labels follow ALT mode
- `4ca8dea59` Update the (touch keypad) LEDs right after a screen change
- `6a7b2c49c` zynaudioplayer: a seek right after load() is no longer lost
- `65daa0e48` Autoconnect: route ports that appear late (PipeWire), snapshot load waits for them
- `bb7a5240b` chain control: SHOW/HIDE/TOGGLE_SIDEBAR reach the control subscreen
- `53482d1b5` LV2: a bank found only through its presets keeps its rdfs:label
- `8c1d90ffb` Widgets without the controller column (SIDEBAR = False)

## 2026-12-17: rebased onto tomita af039ebc2: upstream's jalv restart after a crash (af039ebc2) took the fixes of d7fd4dea and e08257b9 (now tests only), conflict in d94738e9 (jalv start failure), see rebase-onto-tomita-2026-12-17.md

## 2026-12-15: rebased onto tomita 1c11b55a4 (on the devtools snapshot): no conflicts, none of these commits taken upstream; not squashed (one upstream PR per fix); the test harness fix below moved in from devtools, right after `1ebd7a300` (which adds test_exit.py); see rebase-onto-tomita-2026-12-15.md

- `cde5f23df` tests: children of the private jackd keep LD_LIBRARY_PATH (Arch test VM)

## 2026-12-13: zynthian_lv2 first-run fixes: no engine config error, jalv/ made for the caches (placed by age: 2026-11-26)

- `a2f0e6565` zynthian_lv2: no "Loading engine config failed" on a first run
- `f36502d93` zynthian_lv2: make jalv/ when saving the plugin info and presets caches

## 2026-12-13: placed from dev: zynseq fixes for songs (JACK position tick, appending tracks, play position, timebase, tempo change), presets on external storage, standalone engines missing from the engine config; features: processors' own MIDI outputs, zynseq hold / loop / tempo factor

- `88656650c` zynseq: the JACK position's tick moves within the beat, its bar counts on
- `e933052fa` zynseq: setSequencePlayPosition() positions the tracks within their patterns
- `eb5b5f7a9` zynseq: a sequence plays its timebase (tempo and time signature events)
- `a2efbac05` zynseq: a sequenced tempo change takes effect at its tick
- `1126fc206` engines: standalone engines missing from the engine config are added
- `829dc851f` Engines: external storage searched for presets to the bank list's depth, not entirely
- `9f1bf72d0` zynseq: addTrackToSequence() appends by default
- `2697756f6` zynautoconnect: processors' own MIDI outputs to destinations
- `ab5e4e925` zynseq: hold and loop points of a playing sequence, a tempo factor

## 2026-12-05: rebased onto tomita c615f57d6 (for testing): conflicts in the jalv start commit (upstream b7bf1201's dynamic range class attributes and monotonic import, both kept) and in "notes played through the UI zmip reach zynseq's pattern recording" (upstream 050b3e2e's port alias guard ported into route_zynseq_record_inputs), see rebase-onto-tomita-2026-12-05.md

## 2026-12-03: CI builds the native router from zyncoder's tomita branch (its default branch vangelis got per-input SysEx to chains, bb7271f, which tomita's tests don't expect)

- `44086c2a3` CI: build the native router from zyncoder's tomita branch

## 2026-12-03: Tk mixer strip label without bank and preset parts; no SyntaxWarning in any module (after the sfz fix it needs); main menu Snapshots, ZS3s and Tempo on kits without buttons; audio effects get the chain's MIDI without MIDI tools (after the rebuild_midi_graph fix it needs). Placed by the age of the fixed upstream code

- `1781d8233` Tk mixer: the strip label when the description has no bank and preset parts
- `6ed923def` tests: no SyntaxWarning in any module; pytest no longer hides them
- `b90e7ab8a` Main menu: Snapshots, ZS3s and Tempo on kits without buttons for them
- `59b364fb1` Chains: audio effects get the chain's MIDI also when there is no MIDI tool

## 2026-12-03: rebased onto tomita 001ee44d (2026-12-03, testing): upstream 001ee44d/066ba51f fixed the setbfree and config regexes, the escape sequence commit keeps only the sfz block (reworded); the jalv start-failure imports and the notAutomatic conditions next to upstream's trigger queue and trigger checks (4a774b18); see rebase-onto-tomita-2026-12-03.md

- `a37facb8d` zynthian_engine_sfz: no escape warning from the disabled opcode code
- `61c2921ee` jalv engine: a jalv that exits or hangs at start fails the engine start
- `8b2ce2eaf` LV2: controllers of pprops:notAutomatic ports aren't saved or restored

## 2026-12-03: rebased onto tomita 314e5a05 (2026-12-01, testing): upstream 25bc6c01/bae21ad5 rewrote FreewheelRunner.run(), the FreewheelRunner commit keeps only its test (reworded); the options list history fix reapplied inside upstream's screen_lock block (a785b571); see rebase-onto-tomita-2026-12-01.md

- `547da72b8` tests: a freewheel run right after activate() runs the whole time
- `524466c29` zynthian_gui: an options list shown again doesn't end the screen history at an older one

## 2026-11-29: ordered by the age of the upstream code each fix touches, newest first; tests: no forked midiproc, jackd despite a broken metadata DB; pytest-timeout thread method; rebased onto tomita 93399851 without conflicts, see rebase-onto-tomita-2026-11-29b.md

- `439128087` tests: no forked controller midiproc in the hermetic tests; jackd starts despite a broken JACK metadata DB
- `7ae09cd93` tests: pytest-timeout's thread method, so a test hanging in C ends the run

## 2026-11-29: rebased onto tomita e5403431: upstream took the code change of the ZS3 cursor fix (4fa0cd85, issue 1857), the commit keeps its test; see rebase-onto-tomita-2026-11-29.md

- `1429a746e` zynthian_gui_zs3: reset the cursor before filling the list, not after

## 2026-11-29: tests: FreewheelRunner counts a run from the server's current cycle (the zynaudio2midi CI failures)

- `547da72b8` tests: FreewheelRunner counts a run from the server's current cycle

## 2026-11-29: from the retired 02-tkfix: Tk mixer strips without mixer widgets (with tests/unit/test_mixer_strip_widgets.py), engine selector with a type without engines, chain manager when a chain can't move, top bar with a CPU load above 100 %; LV2: controllers of notAutomatic ports aren't saved or restored

- `fadf009d4` Mixer: skip drawing strips built without mixer widgets
- `aa0914c48` Mixer: also skip toggle, mute and DPM drawing on strips without mixer widgets
- `b17472b22` Engine selector: don't fail on a type without available engines
- `5d20c65dc` Chain manager: don't break when a chain can't be moved
- `9dacb4875` Top bar: don't fail on a CPU load above 100 %
- `8b2ce2eaf` LV2: controllers of pprops:notAutomatic ports aren't saved or restored

## 2026-11-28: rebased onto tomita 046817e4: "tests: test_view_state: the keymap state from get_keymap_state()" dropped (upstream 511edda9 made the same change); see rebase-onto-tomita-2026-11-28.md

## 2026-11-28: zs3: SS_ZS3_LIST signal, change_zs3_id(), ZS3_DELETE CUIA

- `7573a3874` zs3: SS_ZS3_LIST signal, change_zs3_id(), ZS3_DELETE CUIA

## 2026-11-27: rebased onto tomita 26c42c46: conflicts in the vanished-device and snapshot-merge commits (upstream's two-channel audio to MIDI converter, its router-output fix 9f5a87c3); the screen history test with an RLock as zynthian_gui (7b6fbaa2); see rebase-onto-tomita-2026-11-27b.md

## 2026-11-27: rebased onto tomita 5b0b6966: conflict in CHAIN_OPTIONS (upstream's audio2midi screen), the legacy snapshot import-cycle commit fixed for 876d5e2d's AUDIO2MIDI_UID; nothing dropped, see rebase-onto-tomita-2026-11-27.md

## 2026-11-27: test_view_state: the keymap state from get_keymap_state() (upstream f1c9be06)

- `603420a04` tests: test_view_state: the keymap state from get_keymap_state()

## 2026-11-26: Tk: an options list shown again keeps the screen history (BACK from Admin's settings)

- `524466c29` zynthian_gui: an options list shown again doesn't end the screen history at an older one

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts, nothing dropped; the ENABLE_MIDI_LEARN_CC / MIDI_UNLEARN_NODE docstrings use "Params:" (upstream's test_cuia_docstrings.py, dd012ced); see rebase-onto-tomita-2026-11-26.md

- `0d430c4db` zynthian_gui: ENABLE_MIDI_LEARN_CC and MIDI_UNLEARN_NODE find the controller by processor id and symbol

## 2026-11-26: chain controllers: the snapshot-merge and purge fixes; UI-zmip notes reach pattern recording; Tk "Record from MIDI" again

- `9acfdfd4a` Chain controllers: removing a processor no longer drops all of them
- `54c9406d0` Snapshot merge: map the chain controllers' processor ids
- `0c7748be8` autoconnect: notes played through the UI zmip reach zynseq's pattern recording
- `9346ee6e4` Tk pattern editor: "Record from MIDI" in the pattern options with touch navigation

## 2026-11-24: Organelle widget: V4 kits' select mode and AUX switches; the push of those switches no longer taken

- `62ba4b604` Organelle widget: the select mode and AUX switches on V4 kits
- `d470bca14` Organelle widget: don't take the push of the select mode and AUX switches

## 2026-11-21: rebased onto tomita 3dbab929d: no conflicts, nothing upstream took (pull requests #618, #619 still open); see rebase-onto-tomita-2026-11-21.md

## 2026-11-21: jalv's output decoded with errors="replace": an invalid UTF-8 byte no longer ends its reading

- `41a4e8852` jalv engine: an invalid UTF-8 byte in jalv's output doesn't stop its reading

## 2026-11-20: rebased onto tomita 0c1098a68: the APC40 mk2 end() and Behringer Motor reset_feedback() fixes (de6ea448, 6a360d91) dropped: upstream's CC feedback broker (d6d08865) rewrote both drivers and removed the code they fixed; the import-cycle fix's conflict with the broker import resolved; see rebase-onto-tomita-2026-11-20c.md

- `b0836d14f` zyngine: break the state manager <-> chain manager / legacy snapshot import cycle

## 2026-11-20: An engine that fails to start (jalv exits or hangs before its prompt) fails the processor add cleanly: no hang, no empty chain

- `e872348ad` Chain manager: an engine that fails to start fails the processor add cleanly
- `61c2921ee` jalv engine: a jalv that exits or hangs at start fails the engine start
- `5ca45b0fb` GUI: a new chain whose processor fails to start isn't left empty
- `7a50c6008` jalv engine: the output thread stops when jalv ends
- `e5c867b20` zynthian_lv2: test_lv2_plugin() returns when jalv ends before its prompt

## 2026-11-20: the strand when the changelog started

52 commits on tomita `6e0527a45`, written 2026-11-02 to 2026-11-20.

- **zynmixer:** no invalid free or stale buffers with solo, sends and period changes; no deadlock
  under pipewire-jack when a strip or send is removed; the Python binding calls the functions
  libzynmixer has (`1ebd7a300`, `372da474f`, `d8b0f740c`).
- **zynseq bindings:** restypes for uint8_t, bool and int16_t results, the `offset` typo, the
  CHANNEL_CHARS comma, save_pattern, transport client ids, reset()/setState() clear the selected
  pattern, zynseq.h without undefined functions (`548dbad74`, `63bac3375`, `5f44f196c`,
  `a2fedbf27`, `9e073f7ff`, `619beebf0`, `14d47b449`, `e2c5ade03`, `32e3f9268`).
- **Native code:** printf formats for 64-bit sizes and 32-bit ARM (`c6d61d555`, `30e05c6f0`);
  invalid escape sequences in Python string literals (`a37facb8d`).
- **Snapshots:** the oldest legacy formats load (87 of 366 shared snapshots failed in the
  converter), LinuxSampler SFZ chains load with sfizz, a vanished MIDI device no longer fails a
  load, load progress in the state manager, bankless mode and bank deletion select the right bank,
  the state manager import cycle broken (`9ae897871`, `0a98e02be`, `bcf4a5ea5`, `caf1d50ab`,
  `a7a3840a0`, `1e14ba206`, `b0836d14f`).
- **Engines:** interactive shells with TERM=dumb, Aeolus and setBfree end the busy state when their
  start fails, Aeolus opens its OSC server first, presets whose id is a list, the plugin UI type
  from lilv, the audio player's exit crash, ALSA mixer start-up (`3668a968b`, `e6871196e`,
  `540907890`, `4ac916ab1`, `8f3c3dec3`, `03b03ac64`, `db4acaecf`, `705fb4065`).
- **Tk UI and CUIAs:** MIXER/ZYNPOT_ABS with string arguments, SELECT without index, MIDI learn
  CUIAs by processor id and symbol, CHAIN_OPTIONS, MENU on special processors, pattern editor and
  ZS3 cursors, MIDI recorder rows, randomize within min/max, the 4-column main menu's MIDI Output
  (`1f494ce6f`, `07c6ad63c`, `0d430c4db`, `3dbb267ab`, `63c59f205`, `854570d44`, `1429a746e`,
  `44eb6dd91`, `d61cbd287`, `305a7d555`).
- **Controller drivers and widgets:** launchpad_pro_mk2 sends mode, the samplv1 widget's module
  path (`0253098e3`, `30964b721`); APC40 mk2 and Behringer Motor unregistered their handlers
  correctly (de6ea448, 6a360d91: dropped in the rebase onto tomita 0c1098a6, see the entry
  there).
- **Robustness and tests:** signal manager unregister_all(), the websocket worker without WS LEDs,
  rebuild_midi_graph() releases its lock, the websocket test skipped where the server is stubbed,
  strict-xfail markers of fixed defects dropped (`c14027756`, `f06094196` (taken upstream as 2c06efc93, 2026-12-21), `3c36a887e`,
  `a144503ce`). The per-fix status is in [upstream-candidates.md](../upstream-candidates.md).

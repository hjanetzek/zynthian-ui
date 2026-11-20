# Changelog: 01-upstream, fixes for upstream

What strand 01 of `main` changes, newest entry first. The strand holds self-contained fixes that
apply directly on origin/tomita; it is offered upstream as zynthian/zynthian-ui#617 (branch
`hjanetzek:upstream-fixes` = `strand/01-upstream`). Its commits carry no Claude-Session lines and
the strand has no changelog commit of its own (it would land in the pull request): this file is a
changelog commit in strand 10, below 10's own. See [README.md](README.md).

## 2026-12-03: CI builds the native router from zyncoder's tomita branch (its default branch vangelis got per-input SysEx to chains, bb7271f, which tomita's tests don't expect)

- `f66031934` CI: build the native router from zyncoder's tomita branch

## 2026-12-03: Tk mixer strip label without bank and preset parts; no SyntaxWarning in any module (after the sfz fix it needs); main menu Snapshots, ZS3s and Tempo on kits without buttons; audio effects get the chain's MIDI without MIDI tools (after the rebuild_midi_graph fix it needs). Placed by the age of the fixed upstream code

- `bccb118b7` Tk mixer: the strip label when the description has no bank and preset parts
- `32402814f` tests: no SyntaxWarning in any module; pytest no longer hides them
- `7a6bcac8c` Main menu: Snapshots, ZS3s and Tempo on kits without buttons for them
- `5395a2512` Chains: audio effects get the chain's MIDI also when there is no MIDI tool

## 2026-12-03: rebased onto tomita 001ee44d (2026-12-03, testing): upstream 001ee44d/066ba51f fixed the setbfree and config regexes, the escape sequence commit keeps only the sfz block (reworded); the jalv start-failure imports and the notAutomatic conditions next to upstream's trigger queue and trigger checks (4a774b18); see rebase-onto-tomita-2026-12-03.md

- `e1afaf921` zynthian_engine_sfz: no escape warning from the disabled opcode code
- `551a6ff04` jalv engine: a jalv that exits or hangs at start fails the engine start
- `549f08aad` LV2: controllers of pprops:notAutomatic ports aren't saved or restored

## 2026-12-03: rebased onto tomita 314e5a05 (2026-12-01, testing): upstream 25bc6c01/bae21ad5 rewrote FreewheelRunner.run(), the FreewheelRunner commit keeps only its test (reworded); the options list history fix reapplied inside upstream's screen_lock block (a785b571); see rebase-onto-tomita-2026-12-01.md

- `14161744b` tests: a freewheel run right after activate() runs the whole time
- `932acc641` zynthian_gui: an options list shown again doesn't end the screen history at an older one

## 2026-11-29: ordered by the age of the upstream code each fix touches, newest first; tests: no forked midiproc, jackd despite a broken metadata DB; pytest-timeout thread method; rebased onto tomita 93399851 without conflicts, see rebase-onto-tomita-2026-11-29b.md

- `186d5677c` tests: no forked controller midiproc in the hermetic tests; jackd starts despite a broken JACK metadata DB
- `31bc796f8` tests: pytest-timeout's thread method, so a test hanging in C ends the run

## 2026-11-29: rebased onto tomita e5403431: upstream took the code change of the ZS3 cursor fix (4fa0cd85, issue 1857), the commit keeps its test; see rebase-onto-tomita-2026-11-29.md

- `556dd525d` zynthian_gui_zs3: reset the cursor before filling the list, not after

## 2026-11-29: tests: FreewheelRunner counts a run from the server's current cycle (the zynaudio2midi CI failures)

- `14161744b` tests: FreewheelRunner counts a run from the server's current cycle

## 2026-11-29: from the retired 02-tkfix: Tk mixer strips without mixer widgets (with tests/unit/test_mixer_strip_widgets.py), engine selector with a type without engines, chain manager when a chain can't move, top bar with a CPU load above 100 %; LV2: controllers of notAutomatic ports aren't saved or restored

- `9e94ae1ed` Mixer: skip drawing strips built without mixer widgets
- `3013e3d1e` Mixer: also skip toggle, mute and DPM drawing on strips without mixer widgets
- `9cd65ed99` Engine selector: don't fail on a type without available engines
- `59a51ba8f` Chain manager: don't break when a chain can't be moved
- `76f1daf3f` Top bar: don't fail on a CPU load above 100 %
- `549f08aad` LV2: controllers of pprops:notAutomatic ports aren't saved or restored

## 2026-11-28: rebased onto tomita 046817e4: "tests: test_view_state: the keymap state from get_keymap_state()" dropped (upstream 511edda9 made the same change); see rebase-onto-tomita-2026-11-28.md

## 2026-11-28: zs3: SS_ZS3_LIST signal, change_zs3_id(), ZS3_DELETE CUIA

- `5f1ec8fca` zs3: SS_ZS3_LIST signal, change_zs3_id(), ZS3_DELETE CUIA

## 2026-11-27: rebased onto tomita 26c42c46: conflicts in the vanished-device and snapshot-merge commits (upstream's two-channel audio to MIDI converter, its router-output fix 9f5a87c3); the screen history test with an RLock as zynthian_gui (7b6fbaa2); see rebase-onto-tomita-2026-11-27b.md

## 2026-11-27: rebased onto tomita 5b0b6966: conflict in CHAIN_OPTIONS (upstream's audio2midi screen), the legacy snapshot import-cycle commit fixed for 876d5e2d's AUDIO2MIDI_UID; nothing dropped, see rebase-onto-tomita-2026-11-27.md

## 2026-11-27: test_view_state: the keymap state from get_keymap_state() (upstream f1c9be06)

- `603420a04` tests: test_view_state: the keymap state from get_keymap_state()

## 2026-11-26: Tk: an options list shown again keeps the screen history (BACK from Admin's settings)

- `932acc641` zynthian_gui: an options list shown again doesn't end the screen history at an older one

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts, nothing dropped; the ENABLE_MIDI_LEARN_CC / MIDI_UNLEARN_NODE docstrings use "Params:" (upstream's test_cuia_docstrings.py, dd012ced); see rebase-onto-tomita-2026-11-26.md

- `80f094829` zynthian_gui: ENABLE_MIDI_LEARN_CC and MIDI_UNLEARN_NODE find the controller by processor id and symbol

## 2026-11-26: chain controllers: the snapshot-merge and purge fixes; UI-zmip notes reach pattern recording; Tk "Record from MIDI" again

- `045aca44c` Chain controllers: removing a processor no longer drops all of them
- `e5f14fffe` Snapshot merge: map the chain controllers' processor ids
- `4955ffb5c` autoconnect: notes played through the UI zmip reach zynseq's pattern recording
- `5f860ae4e` Tk pattern editor: "Record from MIDI" in the pattern options with touch navigation

## 2026-11-24: Organelle widget: V4 kits' select mode and AUX switches; the push of those switches no longer taken

- `b9926167a` Organelle widget: the select mode and AUX switches on V4 kits
- `580c4284f` Organelle widget: don't take the push of the select mode and AUX switches

## 2026-11-21: rebased onto tomita 3dbab929d: no conflicts, nothing upstream took (pull requests #618, #619 still open); see rebase-onto-tomita-2026-11-21.md

## 2026-11-21: jalv's output decoded with errors="replace": an invalid UTF-8 byte no longer ends its reading

- `73cf09ab6` jalv engine: an invalid UTF-8 byte in jalv's output doesn't stop its reading

## 2026-11-20: rebased onto tomita 0c1098a68: the APC40 mk2 end() and Behringer Motor reset_feedback() fixes (de6ea448, 6a360d91) dropped: upstream's CC feedback broker (d6d08865) rewrote both drivers and removed the code they fixed; the import-cycle fix's conflict with the broker import resolved; see rebase-onto-tomita-2026-11-20c.md

- `4b1efae40` zyngine: break the state manager <-> chain manager / legacy snapshot import cycle

## 2026-11-20: An engine that fails to start (jalv exits or hangs before its prompt) fails the processor add cleanly: no hang, no empty chain

- `5163b42c6` Chain manager: an engine that fails to start fails the processor add cleanly
- `551a6ff04` jalv engine: a jalv that exits or hangs at start fails the engine start
- `b6d0801ee` GUI: a new chain whose processor fails to start isn't left empty
- `c4397b9df` jalv engine: the output thread stops when jalv ends
- `95ce8d78a` zynthian_lv2: test_lv2_plugin() returns when jalv ends before its prompt

## 2026-11-20: the strand when the changelog started

52 commits on tomita `6e0527a45`, written 2026-11-02 to 2026-11-20.

- **zynmixer:** no invalid free or stale buffers with solo, sends and period changes; no deadlock
  under pipewire-jack when a strip or send is removed; the Python binding calls the functions
  libzynmixer has (`c1100118c`, `0ecda6a5c`, `3daf0d1b9`).
- **zynseq bindings:** restypes for uint8_t, bool and int16_t results, the `offset` typo, the
  CHANNEL_CHARS comma, save_pattern, transport client ids, reset()/setState() clear the selected
  pattern, zynseq.h without undefined functions (`eabad2c79`, `ab74b5d24`, `6691a878c`,
  `dcd16e96e`, `ce2e7a829`, `4a8c5d0e1`, `86ac3c14b`, `f41b9a12d`, `f4145fbca`).
- **Native code:** printf formats for 64-bit sizes and 32-bit ARM (`9c2205429`, `4190b1cda`);
  invalid escape sequences in Python string literals (`e1afaf921`).
- **Snapshots:** the oldest legacy formats load (87 of 366 shared snapshots failed in the
  converter), LinuxSampler SFZ chains load with sfizz, a vanished MIDI device no longer fails a
  load, load progress in the state manager, bankless mode and bank deletion select the right bank,
  the state manager import cycle broken (`21fe74da9`, `9a0ce6105`, `e42ee42f8`, `c567b0b6b`,
  `4f76ec4a9`, `43813d003`, `4b1efae40`).
- **Engines:** interactive shells with TERM=dumb, Aeolus and setBfree end the busy state when their
  start fails, Aeolus opens its OSC server first, presets whose id is a list, the plugin UI type
  from lilv, the audio player's exit crash, ALSA mixer start-up (`d87e6f017`, `38b529987`,
  `e70e4db91`, `d11021f71`, `5be2da288`, `22fb294ef`, `5f3fe813f`, `685254d0b`).
- **Tk UI and CUIAs:** MIXER/ZYNPOT_ABS with string arguments, SELECT without index, MIDI learn
  CUIAs by processor id and symbol, CHAIN_OPTIONS, MENU on special processors, pattern editor and
  ZS3 cursors, MIDI recorder rows, randomize within min/max, the 4-column main menu's MIDI Output
  (`242e27267`, `ab93d1b39`, `80f094829`, `73f8bb4db`, `c1b075959`, `646e4bd28`, `556dd525d`,
  `b099f6319`, `121cf4533`, `6f154e0c9`).
- **Controller drivers and widgets:** launchpad_pro_mk2 sends mode, the samplv1 widget's module
  path (`1f8cc2aa2`, `6823aa07c`); APC40 mk2 and Behringer Motor unregistered their handlers
  correctly (de6ea448, 6a360d91: dropped in the rebase onto tomita 0c1098a6, see the entry
  there).
- **Robustness and tests:** signal manager unregister_all(), the websocket worker without WS LEDs,
  rebuild_midi_graph() releases its lock, the websocket test skipped where the server is stubbed,
  strict-xfail markers of fixed defects dropped (`0e25fbb28`, `b6ffe287f`, `7e829a7d2`,
  `d7b837e37`). The per-fix status is in [upstream-candidates.md](../upstream-candidates.md).

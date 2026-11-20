# Changelog: 05-tkabs, toolkit-independent UI logic

What strand 05 of `main` changes, newest entry first: the UI logic of Tk screens and widgets moved
into modules both UIs (Tk and Qt) use, `zyngui/zynthian_*_data.py` and friends, with the Tk
screens calling them. Needs strands 02 and 03. Marker `strand/05-tkabs`; this file is the strand's
last commit (see [README.md](README.md)). The curated upstream offer of this work is the separate
branch `tk-ui-abstraction`.

## 2026-12-05: Control grid: a cell follows its controller's range and labels (upstream #629)

- `fe7f11df7` Control grid: a cell changes with its controller's range and labels, not only its value

## 2026-12-03: Control options' info texts and help pages in the shared MIDI learn module; websocket listen address from ZYNTHIAN_UI_WS_BIND; control grid presses fire LV2 triggers (upstream 4a774b18)

- `8b6ab4dae` Control options: the info texts and help pages in the shared MIDI learn module
- `276cdde29` Websocket: listen address from ZYNTHIAN_UI_WS_BIND (default localhost only)
- `3f330c6f3` Control grid: a press fires LV2 triggers without ticks (upstream 4a774b18)

## 2026-12-03: rebased onto tomita 314e5a05 (2026-12-01, testing): conflict in the websocket mixin commit, upstream's localhost binding (d108c4a4) and state_key getattr (3939683b) ported into zyngui/zynthian_websocket.py; see rebase-onto-tomita-2026-12-01.md

- `0d45814a4` zyngui: websocket server and feedback streams in a toolkit-independent mixin

## 2026-12-03: rebased onto tomita 1132870f (2026-11-30, testing): conflicts in the audio input list move (upstream 54c1acd3's input control lookup and log ported into zynthian_audio_out_data.alsa_input_controls()) and the MIDI learn module (upstream #1819's CC mode and unlearn info texts and help page through cc_mode_label(), unlearn_label() and CC_MODES); see rebase-onto-tomita-2026-11-30.md

- `147fbe4f7` Audio input list, ALSA input controls, MIDI device drivers as module functions
- `7885100f1` MIDI learn: binding display, CC modes and note range learning as a shared module

## 2026-11-29: rebased onto tomita 93399851: conflict in the websocket mixin commit (upstream's power_save feedback, 533cbae3, ported into zyngui/zynthian_websocket.py); see rebase-onto-tomita-2026-11-29b.md

## 2026-11-29: Shared modules: the copyright notice of the upstream files their code came from (as upstream a952f875 writes it)

- `37546944d` zyngui: shared modules: the copyright notice of the files their code came from

## 2026-11-29: 02-tkfix retired below: one conflict, the zynthian_gui_control.py imports of the envelope and filter widgets commit (02's selector_info import gone, the zynthian_widget_data import kept)

- `4f4c9e666` Envelope and filter widgets: geometry and drag behaviour as a module

## 2026-11-28: rebased onto tomita 046817e4: conflicts in the wiring and websocket mixin commits (zynthian_gui's imports: zynthian_mainloop_lock, no RLock); nothing lost in moved code (upstream's busy-screen and main-loop changes are in Tk code 05 left in zynthian_gui); see rebase-onto-tomita-2026-11-28.md

## 2026-11-28: CUIA list: ZS3_DELETE (strand 01's zs3 CUIA)

- `1261ec44d` CUIA list: ZS3_DELETE (category zs3)

## 2026-11-27: rebased onto tomita 26c42c46: conflicts in the MIDI config, device drivers and websocket mixin moves; upstream's two-channel audio to MIDI converter (34b22105, acee218e: outputs as devices, route action) ported into zynthian_midi_config_data, the module tests follow; see rebase-onto-tomita-2026-11-27b.md

## 2026-11-27: rebased onto tomita 5b0b6966: conflicts in the MIDI config, admin, pattern editor keymap and audio file moves; upstream's audio2midi/aubionotes list changes, keymap state on demand (f1c9be06) and #1847 ported into the shared modules, see rebase-onto-tomita-2026-11-27.md

## 2026-11-27: upstream's audio to MIDI converter and #1847: SCREEN_AUDIO2MIDI in the CUIA list; tests of the ports into the shared modules

- `72a28e944` CUIA list: SCREEN_AUDIO2MIDI from upstream
- `efae0da44` tests: upstream's audio to MIDI row and #1847 in the shared modules

## 2026-11-26: rebased onto tomita e2f423d33: one conflict in zynthian_gui_pated_notes.py: upstream's keymap screen state (7f25f8f3) ported into zynthian_pated_data (build_keymap, keymap_state; the Tk screen keeps its get_custom_keymap hook); see rebase-onto-tomita-2026-11-26.md

- `6343df2e4` Pattern editor: keymaps and note tables in zyngui/zynthian_pated_data.py

## 2026-11-26: upstream's new CUIAs VNC_START, VNC_STOP, SET_PATTERN_JSON in the CUIA list

- `a7158f1e1` CUIA list: VNC_START, VNC_STOP and SET_PATTERN_JSON from upstream

## 2026-11-26: chain controllers with positions and named pages (model, Tk, stock drivers); the control grid model (chain control's pages as cells, the shared selection) and the controller settings logic

- `8564f37f0` Chain controllers with positions and named pages
- `21382eb55` Chain controller pages in the Tk UI and the controller drivers
- `74320a05d` Control grid model: chain control's pages as a grid of cells, the shared selection (UI independent)
- `0219a9aa6` Controller settings: shared logic for the settings of controller drivers

## 2026-11-24: Organelle keys for the touch keypad and V4 kits (shared mapping)

- `996247ff3` Organelle keys: the touch keypad's and V4 kits' switches, SEL, F-key labels

## 2026-11-20: rebased onto tomita 0c1098a68: upstream's SysEx identity driver autoload (07793ae7) ported into the shared MIDI config module (both UIs): identity requests in midi_config_list(), device_drivers() by device ID, identity and generic, driver_description() with the identity note; see rebase-onto-tomita-2026-11-20c.md

- `41911938e` MIDI config, audio out screens: lists and actions as modules
- `147fbe4f7` Audio input list, ALSA input controls, MIDI device drivers as module functions

## 2026-11-20: Websocket server and feedback streams as a toolkit-independent mixin

- `0d45814a4` zyngui: websocket server and feedback streams in a toolkit-independent mixin

## 2026-11-20: Tests robust in upstream's CI: CUIA list import with zyncoder from ZYNCODER_DIR, envelope drag polygons without nested pytest.approx

- `26982fc5a` tests: CUIA list import check finds zyncoder via ZYNCODER_DIR (upstream's CI)
- `dc74fd1e5` tests: envelope drag polygons compared without nested pytest.approx

## 2026-11-20: the strand when the changelog started

39 commits on strand 04, written 2026-11-05 to 2026-11-19.

- **Screens:** snapshot files, MIDI config and audio out lists, admin settings, MIDI recorder list,
  chain graph, audio inputs and ALSA controls, launcher pads and phrases, wiring, file browser
  roots, init_zyncore() (`97cfb3030`, `41911938e`, `de604f7ee`, `e0023fc39`, `4555c669c`,
  `147fbe4f7`, `fdab161f0`, `31378949d`, `b8cd7fb46`, `1caabc103`).
- **Pattern editor:** keymaps, note tables, chords, per-note parameters, SMF import/export
  (`6343df2e4`, `af9bf3086`, `219d23e5a`, `17be7d0c3`).
- **Widgets:** audio file, envelope and filter, plugin widgets, tempo and radio, EuclidSeq,
  Organelle (with the kits' knob mapping), SooperLooper, drawbar, X-Y touchpad, MIDI learn,
  transport keys, engine_widget() (`ac7df54fc`, `4f4c9e666`, `aee1d02ba`, `2feee31a0`,
  `a6e14a15d`, `71416dbb5`, `4840dc089`, `383aba149`, `c0c2fad3e`, `7885100f1`, `7d5139b67`).
- **CUIA list** in its own module, importable without the Tk UI, with upstream's categories
  (`6204b5b7e`, `8c87f3f76`). Docs: [qt-cuia-plan.md](../qt-cuia-plan.md).
- **Upstream changes carried into the moved code:** all-channel MIDI chains in the output list,
  curved envelopes, the gxgraphiceq widget name (`aa44f26b5`, `7d6c06fc7`, `fdc3cee06`). Docs:
  [rebasing-onto-upstream.md](../rebasing-onto-upstream.md) ("Upstream changes lost in moved
  code").

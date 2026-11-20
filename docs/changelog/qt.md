# Changelog: qt, the Qt Quick UI

What strand qt of `main` changes, newest entry first: the Qt Quick UI (`zynqt/`,
`zynthian_qt_main.py`, its tests and docs), started with ZYNTHIAN_UI=qt. Needs every strand below
it. Marker `strand/qt`; this file is the strand's last commit (see [README.md](README.md)).
Progress log and plan: [qt-port-plan.md](../qt-port-plan.md).

## 2026-12-13: docs: Qt docs: strand names without numbers

- `5f6226e00` docs: Qt docs: strand names without numbers

## 2026-12-13: Multitouch setting (auto / on / off) and the single-touch ways, the Enterprise theme is EASE, Admin Touch Column

- `8c1d48c7d` Qt UI: Multitouch setting (auto / on / off), detected from the input devices
- `f2b47251b` Qt UI, theme playground: Multitouch switch (Theme.multitouch)
- `42d60600a` Qt UI, Grid layout: fine widget knobs without a second finger
- `6e389fcbc` Qt UI, pattern editor: zoom buttons on the bar without multitouch
- `ce8f84631` docs: touch settings (finger size and multitouch), the multitouch inventory
- `2aa63208b` tests: multitouch (the setting, detection, Admin, QML, the single-touch ways)
- `987607a18` Qt UI: the Enterprise theme is EASE
- `acda84994` Qt UI Admin: Touch Column (without LCARS)
- `fba5ffb41` tests: widget shim: the fake system install first on the path (a real uniwidgets installed came first)
- `d45f41971` Qt UI, Grid layout: no resting-press fine turn without multitouch

## 2026-12-13: placed from dev: modulation (bindings, scheduler, storage, the learn UX), the Grid layout of chain control (layout rules with their fixture tool and test, GridModel, GridPages, widget cells; the Lua Sources engine's files split off to 11), layout modes and the daw bar, screen scaling and its audit, mixer scrolling, the theme playground, the chain pane and the control pane, the view button, the Slate theme, uniwidgets, the arranger, MIDI-only chains' mute, the note view; moved here: the UI reimplementation and Qt CUIA plans (from 10-docs), the Qt tool commits of 09-devtools

- `f18406fc6` docs: plan for reimplementing the UI with Qt Quick or JUCE
- `c8f5a2573` docs: ui-reimplementation-plan: Qt Quick with PySide6 decided, link to qt-port-plan.md
- `62ba6ff0e` docs: plan for the 52 CUIAs the Qt UI is missing
- `98d286811` tools: the developer tools in tools/ (qml_preview.py moved from nura/tools)
- `11f2594b1` tools: zynthianos-try-qt.sh, the Qt port on a ZynthianOS install and back
- `43e848448` zynthianos-try-qt.sh: stop without the zombie wait, no revert, websocket-server
- `2edfe79c4` docs, zynthian_power_control: the Nura packaging is in nura-builds (Qt port plan, power control)
- `f7c52c51e` desktop: preview_qt.sh on run_checkout.sh, CUIAs over the websocket
- `70110de29` Qt UI: the theme the launcher gave, not zynthian_envars.sh's again
- `c07682c2a` zctrl: modulation base vs effective value; engines send get_send_value()
- `75b77343c` ModulationManager: sources, bindings and the modulation scheduler
- `e8278b6f1` state: modulation bindings in ZS3s and snapshots
- `bf6cc9771` tests: modulation bindings (controller, engines, scheduler, storage)
- `d4b2ef19d` docs: modulation bindings (design, rates, storage, M4 hooks); upstream candidates
- `269e7fbb2` zyngine: electra_layout, the Electra layout rules from electra-one, with row packing
- `4de36d828` zyngui: ElectraModel, chain control as Electra-like pages (UI independent)
- `a397224b7` Qt UI: the "electra" layout of chain control (Electra-like pages, 6x6; 4x2 experimental)
- `cb13fbc30` zyngui: the learn UX of modulation as a UI-independent model
- `3e953be16` Qt UI: modulation learn UX in chain control (indicator, detail view, learn mode, lanes)
- `fccf18507` Qt UI: chain control works without its modulation view (test doubles); the source tracker survives a clock going back
- `aaa861e46` docs: the learn UX of modulation (M5): three-touch path, detail view, learn mode, lanes; upstream candidates
- `7c9a51375` electra model: widget cells with row spans, placed in the flow or as sections of their own
- `21476d308` qt: Lua widget cells in the electra layout (ElectraWidget, Python fallback, touch, encoders)
- `563f67065` qt electra: Electra sources in their own placement, colours and groups
- `c7945bb41` Electra layout: a drag on a widget cell with knob callbacks as a virtual knob
- `3ae85498e` Electra engine: groups from the page view (electra-one 6d0fe2e), live
- `fa6ac45d0` Electra layout: the Electra's dim / highlight of the active set instead of the window frame
- `bfe48f6f4` docs: the Electra source engine (design as built, tests, Nura build); upstream candidates
- `1611640f8` Anton: electra-one's rename (libanton, zynlibs/anton, AntonWidget, ZYNTHIAN_ANTON_*, engine code AT, anton-NN, presets/anton), zynthian_engine_anton, GridModel, docs anton-engine.md / qt-grid-layout.md
- `feb8247b5` Qt UI: theme tokens for lists, the Grid layout's frame and chain titles
- `6d1b1682f` Qt UI: no binding loop in the keypad's F1-F4 labels (tk, classic)
- `1f89c575d` Qt UI: classic's mixer fader handle 1.5x thicker (9 px)
- `eea5e727b` Electra layout: control names not cut to the Electra's 14 characters
- `d3ca2aa27` Qt UI: the Grid layout and the Anton widget renderer under their own names
- `52fb2e0c7` fonts: Open Sans (OFL 1.1)
- `c5d3cfa9a` Qt UI: the Slate theme, modelled on the Electra One's screen
- `31e193bdb` Qt mixers: drags read in item coordinates (localDrag)
- `424bc3e7d` Qt UI: screen scaling at run time (Admin, Ctrl +/-/0, UI_SCALE_* CUIAs)
- `d15fe030d` Qt UI: layout modes: the keypad frame as before, a touch DAW frame with an options sheet
- `cb1c87e83` desktop: run_checkout.sh --layout, preview_qt.sh -l (the Qt layout mode)
- `6ab5762d9` Qt UI daw bar: sized by the height before screen scaling; BACK's plate for back and close
- `0d43ea285` docs: qt-layout-modes: the bar's sizes with screen scaling
- `9ef783a67` Qt UI daw bar: panel switches lit by the panel shown only
- `adec7f959` Qt UI daw bar: the background is the buttons' colour dimmed, not black
- `25d0fdc9a` Qt UI screen scaling: parts of the screen from the size before scaling
- `95a8745f2` Qt UI: screen scaling audit (ZYNTHIAN_QT_SCALE_AUDIT, tools/scale_audit.py)
- `13d015fd3` Qt UI tk mixer: the strips and pads scroll by whole ones, up to the last chain
- `8b9d5bcf0` Qt UI slate mixer: the strips and pads scroll by whole ones, up to the last chain
- `228691635` Qt UI tk, slate mixer: back to the strip offset when the ListView moves itself
- `16498b77a` Qt UI tk launcher pads: the texts stay apart on low pads
- `c193314e9` Qt UI mixers: drag freely, settle on whole strips; controller moves glide
- `325bde75a` Qt UI mixers: the drag's feel in SnapParams; start distance, axis lock, matched snap
- `44051d492` Qt UI: a theme playground to tune the screens live (mixer / launcher first)
- `5a3312615` Qt UI launcher: the clipboard as Tk's (COPY / PASTE, ALT F1-F3, the LEDs)
- `34438f5de` Qt UI daw bar: the screens' own actions in the context area, MORE for the rest
- `0a65ddcde` Qt UI daw bar: mixer, launcher and pattern editor actions
- `790bde160` docs: the daw layout's per-screen actions (inventory) and a plan / roadmap
- `2aca072c8` Qt UI daw: the launcher stays the launcher under a sheet
- `b37e7aec6` Qt UI daw bar: actions that act while held, and a hint in the top bar
- `b31dcc19b` Qt UI launcher: copy / paste pads by touch, the pad's sheet on a long press
- `9128dd2e7` docs: copy and paste pads by touch, the pad's sheet; roadmap
- `b4a09a774` Slate: no slot bar height (the Grid layout loses its chain and slot bars)
- `bf3167c5c` Grid layout: no chain and slot bars, the grid gets the height
- `d43384e32` Grid layout: the whole row of 6 is selected unless a V4 / V5 kit is set
- `2ed7de76e` tests: the launcher's pad flick as fast as on 84 px pads at least
- `86dbbaaa4` Slate launcher: smaller square pads on the chain's column, progress on the playing pad
- `fc9a088eb` docs: daw roadmap: the chain options side pane, a touch target size
- `e141ffe05` Qt UI theme playground: chain control with the side pane, reload on QML edits
- `0b35ec71a` Qt UI theming: the finger size, touch targets in physical mm (Theme.fingerPx)
- `0d0d95265` Qt UI chain control: the chain pane in the daw layout (slim items, previous / next, chains list)
- `93d96d569` Qt UI layouts: screens shown in a host's control pane (daw: chain control's menus)
- `676200bfa` Qt UI chain control: the chain pane's hooks, menus in the control pane
- `292b4606e` Qt UI theme playground: chain control's menus in the control pane
- `31203cc6a` Qt UI chain control: the chains list swaps back before the chain changes
- `fc668043f` tests: the chain pane, menus in the control pane, the finger size
- `2f7111449` Qt UI layouts: the lit panel under a control pane by its host's workflow
- `19a5bb67d` Qt UI theme playground: the control pane bound at load (v4's chain control has none)
- `1623de943` tests: the layout stand-ins know ZynUI.presented; the pane test's chains have slots
- `466a8a263` docs: the chain pane, menus in the control pane, the finger size, the playground
- `43c97774a` Qt UI chain control: a long pane title shrinks a little before it is elided
- `003405ab1` Qt UI daw: a short tap on the top bar's title does nothing
- `b9a481073` Qt UI daw: a screen's view button (view_button) in BarActions; chain control's widget ⇄ controllers
- `769f5f3f8` Qt UI top bar: the view button in front of the title, in tk, slate and classic
- `4a767ec66` Qt UI chain control: the widget shim leaves out its bars in the daw layout (hostViewSwitch)
- `7fb7fa5a2` Qt UI theme playground: the theme's top bar, a fake third-party widget with the view button
- `257e72176` Qt UI theme playground: the fake shim view constant as the real one, the widget under its bar
- `4da3d7406` tests: the top bar's view button (BarActions, chain control, QML per theme), the shim's bars in daw / keypad
- `64fbe7025` docs: the top bar's view button (daw layout), the playground's fake widget
- `067ce3440` docs: the finger size in the top bar's view button
- `91cf8ae8d` Qt UI daw bar: the options button is labelled OPT, as the kit key
- `243b575a7` Qt UI daw bar: ← without a history is a grey, inactive plate, not left out
- `f1fb40da9` Qt UI layouts: several view buttons in the top bar
- `90159f5a3` Qt UI chain control: the chain pane as a non-modal toggle in the daw layout
- `6fb8bf30c` Qt UI theme playground: the chain pane's toggle (ccPane), select mode off by default
- `b12f58631` tests: the chain pane's toggle
- `7733d5ebf` tests: the chain pane's QML script exits without teardown (as the view button's)
- `03f17b97d` docs: the chain pane as a non-modal toggle, several view buttons
- `973fa89f2` docs: the daw bar's options button is OPT (dev's label)
- `ffb89ecb7` Qt UI chain control: pane items readable on the theme's dark blocks (enterprise)
- `28d3c3976` Qt UI chain pane: ◀ ▶ next to each other on the right, the chains swap first
- `519373bf1` Qt UI Grid layout: the row numbers right of the cells
- `4228664bb` Qt UI Grid layout: no widget over the active row (Theme.gridPagesWidgetOverlay, off)
- `f36908f8f` Qt UI chain control: the page's widget in the lower half of the chain pane (Grid layout)
- `194c01e52` Qt UI theme playground: a Qt widget on the page (ccQtWidget: a fake filter)
- `a7d5b6ad1` tests: the page's widget in the chain pane, no row overlay in the Grid layout
- `c54c74374` docs: Grid widgets in the chain pane, the row overlay off
- `a9ec6314f` Qt UI daw: a gap above the bottom bar (Theme.barTopGap, Slate's gap between bar buttons)
- `93c829216` Qt widget shim: load uniwidgets.hook (the library's new name), zynwidgets.hook as a fallback
- `9cdbc19ee` Qt UI layouts: processor options and the pane screens' submenus in the control pane
- `be0f617e0` Qt UI chain control: a processor's long press in the chain pane opens its options in the control pane
- `c0d8d6888` Qt UI theme playground: a processor's long press, its options in the control pane
- `5daa06b1e` Qt UI layouts: the pane root through a plain method (control_pane_root)
- `b1d020714` tests: processor options and their submenus in the control pane, the long press
- `75b12d57d` docs: a processor's options and the submenus in the control pane, the long press
- `ce9718259` Qt widget shim: load only uniwidgets.hook, also from a system install
- `00f5ccdf7` Qt UI arranger: a zynseq sequence laid out in time, read and play
- `f9531e509` Qt UI arranger: reached by STEP and from a pad's sheet
- `2af4dd750` Qt UI theme playground: the arranger
- `d3a233482` Qt UI arranger: dark group colours' notes tinted white
- `479bc7365` docs: the arranger and the MIDI file import
- `0a12a7fd6` Qt UI arranger: follows zynseq's model changes, the keypad LEDs
- `86621e107` tests: SCREEN_ARRANGER is a CUIA of the Qt UI only
- `412560e01` docs: the tempo change fix's commit
- `7ae34ec8c` Qt UI mixer: mute (and solo) on the strips of MIDI-only chains
- `b7303fb76` Qt UI arranger: track names, the chains' mute / solo / record arm, stop to the start
- `928e2ecc7` docs: the arranger's M S R and stop, song information, MIDI-only chains' mute, hands as MIDI chains (evaluated)
- `d7fdadb45` docs: per-hand mute by MIDI chains per hand (decided)
- `06689a530` Qt UI note view: a sequence's notes falling onto a piano keyboard
- `58fe6d4ea` Qt UI theme playground: the note view, frame times
- `7818ea934` docs: the note view
- `1eb98ba17` Qt UI note view: its keyboard plays, note marks, tempo factor and hold
- `8521b8388` Qt UI note view: extra bar actions for views built on it
- `024736494` docs: note view hooks, zynseq hold / loop / tempo factor upstream candidate

## 2026-12-05: Qt MIDI input devices: SysEx to chains (upstream 6f42cb24)

- `c32afa944` Qt MIDI input devices: the "SysEx to chains" option (upstream 6f42cb24)

## 2026-12-03: the enterprise/LCARS review (Antonio font, theme tokens, touch column, launcher pads), Qt follow-ups of upstream (#1819 control options, bff98251 MIDI learn, 54c1acd3 and 1132870f audio levels, #1864 mixer labels), full screen at the screen's size

- `8488a0748` fonts: Antonio (Vernon Adams, SIL OFL 1.1), the variable TTF with its licence
- `19a15578f` Qt UI: animations and LCARS touch column settings, learn mode, grid page numbers and groups
- `7214cb775` Qt themes: tokens for the enterprise review, defaults keep every theme as it was
- `6596e0291` enterprise: LCARS review: colour by group and state, Antonio, frame by mode, values apart
- `972aeb4c0` Qt grid: page groups only in sections with voices (a key spanning pages)
- `fe0efc212` enterprise: touch column keys in full colour, the current one lighter with a stripe
- `5236ecc47` Launcher pads in the theme's colours (classic's pad), enterprise mapping; NO neutral
- `dfb2a5826` docs: qt-theming: the enterprise review's tokens, the frame, animations and touch column settings
- `9833ce589` enterprise: the arm's first segment pulses with the frame in MIDI learn
- `e5f3c7974` Qt launcher: taller pads, inside the strip's frame; the clip progress clear of the frame
- `994e39238` Qt launcher: idle pads dimmed, playing ones lit; a group palette per theme
- `1057ea95a` qt: control options with zynthian_gui_control's info texts and help pages (upstream #1819)
- `cc755be00` qt: MIDI learn and unlearn of controllers without processor (upstream bff98251)
- `eac705a0b` qt: audio levels of a soundcard input start on their first page (upstream 54c1acd3)
- `858e9cb8b` qt: admin: Audio Levels when no switch shows them (upstream 1132870f)
- `c05cf1aa4` qt: mixer strip labels as Tk's since upstream #1864 (title, bank/preset or preset)
- `16a9bb252` Qt UI: full screen at the screen's size (X without a window manager)

## 2026-11-29: rebase onto tomita 93399851: the Qt power save tick sends upstream's "power_save" websocket feedback

- `35457a876` qt: "power_save" websocket feedback from the power save tick (upstream 533cbae3)

## 2026-11-29: Qt chain control: no input to the page list and grid under a third-party widget overlay

- `c7aef767f` Qt: chain control: no input to the page list and grid under a third-party widget overlay

## 2026-11-29: Upstream e5403431 follow-ups: MIDI learn of processors without a chain (8a24339c), zynthian_help's copyright notice (a952f875)

- `fc56f7b82` qt: MIDI learn: processors without a chain learn global bindings (upstream 8a24339c)
- `bdbc146f9` zynthian_help: the copyright notice of zynthian_gui / zynthian_gui_help

## 2026-11-29: the Qt UI on ZynthianOS: the venv's python3 (env shebang), ZYNTHIAN_QT_WINDOW_SIZE (the zynthian.sh part in 03)

- `4b72aaa58` Qt UI on ZynthianOS: the venv's python3, ZYNTHIAN_QT_WINDOW_SIZE

## 2026-11-28: rebased onto tomita 046817e4: no conflicts; the main-loop lock (046817e4) needs no Qt mapping (Qt's cross-thread calls never wait for the GUI thread), the busy overlay is polled in the GUI thread (7e650774), no stale widget binding after a reload (6435cee7, test); see rebase-onto-tomita-2026-11-28.md

## 2026-11-28: tests: the Qt chain control's widget follows a reloaded processor (upstream 6435cee7: no Qt bug)

- `b477aa447` tests: the Qt chain control's widget follows a reloaded processor (upstream 6435cee7)

## 2026-11-28: Qt: third-party (Tk) widgets through an external widget shim (zynwidgets.hook, manual QML ports, theme); the widget's help page first and upstream #1779's candidate pages

- `647e7793b` Qt help: the help page a processor's widget declares (zyngui:help, custom_gui_help_fpath) first, as Tk
- `b0efde29a` Qt: hook for third-party (Tk) widgets through an external widget shim
- `7401ba598` Qt help: open the widget's help page by its absolute path (find_file takes a leading / as the help directory)
- `71e2b277c` Qt widget shim: pass the theme to the shim's area (its manual QML ports of third-party widgets use the theme tokens)
- `5b3f65647` Qt widget shim: also show a manual QML port for a plugin without a zynthian widget
- `ad730dec8` Qt widget shim: load zynwidgets.hook (the shim's new name), the older zynthian_widgets_qt.qt.hook as a fallback
- `db78ae3dd` Qt help: the candidate pages of upstream #1779 (own page first for the views sharing chain control, the processor's page with underscores, bank: preset.html)

## 2026-11-28: Qt: ZS3_DELETE, change_zs3_id, the ZS3 screen follows SS_ZS3_LIST (strand 01's zs3 commit)

- `c43a2d26b` qt: ZS3_DELETE CUIA, change_zs3_id, the ZS3 screen follows SS_ZS3_LIST

## 2026-11-27: rebased onto tomita 26c42c46: the Qt UI follows upstream's two-channel audio to MIDI converter (outputs as devices, SCREEN_AUDIO2MIDI with the channel) and #1687 (a switch pressed in power save only wakes); see rebase-onto-tomita-2026-11-27b.md

- `4f1930c13` Qt UI: the audio to MIDI converter's two outputs as MIDI devices, as upstream's Tk UI
- `9b619b8cf` Qt UI: a switch pressed in power save only wakes the UI (short press ignored), as upstream #1687

## 2026-11-27: rebased onto tomita 5b0b6966: no conflicts; upstream's audio to MIDI converter added (SCREEN_AUDIO2MIDI, the devices list), see rebase-onto-tomita-2026-11-27.md

## 2026-11-27: Qt UI: SCREEN_AUDIO2MIDI and the audio to MIDI converter in the MIDI devices list, as the Tk UI

- `8758467a7` Qt UI: SCREEN_AUDIO2MIDI and the audio to MIDI converter in the MIDI devices list, as the Tk UI

## 2026-11-26: Bank / preset sub-folders: BACK leaves as Tk, ◀ and BANK_PRESET go up one folder; BANK_PRESET keeps the audio player

- `93b503d0e` Qt bank / preset sub-folders as Tk: BACK leaves the list, BANK_PRESET and ARROW_LEFT go up a folder

## 2026-11-26: V5 keys: Tk's current-screen rule (short CTRL to the banks); arrows in lists as a navigation-only experiment; BACK one sub-folder up

- `35cce8f9a` Qt: a custom switch's short press on its screen runs the bold action, as Tk (V5 CTRL -> banks)
- `9db935126` Qt lists: ARROW_LEFT goes back a level, ARROW_RIGHT enters the entry (a deviation from Tk)
- `0ff6bc8bb` docs: qt-navigation: the custom switch rule (V5 CTRL), arrows left / right in Qt lists
- `c9870b577` Qt bank / preset lists: BACK goes up one sub-folder, as Tk's browse_back
- `831946e57` Qt lists: ARROW_RIGHT only enters a level, never acts (navigation only, as Tk otherwise)
- `c2c5d3efe` docs: qt-navigation: the arrows as a navigation-only experiment, what ARROW_RIGHT enters

## 2026-11-26: BACK: the flat preset list's switch 1 opens the banks; docs/qt-navigation.md (Tk's BACK rules)

- `5baa47d1e` Qt: BACK (switch 1) in the flat preset list opens the bank list, as Tk
- `2c9d9844c` docs: qt-navigation: Tk's screen history and BACK rules, and the Qt UI's mapping

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts; see rebase-onto-tomita-2026-11-26.md

## 2026-11-26: upstream's new CUIAs VNC_START, VNC_STOP, SET_PATTERN_JSON in the Qt UI

- `f1ae6de34` Qt UI: VNC_START, VNC_STOP and SET_PATTERN_JSON, as the Tk UI

## 2026-11-26: chain control's grid layouts, the shared selection and the CHAIN section; Admin > Controller Settings; PATTERN_EDITOR_WINDOW; theme Default; processor Reload

- `ec20ffcb3` Qt UI chain control: grid layouts grid4x6 / grid8x6 (ZYNTHIAN_QT_CONTROL_LAYOUT)
- `43eb4af53` Qt UI chain control: the shared selection (page, selected cell, window), the page list from the grid model
- `f55d5016b` Qt UI chain control: the audio player without a file selectable (also from a driver); a failing page widget keeps the selection
- `6b7cdc98f` Qt UI chain control: a driver's press on a processor without pages opens its banks / presets
- `2be50bce0` Qt chain control: the chain controllers' pages as one CHAIN section
- `95fc05552` Qt: Admin > Controller Settings: drivers, categories, settings
- `64e24ebec` Qt pattern editor: show a controller's step window (PATTERN_EDITOR_WINDOW)
- `a1121473b` Qt: the options list is no screen of the history (a controller setting chosen returned to the pattern editor)
- `d5b25da74` Qt theme: "Default" just removes the user's line
- `3fdbf6167` Qt processor options: "Reload <processor>"

## 2026-11-24: Qt UI: Organelle keys on the keypad and V4 kits, menu highlight as in Tk; SysEx identity note in the device options; pattern editor playhead line and libseq sequence selection

- `b953412d0` qt pattern editor: select the edited sequence in libseq
- `cb8edc770` qt pattern editor: a smoothly moving playhead line with a gradient tail
- `d5b6dc894` qt: Organelle keys on the touch keypad and V4 kits, as on V5
- `ddd667887` qt: Organelle menu highlight under the selected line, as in Tk
- `86a2b1c5a` qt: device options show the SysEx identity note for matching drivers
- `76fa6e4cb` docs: Organelle keys per layout (keypad, V5, V4) in the widget reference

## 2026-11-21: Qt UI: file selector for path controllers (samplv1 sample, models), control mode signal, CUIA thread guards, BACK after adding a chain as in Tk

- `885479b13` qt: CUIA thread guards for ZYNSWITCH and malformed events; websocket check = the thread's parsers
- `f707f33b5` qt: file selector for path controllers (SS_GUI_SHOW_FILE_SELECTOR)
- `01caabb40` qt: SS_GUI_CONTROL_MODE ends chain control's select mode (SooperLooper loop selection)
- `a0d60cd20` qt: BACK after adding a chain goes to the mixer, after adding a processor to the screen before chain control

## 2026-11-20: Qt UI: websocket API on 8370 with Tk's screen_state (upstream's zynthian-operator skill works)

- `e8f3d2e75` qt: the websocket API of the Tk UI (port 8370), with Tk's screen_state

## 2026-11-20: Qt UI: ZYNPOT run directly, bad CUIA parameters, encoders over dialogs

- `6efbd9cb4` zynqt: ZYNPOT run directly, bad parameters, encoders over dialogs

## 2026-11-20: Qt UI: UI calls from any thread, screen signal and Tk screen stand-ins for controller drivers

- `0cb368998` zynqt: UI entry points run in the GUI thread when called from others
- `2dd03c4fb` zynqt: show SS_GUI_SHOW_MESSAGE messages in the info box
- `8b42eff25` zynqt: announce screens with SS_GUI_SHOW_SCREEN under Tk names, accept Tk names
- `7c56e3409` zynqt: stand-ins for the Tk screens controller drivers use

## 2026-11-20: the strand when the changelog started

232 commits on strand 06, written 2026-11-05 to 2026-11-19.

- **Backend and screens (milestones M0 to M3):** the backend in a Qt process, mixer, selectors,
  main menu, chain control, snapshots, options, routing, admin, tempo, ZS3, players and recorder,
  chain manager, launcher, pattern editor (notes, CC, chords, block edit, per-note settings,
  undo, files) (`2935f4177`, `8ccada6b5`, `035cc97db`, `895ccd16f`, `57eb79d85`, `3c7ada5bf`,
  `85d24fafc`, `4e68ebf1b`, `d098eee16`, `cb71a4c80`).
- **Engine widgets:** waveform, envelope and filter, plugin widgets, tempo and radio, EuclidSeq,
  Organelle, SooperLooper, drawbar, Clippy, MIDI learn, X-Y touchpad; widget gaps closed
  (`4bd6c8a36`, `96b28ca7c`, `b070ca920`, `b334b4ef3`, `8916a3352`, `fbab9f1eb`, `09c55b08f`).
  Docs: [zynthian-widgets.md](../zynthian-widgets.md).
- **All 126 CUIAs**, computer keyboard bindings, transport and F keys (`a82d1287b`, `ef40117cf`,
  `e362caddd`, `7885ace03`). Docs: [qt-cuia-plan.md](../qt-cuia-plan.md).
- **Themes:** galactica, enterprise, classic; tk (Tk's look) as the base theme with the others as
  overrides, behaviour as tk's in every theme, v4 for the V4 kits (480x320), chosen and switched
  in Admin > Theme at run time (`bcceeac9d`, `5b84e5752`, `593a68bf3`, `ecdeac2bb`, `4f21275c7`,
  `cb6e892ed`, `2ef5ac649`). Docs: [qt-theming.md](../qt-theming.md),
  [qt-theme-v4.md](../qt-theme-v4.md).
- **Parity with Tk:** Tk's input dispatch for knobs, switches, BACK and MENU, Tk's titles, info
  texts, selector counters, keypad LEDs, screen history, top bar status and meters (`3bee54f65`,
  `6b856075e`, `0f465284b`, `5d7a65858`, `9832a32c3`).
- **Touch keypad:** docked or off (the overlay is gone), F1 to F4 show their function
  (`8b250729e`, `d3c3649d1`, `dbabc97f8`).
- **Zynthian kits:** the encoders and switches with Tk's acceleration, rotation in QML for eglfs
  (`ac3ff912a`, `d6edcd55c`, `6a97cfe66`). Docs: [qt-hardware-input.md](../qt-hardware-input.md).
- **Development:** QML hot reload through qmlpreview (`e84f8781d`, `104b40a8c`). Docs:
  [qt-theme-development.md](../qt-theme-development.md).
- **Start-up:** the boot splash until the first frame, Deferred loaders, LV2 preload when idle,
  ZYNTHIAN_QT_TIMING (`0ff5453dc`, `1359eb1a0`, `ebfbab258`, `435ac8923`).
- **Upstream followed:** the MIDI binding rework, DPM meter positions, the gxgraphiceq rename,
  Tk's ZS3 and pattern editor cursor fixes (`fcde514e2`, `9e6b4b482`, `42697fd25`, `80dc5d3ed`).

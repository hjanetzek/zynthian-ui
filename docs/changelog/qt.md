# Changelog: qt, the Qt Quick UI

What strand qt of `main` changes, newest entry first: the Qt Quick UI (`zynqt/`,
`zynthian_qt_main.py`, its tests and docs), started with ZYNTHIAN_UI=qt. Needs every strand below
it. Marker `strand/qt`; this file is the strand's last commit (see [README.md](README.md)).
Progress log and plan: [qt-port-plan.md](../qt-port-plan.md).

## 2026-12-22: rebased onto tomita 87fb8b091 (2026-12-22): EDIT_PAD, upstream's new CUIA (the launcher's edit_pad)

- `defa879bd` Qt UI: EDIT_PAD edits the selected pad (upstream's efbd05caa)

## 2026-12-22: rebased onto tomita 87fb8b091 (2026-12-22): zynthian_engine_jalv.py imports (upstream's engine_prefs and our MODULATION_FB_HOLD), see rebase-onto-tomita-2026-12-22.md

## 2026-12-22: rebased onto tomita 87fb8b091 (2026-12-22): the keypad LEDs send the wsled_state through the websocket mixin's cb_wsled_state (upstream 9db46e204 removed the polling worker thread)

- `4b04095ad` Qt keypad LEDs: the wsled_state through cb_wsled_state while subscribed

## 2026-12-18: tests found after the rebase onto tomita 9c0ac5597: upstream's KEYBOARD_TEXT CUIA in the Qt UI

- `912bf5273` Qt UI: KEYBOARD_TEXT types into the on-screen keyboard (upstream's 45b69a3e6)

## 2026-12-18: tests found after the rebase onto tomita 9c0ac5597: the Engine channel tests' engine with a chain manager (upstream's default MIDI bindings)

- `e4d15a003` tests: the Engine channel tests' jalv engine has a chain manager for the default MIDI bindings

## 2026-12-18: placed from dev: the Qt part of zynseq's JSON getters fix (the arranger's ZynseqBackend.state())

- `81951c544` Qt arranger: ZynseqBackend.state() takes getState()'s own string (take_string)

## 2026-12-18: rebased onto tomita 9c0ac5597: conflict in zynthian_chain.set_zmop() (our apply_zmop_midi_chan(), then upstream's 7ba512c4b set_zmop_options() reset); see rebase-onto-tomita-2026-12-18.md

## 2026-12-17: placed from dev: Qt UI fixes, garbage collection in the GUI thread, the Grid's shared row, timed modulation and jalv's timed automation (zyntpi), jalv value followers, Engine channel and JACK names, widgets without the controller column

- `f556b56b0` Qt UI: the status area's keypad toggle doesn't save the setting
- `53978f6eb` jalv: value followers, a <sym>_val output without <sym>_set makes the controller follow the plugin
- `d36c6f7ed` Slate: dialogs, help and keyboard at tk's sizes (no dialogScale of its own)
- `3998325a9` jalv synths: an "Engine channel" controller translates the chain's MIDI channel
- `955c511d3` Qt UI: Python's garbage collector runs only in the GUI thread
- `1bdc02f41` tests: garbage collection only in the main thread, after each test
- `65e4bbcb9` Grid layout: the active row is shared (shared_selection.grid_row)
- `4d4975c9a` Qt UI SnapAxis: the finger's time from SnapParams.clockOverride in tests; the scroll test's flicks on the events' clock
- `9ce78e6e1` jalv JACK names: the real name, not pipewire-jack's "pw-" placeholder; unique allocation
- `adbf3d430` Qt UI Slate: list dots fitted to the cell's width
- `28e2029ac` Modulation: timed sources (SampledSource), read at now - SAMPLE_DELAY; bound, watched
- `20e45d523` docs: timed modulation sources (SampledSource, read at now - SAMPLE_DELAY)
- `a870f5dbd` zynlibs/zyntpi: the writer of jalv's timed automation (memfd area, rings)
- `5bd2b7ba1` Modulation: LFOs are computed sources; random S&H fixed per cycle
- `3d7fcfaca` jalv engine: timed automation area (--automation-fd), stdin as fallback
- `d974f118a` Modulation: timed values for engines with a ring (send_timed_values)
- `a136a0e05` Qt UI: widgets without the controller column (SIDEBAR = False)
- `fa2de3bca` qt-theme-development.md: the compare pair on Arch, sync_ui.sh --vm compare1-qt

## 2026-12-15: squashed: 447 commits into 15 chunks (the old commits are kept at tag orig/qt-2026-12-15 in the backup repository; the hashes in the older entries name the chunk each commit went into); rebased onto tomita 1c11b55a4: no conflicts; see rebase-onto-tomita-2026-12-15.md

- `61bea8bf2` Qt UI: M0–M2, the backend process and the core screens
- `43230ccb9` Qt UI: M3, launcher, pattern editor and the engine widgets
- `60d6bd4c6` Qt UI: touch keypad, top bar status and the remaining CUIAs
- `9f805e56b` Qt UI: themes, Tk's input dispatch and the tk theme
- `57b9ff789` Qt UI: QML hot reload and tk parity details
- `12dec7e34` Qt UI: kit encoders and switches, tk as base theme, the V4 theme
- `7bb089bbe` Qt UI: start-up and exit, theme switching, tk behaviour everywhere
- `90b182c78` Qt UI: widget gaps, websocket API, driver support, Tk navigation
- `e8dbd043b` Qt UI: widget shim and help, upstream follow-ups, the EASE review
- `9215c01b8` Qt UI: developer tools, CUIA plan, preview on run_checkout.sh
- `360421c59` Qt UI: modulation and the Grid layout of chain control
- `95079e8e4` Qt UI: Slate theme, screen scaling, layout modes and the daw bar
- `0f71b6843` Qt UI: the daw layout's chain pane, control pane and view buttons
- `5b76bad97` Qt UI: the arranger and the note view
- `ba0762a12` Qt UI: multitouch setting, single-touch ways, EASE name

## 2026-12-13: docs: Qt docs: strand names without numbers

- `ba0762a12` docs: Qt docs: strand names without numbers

## 2026-12-13: Multitouch setting (auto / on / off) and the single-touch ways, the Enterprise theme is EASE, Admin Touch Column

- `ba0762a12` Qt UI: Multitouch setting (auto / on / off), detected from the input devices
- `ba0762a12` Qt UI, theme playground: Multitouch switch (Theme.multitouch)
- `ba0762a12` Qt UI, Grid layout: fine widget knobs without a second finger
- `ba0762a12` Qt UI, pattern editor: zoom buttons on the bar without multitouch
- `ba0762a12` docs: touch settings (finger size and multitouch), the multitouch inventory
- `ba0762a12` tests: multitouch (the setting, detection, Admin, QML, the single-touch ways)
- `ba0762a12` Qt UI: the Enterprise theme is EASE
- `ba0762a12` Qt UI Admin: Touch Column (without LCARS)
- `ba0762a12` tests: widget shim: the fake system install first on the path (a real uniwidgets installed came first)
- `ba0762a12` Qt UI, Grid layout: no resting-press fine turn without multitouch

## 2026-12-13: placed from dev: modulation (bindings, scheduler, storage, the learn UX), the Grid layout of chain control (layout rules with their fixture tool and test, GridModel, GridPages, widget cells; the Lua Sources engine's files split off to 11), layout modes and the daw bar, screen scaling and its audit, mixer scrolling, the theme playground, the chain pane and the control pane, the view button, the Slate theme, uniwidgets, the arranger, MIDI-only chains' mute, the note view; moved here: the UI reimplementation and Qt CUIA plans (from 10-docs), the Qt tool commits of 09-devtools

- `61bea8bf2` docs: plan for reimplementing the UI with Qt Quick or JUCE
- `61bea8bf2` docs: ui-reimplementation-plan: Qt Quick with PySide6 decided, link to qt-port-plan.md
- `9215c01b8` docs: plan for the 52 CUIAs the Qt UI is missing
- `9215c01b8` tools: the developer tools in tools/ (qml_preview.py moved from nura/tools)
- `9215c01b8` tools: zynthianos-try-qt.sh, the Qt port on a ZynthianOS install and back
- `9215c01b8` zynthianos-try-qt.sh: stop without the zombie wait, no revert, websocket-server
- `9215c01b8` docs, zynthian_power_control: the Nura packaging is in nura-builds (Qt port plan, power control)
- `9215c01b8` desktop: preview_qt.sh on run_checkout.sh, CUIAs over the websocket
- `9215c01b8` Qt UI: the theme the launcher gave, not zynthian_envars.sh's again
- `360421c59` zctrl: modulation base vs effective value; engines send get_send_value()
- `360421c59` ModulationManager: sources, bindings and the modulation scheduler
- `360421c59` state: modulation bindings in ZS3s and snapshots
- `360421c59` tests: modulation bindings (controller, engines, scheduler, storage)
- `360421c59` docs: modulation bindings (design, rates, storage, M4 hooks); upstream candidates
- `360421c59` zyngine: electra_layout, the Electra layout rules from electra-one, with row packing
- `360421c59` zyngui: ElectraModel, chain control as Electra-like pages (UI independent)
- `360421c59` Qt UI: the "electra" layout of chain control (Electra-like pages, 6x6; 4x2 experimental)
- `360421c59` zyngui: the learn UX of modulation as a UI-independent model
- `360421c59` Qt UI: modulation learn UX in chain control (indicator, detail view, learn mode, lanes)
- `360421c59` Qt UI: chain control works without its modulation view (test doubles); the source tracker survives a clock going back
- `360421c59` docs: the learn UX of modulation (M5): three-touch path, detail view, learn mode, lanes; upstream candidates
- `360421c59` electra model: widget cells with row spans, placed in the flow or as sections of their own
- `360421c59` qt: Lua widget cells in the electra layout (ElectraWidget, Python fallback, touch, encoders)
- `360421c59` qt electra: Electra sources in their own placement, colours and groups
- `360421c59` Electra layout: a drag on a widget cell with knob callbacks as a virtual knob
- `360421c59` Electra engine: groups from the page view (electra-one 6d0fe2e), live
- `360421c59` Electra layout: the Electra's dim / highlight of the active set instead of the window frame
- `360421c59` docs: the Electra source engine (design as built, tests, Nura build); upstream candidates
- `360421c59` Anton: electra-one's rename (libanton, zynlibs/anton, AntonWidget, ZYNTHIAN_ANTON_*, engine code AT, anton-NN, presets/anton), zynthian_engine_anton, GridModel, docs anton-engine.md / qt-grid-layout.md
- `360421c59` Qt UI: theme tokens for lists, the Grid layout's frame and chain titles
- `360421c59` Qt UI: no binding loop in the keypad's F1-F4 labels (tk, classic)
- `360421c59` Qt UI: classic's mixer fader handle 1.5x thicker (9 px)
- `360421c59` Electra layout: control names not cut to the Electra's 14 characters
- `360421c59` Qt UI: the Grid layout and the Anton widget renderer under their own names
- `95079e8e4` fonts: Open Sans (OFL 1.1)
- `95079e8e4` Qt UI: the Slate theme, modelled on the Electra One's screen
- `95079e8e4` Qt mixers: drags read in item coordinates (localDrag)
- `95079e8e4` Qt UI: screen scaling at run time (Admin, Ctrl +/-/0, UI_SCALE_* CUIAs)
- `95079e8e4` Qt UI: layout modes: the keypad frame as before, a touch DAW frame with an options sheet
- `95079e8e4` desktop: run_checkout.sh --layout, preview_qt.sh -l (the Qt layout mode)
- `95079e8e4` Qt UI daw bar: sized by the height before screen scaling; BACK's plate for back and close
- `95079e8e4` docs: qt-layout-modes: the bar's sizes with screen scaling
- `95079e8e4` Qt UI daw bar: panel switches lit by the panel shown only
- `95079e8e4` Qt UI daw bar: the background is the buttons' colour dimmed, not black
- `95079e8e4` Qt UI screen scaling: parts of the screen from the size before scaling
- `95079e8e4` Qt UI: screen scaling audit (ZYNTHIAN_QT_SCALE_AUDIT, tools/scale_audit.py)
- `95079e8e4` Qt UI tk mixer: the strips and pads scroll by whole ones, up to the last chain
- `95079e8e4` Qt UI slate mixer: the strips and pads scroll by whole ones, up to the last chain
- `95079e8e4` Qt UI tk, slate mixer: back to the strip offset when the ListView moves itself
- `95079e8e4` Qt UI tk launcher pads: the texts stay apart on low pads
- `95079e8e4` Qt UI mixers: drag freely, settle on whole strips; controller moves glide
- `95079e8e4` Qt UI mixers: the drag's feel in SnapParams; start distance, axis lock, matched snap
- `95079e8e4` Qt UI: a theme playground to tune the screens live (mixer / launcher first)
- `95079e8e4` Qt UI launcher: the clipboard as Tk's (COPY / PASTE, ALT F1-F3, the LEDs)
- `95079e8e4` Qt UI daw bar: the screens' own actions in the context area, MORE for the rest
- `95079e8e4` Qt UI daw bar: mixer, launcher and pattern editor actions
- `95079e8e4` docs: the daw layout's per-screen actions (inventory) and a plan / roadmap
- `95079e8e4` Qt UI daw: the launcher stays the launcher under a sheet
- `95079e8e4` Qt UI daw bar: actions that act while held, and a hint in the top bar
- `95079e8e4` Qt UI launcher: copy / paste pads by touch, the pad's sheet on a long press
- `95079e8e4` docs: copy and paste pads by touch, the pad's sheet; roadmap
- `0f71b6843` Slate: no slot bar height (the Grid layout loses its chain and slot bars)
- `0f71b6843` Grid layout: no chain and slot bars, the grid gets the height
- `0f71b6843` Grid layout: the whole row of 6 is selected unless a V4 / V5 kit is set
- `0f71b6843` tests: the launcher's pad flick as fast as on 84 px pads at least
- `0f71b6843` Slate launcher: smaller square pads on the chain's column, progress on the playing pad
- `0f71b6843` docs: daw roadmap: the chain options side pane, a touch target size
- `0f71b6843` Qt UI theme playground: chain control with the side pane, reload on QML edits
- `0f71b6843` Qt UI theming: the finger size, touch targets in physical mm (Theme.fingerPx)
- `0f71b6843` Qt UI chain control: the chain pane in the daw layout (slim items, previous / next, chains list)
- `0f71b6843` Qt UI layouts: screens shown in a host's control pane (daw: chain control's menus)
- `0f71b6843` Qt UI chain control: the chain pane's hooks, menus in the control pane
- `0f71b6843` Qt UI theme playground: chain control's menus in the control pane
- `0f71b6843` Qt UI chain control: the chains list swaps back before the chain changes
- `0f71b6843` tests: the chain pane, menus in the control pane, the finger size
- `0f71b6843` Qt UI layouts: the lit panel under a control pane by its host's workflow
- `0f71b6843` Qt UI theme playground: the control pane bound at load (v4's chain control has none)
- `0f71b6843` tests: the layout stand-ins know ZynUI.presented; the pane test's chains have slots
- `0f71b6843` docs: the chain pane, menus in the control pane, the finger size, the playground
- `0f71b6843` Qt UI chain control: a long pane title shrinks a little before it is elided
- `0f71b6843` Qt UI daw: a short tap on the top bar's title does nothing
- `0f71b6843` Qt UI daw: a screen's view button (view_button) in BarActions; chain control's widget ⇄ controllers
- `0f71b6843` Qt UI top bar: the view button in front of the title, in tk, slate and classic
- `0f71b6843` Qt UI chain control: the widget shim leaves out its bars in the daw layout (hostViewSwitch)
- `0f71b6843` Qt UI theme playground: the theme's top bar, a fake third-party widget with the view button
- `0f71b6843` Qt UI theme playground: the fake shim view constant as the real one, the widget under its bar
- `0f71b6843` tests: the top bar's view button (BarActions, chain control, QML per theme), the shim's bars in daw / keypad
- `0f71b6843` docs: the top bar's view button (daw layout), the playground's fake widget
- `0f71b6843` docs: the finger size in the top bar's view button
- `0f71b6843` Qt UI daw bar: the options button is labelled OPT, as the kit key
- `0f71b6843` Qt UI daw bar: ← without a history is a grey, inactive plate, not left out
- `0f71b6843` Qt UI layouts: several view buttons in the top bar
- `0f71b6843` Qt UI chain control: the chain pane as a non-modal toggle in the daw layout
- `0f71b6843` Qt UI theme playground: the chain pane's toggle (ccPane), select mode off by default
- `0f71b6843` tests: the chain pane's toggle
- `0f71b6843` tests: the chain pane's QML script exits without teardown (as the view button's)
- `0f71b6843` docs: the chain pane as a non-modal toggle, several view buttons
- `0f71b6843` docs: the daw bar's options button is OPT (dev's label)
- `0f71b6843` Qt UI chain control: pane items readable on the theme's dark blocks (enterprise)
- `0f71b6843` Qt UI chain pane: ◀ ▶ next to each other on the right, the chains swap first
- `0f71b6843` Qt UI Grid layout: the row numbers right of the cells
- `0f71b6843` Qt UI Grid layout: no widget over the active row (Theme.gridPagesWidgetOverlay, off)
- `0f71b6843` Qt UI chain control: the page's widget in the lower half of the chain pane (Grid layout)
- `0f71b6843` Qt UI theme playground: a Qt widget on the page (ccQtWidget: a fake filter)
- `0f71b6843` tests: the page's widget in the chain pane, no row overlay in the Grid layout
- `0f71b6843` docs: Grid widgets in the chain pane, the row overlay off
- `0f71b6843` Qt UI daw: a gap above the bottom bar (Theme.barTopGap, Slate's gap between bar buttons)
- `0f71b6843` Qt widget shim: load uniwidgets.hook (the library's new name), zynwidgets.hook as a fallback
- `0f71b6843` Qt UI layouts: processor options and the pane screens' submenus in the control pane
- `0f71b6843` Qt UI chain control: a processor's long press in the chain pane opens its options in the control pane
- `0f71b6843` Qt UI theme playground: a processor's long press, its options in the control pane
- `0f71b6843` Qt UI layouts: the pane root through a plain method (control_pane_root)
- `0f71b6843` tests: processor options and their submenus in the control pane, the long press
- `0f71b6843` docs: a processor's options and the submenus in the control pane, the long press
- `0f71b6843` Qt widget shim: load only uniwidgets.hook, also from a system install
- `5b76bad97` Qt UI arranger: a zynseq sequence laid out in time, read and play
- `5b76bad97` Qt UI arranger: reached by STEP and from a pad's sheet
- `5b76bad97` Qt UI theme playground: the arranger
- `5b76bad97` Qt UI arranger: dark group colours' notes tinted white
- `5b76bad97` docs: the arranger and the MIDI file import
- `5b76bad97` Qt UI arranger: follows zynseq's model changes, the keypad LEDs
- `5b76bad97` tests: SCREEN_ARRANGER is a CUIA of the Qt UI only
- `5b76bad97` docs: the tempo change fix's commit
- `5b76bad97` Qt UI mixer: mute (and solo) on the strips of MIDI-only chains
- `5b76bad97` Qt UI arranger: track names, the chains' mute / solo / record arm, stop to the start
- `5b76bad97` docs: the arranger's M S R and stop, song information, MIDI-only chains' mute, hands as MIDI chains (evaluated)
- `5b76bad97` docs: per-hand mute by MIDI chains per hand (decided)
- `5b76bad97` Qt UI note view: a sequence's notes falling onto a piano keyboard
- `5b76bad97` Qt UI theme playground: the note view, frame times
- `5b76bad97` docs: the note view
- `5b76bad97` Qt UI note view: its keyboard plays, note marks, tempo factor and hold
- `5b76bad97` Qt UI note view: extra bar actions for views built on it
- `5b76bad97` docs: note view hooks, zynseq hold / loop / tempo factor upstream candidate

## 2026-12-05: Qt MIDI input devices: SysEx to chains (upstream 6f42cb24)

- `e8dbd043b` Qt MIDI input devices: the "SysEx to chains" option (upstream 6f42cb24)

## 2026-12-03: the enterprise/LCARS review (Antonio font, theme tokens, touch column, launcher pads), Qt follow-ups of upstream (#1819 control options, bff98251 MIDI learn, 54c1acd3 and 1132870f audio levels, #1864 mixer labels), full screen at the screen's size

- `e8dbd043b` fonts: Antonio (Vernon Adams, SIL OFL 1.1), the variable TTF with its licence
- `e8dbd043b` Qt UI: animations and LCARS touch column settings, learn mode, grid page numbers and groups
- `e8dbd043b` Qt themes: tokens for the enterprise review, defaults keep every theme as it was
- `e8dbd043b` enterprise: LCARS review: colour by group and state, Antonio, frame by mode, values apart
- `e8dbd043b` Qt grid: page groups only in sections with voices (a key spanning pages)
- `e8dbd043b` enterprise: touch column keys in full colour, the current one lighter with a stripe
- `e8dbd043b` Launcher pads in the theme's colours (classic's pad), enterprise mapping; NO neutral
- `e8dbd043b` docs: qt-theming: the enterprise review's tokens, the frame, animations and touch column settings
- `e8dbd043b` enterprise: the arm's first segment pulses with the frame in MIDI learn
- `e8dbd043b` Qt launcher: taller pads, inside the strip's frame; the clip progress clear of the frame
- `e8dbd043b` Qt launcher: idle pads dimmed, playing ones lit; a group palette per theme
- `e8dbd043b` qt: control options with zynthian_gui_control's info texts and help pages (upstream #1819)
- `e8dbd043b` qt: MIDI learn and unlearn of controllers without processor (upstream bff98251)
- `e8dbd043b` qt: audio levels of a soundcard input start on their first page (upstream 54c1acd3)
- `e8dbd043b` qt: admin: Audio Levels when no switch shows them (upstream 1132870f)
- `e8dbd043b` qt: mixer strip labels as Tk's since upstream #1864 (title, bank/preset or preset)
- `e8dbd043b` Qt UI: full screen at the screen's size (X without a window manager)

## 2026-11-29: rebase onto tomita 93399851: the Qt power save tick sends upstream's "power_save" websocket feedback

- `e8dbd043b` qt: "power_save" websocket feedback from the power save tick (upstream 533cbae3)

## 2026-11-29: Qt chain control: no input to the page list and grid under a third-party widget overlay

- `e8dbd043b` Qt: chain control: no input to the page list and grid under a third-party widget overlay

## 2026-11-29: Upstream e5403431 follow-ups: MIDI learn of processors without a chain (8a24339c), zynthian_help's copyright notice (a952f875)

- `e8dbd043b` qt: MIDI learn: processors without a chain learn global bindings (upstream 8a24339c)
- `e8dbd043b` zynthian_help: the copyright notice of zynthian_gui / zynthian_gui_help

## 2026-11-29: the Qt UI on ZynthianOS: the venv's python3 (env shebang), ZYNTHIAN_QT_WINDOW_SIZE (the zynthian.sh part in 03)

- `e8dbd043b` Qt UI on ZynthianOS: the venv's python3, ZYNTHIAN_QT_WINDOW_SIZE

## 2026-11-28: rebased onto tomita 046817e4: no conflicts; the main-loop lock (046817e4) needs no Qt mapping (Qt's cross-thread calls never wait for the GUI thread), the busy overlay is polled in the GUI thread (7e650774), no stale widget binding after a reload (6435cee7, test); see rebase-onto-tomita-2026-11-28.md

## 2026-11-28: tests: the Qt chain control's widget follows a reloaded processor (upstream 6435cee7: no Qt bug)

- `e8dbd043b` tests: the Qt chain control's widget follows a reloaded processor (upstream 6435cee7)

## 2026-11-28: Qt: third-party (Tk) widgets through an external widget shim (zynwidgets.hook, manual QML ports, theme); the widget's help page first and upstream #1779's candidate pages

- `e8dbd043b` Qt help: the help page a processor's widget declares (zyngui:help, custom_gui_help_fpath) first, as Tk
- `e8dbd043b` Qt: hook for third-party (Tk) widgets through an external widget shim
- `e8dbd043b` Qt help: open the widget's help page by its absolute path (find_file takes a leading / as the help directory)
- `e8dbd043b` Qt widget shim: pass the theme to the shim's area (its manual QML ports of third-party widgets use the theme tokens)
- `e8dbd043b` Qt widget shim: also show a manual QML port for a plugin without a zynthian widget
- `e8dbd043b` Qt widget shim: load zynwidgets.hook (the shim's new name), the older zynthian_widgets_qt.qt.hook as a fallback
- `e8dbd043b` Qt help: the candidate pages of upstream #1779 (own page first for the views sharing chain control, the processor's page with underscores, bank: preset.html)

## 2026-11-28: Qt: ZS3_DELETE, change_zs3_id, the ZS3 screen follows SS_ZS3_LIST (strand 01's zs3 commit)

- `90b182c78` qt: ZS3_DELETE CUIA, change_zs3_id, the ZS3 screen follows SS_ZS3_LIST

## 2026-11-27: rebased onto tomita 26c42c46: the Qt UI follows upstream's two-channel audio to MIDI converter (outputs as devices, SCREEN_AUDIO2MIDI with the channel) and #1687 (a switch pressed in power save only wakes); see rebase-onto-tomita-2026-11-27b.md

- `90b182c78` Qt UI: the audio to MIDI converter's two outputs as MIDI devices, as upstream's Tk UI
- `90b182c78` Qt UI: a switch pressed in power save only wakes the UI (short press ignored), as upstream #1687

## 2026-11-27: rebased onto tomita 5b0b6966: no conflicts; upstream's audio to MIDI converter added (SCREEN_AUDIO2MIDI, the devices list), see rebase-onto-tomita-2026-11-27.md

## 2026-11-27: Qt UI: SCREEN_AUDIO2MIDI and the audio to MIDI converter in the MIDI devices list, as the Tk UI

- `90b182c78` Qt UI: SCREEN_AUDIO2MIDI and the audio to MIDI converter in the MIDI devices list, as the Tk UI

## 2026-11-26: Bank / preset sub-folders: BACK leaves as Tk, ◀ and BANK_PRESET go up one folder; BANK_PRESET keeps the audio player

- `90b182c78` Qt bank / preset sub-folders as Tk: BACK leaves the list, BANK_PRESET and ARROW_LEFT go up a folder

## 2026-11-26: V5 keys: Tk's current-screen rule (short CTRL to the banks); arrows in lists as a navigation-only experiment; BACK one sub-folder up

- `90b182c78` Qt: a custom switch's short press on its screen runs the bold action, as Tk (V5 CTRL -> banks)
- `90b182c78` Qt lists: ARROW_LEFT goes back a level, ARROW_RIGHT enters the entry (a deviation from Tk)
- `90b182c78` docs: qt-navigation: the custom switch rule (V5 CTRL), arrows left / right in Qt lists
- `90b182c78` Qt bank / preset lists: BACK goes up one sub-folder, as Tk's browse_back
- `90b182c78` Qt lists: ARROW_RIGHT only enters a level, never acts (navigation only, as Tk otherwise)
- `90b182c78` docs: qt-navigation: the arrows as a navigation-only experiment, what ARROW_RIGHT enters

## 2026-11-26: BACK: the flat preset list's switch 1 opens the banks; docs/qt-navigation.md (Tk's BACK rules)

- `90b182c78` Qt: BACK (switch 1) in the flat preset list opens the bank list, as Tk
- `90b182c78` docs: qt-navigation: Tk's screen history and BACK rules, and the Qt UI's mapping

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts; see rebase-onto-tomita-2026-11-26.md

## 2026-11-26: upstream's new CUIAs VNC_START, VNC_STOP, SET_PATTERN_JSON in the Qt UI

- `90b182c78` Qt UI: VNC_START, VNC_STOP and SET_PATTERN_JSON, as the Tk UI

## 2026-11-26: chain control's grid layouts, the shared selection and the CHAIN section; Admin > Controller Settings; PATTERN_EDITOR_WINDOW; theme Default; processor Reload

- `90b182c78` Qt UI chain control: grid layouts grid4x6 / grid8x6 (ZYNTHIAN_QT_CONTROL_LAYOUT)
- `90b182c78` Qt UI chain control: the shared selection (page, selected cell, window), the page list from the grid model
- `90b182c78` Qt UI chain control: the audio player without a file selectable (also from a driver); a failing page widget keeps the selection
- `90b182c78` Qt UI chain control: a driver's press on a processor without pages opens its banks / presets
- `90b182c78` Qt chain control: the chain controllers' pages as one CHAIN section
- `90b182c78` Qt: Admin > Controller Settings: drivers, categories, settings
- `90b182c78` Qt pattern editor: show a controller's step window (PATTERN_EDITOR_WINDOW)
- `90b182c78` Qt: the options list is no screen of the history (a controller setting chosen returned to the pattern editor)
- `90b182c78` Qt theme: "Default" just removes the user's line
- `90b182c78` Qt processor options: "Reload <processor>"

## 2026-11-24: Qt UI: Organelle keys on the keypad and V4 kits, menu highlight as in Tk; SysEx identity note in the device options; pattern editor playhead line and libseq sequence selection

- `90b182c78` qt pattern editor: select the edited sequence in libseq
- `90b182c78` qt pattern editor: a smoothly moving playhead line with a gradient tail
- `90b182c78` qt: Organelle keys on the touch keypad and V4 kits, as on V5
- `90b182c78` qt: Organelle menu highlight under the selected line, as in Tk
- `90b182c78` qt: device options show the SysEx identity note for matching drivers
- `90b182c78` docs: Organelle keys per layout (keypad, V5, V4) in the widget reference

## 2026-11-21: Qt UI: file selector for path controllers (samplv1 sample, models), control mode signal, CUIA thread guards, BACK after adding a chain as in Tk

- `90b182c78` qt: CUIA thread guards for ZYNSWITCH and malformed events; websocket check = the thread's parsers
- `90b182c78` qt: file selector for path controllers (SS_GUI_SHOW_FILE_SELECTOR)
- `90b182c78` qt: SS_GUI_CONTROL_MODE ends chain control's select mode (SooperLooper loop selection)
- `90b182c78` qt: BACK after adding a chain goes to the mixer, after adding a processor to the screen before chain control

## 2026-11-20: Qt UI: websocket API on 8370 with Tk's screen_state (upstream's zynthian-operator skill works)

- `90b182c78` qt: the websocket API of the Tk UI (port 8370), with Tk's screen_state

## 2026-11-20: Qt UI: ZYNPOT run directly, bad CUIA parameters, encoders over dialogs

- `90b182c78` zynqt: ZYNPOT run directly, bad parameters, encoders over dialogs

## 2026-11-20: Qt UI: UI calls from any thread, screen signal and Tk screen stand-ins for controller drivers

- `90b182c78` zynqt: UI entry points run in the GUI thread when called from others
- `90b182c78` zynqt: show SS_GUI_SHOW_MESSAGE messages in the info box
- `90b182c78` zynqt: announce screens with SS_GUI_SHOW_SCREEN under Tk names, accept Tk names
- `90b182c78` zynqt: stand-ins for the Tk screens controller drivers use

## 2026-11-20: the strand when the changelog started

232 commits on strand 06, written 2026-11-05 to 2026-11-19.

- **Backend and screens (milestones M0 to M3):** the backend in a Qt process, mixer, selectors,
  main menu, chain control, snapshots, options, routing, admin, tempo, ZS3, players and recorder,
  chain manager, launcher, pattern editor (notes, CC, chords, block edit, per-note settings,
  undo, files) (`61bea8bf2`, `61bea8bf2`, `61bea8bf2`, `61bea8bf2`, `61bea8bf2`, `61bea8bf2`,
  `43230ccb9`, `43230ccb9`, `43230ccb9`, `43230ccb9`).
- **Engine widgets:** waveform, envelope and filter, plugin widgets, tempo and radio, EuclidSeq,
  Organelle, SooperLooper, drawbar, Clippy, MIDI learn, X-Y touchpad; widget gaps closed
  (`43230ccb9`, `43230ccb9`, `43230ccb9`, `43230ccb9`, `43230ccb9`, `90b182c78`, `90b182c78`).
  Docs: [zynthian-widgets.md](../zynthian-widgets.md).
- **All 126 CUIAs**, computer keyboard bindings, transport and F keys (`60d6bd4c6`, `60d6bd4c6`,
  `60d6bd4c6`, `60d6bd4c6`). Docs: [qt-cuia-plan.md](../qt-cuia-plan.md).
- **Themes:** galactica, enterprise, classic; tk (Tk's look) as the base theme with the others as
  overrides, behaviour as tk's in every theme, v4 for the V4 kits (480x320), chosen and switched
  in Admin > Theme at run time (`9f805e56b`, `9f805e56b`, `9f805e56b`, `12dec7e34`, `7bb089bbe`,
  `12dec7e34`, `7bb089bbe`). Docs: [qt-theming.md](../qt-theming.md),
  [qt-theme-v4.md](../qt-theme-v4.md).
- **Parity with Tk:** Tk's input dispatch for knobs, switches, BACK and MENU, Tk's titles, info
  texts, selector counters, keypad LEDs, screen history, top bar status and meters (`9f805e56b`,
  `9f805e56b`, `57b9ff789`, `7bb089bbe`, `60d6bd4c6`).
- **Touch keypad:** docked or off (the overlay is gone), F1 to F4 show their function
  (`60d6bd4c6`, `7bb089bbe`, `7bb089bbe`).
- **Zynthian kits:** the encoders and switches with Tk's acceleration, rotation in QML for eglfs
  (`12dec7e34`, `12dec7e34`, `12dec7e34`). Docs: [qt-hardware-input.md](../qt-hardware-input.md).
- **Development:** QML hot reload through qmlpreview (`57b9ff789`, `7bb089bbe`). Docs:
  [qt-theme-development.md](../qt-theme-development.md).
- **Start-up:** the boot splash until the first frame, Deferred loaders, LV2 preload when idle,
  ZYNTHIAN_QT_TIMING (`7bb089bbe`, `7bb089bbe`, `7bb089bbe`, `7bb089bbe`).
- **Upstream followed:** the MIDI binding rework, DPM meter positions, the gxgraphiceq rename,
  Tk's ZS3 and pattern editor cursor fixes (`12dec7e34`, `12dec7e34`, `7bb089bbe`, `90b182c78`).

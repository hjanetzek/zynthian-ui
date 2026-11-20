# Changelog: qt, the Qt Quick UI

What strand qt of `main` changes, newest entry first: the Qt Quick UI (`zynqt/`,
`zynthian_qt_main.py`, its tests and docs), started with ZYNTHIAN_UI=qt. Needs every strand below
it. Marker `strand/qt`; this file is the strand's last commit (see [README.md](README.md)).
Progress log and plan: [qt-port-plan.md](../qt-port-plan.md).

## 2026-12-17: placed from dev: Qt UI fixes, garbage collection in the GUI thread, the Grid's shared row, timed modulation and jalv's timed automation (zyntpi), jalv value followers, Engine channel and JACK names, widgets without the controller column

- `9fffe4e0b` Qt UI: the status area's keypad toggle doesn't save the setting
- `f4a3ea6d2` jalv: value followers, a <sym>_val output without <sym>_set makes the controller follow the plugin
- `20a696e3e` Slate: dialogs, help and keyboard at tk's sizes (no dialogScale of its own)
- `1e2645d84` jalv synths: an "Engine channel" controller translates the chain's MIDI channel
- `ac21e33e9` Qt UI: Python's garbage collector runs only in the GUI thread
- `a40f1fe7b` tests: garbage collection only in the main thread, after each test
- `3a4504f8d` Grid layout: the active row is shared (shared_selection.grid_row)
- `2da011da5` Qt UI SnapAxis: the finger's time from SnapParams.clockOverride in tests; the scroll test's flicks on the events' clock
- `74cfa7df6` jalv JACK names: the real name, not pipewire-jack's "pw-" placeholder; unique allocation
- `a349da580` Qt UI Slate: list dots fitted to the cell's width
- `d79c2f799` Modulation: timed sources (SampledSource), read at now - SAMPLE_DELAY; bound, watched
- `cdeb502fd` docs: timed modulation sources (SampledSource, read at now - SAMPLE_DELAY)
- `e6f35da27` zynlibs/zyntpi: the writer of jalv's timed automation (memfd area, rings)
- `42d2b74c2` Modulation: LFOs are computed sources; random S&H fixed per cycle
- `ee1d320fb` jalv engine: timed automation area (--automation-fd), stdin as fallback
- `a1db56cdd` Modulation: timed values for engines with a ring (send_timed_values)
- `a7994d3bc` Qt UI: widgets without the controller column (SIDEBAR = False)
- `b00be4cb4` qt-theme-development.md: the compare pair on Arch, sync_ui.sh --vm compare1-qt

## 2026-12-15: squashed: 447 commits into 15 chunks (the old commits are kept at tag orig/qt-2026-12-15 in the backup repository; the hashes in the older entries name the chunk each commit went into); rebased onto tomita 1c11b55a4: no conflicts; see rebase-onto-tomita-2026-12-15.md

- `7f4e95636` Qt UI: M0–M2, the backend process and the core screens
- `1a674ed7b` Qt UI: M3, launcher, pattern editor and the engine widgets
- `3acdd3888` Qt UI: touch keypad, top bar status and the remaining CUIAs
- `1d6b7df59` Qt UI: themes, Tk's input dispatch and the tk theme
- `e7e638209` Qt UI: QML hot reload and tk parity details
- `f02aa3406` Qt UI: kit encoders and switches, tk as base theme, the V4 theme
- `9f6da9672` Qt UI: start-up and exit, theme switching, tk behaviour everywhere
- `675db8b25` Qt UI: widget gaps, websocket API, driver support, Tk navigation
- `5df59ba00` Qt UI: widget shim and help, upstream follow-ups, the EASE review
- `fbe83ae9b` Qt UI: developer tools, CUIA plan, preview on run_checkout.sh
- `227f1fab5` Qt UI: modulation and the Grid layout of chain control
- `fe9d3ce2f` Qt UI: Slate theme, screen scaling, layout modes and the daw bar
- `05429e616` Qt UI: the daw layout's chain pane, control pane and view buttons
- `427cac013` Qt UI: the arranger and the note view
- `08da6967d` Qt UI: multitouch setting, single-touch ways, EASE name

## 2026-12-13: docs: Qt docs: strand names without numbers

- `08da6967d` docs: Qt docs: strand names without numbers

## 2026-12-13: Multitouch setting (auto / on / off) and the single-touch ways, the Enterprise theme is EASE, Admin Touch Column

- `08da6967d` Qt UI: Multitouch setting (auto / on / off), detected from the input devices
- `08da6967d` Qt UI, theme playground: Multitouch switch (Theme.multitouch)
- `08da6967d` Qt UI, Grid layout: fine widget knobs without a second finger
- `08da6967d` Qt UI, pattern editor: zoom buttons on the bar without multitouch
- `08da6967d` docs: touch settings (finger size and multitouch), the multitouch inventory
- `08da6967d` tests: multitouch (the setting, detection, Admin, QML, the single-touch ways)
- `08da6967d` Qt UI: the Enterprise theme is EASE
- `08da6967d` Qt UI Admin: Touch Column (without LCARS)
- `08da6967d` tests: widget shim: the fake system install first on the path (a real uniwidgets installed came first)
- `08da6967d` Qt UI, Grid layout: no resting-press fine turn without multitouch

## 2026-12-13: placed from dev: modulation (bindings, scheduler, storage, the learn UX), the Grid layout of chain control (layout rules with their fixture tool and test, GridModel, GridPages, widget cells; the Lua Sources engine's files split off to 11), layout modes and the daw bar, screen scaling and its audit, mixer scrolling, the theme playground, the chain pane and the control pane, the view button, the Slate theme, uniwidgets, the arranger, MIDI-only chains' mute, the note view; moved here: the UI reimplementation and Qt CUIA plans (from 10-docs), the Qt tool commits of 09-devtools

- `7f4e95636` docs: plan for reimplementing the UI with Qt Quick or JUCE
- `7f4e95636` docs: ui-reimplementation-plan: Qt Quick with PySide6 decided, link to qt-port-plan.md
- `fbe83ae9b` docs: plan for the 52 CUIAs the Qt UI is missing
- `fbe83ae9b` tools: the developer tools in tools/ (qml_preview.py moved from nura/tools)
- `fbe83ae9b` tools: zynthianos-try-qt.sh, the Qt port on a ZynthianOS install and back
- `fbe83ae9b` zynthianos-try-qt.sh: stop without the zombie wait, no revert, websocket-server
- `fbe83ae9b` docs, zynthian_power_control: the Nura packaging is in nura-builds (Qt port plan, power control)
- `fbe83ae9b` desktop: preview_qt.sh on run_checkout.sh, CUIAs over the websocket
- `fbe83ae9b` Qt UI: the theme the launcher gave, not zynthian_envars.sh's again
- `227f1fab5` zctrl: modulation base vs effective value; engines send get_send_value()
- `227f1fab5` ModulationManager: sources, bindings and the modulation scheduler
- `227f1fab5` state: modulation bindings in ZS3s and snapshots
- `227f1fab5` tests: modulation bindings (controller, engines, scheduler, storage)
- `227f1fab5` docs: modulation bindings (design, rates, storage, M4 hooks); upstream candidates
- `227f1fab5` zyngine: electra_layout, the Electra layout rules from electra-one, with row packing
- `227f1fab5` zyngui: ElectraModel, chain control as Electra-like pages (UI independent)
- `227f1fab5` Qt UI: the "electra" layout of chain control (Electra-like pages, 6x6; 4x2 experimental)
- `227f1fab5` zyngui: the learn UX of modulation as a UI-independent model
- `227f1fab5` Qt UI: modulation learn UX in chain control (indicator, detail view, learn mode, lanes)
- `227f1fab5` Qt UI: chain control works without its modulation view (test doubles); the source tracker survives a clock going back
- `227f1fab5` docs: the learn UX of modulation (M5): three-touch path, detail view, learn mode, lanes; upstream candidates
- `227f1fab5` electra model: widget cells with row spans, placed in the flow or as sections of their own
- `227f1fab5` qt: Lua widget cells in the electra layout (ElectraWidget, Python fallback, touch, encoders)
- `227f1fab5` qt electra: Electra sources in their own placement, colours and groups
- `227f1fab5` Electra layout: a drag on a widget cell with knob callbacks as a virtual knob
- `227f1fab5` Electra engine: groups from the page view (electra-one 6d0fe2e), live
- `227f1fab5` Electra layout: the Electra's dim / highlight of the active set instead of the window frame
- `227f1fab5` docs: the Electra source engine (design as built, tests, Nura build); upstream candidates
- `227f1fab5` Anton: electra-one's rename (libanton, zynlibs/anton, AntonWidget, ZYNTHIAN_ANTON_*, engine code AT, anton-NN, presets/anton), zynthian_engine_anton, GridModel, docs anton-engine.md / qt-grid-layout.md
- `227f1fab5` Qt UI: theme tokens for lists, the Grid layout's frame and chain titles
- `227f1fab5` Qt UI: no binding loop in the keypad's F1-F4 labels (tk, classic)
- `227f1fab5` Qt UI: classic's mixer fader handle 1.5x thicker (9 px)
- `227f1fab5` Electra layout: control names not cut to the Electra's 14 characters
- `227f1fab5` Qt UI: the Grid layout and the Anton widget renderer under their own names
- `fe9d3ce2f` fonts: Open Sans (OFL 1.1)
- `fe9d3ce2f` Qt UI: the Slate theme, modelled on the Electra One's screen
- `fe9d3ce2f` Qt mixers: drags read in item coordinates (localDrag)
- `fe9d3ce2f` Qt UI: screen scaling at run time (Admin, Ctrl +/-/0, UI_SCALE_* CUIAs)
- `fe9d3ce2f` Qt UI: layout modes: the keypad frame as before, a touch DAW frame with an options sheet
- `fe9d3ce2f` desktop: run_checkout.sh --layout, preview_qt.sh -l (the Qt layout mode)
- `fe9d3ce2f` Qt UI daw bar: sized by the height before screen scaling; BACK's plate for back and close
- `fe9d3ce2f` docs: qt-layout-modes: the bar's sizes with screen scaling
- `fe9d3ce2f` Qt UI daw bar: panel switches lit by the panel shown only
- `fe9d3ce2f` Qt UI daw bar: the background is the buttons' colour dimmed, not black
- `fe9d3ce2f` Qt UI screen scaling: parts of the screen from the size before scaling
- `fe9d3ce2f` Qt UI: screen scaling audit (ZYNTHIAN_QT_SCALE_AUDIT, tools/scale_audit.py)
- `fe9d3ce2f` Qt UI tk mixer: the strips and pads scroll by whole ones, up to the last chain
- `fe9d3ce2f` Qt UI slate mixer: the strips and pads scroll by whole ones, up to the last chain
- `fe9d3ce2f` Qt UI tk, slate mixer: back to the strip offset when the ListView moves itself
- `fe9d3ce2f` Qt UI tk launcher pads: the texts stay apart on low pads
- `fe9d3ce2f` Qt UI mixers: drag freely, settle on whole strips; controller moves glide
- `fe9d3ce2f` Qt UI mixers: the drag's feel in SnapParams; start distance, axis lock, matched snap
- `fe9d3ce2f` Qt UI: a theme playground to tune the screens live (mixer / launcher first)
- `fe9d3ce2f` Qt UI launcher: the clipboard as Tk's (COPY / PASTE, ALT F1-F3, the LEDs)
- `fe9d3ce2f` Qt UI daw bar: the screens' own actions in the context area, MORE for the rest
- `fe9d3ce2f` Qt UI daw bar: mixer, launcher and pattern editor actions
- `fe9d3ce2f` docs: the daw layout's per-screen actions (inventory) and a plan / roadmap
- `fe9d3ce2f` Qt UI daw: the launcher stays the launcher under a sheet
- `fe9d3ce2f` Qt UI daw bar: actions that act while held, and a hint in the top bar
- `fe9d3ce2f` Qt UI launcher: copy / paste pads by touch, the pad's sheet on a long press
- `fe9d3ce2f` docs: copy and paste pads by touch, the pad's sheet; roadmap
- `05429e616` Slate: no slot bar height (the Grid layout loses its chain and slot bars)
- `05429e616` Grid layout: no chain and slot bars, the grid gets the height
- `05429e616` Grid layout: the whole row of 6 is selected unless a V4 / V5 kit is set
- `05429e616` tests: the launcher's pad flick as fast as on 84 px pads at least
- `05429e616` Slate launcher: smaller square pads on the chain's column, progress on the playing pad
- `05429e616` docs: daw roadmap: the chain options side pane, a touch target size
- `05429e616` Qt UI theme playground: chain control with the side pane, reload on QML edits
- `05429e616` Qt UI theming: the finger size, touch targets in physical mm (Theme.fingerPx)
- `05429e616` Qt UI chain control: the chain pane in the daw layout (slim items, previous / next, chains list)
- `05429e616` Qt UI layouts: screens shown in a host's control pane (daw: chain control's menus)
- `05429e616` Qt UI chain control: the chain pane's hooks, menus in the control pane
- `05429e616` Qt UI theme playground: chain control's menus in the control pane
- `05429e616` Qt UI chain control: the chains list swaps back before the chain changes
- `05429e616` tests: the chain pane, menus in the control pane, the finger size
- `05429e616` Qt UI layouts: the lit panel under a control pane by its host's workflow
- `05429e616` Qt UI theme playground: the control pane bound at load (v4's chain control has none)
- `05429e616` tests: the layout stand-ins know ZynUI.presented; the pane test's chains have slots
- `05429e616` docs: the chain pane, menus in the control pane, the finger size, the playground
- `05429e616` Qt UI chain control: a long pane title shrinks a little before it is elided
- `05429e616` Qt UI daw: a short tap on the top bar's title does nothing
- `05429e616` Qt UI daw: a screen's view button (view_button) in BarActions; chain control's widget ⇄ controllers
- `05429e616` Qt UI top bar: the view button in front of the title, in tk, slate and classic
- `05429e616` Qt UI chain control: the widget shim leaves out its bars in the daw layout (hostViewSwitch)
- `05429e616` Qt UI theme playground: the theme's top bar, a fake third-party widget with the view button
- `05429e616` Qt UI theme playground: the fake shim view constant as the real one, the widget under its bar
- `05429e616` tests: the top bar's view button (BarActions, chain control, QML per theme), the shim's bars in daw / keypad
- `05429e616` docs: the top bar's view button (daw layout), the playground's fake widget
- `05429e616` docs: the finger size in the top bar's view button
- `05429e616` Qt UI daw bar: the options button is labelled OPT, as the kit key
- `05429e616` Qt UI daw bar: ← without a history is a grey, inactive plate, not left out
- `05429e616` Qt UI layouts: several view buttons in the top bar
- `05429e616` Qt UI chain control: the chain pane as a non-modal toggle in the daw layout
- `05429e616` Qt UI theme playground: the chain pane's toggle (ccPane), select mode off by default
- `05429e616` tests: the chain pane's toggle
- `05429e616` tests: the chain pane's QML script exits without teardown (as the view button's)
- `05429e616` docs: the chain pane as a non-modal toggle, several view buttons
- `05429e616` docs: the daw bar's options button is OPT (dev's label)
- `05429e616` Qt UI chain control: pane items readable on the theme's dark blocks (enterprise)
- `05429e616` Qt UI chain pane: ◀ ▶ next to each other on the right, the chains swap first
- `05429e616` Qt UI Grid layout: the row numbers right of the cells
- `05429e616` Qt UI Grid layout: no widget over the active row (Theme.gridPagesWidgetOverlay, off)
- `05429e616` Qt UI chain control: the page's widget in the lower half of the chain pane (Grid layout)
- `05429e616` Qt UI theme playground: a Qt widget on the page (ccQtWidget: a fake filter)
- `05429e616` tests: the page's widget in the chain pane, no row overlay in the Grid layout
- `05429e616` docs: Grid widgets in the chain pane, the row overlay off
- `05429e616` Qt UI daw: a gap above the bottom bar (Theme.barTopGap, Slate's gap between bar buttons)
- `05429e616` Qt widget shim: load uniwidgets.hook (the library's new name), zynwidgets.hook as a fallback
- `05429e616` Qt UI layouts: processor options and the pane screens' submenus in the control pane
- `05429e616` Qt UI chain control: a processor's long press in the chain pane opens its options in the control pane
- `05429e616` Qt UI theme playground: a processor's long press, its options in the control pane
- `05429e616` Qt UI layouts: the pane root through a plain method (control_pane_root)
- `05429e616` tests: processor options and their submenus in the control pane, the long press
- `05429e616` docs: a processor's options and the submenus in the control pane, the long press
- `05429e616` Qt widget shim: load only uniwidgets.hook, also from a system install
- `427cac013` Qt UI arranger: a zynseq sequence laid out in time, read and play
- `427cac013` Qt UI arranger: reached by STEP and from a pad's sheet
- `427cac013` Qt UI theme playground: the arranger
- `427cac013` Qt UI arranger: dark group colours' notes tinted white
- `427cac013` docs: the arranger and the MIDI file import
- `427cac013` Qt UI arranger: follows zynseq's model changes, the keypad LEDs
- `427cac013` tests: SCREEN_ARRANGER is a CUIA of the Qt UI only
- `427cac013` docs: the tempo change fix's commit
- `427cac013` Qt UI mixer: mute (and solo) on the strips of MIDI-only chains
- `427cac013` Qt UI arranger: track names, the chains' mute / solo / record arm, stop to the start
- `427cac013` docs: the arranger's M S R and stop, song information, MIDI-only chains' mute, hands as MIDI chains (evaluated)
- `427cac013` docs: per-hand mute by MIDI chains per hand (decided)
- `427cac013` Qt UI note view: a sequence's notes falling onto a piano keyboard
- `427cac013` Qt UI theme playground: the note view, frame times
- `427cac013` docs: the note view
- `427cac013` Qt UI note view: its keyboard plays, note marks, tempo factor and hold
- `427cac013` Qt UI note view: extra bar actions for views built on it
- `427cac013` docs: note view hooks, zynseq hold / loop / tempo factor upstream candidate

## 2026-12-05: Qt MIDI input devices: SysEx to chains (upstream 6f42cb24)

- `5df59ba00` Qt MIDI input devices: the "SysEx to chains" option (upstream 6f42cb24)

## 2026-12-03: the enterprise/LCARS review (Antonio font, theme tokens, touch column, launcher pads), Qt follow-ups of upstream (#1819 control options, bff98251 MIDI learn, 54c1acd3 and 1132870f audio levels, #1864 mixer labels), full screen at the screen's size

- `5df59ba00` fonts: Antonio (Vernon Adams, SIL OFL 1.1), the variable TTF with its licence
- `5df59ba00` Qt UI: animations and LCARS touch column settings, learn mode, grid page numbers and groups
- `5df59ba00` Qt themes: tokens for the enterprise review, defaults keep every theme as it was
- `5df59ba00` enterprise: LCARS review: colour by group and state, Antonio, frame by mode, values apart
- `5df59ba00` Qt grid: page groups only in sections with voices (a key spanning pages)
- `5df59ba00` enterprise: touch column keys in full colour, the current one lighter with a stripe
- `5df59ba00` Launcher pads in the theme's colours (classic's pad), enterprise mapping; NO neutral
- `5df59ba00` docs: qt-theming: the enterprise review's tokens, the frame, animations and touch column settings
- `5df59ba00` enterprise: the arm's first segment pulses with the frame in MIDI learn
- `5df59ba00` Qt launcher: taller pads, inside the strip's frame; the clip progress clear of the frame
- `5df59ba00` Qt launcher: idle pads dimmed, playing ones lit; a group palette per theme
- `5df59ba00` qt: control options with zynthian_gui_control's info texts and help pages (upstream #1819)
- `5df59ba00` qt: MIDI learn and unlearn of controllers without processor (upstream bff98251)
- `5df59ba00` qt: audio levels of a soundcard input start on their first page (upstream 54c1acd3)
- `5df59ba00` qt: admin: Audio Levels when no switch shows them (upstream 1132870f)
- `5df59ba00` qt: mixer strip labels as Tk's since upstream #1864 (title, bank/preset or preset)
- `5df59ba00` Qt UI: full screen at the screen's size (X without a window manager)

## 2026-11-29: rebase onto tomita 93399851: the Qt power save tick sends upstream's "power_save" websocket feedback

- `5df59ba00` qt: "power_save" websocket feedback from the power save tick (upstream 533cbae3)

## 2026-11-29: Qt chain control: no input to the page list and grid under a third-party widget overlay

- `5df59ba00` Qt: chain control: no input to the page list and grid under a third-party widget overlay

## 2026-11-29: Upstream e5403431 follow-ups: MIDI learn of processors without a chain (8a24339c), zynthian_help's copyright notice (a952f875)

- `5df59ba00` qt: MIDI learn: processors without a chain learn global bindings (upstream 8a24339c)
- `5df59ba00` zynthian_help: the copyright notice of zynthian_gui / zynthian_gui_help

## 2026-11-29: the Qt UI on ZynthianOS: the venv's python3 (env shebang), ZYNTHIAN_QT_WINDOW_SIZE (the zynthian.sh part in 03)

- `5df59ba00` Qt UI on ZynthianOS: the venv's python3, ZYNTHIAN_QT_WINDOW_SIZE

## 2026-11-28: rebased onto tomita 046817e4: no conflicts; the main-loop lock (046817e4) needs no Qt mapping (Qt's cross-thread calls never wait for the GUI thread), the busy overlay is polled in the GUI thread (7e650774), no stale widget binding after a reload (6435cee7, test); see rebase-onto-tomita-2026-11-28.md

## 2026-11-28: tests: the Qt chain control's widget follows a reloaded processor (upstream 6435cee7: no Qt bug)

- `5df59ba00` tests: the Qt chain control's widget follows a reloaded processor (upstream 6435cee7)

## 2026-11-28: Qt: third-party (Tk) widgets through an external widget shim (zynwidgets.hook, manual QML ports, theme); the widget's help page first and upstream #1779's candidate pages

- `5df59ba00` Qt help: the help page a processor's widget declares (zyngui:help, custom_gui_help_fpath) first, as Tk
- `5df59ba00` Qt: hook for third-party (Tk) widgets through an external widget shim
- `5df59ba00` Qt help: open the widget's help page by its absolute path (find_file takes a leading / as the help directory)
- `5df59ba00` Qt widget shim: pass the theme to the shim's area (its manual QML ports of third-party widgets use the theme tokens)
- `5df59ba00` Qt widget shim: also show a manual QML port for a plugin without a zynthian widget
- `5df59ba00` Qt widget shim: load zynwidgets.hook (the shim's new name), the older zynthian_widgets_qt.qt.hook as a fallback
- `5df59ba00` Qt help: the candidate pages of upstream #1779 (own page first for the views sharing chain control, the processor's page with underscores, bank: preset.html)

## 2026-11-28: Qt: ZS3_DELETE, change_zs3_id, the ZS3 screen follows SS_ZS3_LIST (strand 01's zs3 commit)

- `675db8b25` qt: ZS3_DELETE CUIA, change_zs3_id, the ZS3 screen follows SS_ZS3_LIST

## 2026-11-27: rebased onto tomita 26c42c46: the Qt UI follows upstream's two-channel audio to MIDI converter (outputs as devices, SCREEN_AUDIO2MIDI with the channel) and #1687 (a switch pressed in power save only wakes); see rebase-onto-tomita-2026-11-27b.md

- `675db8b25` Qt UI: the audio to MIDI converter's two outputs as MIDI devices, as upstream's Tk UI
- `675db8b25` Qt UI: a switch pressed in power save only wakes the UI (short press ignored), as upstream #1687

## 2026-11-27: rebased onto tomita 5b0b6966: no conflicts; upstream's audio to MIDI converter added (SCREEN_AUDIO2MIDI, the devices list), see rebase-onto-tomita-2026-11-27.md

## 2026-11-27: Qt UI: SCREEN_AUDIO2MIDI and the audio to MIDI converter in the MIDI devices list, as the Tk UI

- `675db8b25` Qt UI: SCREEN_AUDIO2MIDI and the audio to MIDI converter in the MIDI devices list, as the Tk UI

## 2026-11-26: Bank / preset sub-folders: BACK leaves as Tk, ◀ and BANK_PRESET go up one folder; BANK_PRESET keeps the audio player

- `675db8b25` Qt bank / preset sub-folders as Tk: BACK leaves the list, BANK_PRESET and ARROW_LEFT go up a folder

## 2026-11-26: V5 keys: Tk's current-screen rule (short CTRL to the banks); arrows in lists as a navigation-only experiment; BACK one sub-folder up

- `675db8b25` Qt: a custom switch's short press on its screen runs the bold action, as Tk (V5 CTRL -> banks)
- `675db8b25` Qt lists: ARROW_LEFT goes back a level, ARROW_RIGHT enters the entry (a deviation from Tk)
- `675db8b25` docs: qt-navigation: the custom switch rule (V5 CTRL), arrows left / right in Qt lists
- `675db8b25` Qt bank / preset lists: BACK goes up one sub-folder, as Tk's browse_back
- `675db8b25` Qt lists: ARROW_RIGHT only enters a level, never acts (navigation only, as Tk otherwise)
- `675db8b25` docs: qt-navigation: the arrows as a navigation-only experiment, what ARROW_RIGHT enters

## 2026-11-26: BACK: the flat preset list's switch 1 opens the banks; docs/qt-navigation.md (Tk's BACK rules)

- `675db8b25` Qt: BACK (switch 1) in the flat preset list opens the bank list, as Tk
- `675db8b25` docs: qt-navigation: Tk's screen history and BACK rules, and the Qt UI's mapping

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts; see rebase-onto-tomita-2026-11-26.md

## 2026-11-26: upstream's new CUIAs VNC_START, VNC_STOP, SET_PATTERN_JSON in the Qt UI

- `675db8b25` Qt UI: VNC_START, VNC_STOP and SET_PATTERN_JSON, as the Tk UI

## 2026-11-26: chain control's grid layouts, the shared selection and the CHAIN section; Admin > Controller Settings; PATTERN_EDITOR_WINDOW; theme Default; processor Reload

- `675db8b25` Qt UI chain control: grid layouts grid4x6 / grid8x6 (ZYNTHIAN_QT_CONTROL_LAYOUT)
- `675db8b25` Qt UI chain control: the shared selection (page, selected cell, window), the page list from the grid model
- `675db8b25` Qt UI chain control: the audio player without a file selectable (also from a driver); a failing page widget keeps the selection
- `675db8b25` Qt UI chain control: a driver's press on a processor without pages opens its banks / presets
- `675db8b25` Qt chain control: the chain controllers' pages as one CHAIN section
- `675db8b25` Qt: Admin > Controller Settings: drivers, categories, settings
- `675db8b25` Qt pattern editor: show a controller's step window (PATTERN_EDITOR_WINDOW)
- `675db8b25` Qt: the options list is no screen of the history (a controller setting chosen returned to the pattern editor)
- `675db8b25` Qt theme: "Default" just removes the user's line
- `675db8b25` Qt processor options: "Reload <processor>"

## 2026-11-24: Qt UI: Organelle keys on the keypad and V4 kits, menu highlight as in Tk; SysEx identity note in the device options; pattern editor playhead line and libseq sequence selection

- `675db8b25` qt pattern editor: select the edited sequence in libseq
- `675db8b25` qt pattern editor: a smoothly moving playhead line with a gradient tail
- `675db8b25` qt: Organelle keys on the touch keypad and V4 kits, as on V5
- `675db8b25` qt: Organelle menu highlight under the selected line, as in Tk
- `675db8b25` qt: device options show the SysEx identity note for matching drivers
- `675db8b25` docs: Organelle keys per layout (keypad, V5, V4) in the widget reference

## 2026-11-21: Qt UI: file selector for path controllers (samplv1 sample, models), control mode signal, CUIA thread guards, BACK after adding a chain as in Tk

- `675db8b25` qt: CUIA thread guards for ZYNSWITCH and malformed events; websocket check = the thread's parsers
- `675db8b25` qt: file selector for path controllers (SS_GUI_SHOW_FILE_SELECTOR)
- `675db8b25` qt: SS_GUI_CONTROL_MODE ends chain control's select mode (SooperLooper loop selection)
- `675db8b25` qt: BACK after adding a chain goes to the mixer, after adding a processor to the screen before chain control

## 2026-11-20: Qt UI: websocket API on 8370 with Tk's screen_state (upstream's zynthian-operator skill works)

- `675db8b25` qt: the websocket API of the Tk UI (port 8370), with Tk's screen_state

## 2026-11-20: Qt UI: ZYNPOT run directly, bad CUIA parameters, encoders over dialogs

- `675db8b25` zynqt: ZYNPOT run directly, bad parameters, encoders over dialogs

## 2026-11-20: Qt UI: UI calls from any thread, screen signal and Tk screen stand-ins for controller drivers

- `675db8b25` zynqt: UI entry points run in the GUI thread when called from others
- `675db8b25` zynqt: show SS_GUI_SHOW_MESSAGE messages in the info box
- `675db8b25` zynqt: announce screens with SS_GUI_SHOW_SCREEN under Tk names, accept Tk names
- `675db8b25` zynqt: stand-ins for the Tk screens controller drivers use

## 2026-11-20: the strand when the changelog started

232 commits on strand 06, written 2026-11-05 to 2026-11-19.

- **Backend and screens (milestones M0 to M3):** the backend in a Qt process, mixer, selectors,
  main menu, chain control, snapshots, options, routing, admin, tempo, ZS3, players and recorder,
  chain manager, launcher, pattern editor (notes, CC, chords, block edit, per-note settings,
  undo, files) (`7f4e95636`, `7f4e95636`, `7f4e95636`, `7f4e95636`, `7f4e95636`, `7f4e95636`,
  `1a674ed7b`, `1a674ed7b`, `1a674ed7b`, `1a674ed7b`).
- **Engine widgets:** waveform, envelope and filter, plugin widgets, tempo and radio, EuclidSeq,
  Organelle, SooperLooper, drawbar, Clippy, MIDI learn, X-Y touchpad; widget gaps closed
  (`1a674ed7b`, `1a674ed7b`, `1a674ed7b`, `1a674ed7b`, `1a674ed7b`, `675db8b25`, `675db8b25`).
  Docs: [zynthian-widgets.md](../zynthian-widgets.md).
- **All 126 CUIAs**, computer keyboard bindings, transport and F keys (`3acdd3888`, `3acdd3888`,
  `3acdd3888`, `3acdd3888`). Docs: [qt-cuia-plan.md](../qt-cuia-plan.md).
- **Themes:** galactica, enterprise, classic; tk (Tk's look) as the base theme with the others as
  overrides, behaviour as tk's in every theme, v4 for the V4 kits (480x320), chosen and switched
  in Admin > Theme at run time (`1d6b7df59`, `1d6b7df59`, `1d6b7df59`, `f02aa3406`, `9f6da9672`,
  `f02aa3406`, `9f6da9672`). Docs: [qt-theming.md](../qt-theming.md),
  [qt-theme-v4.md](../qt-theme-v4.md).
- **Parity with Tk:** Tk's input dispatch for knobs, switches, BACK and MENU, Tk's titles, info
  texts, selector counters, keypad LEDs, screen history, top bar status and meters (`1d6b7df59`,
  `1d6b7df59`, `e7e638209`, `9f6da9672`, `3acdd3888`).
- **Touch keypad:** docked or off (the overlay is gone), F1 to F4 show their function
  (`3acdd3888`, `9f6da9672`, `9f6da9672`).
- **Zynthian kits:** the encoders and switches with Tk's acceleration, rotation in QML for eglfs
  (`f02aa3406`, `f02aa3406`, `f02aa3406`). Docs: [qt-hardware-input.md](../qt-hardware-input.md).
- **Development:** QML hot reload through qmlpreview (`e7e638209`, `9f6da9672`). Docs:
  [qt-theme-development.md](../qt-theme-development.md).
- **Start-up:** the boot splash until the first frame, Deferred loaders, LV2 preload when idle,
  ZYNTHIAN_QT_TIMING (`9f6da9672`, `9f6da9672`, `9f6da9672`, `9f6da9672`).
- **Upstream followed:** the MIDI binding rework, DPM meter positions, the gxgraphiceq rename,
  Tk's ZS3 and pattern editor cursor fixes (`f02aa3406`, `f02aa3406`, `9f6da9672`, `675db8b25`).

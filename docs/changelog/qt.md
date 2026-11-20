# Changelog: qt, the Qt Quick UI

What strand qt of `main` changes, newest entry first: the Qt Quick UI (`zynqt/`,
`zynthian_qt_main.py`, its tests and docs), started with ZYNTHIAN_UI=qt. Needs every strand below
it. Marker `strand/qt`; this file is the strand's last commit (see [README.md](README.md)).
Progress log and plan: [qt-port-plan.md](../qt-port-plan.md).

## 2026-12-18: tests found after the rebase onto tomita 9c0ac5597: upstream's KEYBOARD_TEXT CUIA in the Qt UI

- `2566d1a85` Qt UI: KEYBOARD_TEXT types into the on-screen keyboard (upstream's 45b69a3e6)

## 2026-12-18: tests found after the rebase onto tomita 9c0ac5597: the Engine channel tests' engine with a chain manager (upstream's default MIDI bindings)

- `f7fb4d181` tests: the Engine channel tests' jalv engine has a chain manager for the default MIDI bindings

## 2026-12-18: placed from dev: the Qt part of zynseq's JSON getters fix (the arranger's ZynseqBackend.state())

- `e18c4e4ba` Qt arranger: ZynseqBackend.state() takes getState()'s own string (take_string)

## 2026-12-18: rebased onto tomita 9c0ac5597: conflict in zynthian_chain.set_zmop() (our apply_zmop_midi_chan(), then upstream's 7ba512c4b set_zmop_options() reset); see rebase-onto-tomita-2026-12-18.md

## 2026-12-17: placed from dev: Qt UI fixes, garbage collection in the GUI thread, the Grid's shared row, timed modulation and jalv's timed automation (zyntpi), jalv value followers, Engine channel and JACK names, widgets without the controller column

- `ef9120717` Qt UI: the status area's keypad toggle doesn't save the setting
- `182923f05` jalv: value followers, a <sym>_val output without <sym>_set makes the controller follow the plugin
- `fbf05a7fd` Slate: dialogs, help and keyboard at tk's sizes (no dialogScale of its own)
- `40e53a446` jalv synths: an "Engine channel" controller translates the chain's MIDI channel
- `be9864c18` Qt UI: Python's garbage collector runs only in the GUI thread
- `3674ef16e` tests: garbage collection only in the main thread, after each test
- `401113899` Grid layout: the active row is shared (shared_selection.grid_row)
- `b35bc7ea9` Qt UI SnapAxis: the finger's time from SnapParams.clockOverride in tests; the scroll test's flicks on the events' clock
- `b676f620b` jalv JACK names: the real name, not pipewire-jack's "pw-" placeholder; unique allocation
- `562e6dbd9` Qt UI Slate: list dots fitted to the cell's width
- `a76c0313b` Modulation: timed sources (SampledSource), read at now - SAMPLE_DELAY; bound, watched
- `e955ea94b` docs: timed modulation sources (SampledSource, read at now - SAMPLE_DELAY)
- `552fe32a7` zynlibs/zyntpi: the writer of jalv's timed automation (memfd area, rings)
- `934d60690` Modulation: LFOs are computed sources; random S&H fixed per cycle
- `1b5607991` jalv engine: timed automation area (--automation-fd), stdin as fallback
- `a418debdb` Modulation: timed values for engines with a ring (send_timed_values)
- `e632e7809` Qt UI: widgets without the controller column (SIDEBAR = False)
- `fb65fc981` qt-theme-development.md: the compare pair on Arch, sync_ui.sh --vm compare1-qt

## 2026-12-15: squashed: 447 commits into 15 chunks (the old commits are kept at tag orig/qt-2026-12-15 in the backup repository; the hashes in the older entries name the chunk each commit went into); rebased onto tomita 1c11b55a4: no conflicts; see rebase-onto-tomita-2026-12-15.md

- `b6090e25d` Qt UI: M0–M2, the backend process and the core screens
- `22c15effe` Qt UI: M3, launcher, pattern editor and the engine widgets
- `4a36a7f42` Qt UI: touch keypad, top bar status and the remaining CUIAs
- `7806ce116` Qt UI: themes, Tk's input dispatch and the tk theme
- `e213d39c4` Qt UI: QML hot reload and tk parity details
- `4b6c035f8` Qt UI: kit encoders and switches, tk as base theme, the V4 theme
- `d3442fed6` Qt UI: start-up and exit, theme switching, tk behaviour everywhere
- `0d9b976da` Qt UI: widget gaps, websocket API, driver support, Tk navigation
- `11c60a0f7` Qt UI: widget shim and help, upstream follow-ups, the EASE review
- `c2d06b6fa` Qt UI: developer tools, CUIA plan, preview on run_checkout.sh
- `636781f5b` Qt UI: modulation and the Grid layout of chain control
- `8d2d55015` Qt UI: Slate theme, screen scaling, layout modes and the daw bar
- `64a2e8c52` Qt UI: the daw layout's chain pane, control pane and view buttons
- `9a98306db` Qt UI: the arranger and the note view
- `b2a34928a` Qt UI: multitouch setting, single-touch ways, EASE name

## 2026-12-13: docs: Qt docs: strand names without numbers

- `b2a34928a` docs: Qt docs: strand names without numbers

## 2026-12-13: Multitouch setting (auto / on / off) and the single-touch ways, the Enterprise theme is EASE, Admin Touch Column

- `b2a34928a` Qt UI: Multitouch setting (auto / on / off), detected from the input devices
- `b2a34928a` Qt UI, theme playground: Multitouch switch (Theme.multitouch)
- `b2a34928a` Qt UI, Grid layout: fine widget knobs without a second finger
- `b2a34928a` Qt UI, pattern editor: zoom buttons on the bar without multitouch
- `b2a34928a` docs: touch settings (finger size and multitouch), the multitouch inventory
- `b2a34928a` tests: multitouch (the setting, detection, Admin, QML, the single-touch ways)
- `b2a34928a` Qt UI: the Enterprise theme is EASE
- `b2a34928a` Qt UI Admin: Touch Column (without LCARS)
- `b2a34928a` tests: widget shim: the fake system install first on the path (a real uniwidgets installed came first)
- `b2a34928a` Qt UI, Grid layout: no resting-press fine turn without multitouch

## 2026-12-13: placed from dev: modulation (bindings, scheduler, storage, the learn UX), the Grid layout of chain control (layout rules with their fixture tool and test, GridModel, GridPages, widget cells; the Lua Sources engine's files split off to 11), layout modes and the daw bar, screen scaling and its audit, mixer scrolling, the theme playground, the chain pane and the control pane, the view button, the Slate theme, uniwidgets, the arranger, MIDI-only chains' mute, the note view; moved here: the UI reimplementation and Qt CUIA plans (from 10-docs), the Qt tool commits of 09-devtools

- `b6090e25d` docs: plan for reimplementing the UI with Qt Quick or JUCE
- `b6090e25d` docs: ui-reimplementation-plan: Qt Quick with PySide6 decided, link to qt-port-plan.md
- `c2d06b6fa` docs: plan for the 52 CUIAs the Qt UI is missing
- `c2d06b6fa` tools: the developer tools in tools/ (qml_preview.py moved from nura/tools)
- `c2d06b6fa` tools: zynthianos-try-qt.sh, the Qt port on a ZynthianOS install and back
- `c2d06b6fa` zynthianos-try-qt.sh: stop without the zombie wait, no revert, websocket-server
- `c2d06b6fa` docs, zynthian_power_control: the Nura packaging is in nura-builds (Qt port plan, power control)
- `c2d06b6fa` desktop: preview_qt.sh on run_checkout.sh, CUIAs over the websocket
- `c2d06b6fa` Qt UI: the theme the launcher gave, not zynthian_envars.sh's again
- `636781f5b` zctrl: modulation base vs effective value; engines send get_send_value()
- `636781f5b` ModulationManager: sources, bindings and the modulation scheduler
- `636781f5b` state: modulation bindings in ZS3s and snapshots
- `636781f5b` tests: modulation bindings (controller, engines, scheduler, storage)
- `636781f5b` docs: modulation bindings (design, rates, storage, M4 hooks); upstream candidates
- `636781f5b` zyngine: electra_layout, the Electra layout rules from electra-one, with row packing
- `636781f5b` zyngui: ElectraModel, chain control as Electra-like pages (UI independent)
- `636781f5b` Qt UI: the "electra" layout of chain control (Electra-like pages, 6x6; 4x2 experimental)
- `636781f5b` zyngui: the learn UX of modulation as a UI-independent model
- `636781f5b` Qt UI: modulation learn UX in chain control (indicator, detail view, learn mode, lanes)
- `636781f5b` Qt UI: chain control works without its modulation view (test doubles); the source tracker survives a clock going back
- `636781f5b` docs: the learn UX of modulation (M5): three-touch path, detail view, learn mode, lanes; upstream candidates
- `636781f5b` electra model: widget cells with row spans, placed in the flow or as sections of their own
- `636781f5b` qt: Lua widget cells in the electra layout (ElectraWidget, Python fallback, touch, encoders)
- `636781f5b` qt electra: Electra sources in their own placement, colours and groups
- `636781f5b` Electra layout: a drag on a widget cell with knob callbacks as a virtual knob
- `636781f5b` Electra engine: groups from the page view (electra-one 6d0fe2e), live
- `636781f5b` Electra layout: the Electra's dim / highlight of the active set instead of the window frame
- `636781f5b` docs: the Electra source engine (design as built, tests, Nura build); upstream candidates
- `636781f5b` Anton: electra-one's rename (libanton, zynlibs/anton, AntonWidget, ZYNTHIAN_ANTON_*, engine code AT, anton-NN, presets/anton), zynthian_engine_anton, GridModel, docs anton-engine.md / qt-grid-layout.md
- `636781f5b` Qt UI: theme tokens for lists, the Grid layout's frame and chain titles
- `636781f5b` Qt UI: no binding loop in the keypad's F1-F4 labels (tk, classic)
- `636781f5b` Qt UI: classic's mixer fader handle 1.5x thicker (9 px)
- `636781f5b` Electra layout: control names not cut to the Electra's 14 characters
- `636781f5b` Qt UI: the Grid layout and the Anton widget renderer under their own names
- `8d2d55015` fonts: Open Sans (OFL 1.1)
- `8d2d55015` Qt UI: the Slate theme, modelled on the Electra One's screen
- `8d2d55015` Qt mixers: drags read in item coordinates (localDrag)
- `8d2d55015` Qt UI: screen scaling at run time (Admin, Ctrl +/-/0, UI_SCALE_* CUIAs)
- `8d2d55015` Qt UI: layout modes: the keypad frame as before, a touch DAW frame with an options sheet
- `8d2d55015` desktop: run_checkout.sh --layout, preview_qt.sh -l (the Qt layout mode)
- `8d2d55015` Qt UI daw bar: sized by the height before screen scaling; BACK's plate for back and close
- `8d2d55015` docs: qt-layout-modes: the bar's sizes with screen scaling
- `8d2d55015` Qt UI daw bar: panel switches lit by the panel shown only
- `8d2d55015` Qt UI daw bar: the background is the buttons' colour dimmed, not black
- `8d2d55015` Qt UI screen scaling: parts of the screen from the size before scaling
- `8d2d55015` Qt UI: screen scaling audit (ZYNTHIAN_QT_SCALE_AUDIT, tools/scale_audit.py)
- `8d2d55015` Qt UI tk mixer: the strips and pads scroll by whole ones, up to the last chain
- `8d2d55015` Qt UI slate mixer: the strips and pads scroll by whole ones, up to the last chain
- `8d2d55015` Qt UI tk, slate mixer: back to the strip offset when the ListView moves itself
- `8d2d55015` Qt UI tk launcher pads: the texts stay apart on low pads
- `8d2d55015` Qt UI mixers: drag freely, settle on whole strips; controller moves glide
- `8d2d55015` Qt UI mixers: the drag's feel in SnapParams; start distance, axis lock, matched snap
- `8d2d55015` Qt UI: a theme playground to tune the screens live (mixer / launcher first)
- `8d2d55015` Qt UI launcher: the clipboard as Tk's (COPY / PASTE, ALT F1-F3, the LEDs)
- `8d2d55015` Qt UI daw bar: the screens' own actions in the context area, MORE for the rest
- `8d2d55015` Qt UI daw bar: mixer, launcher and pattern editor actions
- `8d2d55015` docs: the daw layout's per-screen actions (inventory) and a plan / roadmap
- `8d2d55015` Qt UI daw: the launcher stays the launcher under a sheet
- `8d2d55015` Qt UI daw bar: actions that act while held, and a hint in the top bar
- `8d2d55015` Qt UI launcher: copy / paste pads by touch, the pad's sheet on a long press
- `8d2d55015` docs: copy and paste pads by touch, the pad's sheet; roadmap
- `64a2e8c52` Slate: no slot bar height (the Grid layout loses its chain and slot bars)
- `64a2e8c52` Grid layout: no chain and slot bars, the grid gets the height
- `64a2e8c52` Grid layout: the whole row of 6 is selected unless a V4 / V5 kit is set
- `64a2e8c52` tests: the launcher's pad flick as fast as on 84 px pads at least
- `64a2e8c52` Slate launcher: smaller square pads on the chain's column, progress on the playing pad
- `64a2e8c52` docs: daw roadmap: the chain options side pane, a touch target size
- `64a2e8c52` Qt UI theme playground: chain control with the side pane, reload on QML edits
- `64a2e8c52` Qt UI theming: the finger size, touch targets in physical mm (Theme.fingerPx)
- `64a2e8c52` Qt UI chain control: the chain pane in the daw layout (slim items, previous / next, chains list)
- `64a2e8c52` Qt UI layouts: screens shown in a host's control pane (daw: chain control's menus)
- `64a2e8c52` Qt UI chain control: the chain pane's hooks, menus in the control pane
- `64a2e8c52` Qt UI theme playground: chain control's menus in the control pane
- `64a2e8c52` Qt UI chain control: the chains list swaps back before the chain changes
- `64a2e8c52` tests: the chain pane, menus in the control pane, the finger size
- `64a2e8c52` Qt UI layouts: the lit panel under a control pane by its host's workflow
- `64a2e8c52` Qt UI theme playground: the control pane bound at load (v4's chain control has none)
- `64a2e8c52` tests: the layout stand-ins know ZynUI.presented; the pane test's chains have slots
- `64a2e8c52` docs: the chain pane, menus in the control pane, the finger size, the playground
- `64a2e8c52` Qt UI chain control: a long pane title shrinks a little before it is elided
- `64a2e8c52` Qt UI daw: a short tap on the top bar's title does nothing
- `64a2e8c52` Qt UI daw: a screen's view button (view_button) in BarActions; chain control's widget ⇄ controllers
- `64a2e8c52` Qt UI top bar: the view button in front of the title, in tk, slate and classic
- `64a2e8c52` Qt UI chain control: the widget shim leaves out its bars in the daw layout (hostViewSwitch)
- `64a2e8c52` Qt UI theme playground: the theme's top bar, a fake third-party widget with the view button
- `64a2e8c52` Qt UI theme playground: the fake shim view constant as the real one, the widget under its bar
- `64a2e8c52` tests: the top bar's view button (BarActions, chain control, QML per theme), the shim's bars in daw / keypad
- `64a2e8c52` docs: the top bar's view button (daw layout), the playground's fake widget
- `64a2e8c52` docs: the finger size in the top bar's view button
- `64a2e8c52` Qt UI daw bar: the options button is labelled OPT, as the kit key
- `64a2e8c52` Qt UI daw bar: ← without a history is a grey, inactive plate, not left out
- `64a2e8c52` Qt UI layouts: several view buttons in the top bar
- `64a2e8c52` Qt UI chain control: the chain pane as a non-modal toggle in the daw layout
- `64a2e8c52` Qt UI theme playground: the chain pane's toggle (ccPane), select mode off by default
- `64a2e8c52` tests: the chain pane's toggle
- `64a2e8c52` tests: the chain pane's QML script exits without teardown (as the view button's)
- `64a2e8c52` docs: the chain pane as a non-modal toggle, several view buttons
- `64a2e8c52` docs: the daw bar's options button is OPT (dev's label)
- `64a2e8c52` Qt UI chain control: pane items readable on the theme's dark blocks (enterprise)
- `64a2e8c52` Qt UI chain pane: ◀ ▶ next to each other on the right, the chains swap first
- `64a2e8c52` Qt UI Grid layout: the row numbers right of the cells
- `64a2e8c52` Qt UI Grid layout: no widget over the active row (Theme.gridPagesWidgetOverlay, off)
- `64a2e8c52` Qt UI chain control: the page's widget in the lower half of the chain pane (Grid layout)
- `64a2e8c52` Qt UI theme playground: a Qt widget on the page (ccQtWidget: a fake filter)
- `64a2e8c52` tests: the page's widget in the chain pane, no row overlay in the Grid layout
- `64a2e8c52` docs: Grid widgets in the chain pane, the row overlay off
- `64a2e8c52` Qt UI daw: a gap above the bottom bar (Theme.barTopGap, Slate's gap between bar buttons)
- `64a2e8c52` Qt widget shim: load uniwidgets.hook (the library's new name), zynwidgets.hook as a fallback
- `64a2e8c52` Qt UI layouts: processor options and the pane screens' submenus in the control pane
- `64a2e8c52` Qt UI chain control: a processor's long press in the chain pane opens its options in the control pane
- `64a2e8c52` Qt UI theme playground: a processor's long press, its options in the control pane
- `64a2e8c52` Qt UI layouts: the pane root through a plain method (control_pane_root)
- `64a2e8c52` tests: processor options and their submenus in the control pane, the long press
- `64a2e8c52` docs: a processor's options and the submenus in the control pane, the long press
- `64a2e8c52` Qt widget shim: load only uniwidgets.hook, also from a system install
- `9a98306db` Qt UI arranger: a zynseq sequence laid out in time, read and play
- `9a98306db` Qt UI arranger: reached by STEP and from a pad's sheet
- `9a98306db` Qt UI theme playground: the arranger
- `9a98306db` Qt UI arranger: dark group colours' notes tinted white
- `9a98306db` docs: the arranger and the MIDI file import
- `9a98306db` Qt UI arranger: follows zynseq's model changes, the keypad LEDs
- `9a98306db` tests: SCREEN_ARRANGER is a CUIA of the Qt UI only
- `9a98306db` docs: the tempo change fix's commit
- `9a98306db` Qt UI mixer: mute (and solo) on the strips of MIDI-only chains
- `9a98306db` Qt UI arranger: track names, the chains' mute / solo / record arm, stop to the start
- `9a98306db` docs: the arranger's M S R and stop, song information, MIDI-only chains' mute, hands as MIDI chains (evaluated)
- `9a98306db` docs: per-hand mute by MIDI chains per hand (decided)
- `9a98306db` Qt UI note view: a sequence's notes falling onto a piano keyboard
- `9a98306db` Qt UI theme playground: the note view, frame times
- `9a98306db` docs: the note view
- `9a98306db` Qt UI note view: its keyboard plays, note marks, tempo factor and hold
- `9a98306db` Qt UI note view: extra bar actions for views built on it
- `9a98306db` docs: note view hooks, zynseq hold / loop / tempo factor upstream candidate

## 2026-12-05: Qt MIDI input devices: SysEx to chains (upstream 6f42cb24)

- `11c60a0f7` Qt MIDI input devices: the "SysEx to chains" option (upstream 6f42cb24)

## 2026-12-03: the enterprise/LCARS review (Antonio font, theme tokens, touch column, launcher pads), Qt follow-ups of upstream (#1819 control options, bff98251 MIDI learn, 54c1acd3 and 1132870f audio levels, #1864 mixer labels), full screen at the screen's size

- `11c60a0f7` fonts: Antonio (Vernon Adams, SIL OFL 1.1), the variable TTF with its licence
- `11c60a0f7` Qt UI: animations and LCARS touch column settings, learn mode, grid page numbers and groups
- `11c60a0f7` Qt themes: tokens for the enterprise review, defaults keep every theme as it was
- `11c60a0f7` enterprise: LCARS review: colour by group and state, Antonio, frame by mode, values apart
- `11c60a0f7` Qt grid: page groups only in sections with voices (a key spanning pages)
- `11c60a0f7` enterprise: touch column keys in full colour, the current one lighter with a stripe
- `11c60a0f7` Launcher pads in the theme's colours (classic's pad), enterprise mapping; NO neutral
- `11c60a0f7` docs: qt-theming: the enterprise review's tokens, the frame, animations and touch column settings
- `11c60a0f7` enterprise: the arm's first segment pulses with the frame in MIDI learn
- `11c60a0f7` Qt launcher: taller pads, inside the strip's frame; the clip progress clear of the frame
- `11c60a0f7` Qt launcher: idle pads dimmed, playing ones lit; a group palette per theme
- `11c60a0f7` qt: control options with zynthian_gui_control's info texts and help pages (upstream #1819)
- `11c60a0f7` qt: MIDI learn and unlearn of controllers without processor (upstream bff98251)
- `11c60a0f7` qt: audio levels of a soundcard input start on their first page (upstream 54c1acd3)
- `11c60a0f7` qt: admin: Audio Levels when no switch shows them (upstream 1132870f)
- `11c60a0f7` qt: mixer strip labels as Tk's since upstream #1864 (title, bank/preset or preset)
- `11c60a0f7` Qt UI: full screen at the screen's size (X without a window manager)

## 2026-11-29: rebase onto tomita 93399851: the Qt power save tick sends upstream's "power_save" websocket feedback

- `11c60a0f7` qt: "power_save" websocket feedback from the power save tick (upstream 533cbae3)

## 2026-11-29: Qt chain control: no input to the page list and grid under a third-party widget overlay

- `11c60a0f7` Qt: chain control: no input to the page list and grid under a third-party widget overlay

## 2026-11-29: Upstream e5403431 follow-ups: MIDI learn of processors without a chain (8a24339c), zynthian_help's copyright notice (a952f875)

- `11c60a0f7` qt: MIDI learn: processors without a chain learn global bindings (upstream 8a24339c)
- `11c60a0f7` zynthian_help: the copyright notice of zynthian_gui / zynthian_gui_help

## 2026-11-29: the Qt UI on ZynthianOS: the venv's python3 (env shebang), ZYNTHIAN_QT_WINDOW_SIZE (the zynthian.sh part in 03)

- `11c60a0f7` Qt UI on ZynthianOS: the venv's python3, ZYNTHIAN_QT_WINDOW_SIZE

## 2026-11-28: rebased onto tomita 046817e4: no conflicts; the main-loop lock (046817e4) needs no Qt mapping (Qt's cross-thread calls never wait for the GUI thread), the busy overlay is polled in the GUI thread (7e650774), no stale widget binding after a reload (6435cee7, test); see rebase-onto-tomita-2026-11-28.md

## 2026-11-28: tests: the Qt chain control's widget follows a reloaded processor (upstream 6435cee7: no Qt bug)

- `11c60a0f7` tests: the Qt chain control's widget follows a reloaded processor (upstream 6435cee7)

## 2026-11-28: Qt: third-party (Tk) widgets through an external widget shim (zynwidgets.hook, manual QML ports, theme); the widget's help page first and upstream #1779's candidate pages

- `11c60a0f7` Qt help: the help page a processor's widget declares (zyngui:help, custom_gui_help_fpath) first, as Tk
- `11c60a0f7` Qt: hook for third-party (Tk) widgets through an external widget shim
- `11c60a0f7` Qt help: open the widget's help page by its absolute path (find_file takes a leading / as the help directory)
- `11c60a0f7` Qt widget shim: pass the theme to the shim's area (its manual QML ports of third-party widgets use the theme tokens)
- `11c60a0f7` Qt widget shim: also show a manual QML port for a plugin without a zynthian widget
- `11c60a0f7` Qt widget shim: load zynwidgets.hook (the shim's new name), the older zynthian_widgets_qt.qt.hook as a fallback
- `11c60a0f7` Qt help: the candidate pages of upstream #1779 (own page first for the views sharing chain control, the processor's page with underscores, bank: preset.html)

## 2026-11-28: Qt: ZS3_DELETE, change_zs3_id, the ZS3 screen follows SS_ZS3_LIST (strand 01's zs3 commit)

- `0d9b976da` qt: ZS3_DELETE CUIA, change_zs3_id, the ZS3 screen follows SS_ZS3_LIST

## 2026-11-27: rebased onto tomita 26c42c46: the Qt UI follows upstream's two-channel audio to MIDI converter (outputs as devices, SCREEN_AUDIO2MIDI with the channel) and #1687 (a switch pressed in power save only wakes); see rebase-onto-tomita-2026-11-27b.md

- `0d9b976da` Qt UI: the audio to MIDI converter's two outputs as MIDI devices, as upstream's Tk UI
- `0d9b976da` Qt UI: a switch pressed in power save only wakes the UI (short press ignored), as upstream #1687

## 2026-11-27: rebased onto tomita 5b0b6966: no conflicts; upstream's audio to MIDI converter added (SCREEN_AUDIO2MIDI, the devices list), see rebase-onto-tomita-2026-11-27.md

## 2026-11-27: Qt UI: SCREEN_AUDIO2MIDI and the audio to MIDI converter in the MIDI devices list, as the Tk UI

- `0d9b976da` Qt UI: SCREEN_AUDIO2MIDI and the audio to MIDI converter in the MIDI devices list, as the Tk UI

## 2026-11-26: Bank / preset sub-folders: BACK leaves as Tk, ◀ and BANK_PRESET go up one folder; BANK_PRESET keeps the audio player

- `0d9b976da` Qt bank / preset sub-folders as Tk: BACK leaves the list, BANK_PRESET and ARROW_LEFT go up a folder

## 2026-11-26: V5 keys: Tk's current-screen rule (short CTRL to the banks); arrows in lists as a navigation-only experiment; BACK one sub-folder up

- `0d9b976da` Qt: a custom switch's short press on its screen runs the bold action, as Tk (V5 CTRL -> banks)
- `0d9b976da` Qt lists: ARROW_LEFT goes back a level, ARROW_RIGHT enters the entry (a deviation from Tk)
- `0d9b976da` docs: qt-navigation: the custom switch rule (V5 CTRL), arrows left / right in Qt lists
- `0d9b976da` Qt bank / preset lists: BACK goes up one sub-folder, as Tk's browse_back
- `0d9b976da` Qt lists: ARROW_RIGHT only enters a level, never acts (navigation only, as Tk otherwise)
- `0d9b976da` docs: qt-navigation: the arrows as a navigation-only experiment, what ARROW_RIGHT enters

## 2026-11-26: BACK: the flat preset list's switch 1 opens the banks; docs/qt-navigation.md (Tk's BACK rules)

- `0d9b976da` Qt: BACK (switch 1) in the flat preset list opens the bank list, as Tk
- `0d9b976da` docs: qt-navigation: Tk's screen history and BACK rules, and the Qt UI's mapping

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts; see rebase-onto-tomita-2026-11-26.md

## 2026-11-26: upstream's new CUIAs VNC_START, VNC_STOP, SET_PATTERN_JSON in the Qt UI

- `0d9b976da` Qt UI: VNC_START, VNC_STOP and SET_PATTERN_JSON, as the Tk UI

## 2026-11-26: chain control's grid layouts, the shared selection and the CHAIN section; Admin > Controller Settings; PATTERN_EDITOR_WINDOW; theme Default; processor Reload

- `0d9b976da` Qt UI chain control: grid layouts grid4x6 / grid8x6 (ZYNTHIAN_QT_CONTROL_LAYOUT)
- `0d9b976da` Qt UI chain control: the shared selection (page, selected cell, window), the page list from the grid model
- `0d9b976da` Qt UI chain control: the audio player without a file selectable (also from a driver); a failing page widget keeps the selection
- `0d9b976da` Qt UI chain control: a driver's press on a processor without pages opens its banks / presets
- `0d9b976da` Qt chain control: the chain controllers' pages as one CHAIN section
- `0d9b976da` Qt: Admin > Controller Settings: drivers, categories, settings
- `0d9b976da` Qt pattern editor: show a controller's step window (PATTERN_EDITOR_WINDOW)
- `0d9b976da` Qt: the options list is no screen of the history (a controller setting chosen returned to the pattern editor)
- `0d9b976da` Qt theme: "Default" just removes the user's line
- `0d9b976da` Qt processor options: "Reload <processor>"

## 2026-11-24: Qt UI: Organelle keys on the keypad and V4 kits, menu highlight as in Tk; SysEx identity note in the device options; pattern editor playhead line and libseq sequence selection

- `0d9b976da` qt pattern editor: select the edited sequence in libseq
- `0d9b976da` qt pattern editor: a smoothly moving playhead line with a gradient tail
- `0d9b976da` qt: Organelle keys on the touch keypad and V4 kits, as on V5
- `0d9b976da` qt: Organelle menu highlight under the selected line, as in Tk
- `0d9b976da` qt: device options show the SysEx identity note for matching drivers
- `0d9b976da` docs: Organelle keys per layout (keypad, V5, V4) in the widget reference

## 2026-11-21: Qt UI: file selector for path controllers (samplv1 sample, models), control mode signal, CUIA thread guards, BACK after adding a chain as in Tk

- `0d9b976da` qt: CUIA thread guards for ZYNSWITCH and malformed events; websocket check = the thread's parsers
- `0d9b976da` qt: file selector for path controllers (SS_GUI_SHOW_FILE_SELECTOR)
- `0d9b976da` qt: SS_GUI_CONTROL_MODE ends chain control's select mode (SooperLooper loop selection)
- `0d9b976da` qt: BACK after adding a chain goes to the mixer, after adding a processor to the screen before chain control

## 2026-11-20: Qt UI: websocket API on 8370 with Tk's screen_state (upstream's zynthian-operator skill works)

- `0d9b976da` qt: the websocket API of the Tk UI (port 8370), with Tk's screen_state

## 2026-11-20: Qt UI: ZYNPOT run directly, bad CUIA parameters, encoders over dialogs

- `0d9b976da` zynqt: ZYNPOT run directly, bad parameters, encoders over dialogs

## 2026-11-20: Qt UI: UI calls from any thread, screen signal and Tk screen stand-ins for controller drivers

- `0d9b976da` zynqt: UI entry points run in the GUI thread when called from others
- `0d9b976da` zynqt: show SS_GUI_SHOW_MESSAGE messages in the info box
- `0d9b976da` zynqt: announce screens with SS_GUI_SHOW_SCREEN under Tk names, accept Tk names
- `0d9b976da` zynqt: stand-ins for the Tk screens controller drivers use

## 2026-11-20: the strand when the changelog started

232 commits on strand 06, written 2026-11-05 to 2026-11-19.

- **Backend and screens (milestones M0 to M3):** the backend in a Qt process, mixer, selectors,
  main menu, chain control, snapshots, options, routing, admin, tempo, ZS3, players and recorder,
  chain manager, launcher, pattern editor (notes, CC, chords, block edit, per-note settings,
  undo, files) (`b6090e25d`, `b6090e25d`, `b6090e25d`, `b6090e25d`, `b6090e25d`, `b6090e25d`,
  `22c15effe`, `22c15effe`, `22c15effe`, `22c15effe`).
- **Engine widgets:** waveform, envelope and filter, plugin widgets, tempo and radio, EuclidSeq,
  Organelle, SooperLooper, drawbar, Clippy, MIDI learn, X-Y touchpad; widget gaps closed
  (`22c15effe`, `22c15effe`, `22c15effe`, `22c15effe`, `22c15effe`, `0d9b976da`, `0d9b976da`).
  Docs: [zynthian-widgets.md](../zynthian-widgets.md).
- **All 126 CUIAs**, computer keyboard bindings, transport and F keys (`4a36a7f42`, `4a36a7f42`,
  `4a36a7f42`, `4a36a7f42`). Docs: [qt-cuia-plan.md](../qt-cuia-plan.md).
- **Themes:** galactica, enterprise, classic; tk (Tk's look) as the base theme with the others as
  overrides, behaviour as tk's in every theme, v4 for the V4 kits (480x320), chosen and switched
  in Admin > Theme at run time (`7806ce116`, `7806ce116`, `7806ce116`, `4b6c035f8`, `d3442fed6`,
  `4b6c035f8`, `d3442fed6`). Docs: [qt-theming.md](../qt-theming.md),
  [qt-theme-v4.md](../qt-theme-v4.md).
- **Parity with Tk:** Tk's input dispatch for knobs, switches, BACK and MENU, Tk's titles, info
  texts, selector counters, keypad LEDs, screen history, top bar status and meters (`7806ce116`,
  `7806ce116`, `e213d39c4`, `d3442fed6`, `4a36a7f42`).
- **Touch keypad:** docked or off (the overlay is gone), F1 to F4 show their function
  (`4a36a7f42`, `d3442fed6`, `d3442fed6`).
- **Zynthian kits:** the encoders and switches with Tk's acceleration, rotation in QML for eglfs
  (`4b6c035f8`, `4b6c035f8`, `4b6c035f8`). Docs: [qt-hardware-input.md](../qt-hardware-input.md).
- **Development:** QML hot reload through qmlpreview (`e213d39c4`, `d3442fed6`). Docs:
  [qt-theme-development.md](../qt-theme-development.md).
- **Start-up:** the boot splash until the first frame, Deferred loaders, LV2 preload when idle,
  ZYNTHIAN_QT_TIMING (`d3442fed6`, `d3442fed6`, `d3442fed6`, `d3442fed6`).
- **Upstream followed:** the MIDI binding rework, DPM meter positions, the gxgraphiceq rename,
  Tk's ZS3 and pattern editor cursor fixes (`4b6c035f8`, `4b6c035f8`, `d3442fed6`, `0d9b976da`).

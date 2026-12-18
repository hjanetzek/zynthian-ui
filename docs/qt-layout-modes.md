# Layout modes of the Qt Quick UI

The layout mode is the frame around the screens: what is drawn beside the screens (bars, the
touch keypad) and how some screens are presented (full size, or as a sheet over another screen).
It is a dimension of its own, beside the theme: themes style the building blocks, the layout
decides what is where. Design and the later modes (daw-split, phone, portrait, inspector):
zynthian-stuff `results/2026-12-06-layout-modes.md`. Implemented so far: **keypad** (the default,
as before) and **daw** in landscape, with the generic options list as a side sheet and the
screens' own actions in the bar (docs/qt-daw-actions.md). The plan: [Plan / roadmap](#plan--roadmap).

## Choosing the mode

| mode | for | frame |
|---|---|---|
| `keypad` (default) | kits (V4/V5/Z2 hardware), desktop windows, the docked V5 touch keypad | the top bar; the docked keypad (Admin > Docked Touch Keypad, `ZYNTHIAN_QT_KEYPAD`) or nothing; the enterprise elbow |
| `daw` | tablets and touchscreen laptops without a kit (the Duet) | the top bar; one bar along the bottom (below); options lists as side sheets |

- `ZYNTHIAN_QT_LAYOUT=keypad|daw` in the environment zynthian starts with: the session's
  (`/etc/default/zynthian`), the shell's, or `zynthian_envars.sh`, where **Admin > Layout**
  saves the user's choice (applied at once, without a restart or a new QML engine). The launcher
  sources `zynthian_envars.sh` after the session's environment, so a saved choice wins over the
  session's, as for every configuration variable; `desktop/run_checkout.sh --layout NAME` (and
  `desktop/preview_qt.sh -l NAME`) win over both, as `--theme` does.
- Unset, unknown values and the planned modes (`daw-split`, `phone`, `auto`) give `keypad`
  (logged). Automatic detection (touch device, physical size, kit wiring) is later work.
- Python: `zynqt/layout.py` (modes, selection, the panel table, the sheet rule); `ZynUI.layoutMode`,
  `setLayoutMode`, `layoutSheets`, `baseScreen`/`baseList`/`sheetShown`, `canGoBack`,
  `layoutPanel`, `panelSwitch`, `dismissSheet`.

## The frame (Main.qml)

`Main.qml` keeps everything that is the same in every layout: the screens (`StackLayout`, one view
per selector screen), their dialogs (info, confirm, keyboard, help, value editor, busy), the sheet
and power save. The frame comes from a `Loader` by `zyn.layoutMode`: `LayoutKeypad.qml` (today's
top bar, docked keypad and elbow, moved over unchanged) or `LayoutDaw.qml`. A frame gets the
window as `shell` (its state: `keypadDocked`, `elbowShown`, `frameColor`, `screenTitle()`, the
screens item, the layer above the dialogs) and gives back the screens' insets `screensLeft`,
`screensTop`, `screensRight`, `screensBottom`. The frame is drawn below the screens; what must be
above them and their dialogs (the docked keypad) goes into `shell.topLayerItem`. In the keypad
layout the result is pixel-identical to the UI before the split.

`Theme.layoutMode` tells themes the mode (Main.qml binds it).

## The daw layout

```
+----------------------------------------------------------------------------------------+
| [v] title (Tk's: snapshot / select path / list title)          tempo, status, heart    |  TopBar
+----------------------------------------------------------------------------------------+
|                                                                                        |
|                               the screen (full width)                                 |
|                                                                                        |
+----------------------------------------------------------------------------------------+
| ≡ MIX PADS CHAIN STEP |  (context)  |      | ■ ● ▶ | TEMPO | ALT OPT ZS3 ⓘ |      bar
+----------------------------------------------------------------------------------------+
```

| button | tap | long press | lit |
|---|---|---|---|
| ← (the top bar's first button since 2026-12-18, TopBarViewButton: room in the bar; to go from the daw layout later) | `BACK S` (the keypad's BACK key); grey and inactive without a history | `BACK B` (root) | – |
| MIX | the mixer; lit: nothing (MIX, PADS, CHAIN are exclusive) | = tap | the mixer |
| PADS | the launcher; lit: nothing | = tap | the launcher |
| CHAIN | chain control; lit: nothing (the presets: the chain pane's long press, the control pane's breadcrumbs) | = tap | chain control, presets, the special processors' screens |
| STEP | the pattern editor (`SCREEN_PATTERN_EDITOR`) | = tap | the pattern editor |
| ZS3 | the ZS3 list; there the snapshots (the V5's ZS3 key; label SNAP) | = tap | ZS3, snapshots |
| (context) | the screen's own actions (docs/qt-daw-actions.md: mixer, launcher, pattern editor), the bar's buttons left out, MORE | per action | per action |
| OPT | a toggle of the screen's options (docs/qt-daw-actions.md "OPT"; never the main menu) | = tap | the options shown |
| ALT | `TOGGLE_ALT_MODE` | = tap | ALT on |
| TEMPO (bpm) | `TEMPO` (the METRO key) | = tap | – |
| ● ■ ▶ | `TOGGLE_RECORD`, `STOP`, `TOGGLE_PLAY` (the screens' own handling first, as the keys) | ■: `ALL_NOTES_OFF` | the keys' LEDs (recording, playing) |
| ≡ | `MAIN_MENU` | = tap | – |
| ⓘ | `HELP` | = tap | – |

- The panel switches (`zyn.panelSwitch(name)`, `layout.PANEL_SWITCHES`): MIX, PADS and CHAIN
  are exclusive (2026-12-18, `layout.EXCLUSIVE_PANELS`): each its screen, a tap on the lit one
  does nothing (no mixer / launcher toggle, no CTRL cycle to the presets and banks: the chain
  pane's long press and the control pane's breadcrumbs go there). ZS3 and STEP apply Tk's custom
  switch rule (`keypad_leds.current_screen_switch`): a short press on the shown screen's key runs
  its bold action, as the keypad's keys. The ALSA mixer is in the main menu (and the mixer's
  ALSA action).
- The other buttons send CUIAs (not emulated switches), the same the V5 profile gives the keys
  (`zyn.barPress`, `layout.BAR_CUIAS`).
- The lit panel: `zyn.layoutPanel` (the screen, or its workflow as the keypad LEDs know it; under
  a sheet the screen below).
- Sizes: `Theme.barHeight` (the screen height before screen scaling / 12, 44..72 logical px, so
  screen scaling makes the touch targets larger, as Tk's auto font size), buttons at most
  `barButtonWidth`; a narrow window (or screen scaling, Ctrl +/-) shrinks them down to
  `barButtonMinWidth`, then leaves out buttons by priority: ALT first, then TEMPO and ⓘ, then ●,
  then PADS, then STEP, ZS3, ■, ▶; MIX, CHAIN, OPT and ≡ stay. The groups (2026-12-18): ≡ and the
  panels, the context, the transport, TEMPO, ALT / OPT / ZS3 / ⓘ, with a gap between them
  (`groupGap`, a fixed part of the bar's height; the free width after the context). The context area's four slots are
  buttons with priorities in between (one always stays); buttons left out go into the context
  area or under its MORE button (docs/qt-daw-actions.md). On the Duet (1280x800 logical): all 13
  and four slots at 100 %; at 150 % ALT, TEMPO and ⓘ move into the context area; at 200 %
  (640x400) ● too, with one slot (MORE). Without a history ← is a grey, inactive plate (its slot stays), so the panels
  don't move.
- ← and the sheet's ✕ use the BACK key's plate and LED colour (red in tk), ≡ and ⓘ the OPT and
  ALT/HELP keys' plates.
- The top bar is the keypad layout's `TopBar` (all themes' overrides work unchanged); its status
  tap (docking the keypad) does nothing here, nor does a short tap on the title.
- **[v]: the view button** ("The view button" below): at the left, in front of the title, when
  the shown screen declares one.

## The view button

In the daw layout the top bar starts with ← (BACK, long press the root; grey without a history:
moved here from the bottom bar, 2026-12-18), then the screen's view buttons.

A screen can declare buttons at the left of the top bar, in front of the title, that switch
what it shows (`view_button()` on the screen object: a dict or a list of them, polled by
`zynqt/bar_actions.py` with the context actions: `zyn.barActions.viewButtons` (`viewButton` the
first), `triggerView(id)`; the same keys as an action: id, label or glyph, title, tap as a CUIA
or a callable, lit, active). None: no button and no width, the title starts at the left as
before. While a menu is in chain control's control pane the buttons stay chain control's (its top
bar is the one drawn). `TopBarViewButton.qml` draws them in a row for every theme's TopBar
(tk, slate, classic and the themes that inherit it, enterprise above its segments): the bar's
button plate (`BarButton`) with the glyph of what a tap switches to, the finger size wide
(`Theme.fingerPx`, at least `fingerMinPx`) and as high as the title area allows. A theme can
override it with `+<theme>/TopBarViewButton.qml`.

- **Chain control, the chain pane's toggle** (first, columns glyph, lit while the pane shows):
  shows / hides the chain pane ("The chain pane" below); on every chain's chain control, not on
  the special processors' screens (tempo, audio levels, ...).
- **Chain control, the widget switch** (`ChainControl.view_button`): a page whose processor has a third-party widget
  on the widget shim (zyngui:widget bundles, user widgets, manual QML ports and declarations:
  `widgetType` "tk") gets the **widget ⇄ controllers** switch: sliders while the widget shows
  (a tap: the controllers), a chart while the controllers show (a tap: the widget). The tap is
  the shim's `TkWidgetView.toggleCollapsed`, which its bars called (the kits have no key or CUIA
  for it, nor does Tk: there the widgets call `hide_widgets`; a declaration's native node / Z
  still collapses the widget the same way). None while select mode hides the widget, and none for
  the Qt UI's own widget views (envelope, filter, waveform, drawbars, plugin views ...): they
  have no collapsed state to switch. In the v5 layout they show below the page list (envelope,
  filter, waveform, drawbars: half the height) or instead of it (plugin views, ...); in the Grid
  layouts in the chain pane's lower half (daw, pane shown), the envelope in its own cells; in the
  grid4x6 / 8x6 layouts over the cells for a moment after a change.
- **The old strips are gone in the daw layout**: the shim's bar above the widget ("eDrumSynth
  ▾") and the one at the bottom while collapsed ("▴ eDrumSynth"). `ChainControlScreen` tells the
  shim's area `hostViewSwitch: true` (uniwidgets' `TkWidgetArea.qml` leaves them out then; older
  uniwidgets draw them anyway, an older zynthian-ui without the property keeps them); their
  height goes to the widget, and the controllers' grid is no longer covered at the bottom.
- **Keypad layout: no button, the strips stay** (decision 2026-12-09). It is the Tk-parity
  reference, BarActions gives no actions there (as for the context area), and the strips are its
  only touch way to the switch; the kits' keys reach the widget's own functions as before.
- Later: other screens' views (the pattern editor's, the mixer's / launcher's, a processor's
  native plugin UI) can use the same slot.

## Sheets

In the daw layout the generic options list (`option`, the screen `ZynUI.show_options` shows: the
pattern editor's menu, snapshot and preset options, Admin's pickers, controller options, ...) is
drawn as a side sheet (`Sheet.qml`) over the screen that opened it; nothing else is a sheet yet
(chain control's menus go into its control pane: "The chain pane").

- **Only the presentation changes.** `option` stays the current screen; the history, `ui.back()`,
  the websocket's `screen_state`, `SS_GUI_SHOW_SCREEN` for the drivers, OSC, keyboard Escape, the
  kits' switches and Tk's BACK rules see exactly what the keypad layout sees.
- **The screen under it** is `zyn.baseScreen`: `option` is a NO_HISTORY screen, so it is the last
  history entry (its opener). `Main.qml`'s `StackLayout` shows `baseScreen` instead of the current
  screen; the options list's own view (the one kept per selector screen) moves into the sheet.
  The screen below keeps drawing (meters, playhead) but takes no input while the sheet is open.
- **Closing it**: a tap on the scrim, the close button (✕) in the sheet's header, or a swipe
  towards the right edge (30 % of its width, or a fling). Each emits `dismissed()`, which
  `Main.qml` turns into `zyn.dismissSheet()` = `BACK S`, the keypad BACK key's CUIA: the screen's
  own `cuia_back` first, then `ui.back()`. Choosing an entry closes it as always.
- The sheet is `Theme.sheetWidth` wide (40 % of the width, at least 360 px), the selector without
  its info pane (`SelectorScreen.compact`). In the keypad layout the options list is full size,
  as before.
- Qt note: an item that accepts a press (a `MouseArea`) does not keep it from the pointer
  handlers of items below (they still get it for passive grabs), so a modal surface has to disable
  what is below it, as the screens are under the sheet (`enabled: !sheetShown`).

## The chain pane

In the daw layout chain control's left column is the **chain pane** (`ChainSidePane.qml`), no
longer Tk's side chain (the keypad layout keeps that, `ChainNode.qml`, unchanged).

**A non-modal toggle** (2026-12-09, user feedback on the Duet: the pane came with select mode,
which hid the widget, changed the top bar and took the view button away). The pane is shown or
hidden by the top bar's first view button (columns glyph, lit while shown:
`ChainControl.chainPaneShown`, `toggleChainPane`), independent of select mode, and remembered:
`ZYNTHIAN_QT_CHAIN_PANE` on / off in `zynthian_envars.sh`, default on. While it shows, the
controllers or the Grid, the widget and its switch stay usable beside it and the top bar stays
chain control's. Why the top bar and not the bar's context area: the button sits at the top left,
right above the pane it toggles (the usual place of a sidebar toggle), beside the other "what
the screen shows" switch; the context area is for the screen's actions and drops buttons into MORE
when the bar is narrow. Select mode stays for SELECT, the arrows and the knobs (the CUIAs as
before; it still dims the controllers and may hide a widget, the kits' way); in the daw layout
the bar's OPT (MENU) on chain control opens the processor's options at once instead of select mode
(the keypad layout: unchanged, MENU enters select mode).

```
+------------------+------------------------------------------------------------+
| CHAIN OPTIONS    |                                                            |
| MIDI INPUT CH#10 |   the control pane: the page list and controllers, the     |
| EDRUMSYNTH  <sel>|   Grid layout, ... or a menu (Chain Options, MIDI Input,   |
| MIXER            |   Audio Output) with ←, breadcrumbs and a close (✖) button   |
| AUDIO OUTPUT     |                                                            |
|                  |                                                            |
| [ < ] [ ≡ ] [ > ]|                                                            |
+------------------+------------------------------------------------------------+
```

- **Items**: the chain's nodes as chain control has them (`cc.chainNodes`: Chain Options, MIDI
  Input, the chain controllers, the processors, MIDI / Audio Output), slim rows of at least the
  finger size (`Theme.fingerPx`, docs/qt-theming.md "Finger size") with the title and a smaller
  subtitle (the MIDI channel, the chain's name). Taps as before: a processor's pages (again: its
  options), long press (0.5 s, the launcher pads' hold ring fills up meanwhile): its presets in
  the control pane, opened from its options (2026-12-18; the breadcrumbs Options > Bank > Preset;
  before: its options, which a tap shows; the keypad layout's side chain keeps Tk's long press,
  move); the other nodes open their menus.
- **The buttons** at the bottom (the finger size high, the theme's bar buttons on the ◀ / ▼ / ▶
  keys' plates): the previous and the next chain (`cc.chainStep`, as ◀ ▶ in control mode;
  dimmed at the ends) and **≡**, which swaps the items for the **list of the chains**
  (`cc.chains`, zynthian's order with their channels; lit while shown). A tap on a chain makes
  it current (`cc.selectChain`) and swaps back: the list is a way to the chain, its items are
  what one works with; ≡ again swaps back without a change.
- The Grid layout follows: the chain changes in the chain manager, chain control rebuilds
  (`_active_chain_changed`), so the Grid's groups and slots follow, as for `tapGroup`. The pane
  is the Grid layout's only touch way to the chain and its processor (it has no chain or slot
  bar).
- Width: a fifth of the screen within 3.2 and 5 finger sizes.
- **The page's widget** (Grid layouts): a page with a Qt widget (filter, drawbars, plugin views,
  ...; not the envelope, which has its cells in the Grid, nor a third-party widget with its own
  area and switch) shows it in the pane's lower half, the items or chains above it (scrolling),
  the buttons below; its own touch works (the filter's drag) as in the v5 layout. The Grid
  layout's overlay over the active row is off (docs/qt-grid-layout.md "Widgets"). With the pane
  hidden there is no widget.
- The pane hidden: the control subscreen takes the whole width; a menu opened by a CUIA (chain
  options) still shows in the control pane, over the whole width.
- Why not in the keypad layout: the kits and the docked keypad switch chains with ◀ ▶ (and the
  mixer), the keypad layout is the Tk-parity reference, and on the 800x480 kits a row of buttons
  would take a fifth of the column. A keypad-layout window without a kit (a desktop) has the
  keyboard's arrows. (Open: a touch-only keypad window could get the pane too.)

**Menus in the control pane.** Chain Options, a processor's options (its long press, or a tap on
the selected one), MIDI Input / Output and Audio Input / Output (`layout.PANE_SCREENS`) opened
from chain control show in its control pane, right of the chain pane, instead of full screen;
the chain pane stays, with the menu's node selected (the processor for its options;
`ZynUI.paneRoot`: the pane screen the stack started with).

**Their submenus** (`layout.PANE_SUBSCREENS`): what a pane screen opens stays in the pane when it
is a list of this kind: a processor's Presets (banks, presets), a Lua Sources processor's Outputs
(`anton_ports`), and the generic options list (`option`: a bank's or preset's options, Export
chain's folders, ...), which is a sheet elsewhere. Opened from chain control itself (the CHAIN
button's presets) they are full size as before. Dialogs stay dialogs (confirm Remove / Clean
MIDI-learn, the rename keyboard, Info in the help viewer); full screens that aren't lists stay
full size (Replace / Insert: the engines and what follows, as a new chain's flow).

- **Only the presentation changes**, as for the sheets: they are history screens as before
  (`chain_control` is the last history entry), so the current screen, the history, BACK, the
  websocket's `screen_state` and the drivers see what the keypad layout shows.
  `layout.pane_host(current, history)`: a pane screen (or a subscreen) whose history goes back
  through pane screens and subscreens only to chain control, with a pane screen on the way. `ZynUI.presented()` gives (the screen drawn full size, the one
  in its pane, the sheet over them): `baseScreen` is chain control, `paneShown`, `paneScreen`,
  `paneList` for QML; Main.qml moves the menu's selector view into
  `ChainControlScreen.controlPaneBody` (without the info pane below 14 finger sizes).
- **Closing**: the pane's ✕ (BACK's plate, as the sheet's) is BACK (`zyn.dismissSheet`), so the
  screen's own back handling and Tk's rules apply; choosing an entry does what it does. From the
  chain pane: another menu's node closes the menu with its submenus and opens its own (BACK
  still goes to chain control), the same node again closes them, a processor tap closes it (the selected processor's tap only that) and
  so do the chain buttons and the chains list (`ZynUI.close_control_pane`: back to chain
  control, the history ends there, then the chain changes).
- What a menu opens goes on as before: a screen that isn't a pane screen (Add Audio-FX: the
  engines) is full size, BACK comes back to the menu in the pane; an options list over such a
  full-size screen is a sheet as everywhere.
- From elsewhere (the mixer's chain options, the chain manager) the menus are full size.

## Theming

The bars are built from `BarButton.qml`: the theme's `KeyPlate` (filled, rounded or flat as its
keypad) with a label or a ForkAwesome glyph. `key` names the V5 keypad key the button stands for,
so it gets that key's fill (`keyGroupFills`, `keyFills`, `keyBack`) and, where labels carry the
keypad LEDs' colours (`barLedLabels`: tk, v4), the key's LED colour. Lit buttons: labels in
`barLit`, or a strip in it (themes without LED labels: slate; filled keys: enterprise, with the
key a step lighter). Tokens: `barHeight`, `barButtonWidth`, `barButtonMinWidth`, `barBackground` (default: the buttons' `keyBackground` at `barDim` 0.6 over the background), `barDim`,
`barLit`, `barLedLabels`, `sheetWidth`, `sheetBackground`, `sheetEdge`. The context buttons take
the F1 key's plate (the kit's screen-specific keys). Themes can override `BarButton.qml`,
`DawBar.qml` (the bar), `Sheet.qml` and the frames by file selector like any component. The
chain pane: `ChainPaneItem.qml` (an item; tk: slim blocks in Tk's chain-manager colours with the
lines between them; slate: `+slate/ChainPaneItem.qml`), tokens `chainPaneBackground`,
`chainPaneGap`, `chainPaneTextPx`, and the finger size (`fingerPx`, `fingerMinPx`).

## Testing

- `tests/unit/test_qt_layout_modes.py`: the selection, Admin, the history and the drivers' screens
  in both layouts, every dismissal = BACK (= the BACK CUIA, the keypad's BACK key, Escape), the
  panel switches, the websocket state, and `Sheet.qml` offscreen (scrim, ✕, swipe close once;
  content taps, vertical and short drags don't; nothing reaches the screen below).
- `tests/unit/test_qt_chain_pane.py`: the pane rule and `ZynUI.presented` (the history and BACK
  as in the keypad layout, a sheet over the pane, replace / close from the chain pane, full size
  from elsewhere), the chain switching (the Grid layout follows, a menu closes first), the touch
  size, and offscreen: `fingerPx`, the pane's buttons, the chains list, a menu in the control pane
  and its ✕, the keypad layout unchanged.
- `tests/unit/test_qt_view_button.py`: the view button (BarActions: declared → given to QML, only in
  the daw layout, a tap runs it), chain control's (only for a shim widget, not while select mode
  hides it, the glyph, the tap toggles the shim) and offscreen per theme (tk, slate, enterprise):
  no button without one, the finger size in front of the title, a tap switches, the shim's bars
  gone in the daw layout and kept in the keypad layout (the playground's `FakeTkWidgetArea.qml`;
  uniwidgets' `tests/test_qt.py` checks its `TkWidgetArea.qml`).
- `tests/unit/test_qt_daw_actions.py`: the context actions (declared → shown, taps and long
  presses send the CUIA or call, nothing under sheets and dialogs, MORE's list), the bar buttons'
  CUIAs, the mixer / launcher / pattern editor lists, the launcher's clipboard and its F keys and
  LEDs, and `DawBar.qml` offscreen at 1280x800 (100 / 150 / 200 %) and 800x480.
- On the desktop: `desktop/run_checkout.sh --size kiosk --layout daw`;
  `desktop/preview_qt.sh -r 1920x1200@1.5 -l daw -t THEME -s ...`; taps with `wlrctl pointer`
  in the preview's runtime directory (no drags: swipes are covered by the offscreen test).

## Plan / roadmap

Living plan of the daw work (update it with each step). Design and the open questions:
zynthian-stuff `results/2026-12-06-layout-modes.md` (5, 6).

**Done**
- Step 1: `ZYNTHIAN_QT_LAYOUT` / Admin > Layout, the frame split (`LayoutKeypad.qml`, pixel-identical),
  `LayoutDaw.qml` with the bottom bar, the generic options list as a side sheet; the bar's
  background (the buttons' colour dimmed), scaling (bar height by the screen before scaling,
  buttons shrink, then drop by priority).
- Step 2 (2026-12-07): per-screen actions in the context area (docs/qt-daw-actions.md): the
  `bar_actions()` mechanism, `DawBar.qml` with slots and MORE, mixer / launcher / pattern editor
  lists; the launcher clipboard (missing in Qt) ported.
- Pads by touch (2026-12-07): COPY / PASTE as armed modes and hold-and-tap, the pad's sheet on a
  long press with hold feedback (docs/qt-daw-actions.md "Copy and paste by touch").

- The chain pane (2026-12-09, "The chain pane" above): chain control's side column in the daw
  layout, slim items, previous / next chain and the chains list at the bottom, Chain Options /
  MIDI / audio menus in the control pane; Slate's palette (`+slate/ChainPaneItem.qml`). tk too
  (it diverges from Tk's layout there); the keypad layout keeps Tk's side chain.
- The finger size (2026-12-09, docs/qt-theming.md "Finger size"): `Theme.fingerPx` /
  `fingerMinPx` in physical mm from the screen's pixels per mm, Admin > Touch Size; used by the
  chain pane and the control pane's header.
- A processor's options in the control pane (2026-12-09): its long press in the chain pane
  (hold ring), the submenus (presets, banks, options lists) in the pane too.
- Grid widgets (2026-12-09): no overlay over the active row (`Theme.gridPagesWidgetOverlay`
  off); the page's Qt widget in the chain pane's lower half.
- The chain pane as a non-modal toggle (2026-12-09): the top bar's first view button shows /
  hides it, independent of select mode, remembered (`ZYNTHIAN_QT_CHAIN_PANE`); OPT on chain control
  opens the processor's options in the daw layout.
- The view button (2026-12-09, "The view button" above): a slot in front of the top bar's title
  for the screen's `view_button()`; chain control's widget ⇄ controllers switch replaces the
  widget shim's strips in the daw layout (uniwidgets: `hostViewSwitch`).

- **Multitouch** (2026-12-13, docs/qt-touch.md): Admin > Screen > Multitouch (auto / on / off,
  `ZYNTHIAN_UI_MULTITOUCH`, `Theme.multitouch`), auto from the kernel's input devices (Qt's
  Wayland backend says 10 points for any touchscreen) and Qt's; the inventory of what uses
  several fingers; without multitouch: fine widget knobs by a resting press (Grid layout), zoom
  buttons in the pattern editor's bar, COPY / PASTE armed by a tap (as before). The touch
  settings are finger size + multitouch.

- The arranger (2026-12-11, docs/qt-arranger.md, zynkids strand): a zynseq sequence laid out in
  time, read and play; STEP shows the pattern editor and the arranger in turn; IMPORT turns a MIDI
  file into a song (a scene of its own, tempo map in the sequence's timebase).

- OPT as a toggle (2026-12-17, docs/qt-daw-actions.md "OPT"): the screen's options only (no
  main menu), inactive (dimmed) / active / selected (lit), a second tap goes back.

- Presets and banks (2026-12-18, docs/qt-daw-actions.md "Presets and banks"): CHAIN doesn't
  cycle on to the bank list; the control pane's header: ← back (presets → banks), breadcrumbs
  (Options > Bank > Preset: a tap jumps back), ✖ close.
- The preset and bank options beside the lists (2026-12-18, same section): the selected entry's
  options in the info pane's place (the presets' without the rescan).
- MIX, PADS, CHAIN exclusive (2026-12-18, "The daw layout" above): PADS its own button, a tap on
  the lit one does nothing; the chain pane's long press opens a processor's presets.
- ← in the top bar (2026-12-18): the first of its view buttons in the daw layout (room in the bar;
  it is to go from the daw layout at some point).
- Tile grids in the daw layout (2026-12-18, SelectorScreen.qml `dawBox`): the main menu and add
  chain at most 4 columns, tiles of at most ~4.4 x 2.6 finger sizes; a grid smaller than the
  screen is a box, centred. The keypad layout keeps Tk's full-screen grid.
- The pattern editor by touch (2026-12-18, docs/qt-daw-actions.md "Pattern editor"): classic's
  toolbar shared by every theme in the daw layout (no ▶ ● / Menu: the bar's), the bar's context
  without what the toolbar has; the selection a set of notes (drag adds / removes rectangles, tap
  toggles, CLEAR); EDIT and a long press open the note edit overlay (live, one undo step, Cancel
  restores).
- The pattern editor, round 2 (2026-12-18): the new notes' values in the same panel; the toolbar
  right-aligned [new notes / CC lane] [CC / NOTES] [PATTERN] (the options); undo / redo on the
  bar as ↺ ↻; the edit modes' inverted title a theme choice (`Theme.titleInverted`, off in Slate).
- The pads (2026-12-18, docs/qt-daw-actions.md "The pad's sheet", "OPT on the launcher"): the
  pattern's options in the pad's sheet (shared with the pattern editor's menu:
  `zynqt/screens/pattern_menu.py`); OPT on the launcher opens the selected pad's sheet or the
  phrase's options.

**Next**
- Multitouch (docs/qt-touch.md "Next"): widget keys that latch without multitouch (uniwidgets'
  `set_host_info` hook, its Momentary latches), the note view's keyboard, the state for Lua
  widgets; a single-touch screen's daw-layout check (resistive kit, mouse).
- The finger size for more widgets (docs/qt-theming.md "Finger size", candidates): the options
  lists' rows (sheets, control pane), the daw bar's height, the sheet's header, the Grid
  layout's tabs and row numbers, the launcher's pads, the mixer's buttons.
- The chain pane: the chain controllers' and a processor's options from a long press in the
  control pane too (processor options as a pane screen); its look in classic / enterprise /
  galactica (today the default, tk's slim blocks).
- Copy mode: drag-select a range of pads, paste the block at a target pad. The armed-mode scheme
  for the mixer's MOVE.
- The pattern editor: hold feedback for the long press (as the pads' ring), a scale-aware transpose (keymap rows), the
  overlay in the keypad layout (decided against for now: Tk's knob mode), a libzynseq call to copy
  a list of notes (instead of taking the others out of the box).
- More screens' actions: chain control (MIDI learn, presets, options), ZS3 (save), chain manager,
  the audio player / MIDI recorder.
- More view buttons: a processor's native plugin UI, the pattern editor's / launcher's views.
- The note view (2026-12-11, docs/qt-note-view.md): a song's notes falling onto a piano
  keyboard, from the arranger (NOTES) or a pad's sheet.
- The arranger: editing (move, copy, split blocks), a pause; then the piano trainer (zynkids) on
  the note view. The tracks' M S R are the chains'
  (2026-12-11).
- Session vs arrangement (idea, not planned yet): a per-chain toggle whether a chain plays from the
  launcher's pads / clips or from the arranger, as DAWs have it; first how clips and the arranger
  work together.
- More sheets: chain / processor / controller options, bank / preset / engine as browser sheets;
  stacked sheets; the main-menu popover.
- The value editor as a sheet (slider and steps) instead of the dialog.
- Per-screen ALT visibility (screens declare that they use ALT; the slot goes to their actions).
- F1–F4: configurable user buttons (program change, CUIAs) or drop them (open question 5).
- The mixer: MIDI-only chains have mute (and solo as the toggle) since 2026-12-11
  (docs/qt-arranger.md "Mixer: MIDI-only chains"); their fader area stays empty (no audio).
- The Duet's default (`daw` by default there, open question 1), then automatic detection (touch
  device, physical size, kit wiring: design 4.2).
- Phone layout (Pixel 3: side columns, design 3); portrait; the inspector on wide screens.


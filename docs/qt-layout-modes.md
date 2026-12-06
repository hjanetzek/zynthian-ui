# Layout modes of the Qt Quick UI

The layout mode is the frame around the screens: what is drawn beside the screens (bars, the
touch keypad) and how some screens are presented (full size, or as a sheet over another screen).
It is a dimension of its own, beside the theme: themes style the building blocks, the layout
decides what is where. Design and the later modes (daw-split, phone, portrait, inspector):
zynthian-stuff `results/2026-12-06-layout-modes.md`. Implemented so far: **keypad** (the default,
as before) and **daw** in landscape, with the generic options list as a side sheet.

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
| title (Tk's: snapshot / select path / list title)              tempo, status, heart    |  TopBar
+----------------------------------------------------------------------------------------+
|                                                                                        |
|                               the screen (full width)                                 |
|                                                                                        |
+----------------------------------------------------------------------------------------+
| ← | MIXER | CHAIN | STEP | ZS3 |     (context)     | ⋯ | ALT | TEMPO | ● | ■ | ▶ | ≡ | ⓘ |  bar
+----------------------------------------------------------------------------------------+
```

| button | tap | long press | lit |
|---|---|---|---|
| ← | `BACK S` (the keypad's BACK key); shown only with a history | `BACK B` (root) | – |
| MIXER | mixer; on the mixer the launcher, on the launcher the mixer (label PADS there) | = tap | mixer, launcher |
| CHAIN | chain control; there `BANK_PRESET` (the V5's CTRL key: presets, banks, back; label PRESET / BANK) | = tap | chain control, presets, the special processors' screens |
| STEP | the pattern editor (`SCREEN_PATTERN_EDITOR`) | = tap | the pattern editor |
| ZS3 | the ZS3 list; there the snapshots (the V5's ZS3 key; label SNAP) | = tap | ZS3, snapshots |
| (context) | empty for now: room for the screens' own actions (step 2) | | |
| ⋯ | `MENU`: the screen's options (the OPT key; the main menu where a screen has none) | = tap | the OPT key's LED |
| ALT | `TOGGLE_ALT_MODE` | = tap | ALT on |
| TEMPO (bpm) | `TEMPO` (the METRO key) | = tap | – |
| ● ■ ▶ | `TOGGLE_RECORD`, `STOP`, `TOGGLE_PLAY` (the screens' own handling first, as the keys) | ■: `ALL_NOTES_OFF` | the keys' LEDs (recording, playing) |
| ≡ | `MAIN_MENU` | = tap | – |
| ⓘ | `HELP` | = tap | – |

- The panel switches (`zyn.panelSwitch(name)`, the pairs in `layout.PANEL_SWITCHES`) apply Tk's
  custom switch rule (`keypad_leds.current_screen_switch`): a short press on the shown screen's
  key runs its bold action, exactly as the keypad's keys and the kits'. MIXER deviates from the
  V5's MIX key (whose bold action, on the mixer, is the ALSA mixer): the bar has no PAD key, so
  MIXER toggles mixer and launcher; the ALSA mixer is in the main menu.
- The other buttons send CUIAs (not emulated switches), the same the V5 profile gives the keys.
- The lit panel: `zyn.layoutPanel` (the screen, or its workflow as the keypad LEDs know it; under
  a sheet the screen below).
- Sizes: `Theme.barHeight` (the screen height before screen scaling / 12, 44..72 logical px, so
  screen scaling makes the touch targets larger, as Tk's auto font size), buttons at most
  `barButtonWidth`; a narrow window (or screen scaling, Ctrl +/-) shrinks them down to
  `barButtonMinWidth`, then leaves out buttons by priority: ALT first, then TEMPO and ⓘ, then ●,
  then STEP, ZS3, ■, ▶; ←, MIXER, CHAIN, ⋯ and ≡ stay. On the Duet (1280x800 logical): all 13 up
  to 150 %; at 200 % (640x400) ALT, TEMPO and ⓘ are left out. The ← slot stays empty without a
  history, so the panels don't move.
- ← and the sheet's ✕ use the BACK key's plate and LED colour (red in tk), ≡ and ⓘ the OPT and
  ALT/HELP keys' plates.
- The top bar is the keypad layout's `TopBar` (all themes' overrides work unchanged); its status
  tap (docking the keypad) does nothing here.

## Sheets

In the daw layout the generic options list (`option`, the screen `ZynUI.show_options` shows: the
pattern editor's menu, snapshot and preset options, Admin's pickers, controller options, ...) is
drawn as a side sheet (`Sheet.qml`) over the screen that opened it; nothing else is a sheet yet.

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

## Theming

The bars are built from `BarButton.qml`: the theme's `KeyPlate` (filled, rounded or flat as its
keypad) with a label or a ForkAwesome glyph. `key` names the V5 keypad key the button stands for,
so it gets that key's fill (`keyGroupFills`, `keyFills`, `keyBack`) and, where labels carry the
keypad LEDs' colours (`barLedLabels`: tk, v4), the key's LED colour. Lit buttons: labels in
`barLit`, or a strip in it (themes without LED labels: slate; filled keys: enterprise, with the
key a step lighter). Tokens: `barHeight`, `barButtonWidth`, `barButtonMinWidth`, `barBackground` (default: the buttons' `keyBackground` at `barDim` 0.6 over the background), `barDim`,
`barLit`, `barLedLabels`, `sheetWidth`, `sheetBackground`, `sheetEdge`. Themes can override
`BarButton.qml`, `Sheet.qml` and the frames by file selector like any component.

## Testing

- `tests/unit/test_qt_layout_modes.py`: the selection, Admin, the history and the drivers' screens
  in both layouts, every dismissal = BACK (= the BACK CUIA, the keypad's BACK key, Escape), the
  panel switches, the websocket state, and `Sheet.qml` offscreen (scrim, ✕, swipe close once;
  content taps, vertical and short drags don't; nothing reaches the screen below).
- On the desktop: `desktop/run_checkout.sh --size kiosk --layout daw`;
  `desktop/preview_qt.sh -r 1920x1200@1.5 -l daw -t THEME -s ...`; taps with `wlrctl pointer`
  in the preview's runtime directory (no drags: swipes are covered by the offscreen test).

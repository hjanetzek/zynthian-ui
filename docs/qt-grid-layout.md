# Chain control as Grid pages (Qt UI)

Status: M1 of electra-one's `docs/zynthian-page-model.md` (2026-12-02): the page model and the
`grid` layout of chain control (modelled on the Electra One), processors, the mixer strip and the chain controllers; checked
in the QEMU VM (800x480, tk theme) with the KR-106 (LV2), ZynAddSubFX, the mixer strip and a
chain controller page.
L4 part 2 (2026-12-02): Lua widget cells (below, "Widget cells"), checked in the compare Qt VM with
Euclidean 1.2 and CARTESIAN 1.0 (electra-one ccda557, the native module and the Python fallback).
M5 (2026-12-02): the modulation learn UX (below, "Modulation"), checked in the compare Qt VM with
the Anton engine (Send LFO's lane on Nekobi).
Native placement (2026-12-03): Anton sources in their own grid places, colours and groups (below).
Page view groups (2026-12-03): the groups from the page view (electra-one 6d0fe2e), live, with
their variant (below, "Native placement").
Widget drags (2026-12-03): a drag on a widget cell with knob callbacks as a virtual knob (below,
"Widget cells", Touch).

A layout of chain control next to `v5` (the page list and four controllers), not a
screen of its own: navigation, encoder pushes, MIDI learn, the controller options, the side chain
(select mode) and the page widgets are chain control's.

| Layout | Grid | Encoders |
|---|---|---|
| `grid` | by the processor (below, "Shapes"): zynthian's screens 4 x 4, a screen a row; an Anton mk2 preset 6 x 6 (the Electra One mk2's: 3 control sets of 2 rows); an Anton Mini preset 4 x 2 | the whole active row; with a V4 / V5 kit's 4 encoders (`ZYNTHIAN_KIT_VERSION` V4* / V5*): columns 0-3, then 4-5 (on 6 columns) |

Before 2026-12-19 there were two layouts, `grid` (6 x 6, everything packed) and `grid4x2` (4 x 2,
everything packed in rows of 4). They are one now; a saved `grid4x2` is an unknown value (the
theme's default), no migration.

## Shapes

Status: 2026-12-19 (branch `grid4x4`; tests/unit/test_grid_screen_rows.py). The shape goes by
the content, page by page (`GridPage.grid`, `GridModel.page_size`):

- **zynthian controller screens** (every processor except an Anton source, the mixer strip, the
  chain controllers): **4 x 4, one screen a row, no packing** (`GridModel(pack=False)`,
  `build_screen_pages`): screen i is row i % 4 of page i // 4, controller k of the screen in
  column k. A screen with fewer than 4 controllers (or an empty slot) leaves its places empty, an
  empty screen leaves its row empty, the last page may have fewer rows. A screen that is exactly an
  envelope is one envelope cell over its stages. A label per row: the screen's title; colours by
  section (the shared rules' `sections_of`). Each page knows its rows' screens
  (`GridPage.row_screens`), so following zynthian's screen, selecting a row and the row's screen
  are direct (`_screen_row`, `_screen_of`). The pattern is the same on every screen: helpful to
  learn on a control surface (the JAM's 8 strips: two screens).
- **Anton sources** (the Lua Sources engine: native pages or Lua widgets, `has_own_pages`): their
  preset's layout. An **mk2** layout natively on **6 x 6**, a **Mini** layout natively on its
  **4 x 2** with the context buttons. Nothing is repacked from one into the other. A project
  (`.eproj`) has an mk2 layout, a Mini layout or both (`layouts[].targetDevice`,
  `zynthian_engine_anton.project_layouts`); which one a project with both loads:
  - the source's own choice (the engine's layout option: Auto, mk2, Mini; a layout the project
    hasn't is refused), and on Auto
  - **Admin > Lua Sources Pages** (`ZYNTHIAN_QT_GRID_ANTON`): **Mk2 preferred** (default; the mk2
    layout if the project has one, else its Mini) or **Mini preferred** (the Mini layout if it has
    one, else its mk2). The library's own Auto is the mk2 one, so "Mk2 preferred" is the plain Auto;
    there is no third, project-defined default.
  - The option is passed in the layout's reported name (`zynthian_control_grid_data.reported_layout`:
    `grid44`, `grid44-mini`; the engine's `AUTO_MINI_GRIDS`), so a change reloads the Auto sources
    whose layout changes (`SS_GUI_CONTROL_GRID_LAYOUT`, as a layout switch did).
- **The active set with controller paging** (`zyngine/zynthian_ctrl_paging.py`, Admin >
  Controller Paging, or a driver's announcement): paging 4, the active row; paging **8**, the rows
  of the window's two screens (`GridModel.active_rows`: `zynthian_ctrl_paging.window_screens` of
  the active row's screen, even-aligned over the processor's screens, so the alignment changes in
  one place). Both rows' cells and labels are undimmed and both row numbers lit (QML
  `em.activeRows`); the encoders of a kit still drive the active row. Paging the window
  (`CTRL_PAGE`, the JAM's page buttons) moves zynthian's screen, the layout follows: the two rows
  move, and to the next 4 x 4 page when the window leaves it. A paging change while shown (the
  admin option, a driver) is seen at the next poll (`GridPagesModel.poll`). **An Anton Mini page**
  (4 x 2, its 8 pots): paging 4, the active row; paging 8, **the whole page** (both rows: the
  window of 8 is the Mini page, as on the Mini itself and as the DrivenByMoss host pages' set).
  The source's windows are its pages (`zynthian_engine_anton.ctrl_page_windows`, through
  `zynthian_ctrl_paging.engine_windows`): `CTRL_PAGE` steps the Mini pages, the plugin widgets'
  window (`ctrl_page_window`) is the page's controllers, its context buttons included. The kit's
  encoders still drive the active row. Anton mk2 pages and the chain controllers: one row (their
  pages aren't zynthian's screens).
- **The MIDI Controllers page last**: a jalv (LV2) synth's MIDI Controllers page (the standard
  MIDI controllers, the "Engine channel") comes after the plugin's own pages
  (`zynthian_engine_jalv.midi_ctrl_screens_last`), so with paging 8 the windows pair the plugin's
  own pages (a leading MIDI page shifted every pair by one).
- **Packing** of controls into rows stays the model's default (`GridModel(pack=True)`), but
  neither the screen's Grid (`GridPagesModel`) nor the DrivenByMoss host pages use it: both pass
  `pack=False`. Packing for a control surface is the placement's job ("Pack for surface", see
  the DrivenByMoss host pages), not this flag.

**Encoders** (2026-12-08): without a V4 / V5 kit set explicitly (touch, desktop: `CUSTOM`), the
active row is one window of all its columns (`control_grid_pages.encoders()` None), so the
whole row of 6 is lit and selected. A tap or long press works on every column; chain control's
four controller slots hold the row's first four (columns 4-5 have no slot: MIDI learn there
needs one, modulation learn works). The mapping of 4 encoders onto 6 columns without windows is
left for later.

## What it shows

- **No chain or slot bars** (2026-12-08): the chain and its slot, "Chain" (the chain controllers'
  pages, when there are any: docs/chain-controller-pages.md), a processor or "Mixer" (the
  chain's mixer strip, zynmixer `MI` / `MR`), are chosen in the chain options side bar, so the
  grid gets the height. The model keeps them (`groups`, `slots`, `tapGroup`, `tapSlot`; groups:
  the chains in zynthian's order with title, MIDI channel and colour index).
- **The page tabs** of the current slot (only with more than one page).
- **The page**: rows of cells; above each row a label band (runs of a group's cells: the group's
  name, a line in its section's colour); at the right the row numbers (control sets of two rows
  shaded alike, the active row lit in `select`); the active set undimmed, the rest dimmed (below
  "Active row"); the selected cell with the grid's `controlGridCurrent` frame.
- **Cells** (Anton sources: in the Electra's own places, below "Native placement"): the grid layouts' `ControlCell` (themed: every theme's cell look applies), and
  `GridEnvelopeCell` for an envelope: one cell over a column per stage (A, D, S, R or A, D, R),
  the curve across the top, each stage's name and value in its column, so each stage stays under
  its encoder.
- **Active row** (the Electra's dim / highlight of the active control set, firmware
  `PageView`): what the active row's encoders drive is the active set, everything else is dimmed.
  A control is active when one of the active row's encoder places (the encoder window's columns
  on the active row) is one of its places: on native pages the page view's knobs, on packed pages
  the window's cells; a widget spanning rows (PATTERNS, Send LFO's scope) is active as a whole
  when the active row is one of its rows. A group (a native page's group label or frame, a packed
  page's label) is active when it frames an active cell, by geometry (model `cell_active`,
  `active_cells`, `area_active`, `labels_active`; QML `GridPagesCellProxy.selected`,
  `labelsActive`). Inactive cells (their content, Lua widgets included) and groups are drawn at
  `gridPagesDimOpacity` (0.45); the row number keeps its accent, there is no window frame. Tokens:
  `gridPagesActiveStyle` "dim" (default) or "background" (the Electra's alternative: nothing dimmed,
  the active cells on `gridPagesActiveBackground`, the panel tinted lighter), `gridPagesDimMs` (80 ms
  fade with animations on, else at once). Touch selection, row stepping and row taps move the
  active row; the set follows. Not shown in select mode or on an empty or lanes page.
- **Widgets**: a page's Qt widget (filter, drawbars, plugin views, ...) no longer pops over the
  active row after a change (2026-12-09: irritating on the Duet; `Theme.gridPagesWidgetOverlay`
  brings it back, `controlGridWidgetMs` long). In the daw
  layout the chain pane shows it in its lower half while the pane is shown
  (docs/qt-layout-modes.md "The chain pane"); with the pane hidden, or in the keypad layout, the
  Grid layout shows no such widget. The envelope widget has its envelope cells. Third-party
  widgets of the widget shim keep their placement (an "overlay" one covers the layout, as it
  covers the grid) and their widget ⇄ controllers switch.

## Native placement (Anton sources)

An Anton source (engine AT, `zyngine/zynthian_engine_anton.py`) shows its pages **as the Electra
shows them** in the `grid` layout (6 x 6, the mk2's grid); every other processor shows
zynthian's screens unpacked (above, "Shapes"). Checked in the compare Qt VM against the emulator (electra-one fd44042, Euclidean
1.2: Patterns, Config, Ch 1-3; zynthian-stuff `screenshots/electra-native/`).

- **One zynthian page = one Electra page** (the page tabs: the preset's shown pages, then "Lanes").
- **Cells at the Electra's places**: each control at its page view's `cell` (row, column) with its
  `span` (columns, rows), the firmware's own grid from the bounds (electra-one
  `docs/surface-link.md` §6c); **empty places stay empty**, nothing is repacked or moved up.
  Invisible controls and controls without shown values (text boxes) leave their place empty; a
  control overlapping an earlier one is left out (logged).
- A control with several values shows the value its knob turns (its first input's, else the
  active value): the Electra's single knob. An envelope type (`adsr`, `adr`) with a column per
  value is an envelope cell. A Lua widget is its widget cell at its place (PATTERNS: 6 x 5, as
  the firmware gives its span).
- **Encoders**: the active row's columns drive the controls at those places; empty places have no
  knob; a cell taller than a row has its controller on its first row only (its knob's row), so
  row stepping skips rows (and encoder windows) without controllers. Widgets: their knobs as
  below.
- **Groups**: the page view's (electra-one 6d0fe2e: `groups` after `controls`, every group of
  the page in id order, `{id, name, color, variant, visible, bounds, cell, span}`, live: Lua's
  `setLabel`, `setColor`, `setVisible`, `setBounds`, `setSlot`, spans and `setVariant` show up;
  `page_groups`). Hidden groups and groups without a name aren't drawn. Their place is the
  firmware's cell and span (the controls' grid functions: a frame lands in the row of its
  controls, a 16 px label bar in the row of the controls under it), else from the bounds
  (`group_place`: row (y - 6) / 90, column (x - 14) / 167, columns (w + 9) / 167, rows (h + 9) /
  90). A one-row group is a label over its columns in the row's label band (its text centred on
  a thin line in its colour); a group spanning rows ("PATTERN MIDI CHANNELS", "CHANNEL 1") is a
  frame around them, its text on the top edge. `variant` highlighted / buttonlike: the label as a
  bar filled in its colour (buttonlike rounded), the text in `paletteBackground`. A group change
  raises CONTROLS_CHANGED: the pages differ (`native` is part of the engine's signature), so the
  layout is rebuilt even when the zctrls are the same. (Until 2026-12-03 the groups came from the
  preset file, `.epr` groups / `.eproj` label tiles, and stayed static.)
- Data: the engine's `native_pages` (`get_anton_pages()`: per page its controls with cell,
  span, colour, symbols, knob, and its groups); the model's `build_native_pages` (GridPage
  `groups`, `native`; GridCell `color`); the shared rules (`zyngine/anton_layout.py`) are not
  involved.
- Other shapes: a Mini preset on its own 4 x 2 grid (below, "Mini presets"), zynthian's screens
  4 x 4 (above, "Shapes"). The model still packs an mk2 preset into a grid of another size (its
  API: `GridModel` with other columns / rows), the Grid layout never asks for one; before
  2026-12-19 the `grid4x2` layout did (since merged into the Grid layout).

**Colours**: each cell's accent (value bar, arc, toggle and button frames) is its Electra
control's colour, the groups' lines, frames and texts their group's (QML `GridPagesCellProxy.
paletteColor`, `labels[].color`). The theme maps them (`Theme.paletteColor(hex)`, the table
`Theme.paletteColors`), 1:1 by default:

| Electra (editor palette) | Token | Default |
|---|---|---|
| `FFFFFF` | `paletteWhite` | the theme's text |
| `F45C51` | `paletteRed` | `#f45c51` |
| `F49500` | `paletteOrange` | `#f49500` |
| `529DEC` | `paletteBlue` | `#529dec` |
| `03A598` | `paletteGreen` | `#03a598` |
| `C44795` | `palettePurple` | `#c44795` |
| any other RGB (`8BC34A`, `FFC107`, `808080`, ...) | - | as it is (not the nearest entry) |

The tk theme sets the five named tokens to Tk's nearest colours (on, alt2, midi, hl, alt), so
there the palette colours follow Tk's; a theme may override the tokens or the whole table.

Tests: `tests/unit/test_anton_native.py` (all six Euclidean pages recorded with electra-one
fd44042: the Config page's places and gaps, colours, groups from the .epr and the .eproj, group
places, the PATTERNS widget, the Ch page, encoders and row stepping, Send LFO's tall controls,
the packing kept for 4 x 2 and engines without native pages).

## Mini presets

Status: 2026-12-14 (Anton library API 11; docs/anton-engine.md "Mini presets"); checked in a Qt
VM at 800x480 and 1280x800 with anton-ctrl's Grid_Test_Mini and HARP 2.4 in its Mini layout
(zynthian-stuff `screenshots/anton-mini/`).

An Electra One Mini preset's pages are shown **as the Mini shows them**: in the Grid layout a
Mini page has its own 4 x 2 grid (`GridPage.grid`), drawn over the whole page area, with its four context buttons in a row below it. Placing the
4 x 2 page as a block inside the 6 x 6 grid would leave a third of the width and two thirds of the
height empty and shrink every cell; a source keeps its own device's grid ("each source in its own
layout", anton-ctrl's mini-plan), so a chain with an mk2 and a Mini source shows each in its own
(until 2026-12-19 the `grid4x2` layout packed an mk2 preset in rows of 4; merged into the Grid).

- **Cells**: at the page view's places (cells, spans, a widget over both rows), empty places
  empty, the page's groups; the whole grid is drawn (its two rows numbered, an empty one too);
  a page with nothing ("No controllers") keeps zynthian's screen as any empty page.
- **The model's geometry is the page's**: `columns`, `rows`, `encoders` and `windows` are the
  current page's (`page_size`, `page_encoders`, `page_windows`; the layout's size for other
  pages), so the cell places (`row * columns + column`) count in 4 columns there.
- **Encoders**: the V5's four encoders turn the active row's four controls (one window);
  ARROW_UP / ARROW_DOWN walk the upper and the lower row (the Mini's two banks of knobs), then
  the pages. A widget's knob is the input on that place's pot (1-4 the upper row, 5-8 the lower).
- **Pushes** (a control whose script set `setSwitchCallback`): a V5 knob push on its place is the
  Mini's encoder push (`anton_switch_control` by the control's id, API 12: press and release; no
  MIDI learn on that push), a touch on its cell too (a widget's only when its script has no touch
  callback: then the touch is its own). It reaches the control on any page, whatever the
  source's current page is (docs/anton-engine.md).
- **Context buttons** (`GridPage.buttons`, `GridButton`): a row below the grid, half a row high,
  a button a column, in the control's colour, its name and value (a list's, a number's), lit while
  on (a toggle) or held. A touch holds it: a pad is held while touched, a toggle switches and a
  list steps on the press, a switch callback hears the press and the release (pot 9-12). The
  release goes to the button pressed even if the page changed meanwhile.
- **F1-F4** (the V5's, and the touch keypad's: switches 11, 15, 19, 23) press the context
  buttons of a Mini page in control mode (the keypad labels them with the buttons' names): the
  key's press and release, no long press while held. A slot without a control, ALT, select mode
  and every other page keep the keys' own action (the wiring's PROGRAM_CHANGE 1-4); as the
  Organelle's F3 / F4.
- **DrivenByMoss host pages** (`zyngine/ctrldev/dbm_zynthian/host_page.py`): a Mini page is a
  set of 8 cells (pots 1-4 then 5-8), named after it, its context buttons cells after the sets
  (`8 * pages + page * 4 + k`; kinds toggle 3, trigger 4 for a momentary pad or a switch callback,
  list 2, an empty slot 0). zynthian places them (the Mini shape): on the JAM a row of 8 a Mini
  page, up to 6 a host page, the active page's buttons in the bottom row's pads 1-4; on the Mk2
  one page 4 x 2 with its buttons below. Turns and pushes reach any page's controls. **The shared
  selection**: the device's active set is the Grid layout's page (slot, page) of the source,
  whichever of its two rows is active there; selecting a set on the device shows that page here
  (its first row with controls). mk2 presets keep 6 columns, zynthian's screens 4 x 4
  ("DrivenByMoss host pages: the placement" below).
  Live colours and detail pages: below, "DrivenByMoss host pages".
- **Pressed or pushed, not both**: a context button that is a pad with a switch callback
  (Euclid Drums' Mute, Prev, Next; Step Seq's Multi, Clear, Prev, Next) is only pushed
  (`GridModel.press_button`: the switch callback's press and release, no pad press or toggle):
  anton-ctrl's presets act on either, "the same either way" (its presets/README.md), so both acted
  twice (Next two pages on, Mute toggled back). Touch, F1-F4 and the host pages alike.
- **Next**: MENU / CONTEXT.

## Following the source's page

Status: 2026-12-14, Anton library API 12 (anton-ctrl e9a6052); checked in a Qt VM at 800x480
with HARP 2.4 and Euclidean 1.2 in their Mini layouts (zynthian-stuff `screenshots/anton-api12/`).

An Anton source's script can switch its own current page (`commands.run("switchPage"...)`,
`pages.display`: HARP's and Euclidean's `< PAGE >` / PAGE context buttons, HARP's knob-switch
shortcuts). The library reports each change once (`ANTON_VIEW_PAGE_SWITCHED`, on screen or in the
background); the engine keeps it (`current_page`) and calls its `page_listeners` on the poller
thread; `GridPagesModel.source_page_switched` gets it in the UI thread:

- **The Grid layout shows that processor** (chain control shown, the Grid's current slot is the
  processor): `GridModel.follow_source_page` shows the page, as a page selection through the
  owner's hooks: zynthian shows its screen, the shared selection reports the row
  (`SS_GUI_CONTROL_GRID_ROW`), DrivenByMoss host pages follow through their existing paths. A
  native page is the page with that id (`GridPage.page_id`). **The row**: the active row and
  window stay when the new page has a controller there (as the Electra keeps the active control
  set), else the page's first stop (its first row with a controller; an empty page its row 0).
  Packed pages (a source without native pages, only Lua widgets): the first row holding a screen of that page
  (`engine.page_screens`), unless the active row holds one already. Nothing moves on the
  processor's Lanes page (it isn't a page of the preset), for the page shown already, or for a
  page the model hasn't (a hidden page).
- **Another layout shows the processor** (v5): nothing moves (that layout shows
  zynthian's screens, not the source's pages).
- **Otherwise** (chain control hidden, another chain, another slot of the chain): nothing moves,
  but the processor's current screen becomes the page's first (unless it is one of that page's
  already), so opening the processor later (chain control, a slot tap, `selectProcessor`) starts
  on the source's current page, as the Electra would show it.
- **Only events move it**: the user's page choice stays free, the next switch of the script moves
  it again. zynthian's own selection doesn't change the source's current page (it reads page views
  with `anton_page_view`, which never switches; no library call switches pages), so it causes no
  event and no loop (tests/unit/test_anton_mini.py).
- Latency: on screen 20-60 ms, in the background up to about 100 ms (the library's), then the
  next poll and the queued signal.
- Known, not ours: a background source's script doesn't get `pages.onChange`, so its own page
  displays may lag (anton-ctrl).

## Detail pages

Status: 2026-12-15, Anton library API 15 (anton-ctrl S1b; docs/anton-engine.md "Detail pages").

An Anton source's script may show a **detail page** over its current page (Step Seq: hold a step,
its "Step" panel). The Grid shows it while the current slot is that source's processor on one of
its native pages (`GridModel.detail`, a `GridDetail` from the engine's `get_anton_detail()`; the
model reads it on the engine's `"detail"` view event and on every page or slot change):

- **Drawn** as a framed panel at the overlay's `cell` / `span` (the page's grid; its name on the
  frame) over the dimmed page, the detail page's controls in their cells inside it (native cells
  on a proxy set of their own, `detailCellList`; the page's stay on theirs, dimmed). On a Mini
  preset the panel's context buttons replace the page's while it shows.
- **The selection and encoders move into the panel**: `GridModel.cells` (what places, the active
  row and the encoders address) are the detail's; the active row starts on the first row of the
  panel's control set with a controller (mk2: two rows a set; Mini: the first), chain control's
  four controllers turn its controls, the arrows walk the panel's rows only (no page or slot
  stepping); a selection inside it shows no zynthian screen (its zctrls are on none). **On close**
  the row, window and selected cell return to where they were on the page.
- **Closing**: a touch outside the panel (the dimmed page, the page tabs) calls
  `engine.detail_close()`; touches inside go to its controls as usual (Step Seq's step widget in
  the panel: taps pick steps). BACK (the key, `cuia_back`, and the daw bar's back, which stays
  active while a detail shows: `zyn.canGoBack` asks the screen's `can_back()`) closes it first;
  without one BACK does what it did (ANTON_EREFUSED: none). The panel goes when the close comes
  back as `ANTON_VIEW_OVERLAY`.
- The panel shows over the page zynthian shows for that source (zynthian's page choice doesn't
  switch the source's page); leaving the slot or chain keeps the detail open in the source (as the
  unit keeps it for a pinned source moved off screen) and shows it again on return.

## Long press

- **Widget cells with a touch callback** (Lua Custom controls, `hasTouchCallback`): held
  `LONG_MS` (500 ms) without moving past the tap slop, `ANTON_TOUCH_LONG` goes to the widget once,
  while the finger is still down: Down, Move..., Long, Move..., Up, and no Click after it
  (`WidgetGestures`, a QTimer per touch point; a drag or the release stops it). A script may open
  a detail page on it.
- **Momentary pads**: their press and release pass through as they happen (down on touch down, up
  on touch up), and a long hold never opens the controller options (Step Seq's steppads time the
  hold themselves: a tap toggles, a 500 ms hold opens the detail).
- **Other cells** keep zynthian's long press: the controller's options.

## Live colours

A source's control colours may change at any time (Step Seq's step pads carry their state in
them): the engine's `"colors"` view event updates the cells' and context buttons' colours in place
(`GridModel.update_colors`: the cells stay, a held pad stays held); the page shown is read again
once when it becomes shown (`engine.page_shown`). See docs/anton-engine.md "Live colours".

## DrivenByMoss host pages: the placement

Status: 2026-12-19, DrivenByMoss `host-page-placed` (`zyngine/ctrldev/dbm_zynthian/host_page.py`,
`zyngui/zynthian_grid_placement.py`; tests: `tests/unit/test_grid_placement.py`, tests/dbm
`PlacementTest`, `GridModeTest`, `MiniSectionTest`, `AntonLiveTest`, `JamEndToEndTest`;
DrivenByMoss `doc/HOST_PAGE_PLAN.md`). **zynthian places every cell on the surface; the core only
draws and sends the input.** The host pages (the JAM, the Mk2) keep their own Grid model on the
driver's tick thread, built as the screen's (`GridModel(None, 6, 6, pack=False)`), so the
**shapes** are the screen's; the **placement** is zynthian's.

- **The surface** (`HostPageSurface`, right after every `HostPageShow` on; a switch between the
  JAM's strips and its full surface is show off, then show on with the other surface): pads x, y
  and encoders. The JAM's full surface 8 x 8 / 8 (all pads the host's: the core reserves no
  row), its host page strips 0 x 0 / 8, the Mk2's parameters mode 4 x 4 / 8.
- **Control sets** (`zynthian_grid_placement.SetShape`): **a screen page's paging window** (the
  rows of the screens of `zynthian_ctrl_paging.window_screens` with the model's paging size, as
  `GridModel.active_rows`: two rows with paging 8, one with 4; the chain controllers one row),
  **a row of an Anton mk2 page** (6), **an Anton Mini page** (its 8 pots). `HostPageRows` is the
  set count and `HostPageRow` the active set (the core's row stepping steps the sets).
- **Cells**: ids by set (each set's places in reading order: a screen page with paging 4 or a
  mirrored mk2 page row * columns + column, as before), then the Mini pages' context buttons
  (4 a set), the navigation cells at 112 (pages) and 120 (sections). The ids don't depend on the
  placement: a pad change (a mirrored page taller than the pads scrolling with the active set, a
  Mini page's buttons following the active page) is a `HostCellPad` change, not a new epoch. All
  128 cells are reported, the unused ones empty.
- **The option** "Surface Placement" (admin, Tk and Qt: `ZYNTHIAN_UI_SURFACE_PLACEMENT`,
  `zynthian_ctrl_paging.placement()`), one for every surface:
  - **Mirror screen** (default): a host page is a page of the screen's Grid, its sets at their
    places of the page (a page wider than half the pads centred: an mk2 page on the JAM's pads
    2-7). A page taller than the pads (an mk2 page on the Mk2's 4 rows) shows the rows from the
    active set's.
  - **Pack for surface**: a host page holds as many of the section's sets as fit, the screen's
    pages one after the other (those it doesn't show included), flowing left to right in
    shelves. **The JAM: a pad row two screens**, each strip under its pad column (as an Anton
    Mini page): with paging 8 a window is one pad row of 8 (its first screen in pad columns 1-4,
    the second in 5-8; `screen_set` with the surface and the mode), with paging 4 (and the chain
    controllers, never paged) two sets of 4 side by side (the right one on strips 5-8, strips
    1-4 empty while it is active). Pad rows 2-7: 6 rows = 12 screens a host page, the same pads
    with paging 4 and 8. **The Mk2** (4 columns: a window doesn't fit a row): a window 4 x 2
    (encoders 1-4 its upper row, 5-8 the lower), two a host page (4 x 4).
    (2026-12-20; before, the JAM's windows were 4 x 2 blocks side by side, so pads and strips
    didn't line up.)
  - **An Anton source's pages are designed layouts: always mirrored** (`has_own_pages`).
- **The Mini shape** (either mode): on a surface 8 wide one row of 8 a Mini page (pots 1-4, then
  5-8; up to 6 a host page on the JAM), the active Mini page's context buttons in the bottom row's
  pads 1-4; on 4 columns (the Mk2) one Mini page a host page, 4 x 2 with its buttons in row 3.
  The strips: the 8 pots, no buttons.
- **Navigation cells** (a surface 8 x 8 or larger): the top row the section's host pages (the
  window of 8 holding the shown one), the bottom row the sections (on a Mini host page after its
  context buttons): toggles (`on` the shown one) in the section's colour; a press selects the page
  / section (`HostPageCellPress`, as the core's page and section commands). They are drawn as the
  active set's (`HostCellSet` the active set). The Mk2 has none (its buttons page and step).
- **Encoders** (`HostSetSlot`): a set on one pad row of a surface with an encoder per pad column
  (the JAM): the strip under each pad; else the reading order (two rows: 1-4 the upper row, 5-8
  the lower), one row wider than half the encoders centred (an mk2 row of 6 on 2-7).
- **The layout followed** (`_grid_layout`): the name chain control reports for the active
  chain's Grid (`report_grid_row`), else its chosen layout (`shared_selection.grid_layout`), else
  the configured one: `grid44` or `grid44-mini` (`gd.GRID_NAMES`, the Lua Sources Pages option), any
  other layout `grid44`. A change while shown builds the pages again (a new epoch); a change of
  the paging size, the surface or the option builds the host pages again at the next full pass.
- **The shared selection**: chain control's (slot, page, row) is the active set; a set on the
  device asks for its first row (`request_grid_row`).
- **Display widgets**: a widget cell without input (no knob and no switch callback, e.g. Euclid
  Drums' Ring) is reported disabled.
- **Counted lists**: the core drops a list's items past a smaller count (`HostSetCount` 0 on a
  page without sets, the Lanes; fewer sets, host pages or sections); the reporter only sends
  changes, so `collect_full` forgets the items past it (the reporter's `forget`) and they are
  reported again when the count grows. (2026-12-20: before, the next page's set slots equal to
  those before the Lanes page weren't sent: the JAM's strips stayed dark until the next show.)
- **Colours** (2026-12-20): a cell in its section's colour (`gd.section_color`, the theme's
  `controlGridColors`, as the screen's Grid); **the chain's own controllers** (the chain
  controller pages and the mixer strip, `em.CHAIN_SLOTS`: `GridCell.color_index` -1) **in the
  chain's colour** (`gd.chain_rgb`: its MIDI channel's launcher colour, the theme's
  `launcherGroupColors` when it has them, as the arranger's tracks; an audio chain
  `controlGridChainColor`), their section and set colours too; the processors count their
  section colours without them. The core maps the RGB to the surface's palette (the JAM's strips).
  The screen's Grid shows them the same (`GridPagesModel.chainColor`, `accent(-1)`); the classic
  layout keeps `controlGridChainColor` for its CHAIN section.
- **Not on the surface**: a processor without pages (its empty page has no cells; the screen's
  tap opens its banks / presets).

## DrivenByMoss host pages: notifications

Status: 2026-12-20 (`zyngine/ctrldev/dbm_zynthian/notify.py`, `host_page.py`; tests/dbm
`NotifyTest`). On zynthian's screen (`SS_GUI_SHOW_MESSAGE` with `ms`: Qt's info box, Tk's
title), not on the surface (the JAM has no display, the Mk2 shows its page / set itself).

- **The mapping** (`mapping_notice`, `MAPPING_NOTICES`): after every change of what the strips /
  encoders control (the active set: up / down, the page buttons, a window move; the host page,
  the section, the chain, also from the screen; the surface switch: show on and
  `HostPageSurface`): "Strips: Helm · Osc 1 / Osc 2" (the surface's controls: "Strips" without
  pads, "Encoders" on the Mk2's 4 x 4, "Surface" on the JAM's full surface; the section,
  "Chain controls" for the chain controller pages; the active set's name), 2 s. Compared per
  full pass (surface, chain, text): values never notify.
- **A touched or turned control's value** (`value_notice`, `VALUE_NOTICES`; a function of its
  own): a strip touched (`HostPageCellTouch`) shows "Helm · Engine: Drum" (zynthian's value text,
  `gd.cell_value_text`, as the screen's cells: a selector's label, a number as the screen shows
  it), turning it "Helm · Engine: Drum → Cymbal" (the value at the touch → now), kept while the
  strip is held, 0.8 s after the release (also when the host pages hide meanwhile). Without a touch
  (the Mk2's encoders) turns closer than 1.5 s share their start value, 1.5 s. Lua widgets: none.
- **Coalesced** (`Notices`): the latest notice only, at most one every 80 ms, sent from the
  passes (rapid stepping: the last set).
- Plain functions with a switch each (no admin option yet).

## DrivenByMoss host pages: live colours and detail pages

Status: 2026-12-15 (`zyngine/ctrldev/dbm_zynthian/host_page.py`; tests/dbm
`AntonLiveTest`). The host pages keep a Grid model of their own (the driver's tick thread), so
they listen to the engine's view events too (`zynthian_engine_anton.view_listeners`, registered
once the module is loaded): the worker thread's events are kept and taken by the next pass.

- **Colours**: `"colors"` → `update_colors` on the own model; the next fast pass puts every shown
  cell's `HostCellColor` and `HostCellOn` again (the reporter's put sends only the changes: no
  dump, no epoch change). The JAM draws a pad only by its colour (the core ignores `HostCellOn`),
  so the colour carries the state: an Anton pad's page view colour as it is (Step Seq: F49500
  on, 03A598 picked, 5A5A5A off, 262626 past the length), a **toggle that is off dimmed** (30 %:
  Mini Multi, a toggle of the shared MULTI value, white when on). `HostCellOn`: a toggle's value,
  a momentary pad held, and for an Anton momentary pad in the grid (not a context button) also a
  colour that isn't a grey. A press of a pad or button puts them again too.
- **Detail pages**: `"detail"` asks for a full pass, which runs `update_detail` on the own model
  (the current slot's source). While one shows over the host page's page, the **panel's places
  hold the detail page's cells in place of the page's** (a new epoch): on a Mini section the
  active Mini row is the detail's 4 x 2 (its set named after it) and its context buttons the
  detail's (Multi, Close); on an mk2 page the panel's rows and columns (Step Seq mk2: rows 3-5,
  sets for them even below the page's rows). The placement stays; every other place is reported disabled (the page under it, dimmed on
  the JAM as in the Qt Grid). Turns, touches, resets and presses reach the detail's zctrls; the
  active row moves within the panel only (the row and set commands outside it do nothing), shared
  with the Qt Grid as any row (`request_grid_row`; without the Grid layout the own model's
  `select`); no zynthian screen is requested (its zctrls are on none).
- **Closing**: Close (the detail's own button / cell: the script closes), a press on a dimmed
  place (as a touch outside the panel), and a page or section command call
  `engine.detail_close()`; the close comes back as `"detail"`, the places return to the page's
  and the model's row, window and selected cell to where they were.
- **Long press**: a pad's press and release reach its controller as they arrive (a step pad's
  push, or a momentary pad held: the script times the hold). A release goes to the place its
  press went to even when the epoch changed meanwhile (the hold opened the detail), so nothing
  stays held.
- **Not in the protocol yet** (dbm-surface-link): a back input of the host pages (the JAM has no
  key for it in the surface; Close and the dimmed pads do it), drawing `HostCellOn` (an off pad in
  the Inactive role instead of the host's dimmed colour), a modal host page (the panel's bounds,
  so the core could frame it). See the report in zynthian-stuff results/2026-12-15-dbm-detail-issues.txt.

## Widget cells (L4 part 2)

An Electra preset's **Lua widgets** (Custom controls with a paint callback: Euclidean's PATTERNS
grid, QUICK MODE and RUN, Cartesian's STEP cells and grooves) are cells of their own, drawn from
the display lists the Anton runtime records (docs/anton-engine.md "Lua widgets"; electra-one
`docs/display-list.md`).

**Span** (`widget_span`): from the control's Electra bounds, the mk2's 6 x 6 grid over 1024 x 600
scaled to the layout's grid: columns = round(w / (1024 / columns)), rows = round(h / (600 / rows)),
at least 1 x 1, at most the grid. mk2: PATTERNS (981 x 416) 6 x 4, a 146 x 56 control 1 x 1,
Cartesian's groove (647 x 56) 4 x 1; Mini (4 x 2): PATTERNS 4 x 1.

**Placement**: the shared rules place widgets (`zyngine/anton_layout.py`, electra-one 9ba1eb0:
`Control.span`, electra-one `docs/zynthian-page-model.md` §10 rule 8); the model only puts them
into the flow (`place_widgets`) and turns the packed cells into grid cells:
- a widget is one `Control(kind "widget", span=widget_span(...))` of its Electra page's group, where
  it is in that page's order: before the next shown controller of its page, else after the last
  shown one before it; `pack_rows(screens, columns, rows, keep_paths=True)` packs it with the rest;
- **wider than a column**: on a row with room, else on the next row whole (never wrapped, like an
  envelope); the flow goes on beside it;
- **taller than a row**: starts a row at column 0, its rows taken whole: the rows under it are
  `ReservedRow`s (empty; nothing joins them, no labels); a page break never falls inside them;
  spans are clamped to the grid (a one-row grid makes a tall widget wide);
- labels: the shared rules' (the group's label over its cells); over a widget alone whose group
  is named after it, the widget's own name ("PATTERNS" over page "Patterns");
- the widget's own values are no cells (the widget is their face; they stay zctrls for MIDI learn,
  modulation and the other layouts); zynthian showing a screen of those values shows the widget;
- the model has **row spans** (`GridCell.rows` = `RowCell.rows`): `cell_at`, encoder windows,
  row stepping, selection and following count them; reserved rows have no cells and no knobs.

**Encoders**: a widget gets the encoders of the columns it spans in the active row. Each place has
the knob (potId) of the control's input in that column (column for column from the control's left
on the Electra) and in that row of its control set (pots 1-6 the upper row, 7-12 the lower; a tall
widget's third row on has none, so row stepping skips it); a 1 x 1 widget with one input: that
input. PATTERNS: row 1 quick1-6 (windows 0-3, 4-5), row 2 quick7-8. A turn is `anton_pot_control`
ANTON_POT_TURN (3 knob steps a detent; push-rotate ANTON_POT_TURN_FINE, 3 fine steps), touched before and let go 600 ms after the last turn; a Z2
encoder touch touches the knob. A widget whose script has no knob callbacks (page view `hasPotCallback`) steps its input's zctrl.

**Touch** (`GridWidgetCell` -> `GridPagesCellProxy.widgetPoint` -> `WidgetGestures`, all in
logical px, Qt's device-independent pixels, so the device pixel ratio is applied): each touch point
(MultiPointTouchArea, ids 0-9) on its own; the first finger down makes its row the active row.
- **The stream**: Down, Move, Up go to the widget's touch callback (`anton_touch_control`) in its
  logical coordinates (`toLogical`) as they come, taps and drags alike (a preset may use Move).
- **Tap vs drag**: a press that moves less than `TAP_SLOP_PX` (8) and is released within 500 ms
  is a tap: Click after the Up, or DoubleClick for a second tap within 400 ms and 24 px. Once past
  the slop it is a drag: no Click (nor after a canceled point or a press held longer).
- **A drag as a virtual knob** on a widget whose script has knob callbacks (page view
  `hasPotCallback`): the knob of the place it was pressed at (row and column, `pot_at`, as the
  encoders; a place without a knob turns nothing): `ANTON_POT_TOUCH_DOWN` when it passes the slop
  (counting from there: no jump), `ANTON_POT_TURN` knob steps while it moves, `ANTON_POT_TOUCH_UP` at
  its end. Steps: `DRAG_STEPS_PER_TURN / DRAG_PX_PER_TURN`, 72 (an encoder turn: 24 detents x 3
  steps) per 150 px, 0.48 a px (`widget_pot(..., steps=n)`); up = more; on a cell wider than tall
  also right = more, whichever of the two movements is larger. **Fine** (`ANTON_POT_TURN_FINE`,
  1/512 turn a step): while another finger rests on the cell (pressed, not past the slop);
  fingers that all drag turn their own knobs, coarse." Without multitouch there is no fine
  way yet (docs/qt-touch.md "Next"). A knob held by fingers and an encoder at
  once is touched once (one Down, one Up when the last lets go).
- **Flags**: `hasPotCallback`: drags turn knobs (and a small grip, two triangles in the cell's
  bottom right corner in `paletteWhite`, marks the cell); `hasTouchCallback` only: taps (and the
  stream); neither: display only (the engine drops the touches).
No wheel or long press on widget cells.

**Drawing**: Anton's `AntonWidget` QML item (`import AntonWidget`), its module found once
at start next to `libanton.so.1` (`qml/` beside the library: anton-ctrl's `build/qml`; the package's `/usr/lib/zynthian/qml`),
`ZYNTHIAN_LIB_DIR/qml`, `/usr/lib/zynthian/qml`, `/usr/lib/electra-one/qml`, or only
`$ZYNTHIAN_ANTON_QML` when set, and added to each QML engine's import path; an item is created
once to check it. Otherwise (logged once) `AntonWidgetPy` (zynqt/anton_widget.py) draws the
frame with `anton_widget.render()` into an image at the cell's size and device pixel ratio
(QML context `zynAntonWidget`: "native" / "python"). The frame keeps its proportions when the
cell's differ from the control's by more than 30 % (PATTERNS letterboxed), else it is stretched.

**Theme**: Electra's palette as tokens (`ThemeBase`): WHITE `paletteWhite` (the text), RED, ORANGE,
BLUE, GREEN, PURPLE `paletteRed` ... `palettePurple` (Electra's own colours; tk: Tk's on, alt2,
midi, hl, alt), the control's background `paletteBackground` (the cell's panel). Palette 16
(BACKGROUND) is exactly the cell's background (`GridWidgetCell.background`: `paletteBackground`,
the active set's `gridPagesActiveBackground` in the "background" style), in the native item and the
Python fallback alike, so a widget's literal black fill (`0x000000`, which electra-one tags as 16)
takes the cell's grey.

**Visible set and frames**: the page's widgets are watched (`anton_widget_watch`) while chain control
shows the layout, and unwatched when they leave (page, slot, layout change, chain control hidden).
New frames come from the runtime's poller thread through a queued signal; the cell takes the
engine's latest frame (`widgetFrame`, `widgetGeneration`).

Tests: `tests/unit/test_anton_widgets.py` (span 6 x 6 / 4 x 2, placement with recorded ccda557 page
views of Euclidean and Cartesian, wide and too tall widgets, knobs and encoder windows; in
ChainControl the visible set, frames from another thread, touch points and encoders, taps vs
drags, a drag's knob steps, fine, TOUCH_DOWN / UP pairing with an encoder, the flags; the Python
fallback rendering a recorded frame, its theme and mapping).

## The packing (`zyngine/anton_layout.py`)

A byte-identical copy of anton-ctrl's `tools/lv2/anton_layout.py` (c47ec16; the LV2 -> Electra
converter's rules and the row packing, `pack_rows`, §10 of the plan), without an origin note (sha256 a00c0af5…):

- controls fill rows of `columns` in zynthian's order (its screens of 4 are no blocks);
- a section (consecutive screens whose group names share a prefix before `" - "`, `": "`,
  `" | "`, else the first word) starts on a new row; a section that fits a page isn't split (it
  starts a new page), a bigger one fills pages ("Name 2", ...); page names as electra-one's
  (sections joined with "/", shortened, "+");
- a screen that is exactly an envelope (attack, decay, sustain, release or attack, decay,
  release; by the zctrl's `envelope` or by name in a group named "...env...", "ADSR", "EG") is
  one cell spanning a column per stage; it starts the next row when the row hasn't room, and
  stays plain controls on a row narrower than its stages;
- a control with a span (`Control.span`, a Lua widget, see "Widget cells") is that many columns
  wide on a row with room; a tall one starts a row at column 0 and the rows under it are
  `ReservedRow`s (`RowCell.rows`, `Cell.rows`, "rows" in `layout_json`; the 2 x 2 blocks ignore
  spans);
- file controllers (`path`) are kept (a press opens the file selector);
- a group is the zctrl's own (LV2 port groups), else the screen's title (engines without groups:
  ZynAddSubFX's "portamento time", the mixer's "level").

**Drift check**: `tests/unit/test_anton_layout.py` compares the copy with
`tests/unit/data/anton_layout_fixture.json`, made by `tools/anton_layout_fixture.py`: real
controller screens (ZynAddSubFX, FluidSynth, setBfree, the mixer from zynthian's engine
definitions, dumped in the test VM; Helm, Obxd, amsynth, Nekobi, padthv1 from their TTL through
electra-one's `lv2model`), electra-one's `tests/fixtures/layout-zynthian/` screens and widgets
(Euclidean-like, Cartesian-like, with spans) and the pages electra-one's tool makes of them (the
2 x 2 pages and the row pages on 6 x 6 and 4 x 2, with each cell's `rows`). The fixture also
records the hash of electra-one's file: the copy's shared part must be that file.

## The model (`zyngui/zynthian_grid_model.py`)

UI independent (no Qt), for the Qt layout and a later surface-link provider (DrivenByMoss, the
Electra itself). `GridModel(chain_manager, columns=6, rows=6, encoders=None)`:

- `groups` (`GridGroup`: chain_id, name, color_index, midi_chan), `slots` of the current
  group (`GridSlot`: kind `chain` / `proc` / `mixer`, processor, name), `pages_of(slot)` /
  `pages` (`GridPage`: name, rows, cells, labels, sections), `cells` of the current page
  (`GridCell`: row, column, span, zctrls (one per column), kind (`grid` kinds or `envelope`),
  name, color_index, screens);
- state: `group`, `slot`, `page`, `row` (the active row), `window` (the encoders' part of it),
  `selected` (a place: row * columns + column);
- `build(chain, processors, special)` (groups from the chain manager, slots of the chain),
  `follow(proc, screen)` / `follow(chain_page=n)` (zynthian shows a screen: the model shows the
  page and row of its first controller, unless the active row already holds one of the screen's
  controllers);
- selection (through the owner's hooks `on_group(chain_id)` and `on_screen(slot, screen)`, which
  select in zynthian and call `follow`; without hooks the model sets the active chain / the
  processor's screen itself): `group_select(i)`, `group_step`, `slot_select(i)` (where zynthian
  was: the processor's current screen), `page_select(n)`, `row_select(r, window=0)`,
  `row_step(±1)` (windows, rows, pages, slots; no wrap), `select(pos)`, `select_encoder(i)`;
- values: `turn(pos, delta, fine)` (`zctrl.nudge`), `encoder_turn(i, delta, fine)`,
  `set(pos, 0..1)` (stepped controllers to a step, logarithmic ones on their curve), `press`,
  `release`, `touch(pos, on)`, `selected_turn`, `selected_reset`; `encoder_zctrls()`;
- `poll()`: compares a snapshot of the shown controllers' values (never `zctrl.is_dirty`, which
  chain control's controller slots consume); listeners get `("structure", None)`,
  `("state", None)`, `("values", cells)`.

## Encoders and keys

- Chain control's four controller slots (`ChainControl.controllers`) hold the active row's
  window, so the V5's encoders, push-rotate fine, MIDI learn by knob push and the options by bold
  push work as in the other layouts. With 6 columns and 4 encoders a row has two windows (columns
  0-3 and 4-5; a window without controllers is skipped).
- **ARROW_UP / ARROW_DOWN** (control mode) walk the windows and rows, then the next page and
  slot (no wrap); in select mode they move chain control's page as before (the model follows).
  **ARROW_LEFT / RIGHT** change the chain (group), as before.
- **ZYNPOT 4 and 5** (no V5 knob: an encoder row of 6, e.g. a controller or CUIAs) turn columns 4
  and 5 of the active row directly.
- Chain control's page follows the model: a row (window) selects the zynthian screen of its
  first controller, so the page list, the widgets and the shared selection
  (docs/qt-control-grid.md) stay in step.

## Touch

- (the chain options side bar, via the model's `tapGroup` / `tapSlot`: activate the chain; that
  slot where zynthian last was, the selected processor without controllers: its banks /
  presets); page tabs: the page's first row; a row
  number: that row;
- cells as the grid layouts' (`GridCellTouch`): drag or wheel turns it (the active row stays),
  a tap selects its row and presses toggles / triggers / lists / files (MIDI learning: learns
  it; learning modulation: the target), a long press selects its row and opens the controller's
  **detail view** (below; the options are a button there). On an envelope the stage under the
  finger.

## Modulation (M5)

The learn UX of modulation bindings (docs/modulation.md "UX"): the logic in
`zyngui/zynthian_modulation_ui.py` (UI independent), its Qt face `zynqt/screens/modulation.py`
(`ChainControl.modulation`), QML `ModulationMarker`, `ModulationDetail`, the lanes page in
`GridPages` and the source picker in `ControlOverlays`.

**Bind a lane to a parameter in three touches** (the plan's M5 "done when"), from the Grid
layout showing the target's page:

1. **long press** the target cell: its detail view opens; the sources to add are listed at the
   right, the chain's own lanes first, then the modulation chains' sources (ZM modulators, CV
   outputs) and the other chains' lanes (each under the chain's name), each with its live value
   (moving ones framed);
2. **tap the lane**: bound at depth +0.50 (mode modulate), the binding listed above the sources;
3. **Close** (or BACK).

Checked in the compare Qt VM (electra-m4 snapshot, enterprise theme): Nekobi's Cutoff, Send LFO's
`output` lane (in a chain of its own) - 3 touches, the binding `proc:14:1.1.output -> 13/cutoff
+0.50`, the cell's marker moving.

**The indicator**: a controller with bindings gets a strip along its cell's bottom edge
(`ModulationMarker`, colour `Theme.controlGridModulation`: the theme's `midiActivity` unless a
theme sets it): dim track, the part between the base (what the cell shows) and the effective value,
a marker at the effective value. Polled at chain control's 50 ms tick (`ControllerProxy.modBound` /
`modFraction`, changed values only), in every layout: the Grid cells and the controller
column. Envelope cells: the first stage's controller only.

**The detail view** (`ModulationDetail`, over chain control; also from the controller options'
"Modulation..." in every layout):
- left: the controller as a big `ControlCell` (the theme's look; drag or wheel: the base), its MIDI
  learn binding, "Chain learn" / "Global learn" (the existing learn of its controller slot) and
  "Options..." (the controller options); shown when the controller is in one of chain control's
  four slots (a long press puts it there; a "bind to..." from a lanes page doesn't);
- right: its bindings, each a row: the source's name and live value (a tap: a ZM LFO's rate and
  shape), the depth as a bipolar fader (drag; the middle is 0, snaps there within ±0.03; wheel:
  ±0.01), "Mod" / "Set" (mode), "✕" (remove); under them, always shown, "Add Modulator"
  (SELECT: a modulation chain if there are several, the modulator picker of ADD → Modulation,
  its output bound and selected: docs/modulation.md "UX") and "Learn source..." (the learn
  mode's source stage for this controller: move a lane or a MIDI CC); then the sources not bound
  yet, a list that scrolls (a tap binds at +0.50);
- a controller that can't be modulated says why (`unsupported_reason`: file, trigger, no range,
  "<engine> doesn't take modulation ...");
- encoders while shown: 0 the base, 1 the selected binding's depth (0.01 per detent), 2 the
  selected binding; keys: ↑ ↓ the binding, ← → its depth (0.05), SELECT "Add Modulator"; BACK
  closes.

**Learn modulation** (in zynthian's learn flow): the CUIA `LEARN_MODULATION` (chain control's
`cuia_learn_modulation`), or "Modulation" on the MIDI learn banner while MIDI learning. The banner
says "Modulation learn: touch a control"; touching a cell, tapping it or turning its encoder makes
it the target (a controller without modulation: the banner says why). Then "Modulate <name>: move
a source or pick one", with the sources in a picker over the banner (moving ones framed):
- a source is picked by itself when exactly one moves once the movement history covers 0.6 s
  (`SourceTracker`: a span over 4 % of the source's range); with several moving, the one that
  starts moving next (exactly one) is picked;
- a tap on a source in the picker;
- a MIDI CC moved: a MIDI CC source (any device, its channel) is created (or reused) and bound.
The binding gets depth +0.50 and the detail view opens to adjust it. BACK or "Stop" end the mode.

**Lanes as slots**: a source processor's slot (the Anton engine:
`provides_modulation_sources`) ends with a "Lanes" page: a tile per lane with its name, how many
bindings it has, its live value (a bar from the middle for a bipolar lane). A tap: "Bind <lane>
to" - "Touch a control..." (learn modulation the other way round: the next control touched is the
target), the controllers of the lane's chain by processor, then the other chains' (under their
names), and "Remove => <target>" per existing binding. A target from the list opens its detail
view.

Not yet: the indicator on each stage of an envelope cell; the detail view's MIDI learn for a
controller outside chain control's slots; curve and range limits of a binding (the manager has
them, the UI doesn't set them); the Tk UI.

## Choosing it

`ZYNTHIAN_QT_CONTROL_LAYOUT=grid`, or Admin > User Interface > Chain Control Layout > Grid; the
Anton pages with Admin > Lua Sources Pages (shown with the Grid layout; `ZYNTHIAN_QT_GRID_ANTON` mk2 /
mini).

## Left for later

- Widget cells: MIDI learn of a widget's values from the cell; the Tk UI.
- Mini presets' 4 x 2 pages: above, "Mini presets".
- Sections of one small screen each take a row of their own (ZynAddSubFX: 11 screens of 2-4
  controllers on 10 rows); packing short sections together is a rule change for electra-one.

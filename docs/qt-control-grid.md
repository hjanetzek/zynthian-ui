# Chain control's page grid model and the shared selection

Status: 2026-12-19. `zyngui/zynthian_control_grid_data.py`: chain control's controller pages as
a grid of cells (UI independent) and the selection chain control shares with controller drivers
(DrivenByMoss's host pages). The Qt UI's layouts that drew this grid on the screen (`grid4x6`,
`grid8x6`: `ControlGrid.qml`, `zynqt/screens/control_grid.py`) were removed on 2026-12-19; chain
control's layouts are now `v5` (the page list and four controllers in a column) and the Grid
layout (`grid`: docs/qt-grid-layout.md). The model's `grid4x6` / `grid8x6` layouts
stay: DrivenByMoss's host pages use them for surfaces that aren't in Grid mode.

## The model (`zyngui/zynthian_control_grid_data.py`)

UI independent (no Qt, no Tk). Its consumer is DrivenByMoss's zynthian adapter, which maps it onto
a controller's pad grid (the Maschine JAM's host pages, below); the Qt UI builds its page list with
`chain_page_items` and passes the theme's section colours.

- `GridPage(key, title, section, section_index, zctrls, empty, kind, color_index)`: one
  controller page; `kind` "chain" (a chain controller page), "proc" or "empty"; `color_index` -1
  for the chain controllers (their own colour), else the processor sections counted from 0
  without them.
- `LAYOUTS`: `GridLayout(name, columns, rows, pages_per_row)` for `grid4x6` (one page a row),
  `grid8x6` (two pages a row): the host pages' surface shapes.
- **Pages without Qt**: `chain_page_items(chain, processors, current_processor)` is chain
  control's page list (`PageItem(title, separator, header, data)`: the chain controllers' pages
  first under "CHAIN" (data `("chain", None, (page, zctrls))`), each processor's controller
  screens under its name (`("proc", processor, screen index)`), a processor without screens as
  one selectable header (`("empty", processor, 0)`)) and the row of the chain controller page
  shown (`zctrl_pages.shown`), else of the current processor's current screen;
  `grid_pages(items)` its `GridPage`s (also from the Qt UI's entry dicts) and each page's row;
  `chain_pages(...)` both at once with the selected page's index. The Qt screen builds its page
  list with them, so a driver's page indices are the screen's.
- **Section colours**: `page_color(page)` / `section_color(color_index)` (RGB, wrapping as
  the Qt cells' accent): -1 the chain controllers' `controlGridChainColor`, else the
  theme's `controlGridColors`. `Main.qml` passes them on every QML load
  (`ChainControl.setThemeGridColors` -> `set_section_colors`, `setThemeChainColor` ->
  `set_chain_color`); without it `ThemeBase`'s defaults (`DEFAULT_SECTION_COLORS`,
  `DEFAULT_CHAIN_COLOR`, the same as in `ThemeBase.qml`: keep both in step).
- `ControlGrid(layout, paged=False)`: `pages`, `layout`, `first_row` (the window), `selected` (a page index),
  `selected_row`, `selected_half`, `selected_zctrl` (the anchor: the selected page's first
  controller, for views with other row widths), `cells` (rows × columns `GridCell`s in reading
  order; cell id = row · columns + column).
- `GridCell`: `row`, `column`, `id`, `slot` (0-3 in its page), `page` (-1: none), `zctrl`, and
  `kind` (`empty`, `float`, `integer`, `list`, `toggle`, `trigger`, `path`), `name`, `value`,
  `value_text` (the zctrl's label for its value), `fraction` (0..1), `items` (a list's labels and
  values), `enabled` (has a controller, not read-only). The functions behind them (`cell_kind`,
  `cell_value_text`, `cell_fraction`, `cell_origin`, `cell_list_index`, `cell_items`) are shared
  with the Qt cells (the Grid layouts' `ControlCell`).
- Events (`add_listener(cb)`): `("structure", None)` pages, layout or window changed (cells hold
  other controllers), `("state", None)` only the selection changed, `("values", cells)` from
  `poll(watcher)`.
- **Values are compared, not flagged**: `ValueWatcher` (one per consumer) remembers each cell's
  controller and value and returns the changed cells. The model never reads or resets
  `zctrl.is_dirty`: chain control's four controller slots consume that flag (as before), and two
  consumers of it would steal each other's updates. Cost: 48 comparisons per 50 ms tick.
- The selected cell: `selected_slot` (0-3 in the selected page, -1 none), `selected_cell` (its
  id, -1 when not shown), `select_slot(slot)`, `select(page, slot=None)` (None: the page's first
  controller, `first_slot(page)`). `paged=True` moves the window by whole windows (`first_row` a
  multiple of `rows`, the last window may be partly empty: a controller's pages); `window`,
  `window_count`, `first_page`, `shown_pages`.
- Input methods: `select_page`, `select_row`, `select_cell` (through `on_select` when the owner
  set it: chain control selects the page and the model follows), `turn(cell, delta, fine)` (an
  encoder's detent: `zctrl.nudge`), `turn_travel(cell, delta, fine)`, `press(cell)`, `release`,
  `touch`, `set_default`.
- **`turn_travel`**: a strip's or fader's travel. The normalized value moves by delta / 127
  (`TRAVEL`; fine: a tenth, `FINE`), so a swipe over the whole strip is the whole range;
  logarithmic controllers in their logarithmic scale (as `nudge`). Stepped controllers
  (`cell_steps`: lists' and toggles' ticks, toggles' two values, integer ranges) accumulate the
  travel and step one value per 1 / (values - 1); the rest is kept per controller and dropped
  when the direction turns, the value was changed elsewhere, or after a detent `turn`. Triggers
  and file controllers don't move.
- Not thread safe: use it from the GUI thread.

## The shared selection (`shared_selection`)

Chain control's selection is shared with other consumers (DrivenByMoss's host pages:
`dbm_zynthian/host_page.py` in the drivenbymoss-rust repository, doc/HOST_PAGE_PLAN.md §12).
The screen owns it; a consumer shows it and asks for changes.

- **State** (`Selection(chain, page, slot, first_row, rows, layout)`): the chain (`chain_id`),
  the selected page (its index in `chain_pages`), the selected cell (slot), a grid window
  (`first_row`, `rows`, `layout`; chain control reports none: 0, 0, "", since no layout of it
  scrolls a grid of pages by rows). `shared_selection.get(chain_id)`
  from any thread: the state if it is that chain's, else None (the consumer then uses
  `chain_pages`' default, as the screen would when it builds that chain).
- **Signals** (zynsigman `S_GUI`, sent directly from the GUI thread for every change, whatever
  its origin: touch, encoders, the page list, a driver): `SS_GUI_CONTROL_GRID_PAGE` (chain, page,
  slot), `SS_GUI_CONTROL_GRID_CELL` (chain, page, slot), `SS_GUI_CONTROL_GRID_WINDOW` (chain,
  first_row, rows, layout). Receivers on other threads only take note (DrivenByMoss: the next
  pass reads the state).
- **Requests** (any thread): `request_page(chain, page)` (its first controller the cell),
  `request_cell(chain, page, slot)`, `request_open(chain, page)` (as a tap on the page's header,
  `pageTapped`: selects it; on the selected page of a processor without pages, e.g. a
  soundfont player without soundfont or the audio player without a file, opens its banks /
  presets; the JAM sends it for a press on such a page's cells, which have no controllers),
  `request_window(chain, first_row)` (chain control ignores it: it shows no window); `request_show(chain)`: chain control of the active chain
  to the front if it isn't shown (the JAM switching to the host's pages or navigating them; not
  over a menu, a dialog, the keyboard, the file selector, a move or the busy screen; a page
  request right after it puts it on the driver's page); `owner_shown()`: chain control is on screen (a driver
  that moves the screen with its own selection, the adapter's device pages, does it only then);
  `request_zctrl_assign(chain, zctrl, slot)`: a chain controller slot (docs/chain-controller-pages.md). The owner
  (`ChainControl.grid_selection_request`) posts them to the GUI thread (`GuiCaller.run`); one for
  another chain than the active one is dropped. Not shown, or built for another chain: the
  screen builds the active chain's pages first. A page request goes through `setPage` (the same
  path as the page list: the processor becomes current, its screen index is set), so a
  driver's selection is always on screen. Without an owner (the Tk UI) a request is applied to the state at once (an open only
  selects). An exception in a page's widget (`_set_widget`) is logged and the page still
  selected and reported (it was the audio player without a file: KeyError 'zoom').
- **The selected cell** on the screen (`ChainControl.cell`): set to the page's first controller
  by every page change, and to a slot when its controller is turned or touched: the four
  encoders (`zynpot`), the controller column's touch (`ControllerProxy`: nudge, toggle, set_abs,
  touch).
- The Qt side: `ChainControl` reports in `setPage` / `_build` (page and cell), `set_cell`
  (cell), `report_window` (layout changes: always no window). Tests: `tests/unit/test_control_grid_data.py` (the
  model), `tests/unit/test_qt_control_grid_selection.py` (the screen with a real
  `ChainControl`).
- **The Grid layout's active row** (`GridRow(chain, slot, page, row, layout)`, docs/qt-grid-layout.md):
  `ChainControl.report_grid_row` reports its Grid model's slot, page (of the slot) and row with
  the layout's name (the reported name: "grid44", "grid44-mini"; "" and -1s in other layouts) on every structure / state
  event of the model and every layout change; `SS_GUI_CONTROL_GRID_ROW` (chain, slot, page, row,
  layout); `grid_row(chain_id)` reads it. `request_grid_row(chain, slot, page, row)`: the owner
  shows the row (`GridModel.show_row`: the row's screen with it) while a Grid layout is shown,
  else drops it; without an owner it is reported at once (layout ""). DrivenByMoss's Grid mode
  (`host_page.py`, a surface of rows of 6: the Maschine JAM's strips, the Maschine mk2) builds
  its own GridModel of the chain (6 x 6) and shares the row only with the "grid" layout; else it
  keeps its own row, following the selected page. Tests: `tests/unit/test_qt_grid_layout.py`
  (`test_shared_grid_row`), `tests/dbm/test_host_page.py` (`GridModeTest`).

## Chain types (checked 2026-11-25 in the QEMU VM, then with the grid8x6 screen layout, with the adapter's reports)

Every chain type has its pages on the screen and in the host pages, the same ones: the mixer
strip is a processor of the chain (zynmixer `MI` for the chains with audio, `MR` for the main
chain and the mixbuses, in its audio slots), so its pages (`level`: gain, level, balance;
`toggles`: mute, solo, PFL, A/B; `signal`; `recorder`; one `send n - <mixbus>` page per mixbus,
level and pre/post; the main chain's `global` and `aux`) come with `chain.get_processors()`:

| Chain | Sections (pages) |
| --- | --- |
| instrument (FluidSynth without soundfont) | FluidSynth (empty), Mixer (level, toggles, signal, recorder, sends) |
| main | Mixer (level, toggles, signal, global, aux, recorder) |
| mixbus | Mixer (level, toggles, signal, recorder) |
| Pure Data (no patch), audio player (no file) | PureData / AudioPlayer (empty), Mixer (…, sends) |
| audio input | Mixer (…, sends) |
| clippy (clip launcher) | Clip Launcher (Clip: file, mode, record), Mixer (…, sends) |
| MIDI-only chain, empty chain | none (no processor, no chain controllers): `exists` with no pages |

Selection (page and cell, from the screen or a driver), presses (mute, solo, record toggles)
and `turn_travel` (level) work on all of them.

## Left for later

- Other sizes (e.g. 6 or 8 columns with other page arrangements): add a `GridLayout` and, if a
  page should not be one row, a placement rule in `ControlGrid._fill` / `page_at`.
- Mapping the grid onto a control surface: done for DrivenByMoss's host pages (the JAM, see the
  shared selection above). MIDI-only and empty chains have no pages (nothing on the screen
  either); a page for them (the chain's MIDI options, or chain controllers) would be an idea. The JAM's touch (`HostPageCellTouch`) could later show the page's
  widget (`gridWidgetPoke`).
- A per-zctrl change signal (the grid polls by value, which also sees engines that write
  `zctrl.value` directly).

# Chain control as Electra-like pages (Qt UI)

Status: M1 of electra-one's `docs/zynthian-page-model.md` (2026-12-02): the page model and the
`electra` layout of chain control, processors, the mixer strip and the chain controllers; checked
in the QEMU VM (800x480, tk theme) with the KR-106 (LV2), ZynAddSubFX, the mixer strip and a
chain controller page.
M5 (2026-12-02): the modulation learn UX (below, "Modulation"), checked in the compare Qt VM with
the Electra source engine (Send LFO's lane on Nekobi).
Native placement (2026-12-03): Electra sources in their own grid places, colours and groups (below).
Page view groups (2026-12-03): the groups from the page view (electra-one 6d0fe2e), live, with
their variant (below, "Native placement").
Widget drags (2026-12-03): a drag on a widget cell with knob callbacks as a virtual knob (below,
"Widget cells", Touch).

A layout of chain control next to `v5`, `grid4x6` and `grid8x6` (docs/qt-control-grid.md), not a
screen of its own: navigation, encoder pushes, MIDI learn, the controller options, the side chain
(select mode) and the page widgets are chain control's.

| Layout | Grid | Encoders |
|---|---|---|
| `electra` | 6 columns x 6 rows (the Electra One mk2's: 3 control sets of 2 rows) | the active row; zynthian's 4: columns 0-3, then 4-5 |
| `electra4x2` | 4 x 2 (the Mini's; experimental, its own encoder mapping comes later) | the active row (4 columns: one window) |

## What it shows

- **The group bar**: the chains in zynthian's order (title and MIDI channel), the active one lit,
  each with a colour of the theme's `controlGridColors` at its bottom edge.
- **The slot tiles** of the active chain: "Chain" (the chain controllers' pages, when there are
  any: docs/chain-controller-pages.md), the processors in chain order, "Mixer" (the chain's mixer
  strip, zynmixer `MI` / `MR`).
- **The page tabs** of the current slot (only with more than one page).
- **The page**: rows of cells; above each row a label band (runs of a group's cells: the group's
  name, a line in its section's colour); at the left the row numbers (control sets of two rows
  shaded alike, the active row lit in `select`); the active set undimmed, the rest dimmed (below
  "Active row"); the selected cell with the grid's `controlGridCurrent` frame.
- **Cells** (Electra sources: in the Electra's own places, below "Native placement"): the grid layouts' `ControlCell` (themed: every theme's cell look applies), and
  `ElectraEnvelopeCell` for an envelope: one cell over a column per stage (A, D, S, R or A, D, R),
  the curve across the top, each stage's name and value in its column, so each stage stays under
  its encoder.
- **Active row** (the Electra's dim / highlight of the active control set, firmware
  `PageView`): what the active row's encoders drive is the active set, everything else is dimmed.
  A control is active when one of the active row's encoder places (the encoder window's columns
  on the active row) is one of its places: on native pages the page view's knobs, on packed pages
  the window's cells; a widget spanning rows (PATTERNS, Send LFO's scope) is active as a whole
  when the active row is one of its rows. A group (a native page's group label or frame, a packed
  page's label) is active when it frames an active cell, by geometry (model `cell_active`,
  `active_cells`, `area_active`, `labels_active`; QML `ElectraCellProxy.selected`,
  `labelsActive`). Inactive cells (their content, Lua widgets included) and groups are drawn at
  `electraDimOpacity` (0.45); the row number keeps its accent, there is no window frame. Tokens:
  `electraActiveStyle` "dim" (default) or "background" (the Electra's alternative: nothing dimmed,
  the active cells on `electraActiveBackground`, the panel tinted lighter), `electraDimMs` (80 ms
  fade with animations on, else at once). Touch selection, row stepping and row taps move the
  active row; the set follows. Not shown in select mode or on an empty or lanes page.
- **Widgets**: a page's widget (filter, plugin widgets, ...) shows over the active row for
  `controlGridWidgetMs` after a change, as in the grid layouts (not for the envelope widget: the
  envelope cell shows it). Third-party widgets of the widget shim keep their placement (an
  "overlay" one covers the layout, as it covers the grid).

## The packing (`zyngine/electra_layout.py`)

A byte-identical copy of electra-one's `tools/lv2/electra_layout.py` (9ba1eb0; the LV2 -> Electra
converter's rules and the row packing, `pack_rows`, §10 of the plan) under an origin note:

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

**Drift check**: `tests/unit/test_electra_layout.py` compares the copy with
`tests/unit/data/electra_layout_fixture.json`, made by `tools/electra_layout_fixture.py`: real
controller screens (ZynAddSubFX, FluidSynth, setBfree, the mixer from zynthian's engine
definitions, dumped in the test VM; Helm, Obxd, amsynth, Nekobi, padthv1 from their TTL through
electra-one's `lv2model`), electra-one's `tests/fixtures/layout-zynthian/` screens and widgets
(Euclidean-like, Cartesian-like, with spans) and the pages electra-one's tool makes of them (the
2 x 2 pages and the row pages on 6 x 6 and 4 x 2, with each cell's `rows`). The fixture also
records the hash of electra-one's file: the copy's shared part must be that file.

## The model (`zyngui/zynthian_electra_model.py`)

UI independent (no Qt), for the Qt layout and a later surface-link provider (DrivenByMoss, the
Electra itself). `ElectraModel(chain_manager, columns=6, rows=6, encoders=None)`:

- `groups` (`ElectraGroup`: chain_id, name, color_index, midi_chan), `slots` of the current
  group (`ElectraSlot`: kind `chain` / `proc` / `mixer`, processor, name), `pages_of(slot)` /
  `pages` (`ElectraPage`: name, rows, cells, labels, sections), `cells` of the current page
  (`ElectraCell`: row, column, span, zctrls (one per column), kind (`grid` kinds or `envelope`),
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

- group bar: activate the chain; slot tiles: that slot where zynthian last was (the selected
  processor without controllers: its banks / presets); page tabs: the page's first row; a row
  number: that row;
- cells as the grid layouts' (`ElectraCellTouch`): drag or wheel turns it (the active row stays),
  a tap selects its row and presses toggles / triggers / lists / files (MIDI learning: learns
  it; learning modulation: the target), a long press selects its row and opens the controller's
  **detail view** (below; the options are a button there). On an envelope the stage under the
  finger.

## Modulation (M5)

The learn UX of modulation bindings (docs/modulation.md "UX"): the logic in
`zyngui/zynthian_modulation_ui.py` (UI independent), its Qt face `zynqt/screens/modulation.py`
(`ChainControl.modulation`), QML `ModulationMarker`, `ModulationDetail`, the lanes page in
`ElectraLayout` and the source picker in `ControlOverlays`.

**Bind a lane to a parameter in three touches** (the plan's M5 "done when"), from the electra
layout showing the target's page:

1. **long press** the target cell: its detail view opens; the sources to add are listed at the
   right, the chain's own lanes first, then the other chains' lanes (under the chain's name), the
   LFOs, the MIDI CC sources, each with its live value (moving ones framed);
2. **tap the lane**: bound at depth +0.50 (mode modulate), the binding listed above the sources;
3. **Close** (or BACK).

Checked in the compare Qt VM (electra-m4 snapshot, enterprise theme): Nekobi's Cutoff, Send LFO's
`output` lane (in a chain of its own) - 3 touches, the binding `proc:14:1.1.output -> 13/cutoff
+0.50`, the cell's marker moving.

**The indicator**: a controller with bindings gets a strip along its cell's bottom edge
(`ModulationMarker`, colour `Theme.controlGridModulation`: the theme's `midiActivity` unless a
theme sets it): dim track, the part between the base (what the cell shows) and the effective value,
a marker at the effective value. Polled at chain control's 50 ms tick (`ControllerProxy.modBound` /
`modFraction`, changed values only), in every layout: electra, grid4x6/8x6 and the controller
column. Envelope cells: the first stage's controller only.

**The detail view** (`ModulationDetail`, over chain control; also from the controller options'
"Modulation..." in every layout):
- left: the controller as a big `ControlCell` (the theme's look; drag or wheel: the base), its MIDI
  learn binding, "Chain learn" / "Global learn" (the existing learn of its controller slot) and
  "Options..." (the controller options); shown when the controller is in one of chain control's
  four slots (a long press puts it there; a "bind to..." from a lanes page doesn't);
- right: its bindings, each a row: the source's name and live value (a tap: an LFO's rate and
  shape), the depth as a bipolar fader (drag; the middle is 0, snaps there within ±0.03; wheel:
  ±0.01), "Mod" / "Set" (mode), "✕" (remove); under them the sources not bound yet (a tap binds
  at +0.50), "+ New LFO" (a built-in LFO, 1 Hz sine, bound), "Learn source..." (the learn mode's
  source stage for this controller: move a lane or a MIDI CC);
- a controller that can't be modulated says why (`unsupported_reason`: file, trigger, no range,
  "<engine> doesn't take modulation ...");
- encoders while shown: 0 the base, 1 the selected binding's depth (0.01 per detent), 2 the
  selected binding; BACK closes.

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

**Lanes as slots**: a source processor's slot (the Electra source engine:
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

`ZYNTHIAN_QT_CONTROL_LAYOUT=electra` (or `electra4x2`), or Admin > User Interface > Chain Control
Layout > Electra 6x6 / Electra Mini 4x2.

## Left for later

- The Mini's own mapping for the V5 (§10: the 4 encoders on a row of 4); the 4x2 layout is there
  but not tuned (texts, header height).
- Sections of one small screen each take a row of their own (ZynAddSubFX: 11 screens of 2-4
  controllers on 10 rows); packing short sections together is a rule change for electra-one.

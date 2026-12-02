# Chain control as Electra-like pages (Qt UI)

Status: M1 of electra-one's `docs/zynthian-page-model.md` (2026-12-02): the page model and the
`electra` layout of chain control, processors, the mixer strip and the chain controllers; checked
in the QEMU VM (800x480, tk theme) with the KR-106 (LV2), ZynAddSubFX, the mixer strip and a
chain controller page.
Not yet: Electra sources (M4), modulation bindings (M2), the detail view and learn UX (M5).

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
  shaded alike, the active row lit); the active row's encoder window framed (`frameActive`); the
  selected cell with the grid's `controlGridCurrent` frame.
- **Cells**: the grid layouts' `ControlCell` (themed: every theme's cell look applies), and
  `ElectraEnvelopeCell` for an envelope: one cell over a column per stage (A, D, S, R or A, D, R),
  the curve across the top, each stage's name and value in its column, so each stage stays under
  its encoder.
- **Widgets**: a page's widget (filter, plugin widgets, ...) shows over the active row for
  `controlGridWidgetMs` after a change, as in the grid layouts (not for the envelope widget: the
  envelope cell shows it). Third-party widgets of the widget shim keep their placement (an
  "overlay" one covers the layout, as it covers the grid).

## The packing (`zyngine/electra_layout.py`)

A copy of electra-one's `tools/lv2/electra_layout.py` (the LV2 -> Electra converter's rules) with
a **row-packing** section (`pack_rows`), zynthian's until electra-one has the mode (§10 of the
plan):

- controls fill rows of `columns` in zynthian's order (its screens of 4 are no blocks);
- a section (consecutive screens whose group names share a prefix before `" - "`, `": "`,
  `" | "`, else the first word) starts on a new row; a section that fits a page isn't split (it
  starts a new page), a bigger one fills pages ("Name 2", ...); page names as electra-one's
  (sections joined with "/", shortened, "+");
- a screen that is exactly an envelope (attack, decay, sustain, release or attack, decay,
  release; by the zctrl's `envelope` or by name in a group named "...env...", "ADSR", "EG") is
  one cell spanning a column per stage; it starts the next row when the row hasn't room, and
  stays plain controls on a row narrower than its stages;
- file controllers (`path`) are kept (a press opens the file selector);
- a group is the zctrl's own (LV2 port groups), else the screen's title (engines without groups:
  ZynAddSubFX's "portamento time", the mixer's "level").

**Drift check**: `tests/unit/test_electra_layout.py` compares the copy with
`tests/unit/data/electra_layout_fixture.json`, made by `tools/electra_layout_fixture.py`: real
controller screens (ZynAddSubFX, FluidSynth, setBfree, the mixer from zynthian's engine
definitions, dumped in the test VM; Helm, Obxd, amsynth, Nekobi, padthv1 from their TTL through
electra-one's `lv2model`) and the pages electra-one's tool makes of them (the 2 x 2 pages; the
row pages from this copy until electra-one has `pack_rows`: then regenerate). The fixture also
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
  it), a long press selects its row and opens the controller's options. On an envelope the
  stage under the finger.

## Choosing it

`ZYNTHIAN_QT_CONTROL_LAYOUT=electra` (or `electra4x2`), or Admin > User Interface > Chain Control
Layout > Electra 6x6 / Electra Mini 4x2.

## Left for later

- The Mini's own mapping for the V5 (§10: the 4 encoders on a row of 4); the 4x2 layout is there
  but not tuned (texts, header height).
- Long press detail view, modulation bindings and lane picker (M5); sources as slots (M4).
- Sections of one small screen each take a row of their own (ZynAddSubFX: 11 screens of 2-4
  controllers on 10 rows); packing short sections together is a rule change for electra-one.

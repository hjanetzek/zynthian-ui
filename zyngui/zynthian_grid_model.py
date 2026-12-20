"""The Grid page model of chain control (GridModel): chains as groups, their
processors (and chain controllers) as slots, each slot's controllers on pages of a grid of
`rows` x `columns` cells (6 x 6 as the Electra One mk2, 4 x 2 as the Mini), and a row of
encoders driving the active row. UI independent (no Qt, no Tk): the Qt UI's "grid" layout of
chain control draws it, a later surface-link provider can wrap it. electra-one
docs/zynthian-page-model.md §2, §9, §10; zynthian-ui docs/qt-grid-layout.md.

- **Groups** (GridGroup): one per chain, in zynthian's chain order (name, colour index, MIDI
  channel). Rebuilt by build() (the owner calls it on chain changes).
- **Slots** (GridSlot) of the current group: the chain controllers' pages (when the chain
  has any, docs/chain-controller-pages.md), then the chain's processors in chain order
  (chain.get_processors(): MIDI tools, the synth, audio effects, the mixer strip). Built for the
  current group only, kept until build().
- **Pages** (GridPage) of a slot: its controller screens, row-packed by the shared layout
  rules (zyngine.anton_layout.pack_rows: controls fill rows in zynthian's order, a section
  starts a new row, an envelope screen is one cell spanning its stages); a slot without
  controllers has one empty page.
- **Native pages**: an Anton source's slot (its engine's get_anton_pages()) on the 6 x 6 grid
  has the Electra's own pages instead (build_native_pages): each control at its page view cell
  and span, empty places empty, its colour (GridCell.color), the preset's groups
  (GridPage.groups). Other grids keep the packing.
- **Lanes**: a source processor's slot (its engine's provides_modulation_sources: the Anton
  engine) ends with a "Lanes" page (PAGE_LANES, no cells): the UI lists its lanes
  (zyngui.zynthian_modulation_ui.lanes_of) with their live values and "bind to...".
- **Cells** (GridCell): the page's cells; each column of a cell has one controller (an
  envelope cell one per stage). Input addresses a place: `pos` = row * columns + column.
- **Widget cells** (KIND_WIDGET): the Lua widgets of an Electra preset (the processor's engine's
  get_anton_widgets(): Custom controls with a paint callback), drawn from the engine's display
  lists. Their span comes from their Electra bounds (widget_span: the mk2's 6 x 6 grid over
  1024 x 600, scaled to the model's grid), so a cell may span rows (`rows`). Each widget is a
  Control with that span in the flow of its page's controllers (at its place in the Electra
  page's order, place_widgets), and the shared rules place it (pack_rows: a wide one on a row
  with room, else the next row whole; a tall one from column 0 of a row, the rows under it
  reserved, never split by a page break). The widget's own values aren't cells (the widget is
  their face). Encoders: the widget gets those of the columns it spans in the active row, each
  the knob (potId) of the control's input for that column (widget_pot).
- **State** follows zynthian: the current group is the active chain, the current slot the
  current processor (or the chain controllers), the current page and the active row the ones
  holding the controller screen chain control shows (follow()). The model's own selections
  (group_select, slot_select, page_select, row_select, row_step) go through the owner's hooks
  (on_group(chain_id), on_screen(slot, screen)), which select in zynthian and call follow();
  without hooks the model applies them itself (chain manager, processor screen index).
- **Encoders**: `encoders` of them (default: columns) drive the active row; with fewer encoders
  than columns the row has windows of `encoders` columns (zynthian's 4 V5 encoders on a row of
  6: columns 0-3, then 4-5), row_step() walks the windows, then the rows, pages and slots.
- **Change notification**: listeners get ("structure", None) (groups, slots, pages, the page
  shown), ("state", None) (the active row, window or selected cell), ("values", [GridCell])
  from poll(). Values are compared with a snapshot of the shown cells (never zctrl.is_dirty,
  which chain control's controller slots consume).

Not thread safe: use it from the GUI thread.
"""

import logging
import math
from collections import namedtuple

from zyngine import anton_layout as el
from zyngui import zynthian_control_grid_data as gd
from zyngine import zynthian_ctrl_paging as paging
from zyngui.zynthian_modulation_ui import provides_lanes

GridSize = namedtuple("GridSize", "name columns rows")

# The grids: the Electra One mk2's (6 x 6, 3 control sets of 2 rows) and the Mini's (4 x 2)
SIZES = {
    "mk2": GridSize("mk2", 6, 6),
    "mini": GridSize("mini", 4, 2),
}

DETAIL_POS = 1000           # shown_positions: a detail page's places from here
KIND_ENVELOPE = "envelope"
KIND_WIDGET = "widget"      # a Lua widget of an Electra preset (the processor's engine draws it)
PAGE_CONTROLS = "controls"
PAGE_LANES = "lanes"        # a source processor's lanes (its modulation sources), live values
SLOT_CHAIN = "chain"        # the chain controllers' pages
SLOT_PROC = "proc"
SLOT_MIXER = "mixer"        # the chain's mixer strip (zynmixer MI / MR)
CHAIN_SLOTS = (SLOT_CHAIN, SLOT_MIXER)  # the chain's own controllers: in the chain's colour
CHAIN_COLOR_INDEX = -1      # GridCell.color_index of the chain's own controllers (gd.chain_rgb)


# Controllers as the layout rules' neutral Controls

def _number(x, default):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else default


def zctrl_control(zctrl, screen_title, screen):
    """A zctrl as an anton_layout.Control (its zctrl and screen index attached): its kind
    (gd.cell_kind), range, list points; the group: the zctrl's own (LV2 port groups), else the
    screen's title (engines without groups: ZynAddSubFX's "portamento time", ...)"""
    kind = gd.cell_kind(zctrl)
    points = []
    if kind == gd.KIND_LIST:
        points = [(v, label) for label, v in gd.cell_items(zctrl)]
    lo, hi = _number(zctrl.value_min, 0.0), _number(zctrl.value_max, 1.0)
    gsym = getattr(zctrl, "group_symbol", None)
    gname = getattr(zctrl, "group_name", None)
    if gsym in (None, "", "params") or not gname:
        gkey = gname = screen_title
    else:
        gkey = gsym
    control = el.Control(gd.cell_name(zctrl) or zctrl.symbol, zctrl.symbol, kind, lo, hi,
                         points=points, logarithmic=bool(getattr(zctrl, "is_logarithmic", False)),
                         envelope=getattr(zctrl, "envelope", None) or None, group_name=gname)
    control.zctrl = zctrl
    control.screen = screen
    control.group_key = gkey
    return control


def processor_screens(proc):
    """A processor's controller screens as the layout rules take them: [(title, group key, group
    name, [Control])]; a screen's group: its first controller's"""
    out = []
    try:
        screens = proc.get_ctrl_screens()
    except Exception as e:
        logging.error(f"controller screens of {proc}: {e}")
        return out
    for j, title in enumerate(screens):
        try:
            zctrls = proc.get_ctrl_screen(title)
        except Exception:
            zctrls = []
        controls = [zctrl_control(z, title, j) for z in zctrls if z is not None]
        if controls:
            out.append((title, controls[0].group_key, controls[0].group_name, controls))
    return out


def chain_screens(zpages):
    """The chain controllers' named pages as screens (gaps left out)"""
    out = []
    for i, page in enumerate(list(zpages.pages)):
        controls = [zctrl_control(z, page.name, i) for z in zpages.zctrls(i) if z is not None]
        for c in controls:
            c.group_key = c.group_name = page.name
        if controls:
            out.append((page.name, page.name, page.name, controls))
    return out


# Widgets (Lua widgets of an Electra preset)

ELECTRA_GRID = (6, 6)
POT_COLUMNS = 6                 # the mk2's knobs: pots 1-6 the upper row of a control set, 7-12 the lower


# The mk2's control grid: 6 x 6 cells, a column every 167 pixels, a row every 90 (rows at
# y = 28, 118, ..., 478; electra-one eproj_convert.py)
MK2_GRID = 6
MK2_PITCH = (167.0, 90.0)


def widget_span(bounds, columns=6, rows=6, span=None):
    """(columns, rows) a widget spans in a grid of columns x rows: the page view's span (the
    firmware's own, on the mk2's 6 x 6; authoritative) or, without one, its bounds [x, y, w, h] at
    the mk2's pitch; scaled from 6 x 6 to the grid, rounded, at least 1 x 1, at most the grid"""
    c = r = None
    if isinstance(span, dict):
        try:
            c, r = float(span.get("columns", 1)), float(span.get("rows", 1))
        except (TypeError, ValueError):
            c = r = None
    if c is None:
        try:
            c, r = float(bounds[2]) / MK2_PITCH[0], float(bounds[3]) / MK2_PITCH[1]
        except (TypeError, ValueError, IndexError):
            return 1, 1
        c, r = math.floor(c + 0.5), math.floor(r + 0.5)
    return (max(1, min(columns, int(math.floor(c * columns / MK2_GRID + 0.5)))),
            max(1, min(rows, int(math.floor(r * rows / MK2_GRID + 0.5)))))


def widget_pot(widget, span, rows, row_offset, column_offset, pot_columns=POT_COLUMNS):
    """The knob (potId 1-12) of a widget cell's place (row_offset, column_offset within the cell of
    span columns x rows), None: the control's input whose knob sits in that column of the control
    on the Electra (column for column from the left) and in that row of its control set (pots
    1-6 the upper row, 7-12 the lower; a control set has two rows, so a tall widget's third row on
    has none). pot_columns: knobs a row (the mk2's 6; an Electra One Mini preset's 4: pots 1-4
    the upper row, 5-8 the lower). A 1 x 1 cell with one input: that input."""
    pots = [i.get("potId") for i in widget.get("inputs") or [] if isinstance(i.get("potId"), int)]
    if not pots or not (0 <= row_offset < rows and 0 <= column_offset < span):
        return None
    cell = widget.get("cell") or {}
    espan = max(1, int((widget.get("span") or {}).get("columns", 1) or 1))
    erow = max(0, int(cell.get("row", 1) or 1) - 1)
    # the cell's columns over the control's: one for one from its left (a narrower grid's cell
    # reaches its first knobs), spread when the cell is wider than the control
    offset = column_offset if span <= espan else column_offset * espan // span
    ecol = max(0, int(cell.get("column", 1) or 1) - 1) + min(espan - 1, offset)
    pot_row = erow % 2 + row_offset
    if pot_row < 2 and ecol < pot_columns:
        pot = pot_row * pot_columns + ecol + 1
        if pot in pots:
            return pot
    if span == 1 and rows == 1 and len(pots) == 1:
        return pots[0]
    return None


def widget_control(widget, screen, group_key, group_name, columns, rows):
    """A widget as a Control of the layout rules' flow: span its widget_span(), group its page's"""
    control = el.Control(widget.get("name") or "Widget", f"widget{widget['control']}", KIND_WIDGET,
                         group_name=group_name, span=widget_span(widget.get("bounds"), columns, rows, widget.get("span")))
    control.zctrl = None
    control.screen = screen
    control.group_key = group_key
    control.widget = widget
    return control


def place_widgets(screens, widgets, columns, rows):
    """The processor's screens ([(title, group key, group name, [Control])]) with its widgets put
    in as Controls with a span (widget_control), for the shared rules' row packing (pack_rows: a
    wide one on a row with room, a tall one from column 0 of a row with its rows reserved). A
    widget goes where it is in its Electra page's order: before the shown controller after it on
    its page (widget["before"]), else after the one before it (widget["after"]), else first. The
    widgets' own values are left out."""
    drop = {sym for w in widgets for sym in w.get("symbols") or ()}
    tokens = []     # [(screen index, title, gkey, gname), Control]
    value_screens = {}  # a widget value's symbol => its zynthian screen
    for title, gkey, gname, controls in screens:
        for c in controls:
            if c.symbol in drop:
                value_screens[c.symbol] = c.screen
                continue
            tokens.append([(c.screen, title, gkey, gname), c])

    def is_zctrl(i):
        return tokens[i][1].kind != KIND_WIDGET

    for w in widgets:
        # the zynthian screens of its values: zynthian showing one of them shows the widget
        w["_screens"] = sorted({value_screens[s] for s in w.get("symbols") or () if s in value_screens})
        at = None
        meta = None
        if w.get("before") is not None:
            at = next((i for i, t in enumerate(tokens) if is_zctrl(i) and t[1].symbol == w["before"]), None)
            if at is not None:
                meta = tokens[at][0]
        if at is None and w.get("after") is not None:
            i = next((i for i, t in enumerate(tokens) if is_zctrl(i) and t[1].symbol == w["after"]), None)
            if i is not None:
                at = i + 1
                while at < len(tokens) and not is_zctrl(at):
                    at += 1
                if tokens[i][0][3] == w.get("page_name"):
                    meta = tokens[i][0]
                else:
                    meta = (tokens[i][0][0], w.get("page_name"), w.get("group_symbol"), w.get("page_name"))
        if at is None:
            at = 0
            while at < len(tokens) and not is_zctrl(at):
                at += 1
            if w.get("after") is not None and w.get("before") is None:
                at = len(tokens)    # (after a controller that isn't shown: at the end)
        if meta is None:
            near = tokens[at][0] if at < len(tokens) and is_zctrl(at) else None
            screen = near[0] if near is not None else 0
            meta = (screen, w.get("page_name"), w.get("group_symbol"), w.get("page_name"))
        tokens.insert(at, [meta, widget_control(w, meta[0], meta[2], meta[3], columns, rows)])
    run = []
    for meta, control in tokens:
        if run and run[-1][4] == meta:
            run[-1][3].append(control)
        else:
            run.append([meta[1], meta[2], meta[3], [control], meta])
    return [tuple(sc[:4]) for sc in run]


class GridCell:
    """A cell of a page: its place (row, column, span; rows: the rows it spans, a widget's), the
    controllers of its columns (one; an envelope one per stage; a widget none), kind (gd's cell
    kinds, "envelope" with `envelope` "adsr" / "adr", or "widget" with `widget` (the engine's
    description) and `engine`), name, its group's and section's names, color_index (its
    section's, from 0; CHAIN_COLOR_INDEX on the chain's own controllers), the screen each controller came from (screens, for state following),
    color (an Anton source's control colour, hex "RRGGBB", on its native pages; None); on native
    pages also control (the source's control id), pot (its knob: a push goes there) and switch (its
    script hears knob pushes: setSwitchCallback), pot_columns (knobs a row: 6, a Mini preset's 4)"""

    def __init__(self, page, row, column, span, zctrls, kind, name, group_name, section_name, color_index,
                 screens, envelope=None, rows=1, widget=None, engine=None, color=None, control=None, pot=None,
                 switch=False, pot_columns=POT_COLUMNS):
        self.page = page
        self.row = row
        self.column = column
        self.span = span
        self.zctrls = zctrls
        self.kind = kind
        self.name = name
        self.group_name = group_name
        self.section_name = section_name
        self.color_index = color_index
        self.screens = screens
        self.envelope = envelope
        self.rows = rows
        self.widget = widget
        self.engine = engine
        self.color = color      # the Electra control's colour (hex "RRGGBB"; native pages), None
        self.control = control
        self.pot = pot
        self.switch = switch
        self.pot_columns = pot_columns

    @property
    def is_widget(self):
        return self.kind == KIND_WIDGET

    def covers(self, row, column):
        return self.row <= row < self.row + self.rows and self.column <= column < self.column + self.span

    def pot_at(self, row, column):
        """A widget cell's knob at a place (widget_pot), None"""
        if self.widget is None or not self.covers(row, column):
            return None
        return widget_pot(self.widget, self.span, self.rows, row - self.row, column - self.column, self.pot_columns)

    @property
    def zctrl(self):
        return self.zctrls[0] if self.zctrls else None

    def zctrl_at(self, column):
        i = column - self.column
        return self.zctrls[i] if 0 <= i < len(self.zctrls) else None

    @property
    def enabled(self):
        if self.widget is not None:
            return True
        return any(z is not None and not getattr(z, "readonly", False) for z in self.zctrls)

    @property
    def value_text(self):
        return gd.cell_value_text(self.zctrl) if self.kind not in (KIND_ENVELOPE, KIND_WIDGET) else ""

    @property
    def fraction(self):
        return gd.cell_fraction(self.zctrl)

    @property
    def fractions(self):
        return [gd.cell_fraction(z) for z in self.zctrls]

    def __repr__(self):
        rows = f"x{self.rows}" if self.rows != 1 else ""
        return f"GridCell({self.row},{self.column}+{self.span}{rows} {self.kind} {self.name})"


class GridPage:
    """A page: name, rows (the number with cells), cells (in reading order), labels ([(row,
    first column, last column, text)]), sections (names); kind PAGE_CONTROLS, or PAGE_LANES (a
    source processor's lanes: no cells, the UI lists the processor's modulation sources); groups:
    a native page's Electra group labels (None: a packed page); grid: the page's own grid (columns,
    rows), an Electra One Mini preset's native page (4, 2) in any layout, None: the model's;
    buttons: a Mini preset's four context buttons below the grid ([GridButton or None] x 4), None;
    page_id: a native page's Electra page id (the source's page), None"""

    def __init__(self, name, cells=(), rows=0, labels=(), sections=(), kind=PAGE_CONTROLS, processor=None,
                 groups=None, grid=None, buttons=None, page_id=None):
        self.name = name
        self.page_id = page_id
        self.cells = list(cells)
        self.rows = rows
        self.labels = list(labels)
        self.sections = list(sections)
        self.kind = kind
        self.processor = processor
        self.groups = groups    # a native page's Electra groups ({name, color, row, column, columns, rows}), None
        self.grid = grid
        self.buttons = buttons
        self.row_screens = None     # an unpacked page (build_screen_pages): each row's screen index
        self.screen_count = 0       # ... and how many screens its slot has

    @property
    def native(self):
        """An Anton source's page in the Electra's own placement (build_native_pages)"""
        return self.groups is not None

    @property
    def empty(self):
        return not self.cells and not any(self.buttons or ())

    @property
    def mini(self):
        """An Electra One Mini preset's page (its own 4 x 2 grid and context buttons)"""
        return self.buttons is not None


class GridButton:
    """A context button of an Electra One Mini preset's page (below its 4 x 2 grid): slot (1-4),
    pot (9-12: a push only), the source's control (id, name, colour, kind), its zctrl (a pad, a
    toggle, a list; None) and the zynthian screen it is on, switch (its script hears pushes:
    setSwitchCallback), engine"""

    def __init__(self, slot, pot, control, name, zctrl, kind, color=None, switch=False, engine=None, screen=None):
        self.slot = slot
        self.pot = pot
        self.control = control
        self.name = name
        self.zctrl = zctrl
        self.kind = kind
        self.color = color
        self.switch = switch
        self.engine = engine
        self.screen = screen

    @property
    def value_text(self):
        return gd.cell_value_text(self.zctrl) if self.zctrl is not None else ""

    def __repr__(self):
        return f"GridButton({self.slot} {self.kind} {self.name})"

    def __repr__(self):
        return f"GridPage({self.name}, {len(self.cells)} cells)"


class GridSlot:
    """A slot of a group: kind (SLOT_CHAIN, SLOT_PROC, SLOT_MIXER), its processor (None for the
    chain controllers), name, and its pages (built by the model when first needed)"""

    def __init__(self, kind, processor, name):
        self.kind = kind
        self.processor = processor
        self.name = name
        self.pages = None

    def screen_count(self):
        if self.processor is None:
            return 0
        try:
            return len(self.processor.get_ctrl_screens())
        except Exception:
            return 0

    def __repr__(self):
        return f"GridSlot({self.kind} {self.name})"


class GridGroup:
    """A group: a chain (chain_id, name, color_index, midi_chan) and, for the current group, its
    slots"""

    def __init__(self, chain, index):
        self.chain = chain
        self.chain_id = chain.chain_id
        self.name = ""
        for getter in ("get_title", "get_name"):
            try:
                self.name = getattr(chain, getter)() or ""
            except Exception:
                pass
            if self.name:
                break
        self.name = self.name or f"Chain {chain.chain_id}"
        self.color_index = index
        chan = getattr(chain, "midi_chan", None)
        self.midi_chan = chan if isinstance(chan, int) and chan < 16 else None
        self.slots = None

    def __repr__(self):
        return f"GridGroup({self.chain_id} {self.name})"


def build_slots(chain, processors=None):
    """A chain's slots: the chain controllers (when it has pages), then its processors"""
    slots = []
    zpages = gd.chain_zctrl_pages(chain)
    if zpages is not None and zpages.pages:
        slots.append(GridSlot(SLOT_CHAIN, None, "Chain"))
    if processors is None:
        processors = chain.get_processors() if chain is not None else []
    for proc in processors:
        kind = SLOT_MIXER if getattr(proc, "eng_code", None) in ("MI", "MR") else SLOT_PROC
        try:
            name = proc.get_name() if kind == SLOT_PROC else "Mixer"
        except Exception:
            name = ""
        if not name:
            name = getattr(getattr(proc, "engine", None), "name", "") or "?"
        slots.append(GridSlot(kind, proc, name.split("/")[-1]))
    return slots


def slot_widgets(slot):
    """The Lua widgets of a slot's processor (its engine's get_anton_widgets()), []"""
    engine = getattr(slot.processor, "engine", None) if slot.processor is not None else None
    getter = getattr(engine, "get_anton_widgets", None)
    if not callable(getter):
        return engine, []
    try:
        return engine, [dict(w) for w in getter() or []]
    except Exception as e:
        logging.error(f"grid widgets of {slot}: {e}")
        return engine, []


def _label(label, cells):
    """A page's label (row, first, last, text) from the shared rules' (the group's label over its
    cells); over just a widget whose group is named after it, the widget's own name (as the
    Electra shows it: "PATTERNS" over page "Patterns")"""
    r, first, last, text = label[:4]
    over = [c for c in cells if c.row == r and first <= c.column <= last]
    if len(over) == 1 and over[0].is_widget and over[0].name.lower() == (over[0].group_name or "").lower():
        text = el.shorten(over[0].name, el.LABEL_NAME)
    return (r, first, last, text)


def slot_native_pages(engine):
    """An Anton source's pages as the Electra shows them (its engine's get_anton_pages()), []"""
    getter = getattr(engine, "get_anton_pages", None)
    if not callable(getter):
        return []
    try:
        return list(getter() or [])
    except Exception as e:
        logging.error(f"grid pages of {engine}: {e}")
        return []


ENVELOPE_TYPES = {"adsr": "adsr", "adr": "adr"}     # Electra control types drawn as envelope cells


def native_grid(np):
    """A native page's own grid (columns, rows): an Electra One Mini preset's (4, 2), None: an mk2
    preset's (the model's grid)"""
    grid = np.get("grid") or {}
    if grid.get("device") != "mini":
        return None
    try:
        return max(1, int(grid.get("columns", 4))), max(1, int(grid.get("rows", 2)))
    except (TypeError, ValueError):
        return MINI_GRID


def is_mini_source(native):
    """An Anton source's native pages are an Electra One Mini preset's"""
    return bool(native) and all(native_grid(np) is not None for np in native)


MINI_GRID = (4, 2)


def native_button(b, by_symbol, engine):
    """A context button of a Mini page (native_pages' "buttons" entry) as a GridButton, None"""
    if not b:
        return None
    knob = b.get("knob") if b.get("knob") in by_symbol else None
    zctrl, screen = by_symbol.get(knob, (None, None)) if knob else (None, None)
    if zctrl is None and not b.get("switch"):
        return None
    kind = gd.cell_kind(zctrl) if zctrl is not None else "switch"
    return GridButton(b.get("slot", 0), b.get("pot"), b.get("control"), b.get("name") or "", zctrl, kind,
                      color=b.get("color") or None, switch=bool(b.get("switch")), engine=engine, screen=screen)


def build_native_pages(native, screens, widgets, engine, columns, rows, extra=None):
    """An Anton source's pages in the Electra's own placement (the mk2's 6 x 6 grid; an Electra One
    Mini preset's pages in their own 4 x 2 grid, GridPage.grid, with their context buttons,
    GridPage.buttons): one page a page of the preset, each control at its cell with its span (the
    page view's), empty places left empty, its colour; the page view's groups as the page's
    groups. A control with several values has the value its knob turns (an envelope type with a
    column per value: a column per stage); a Lua widget is its widget cell. No repacking: a cell
    that would overlap an earlier one is left out (logged). extra: {symbol: zctrl} of controllers on
    no zynthian screen (a detail page's: their cells have no screens)."""
    by_symbol = {}      # symbol => (zctrl, its zynthian screen)
    for _title, _gkey, _gname, controls in screens:
        for c in controls:
            by_symbol.setdefault(c.symbol, (c.zctrl, c.screen))
    for symbol, z in (extra or {}).items():
        by_symbol.setdefault(symbol, (z, None))
    widgets_by_control = {w.get("control"): w for w in widgets}
    pages = []
    model_size = (columns, rows)
    for np in native:
        grid = native_grid(np)
        columns, rows = grid or model_size
        pot_columns = columns if grid else POT_COLUMNS
        page = GridPage(np.get("name") or "", groups=[], grid=grid, page_id=np.get("page_id"))
        taken = set()
        bottom = 0
        for c in np.get("controls") or ():
            row, column = c.get("row", 0), c.get("column", 0)
            if not (0 <= row < rows and 0 <= column < columns):
                continue
            span = max(1, min(columns - column, c.get("columns", 1)))
            nrows = max(1, min(rows - row, c.get("rows", 1)))
            places = {(r, k) for r in range(row, row + nrows) for k in range(column, column + span)}
            if places & taken:
                logging.warning(f"grid page {page.name}: {c.get('name')} overlaps an earlier control, left out")
                continue
            color = c.get("color") or None
            name = c.get("name") or ""
            w = widgets_by_control.get(c.get("control")) if c.get("widget") else None
            if w is not None:
                w["_screens"] = sorted({by_symbol[s][1] for s in w.get("symbols") or ()
                                        if s in by_symbol and by_symbol[s][1] is not None}) or ([0] if extra is None else [])
                cell = GridCell(page, row, column, span, [], KIND_WIDGET, w.get("name") or name, page.name,
                                   page.name, 0, list(w["_screens"]), rows=nrows, widget=w, engine=engine,
                                   color=color, control=c.get("control"), pot=c.get("pot"),
                                   switch=bool(c.get("switch")), pot_columns=pot_columns)
            else:
                symbols = [s for s in c.get("symbols") or () if s in by_symbol]
                if not symbols:
                    continue
                envelope = ENVELOPE_TYPES.get(c.get("type"))
                if envelope and len(symbols) == span:
                    zctrls = [by_symbol[s][0] for s in symbols]
                    kind = KIND_ENVELOPE
                else:
                    knob = c.get("knob") if c.get("knob") in symbols else symbols[0]
                    zctrls, symbols, envelope = [by_symbol[knob][0]], [knob], None
                    kind = gd.cell_kind(zctrls[0])
                cell = GridCell(page, row, column, span, zctrls, kind, name, page.name, page.name, 0,
                                   [by_symbol[s][1] for s in symbols if by_symbol[s][1] is not None], envelope,
                                   rows=nrows, color=color,
                                   engine=engine, control=c.get("control"), pot=c.get("pot"),
                                   switch=bool(c.get("switch")), pot_columns=pot_columns)
            taken |= places
            bottom = max(bottom, row + nrows)
            page.cells.append(cell)
        for g in np.get("groups") or ():
            row, column = g.get("row", 0), g.get("column", 0)
            if not (0 <= row < rows and 0 <= column < columns):
                continue
            page.groups.append({"name": g.get("name") or "", "color": g.get("color") or "FFFFFF",
                                "variant": g.get("variant") or "default", "row": row,
                                "column": column, "columns": max(1, min(columns - column, g.get("columns", 1))),
                                "rows": max(1, min(rows - row, g.get("rows", 1)))})
            bottom = max(bottom, row + 1)
        if grid is not None:
            page.buttons = [native_button(b, by_symbol, engine) for b in (np.get("buttons") or [None] * 4)]
            # (a Mini page shows its whole grid: its rows are the grid's, empty ones too)
            bottom = rows if page.cells or any(page.buttons) else bottom
        page.cells.sort(key=lambda c: (c.row, c.column))
        page.rows = bottom
        page.labels = [(g["row"], g["column"], g["column"] + g["columns"] - 1, g["name"]) for g in page.groups]
        pages.append(page)
    if not pages:
        pages.append(GridPage("No controllers"))
    return pages



class GridDetail:
    """A detail page shown over the current page (an Anton source's, API 15: its engine's
    get_anton_detail()): page (a GridPage of its cells on the page's grid, its context buttons on a
    Mini page), page_id, name, the panel (row, column, columns, rows: its cells on the page's grid,
    from 0), control_set (the control set whose knobs its controls take: 1-3), engine"""

    def __init__(self, page, page_id, name, row, column, columns, rows, control_set, engine):
        self.page = page
        self.page_id = page_id
        self.name = name
        self.row = row
        self.column = column
        self.columns = columns
        self.rows = rows
        self.control_set = control_set
        self.engine = engine

    def key(self):
        """What the panel shows (a new one: the selection starts again in it)"""
        return (id(self.engine), self.page_id)

    def __repr__(self):
        return f"GridDetail({self.name} {self.row},{self.column}+{self.columns}x{self.rows})"


def build_detail(info, proc, engine, columns, rows):
    """A GridDetail from an engine's get_anton_detail() (None without one): the detail page's cells
    as a native page's (build_native_pages; its zctrls are on no zynthian screen)"""
    if not info or info.get("page") is None:
        return None
    zctrls = dict(getattr(proc, "controllers_dict", None) or {})
    page = build_native_pages([info["page"]], [], list(info.get("widgets") or ()), engine, columns, rows,
                              extra=zctrls)[0]
    page.name = info.get("name") or page.name
    return GridDetail(page, info.get("page_id"), page.name, info.get("row", 0), info.get("column", 0),
                      info.get("columns", columns), info.get("rows", rows), info.get("control_set", 1), engine)


def pack_rows_full_names(screens, columns, rows):
    """el.pack_rows with the controls' names as they are: the shared rules cut them to the
    Electra's CONTROL_NAME (14 characters, the unit's 146 px controls; the longest word to four
    letters: "Pitchbend Range" -> "Pitc Range"), zynthian's cells fit the text. anton_layout.py
    is electra-one's file (tests/unit/test_anton_layout.py checks the copy), so the limit is
    lifted around the call instead (the UI thread only builds layouts)"""
    saved = el.CONTROL_NAME
    el.CONTROL_NAME = 1 << 30
    try:
        return el.pack_rows(screens, columns, rows, keep_paths=True)
    finally:
        el.CONTROL_NAME = saved

def chain_colored(slot):
    """The cells of the chain's own controllers (the chain controller pages, the mixer strip) in
    the chain's colour (color_index CHAIN_COLOR_INDEX: gd.chain_rgb, the Qt Grid's chainColor)
    instead of the section colours; an Anton control's own colour stays"""
    if slot.kind not in CHAIN_SLOTS:
        return
    for page in slot.pages or ():
        for cell in page.cells:
            cell.color_index = CHAIN_COLOR_INDEX


def build_pages(slot, chain, columns, rows):
    """A slot's pages: its screens row-packed by the shared rules (zyngine.anton_layout.pack_rows),
    an Electra preset's widgets placed in as controls with a span (place_widgets); one empty page
    without controllers"""
    if slot.kind == SLOT_CHAIN:
        zpages = gd.chain_zctrl_pages(chain)
        screens = chain_screens(zpages) if zpages is not None else []
        engine, widgets = None, []
    else:
        screens = processor_screens(slot.processor)
        engine, widgets = slot_widgets(slot)
        native = slot_native_pages(engine)
        if native and ((columns, rows) == ELECTRA_GRID or is_mini_source(native)):
            # (an mk2 preset's pages natively on the 6 x 6 grid, a Mini preset's on their own 4 x 2
            # in any layout; an mk2 preset in another grid: packed)
            pages = build_native_pages(native, screens, widgets, engine, columns, rows)
            if provides_lanes(slot.processor):
                pages.append(GridPage("Lanes", kind=PAGE_LANES, processor=slot.processor))
            return pages
    if widgets:
        screens = place_widgets(screens, widgets, columns, rows)
    try:
        packed = pack_rows_full_names(screens, columns, rows)
    except Exception as e:
        logging.exception(f"grid pages of {slot}: {e}")
        packed = []
    pages = []
    for rp in packed:
        page = GridPage(rp.name, rows=len(rp.rows), sections=rp.sections)
        for r, row in enumerate(rp.rows):
            # (a tall widget's reserved rows have no cells)
            for rc in row:
                if rc.kind == KIND_WIDGET:
                    c = rc.controls[0]
                    w = c.widget
                    page.cells.append(GridCell(page, r, rc.column, rc.span, [], KIND_WIDGET, w.get("name") or rc.name,
                                                  rc.group_name, rc.section_name, rc.section,
                                                  list(w.get("_screens") or [c.screen]), rows=rc.rows, widget=w,
                                                  engine=engine))
                    continue
                zctrls = [c.zctrl for c in rc.controls]
                if rc.kind in el.ENVELOPES.values():
                    kind, envelope = KIND_ENVELOPE, rc.kind
                else:
                    kind, envelope = gd.cell_kind(zctrls[0]), None
                page.cells.append(GridCell(page, r, rc.column, rc.span, zctrls, kind, rc.name, rc.group_name,
                                              rc.section_name, rc.section, [c.screen for c in rc.controls],
                                              envelope))
        page.labels = [_label(lab, page.cells) for lab in rp.labels]
        pages.append(page)
    if not pages:
        pages.append(GridPage("No controllers"))
    if slot.processor is not None and provides_lanes(slot.processor):
        # a source processor (the Anton source engine): its lanes on a page of their own
        pages.append(GridPage("Lanes", kind=PAGE_LANES, processor=slot.processor))
    return pages
# Unpacked pages (the Grid layout, docs/qt-grid-layout.md "Shapes"): zynthian's controller

# Unpacked pages (the "grid4x4" layout, docs/qt-grid-layout.md "Grid 4x4"): zynthian's controller
# screens one a row at fixed places, 4 rows a page; an Anton source's pages keep their own shape
# (an mk2 preset's 6 x 6, a Mini preset's 4 x 2)

SCREEN_GRID = (4, 4)        # an unpacked page: 4 screens of 4 controllers


def all_screens(slot, chain):
    """Every zynthian screen of a slot, empty ones too, at their indexes: [(index, title,
    [zctrl or None])] (a processor's screens, or the chain controllers' pages)"""
    out = []
    if slot.kind == SLOT_CHAIN:
        zpages = gd.chain_zctrl_pages(chain)
        if zpages is None:
            return out
        for i, page in enumerate(list(zpages.pages)):
            out.append((i, page.name, list(zpages.zctrls(i) or [])))
        return out
    try:
        screens = slot.processor.get_ctrl_screens()
    except Exception as e:
        logging.error(f"controller screens of {slot}: {e}")
        return out
    for j, title in enumerate(screens):
        try:
            zctrls = list(slot.processor.get_ctrl_screen(title) or [])
        except Exception:
            zctrls = []
        out.append((j, title, zctrls))
    return out


def has_own_pages(slot):
    """A slot whose pages keep their own shape in the unpacked layout: an Anton source's (native
    pages or Lua widgets)"""
    if slot.processor is None:
        return False
    engine, widgets = slot_widgets(slot)
    return bool(widgets) or bool(slot_native_pages(engine))


def build_screen_pages(slot, chain, columns=SCREEN_GRID[0], rows=SCREEN_GRID[1]):
    """A slot's pages without packing: screen i on page i // rows, row i % rows, controller k of
    the screen in column k (an empty slot or screen leaves its cells empty); a screen that is
    exactly an envelope one cell spanning its stages. Each page has its own grid (columns x rows,
    GridPage.grid) and row_screens (the screen index of each row). One empty page without
    screens; a source processor's Lanes page at the end."""
    screens = all_screens(slot, chain)
    controls = []       # per screen: [Control or None] (columns long at most)
    for j, title, zctrls in screens:
        cs = [zctrl_control(z, title, j) if z is not None else None for z in zctrls[:columns]]
        if slot.kind == SLOT_CHAIN:
            for c in cs:
                if c is not None:
                    c.group_key = c.group_name = title
        controls.append(cs)
    # sections (colours) as the shared rules group them
    present = [(title, cs) for (j, title, _z), cs in zip(screens, controls) if any(cs)]
    blocks = el.sections_of([(t, next(c for c in cs if c).group_key, next(c for c in cs if c).group_name,
                              [c for c in cs if c]) for t, cs in present])
    section_of = {}     # title => (section index, section name)
    k = 0
    for si, (name, _prefixed, bl) in enumerate(blocks):
        for _b in bl:
            section_of[id(present[k][1])] = (si, name)
            k += 1
    pages = []
    total = len(screens)
    for first in range(0, total, rows):
        part = list(zip(screens[first:first + rows], controls[first:first + rows]))
        page = GridPage("", rows=len(part), grid=(columns, rows))
        page.row_screens = [j for (j, _t, _z), _cs in part]
        page.screen_count = total
        names = []
        for r, ((j, title, _z), cs) in enumerate(part):
            si, sname = section_of.get(id(cs), (0, title))
            if sname not in names and any(cs):
                names.append(sname)
            used = [(col, c) for col, c in enumerate(cs) if c is not None]
            if not used:
                continue
            cols = [col for col, _c in used]
            env = el.envelope_type([c for _col, c in used])
            if env is not None and cols == list(range(cols[0], cols[0] + len(cols))):
                page.cells.append(GridCell(page, r, cols[0], len(cols), [c.zctrl for _col, c in used],
                                           KIND_ENVELOPE, el.shorten(title, el.LABEL_NAME), used[0][1].group_name,
                                           sname, si, [j] * len(cols), env))
            else:
                for col, c in used:
                    page.cells.append(GridCell(page, r, col, 1, [c.zctrl], gd.cell_kind(c.zctrl), c.name,
                                               c.group_name, sname, si, [j]))
            page.labels.append((r, cols[0], cols[-1], el.shorten(title, el.LABEL_NAME)))
        page.sections = names
        page.name = el.page_title(names) if names else f"{first + 1}-{first + len(part)}"
        pages.append(page)
    if not pages:
        pages.append(GridPage("No controllers"))
    if slot.processor is not None and provides_lanes(slot.processor):
        pages.append(GridPage("Lanes", kind=PAGE_LANES, processor=slot.processor))
    return pages


class GridModel:
    """The page model (see the module's doc). columns x rows: the grid (SIZES); encoders: how
    many drive the active row (None: columns)"""

    def __init__(self, chain_manager=None, columns=6, rows=6, encoders=None, pack=True):
        self.chain_manager = chain_manager
        self.groups = []
        self.group = -1
        self.slot = -1
        self.page = -1
        self.row = 0
        self.window = 0
        self.selected = -1          # the selected cell's place (pos), -1: none
        self.special = None         # a processor shown without chain (one slot, no groups)
        self._listeners = []
        self._seen = {}             # pos -> (zctrl, value): the value snapshot of the shown cells
        self._empty_hold = None     # (slot, page, screen): an empty page shown, zynthian kept that screen
        self.detail = None          # GridDetail: an Anton source's detail page over the current page
        self._detail_return = None  # (row, window, selected) of the page under it
        self.on_group = None        # f(chain_id): the owner activates the chain (and calls follow)
        self.on_screen = None       # f(slot, screen): the owner shows the screen (and calls follow)
        self.paging_size = None     # f(): controllers a control surface pages (None: zynthian_ctrl_paging's)
        self.set_size(columns, rows, encoders, pack)

    # Notification

    def add_listener(self, cb):
        """cb(event, data): ("structure", None), ("state", None), ("values", [GridCell])"""
        self._listeners.append(cb)

    def remove_listener(self, cb):
        if cb in self._listeners:
            self._listeners.remove(cb)

    def _notify(self, event, data=None):
        for cb in list(self._listeners):
            try:
                cb(event, data)
            except Exception as e:
                logging.exception(f"grid model listener: {e}")

    # Size

    def set_size(self, columns, rows, encoders=None, pack=True):
        """The grid (columns x rows) and the encoders (None: columns); pages are built again. A
        page with a grid of its own (an Electra One Mini preset's 4 x 2, GridPage.grid) keeps it:
        columns, rows, encoders and windows are the current page's (page_size). pack False: the
        zynthian screens unpacked, one a row of a 4 x 4 page (build_screen_pages); an Anton
        source's pages keep their own shapes (an mk2 preset's on the columns x rows grid, a Mini
        preset's 4 x 2)"""
        if columns < 1 or rows < 1:
            raise ValueError(f"grid {columns} x {rows}")
        self.grid_columns = columns
        self.grid_rows = rows
        self.grid_encoders = encoders
        self.grid_pack = bool(pack)
        for g in self.groups:
            for s in g.slots or ():
                s.pages = None
        self._seen.clear()

    def page_size(self, page=None):
        """(columns, rows) of a page's grid (None: the current page): its own (a Mini preset's
        page), else the model's"""
        if page is None:
            page = self.current_page
        grid = getattr(page, "grid", None)
        return tuple(grid) if grid else (self.grid_columns, self.grid_rows)

    def page_encoders(self, page=None):
        """How many encoders drive a page's active row (None: the current page's)"""
        columns = self.page_size(page)[0]
        return max(1, min(columns, self.grid_encoders or columns))

    def page_windows(self, page=None):
        return math.ceil(self.page_size(page)[0] / self.page_encoders(page))

    @property
    def columns(self):
        """The current page's columns (page_size)"""
        return self.page_size()[0]

    @property
    def rows(self):
        return self.page_size()[1]

    @property
    def encoders(self):
        return self.page_encoders()

    @property
    def windows(self):
        """Encoder windows per row (1 with an encoder per column)"""
        return self.page_windows()

    def _page(self, slot, page):
        pages = self.pages_of(slot)
        return pages[page] if 0 <= page < len(pages) else None

    # Structure

    def build(self, chain=None, processors=None, special=None):
        """Groups from the chain manager (every chain), slots of the active chain (chain /
        processors: the owner's, else the chain manager's active chain and its processors);
        special: a processor shown without a chain (one group-less slot). The state stays where
        it was if it still exists; call follow() after it"""
        self.special = special
        groups = []
        if self.chain_manager is not None and special is None:
            for i, ch in enumerate(list(self.chain_manager.chains.values())):
                groups.append(GridGroup(ch, i))
        self.groups = groups
        if special is not None:
            self.group = -1
            slots = build_slots(None, [special])
        else:
            if chain is None and self.chain_manager is not None:
                chain = self.chain_manager.get_active_chain()
            self.group = next((i for i, g in enumerate(groups) if g.chain is chain), -1)
            slots = build_slots(chain, processors) if chain is not None else []
            if 0 <= self.group < len(groups):
                groups[self.group].slots = slots
        self._slots = slots
        self._chain = chain
        self.slot = min(self.slot, len(slots) - 1) if slots else -1
        if self.slot < 0 and slots:
            self.slot = 0
        self.page = 0 if self.slot >= 0 else -1
        self.row = 0
        self.window = 0
        self.selected = -1
        self._seen.clear()
        self.detail, self._detail_return = None, None
        self.update_detail(notify=False)
        self._notify("structure")

    @property
    def slots(self):
        return getattr(self, "_slots", [])

    @property
    def current_group(self):
        return self.groups[self.group] if 0 <= self.group < len(self.groups) else None

    @property
    def current_slot(self):
        slots = self.slots
        return slots[self.slot] if 0 <= self.slot < len(slots) else None

    def pages_of(self, slot_index):
        slots = self.slots
        if not 0 <= slot_index < len(slots):
            return []
        slot = slots[slot_index]
        if slot.pages is None:
            chain = getattr(self, "_chain", None)
            if not self.grid_pack and not has_own_pages(slot):
                slot.pages = build_screen_pages(slot, chain)
            else:
                slot.pages = build_pages(slot, chain, self.grid_columns, self.grid_rows)
            chain_colored(slot)
        return slot.pages

    @property
    def pages(self):
        return self.pages_of(self.slot)

    @property
    def current_page(self):
        pages = self.pages
        return pages[self.page] if 0 <= self.page < len(pages) else None

    @property
    def cells(self):
        """The cells input addresses (places, the active row, the encoders): the detail page's while
        one shows over the current page, else the current page's"""
        if self.detail is not None:
            return self.detail.page.cells
        return self.page_cells

    @property
    def page_cells(self):
        """The current page's cells (under a detail page too: dimmed)"""
        page = self.current_page
        return page.cells if page is not None else []

    @property
    def detail_cells(self):
        """The detail page's cells shown over the current page, []"""
        return self.detail.page.cells if self.detail is not None else []

    def cell_at(self, pos, cells=None):
        """The cell at a place (row * columns + column) of the current page (the detail page's
        while one shows; cells: those), None"""
        if pos is None or pos < 0:
            return None
        row, column = divmod(pos, self.columns)
        for c in self.cells if cells is None else cells:
            if c.covers(row, column):
                return c
        return None

    def zctrl_at(self, pos):
        """The controller of a place (a cell taller than a row: on its first row, where its knob is)"""
        c = self.cell_at(pos)
        if c is None or pos // self.columns != c.row:
            return None
        return c.zctrl_at(pos % self.columns)

    def pos_of(self, cell, column=None):
        return cell.row * self.columns + (cell.column if column is None else column)

    # The active row and the encoders

    def window_columns(self, window=None, page=None):
        """The columns of an encoder window (None: the active one) of a page (None: the current)"""
        w = self.window if window is None else window
        encoders = self.page_encoders(page)
        first = w * encoders
        return list(range(first, min(first + encoders, self.page_size(page)[0])))

    def encoder_pos(self, i):
        """The place encoder i turns (-1: none)"""
        cols = self.window_columns()
        return self.row * self.columns + cols[i] if 0 <= i < len(cols) else -1

    def encoder_zctrls(self):
        """The controllers of the encoders (None where a column is empty), `encoders` long"""
        return [self.zctrl_at(self.encoder_pos(i)) for i in range(self.encoders)]

    def pot_at(self, pos):
        """(widget cell, potId) of a place a widget's knob is on, (None, None)"""
        c = self.cell_at(pos)
        if c is None or not c.is_widget:
            return None, None
        row, column = divmod(pos, self.columns)
        pot = c.pot_at(row, column)
        return (c, pot) if pot is not None else (None, None)

    def encoder_widget(self, i):
        """(widget cell, potId) encoder i turns, (None, None): the widget's knob of that column"""
        return self.pot_at(self.encoder_pos(i))

    def widget_cells(self):
        """The current page's widget cells (and a detail page's over it)"""
        return [c for c in self.page_cells + self.detail_cells if c.is_widget]

    # The active set: what the active row's encoders drive (the Electra's dim / highlight of the
    # active control set; docs/qt-grid-layout.md "Active row")

    def page_paging(self):
        """Controllers a control surface pages at once (4, 8: zynthian_ctrl_paging)"""
        try:
            return self.paging_size() if self.paging_size is not None else paging.page_size()
        except Exception:
            return paging.SCREEN_SIZE

    def active_rows(self):
        """The rows of the active set: the active row; on an unpacked page (row_screens) of a
        processor while a control surface pages more than a screen (8), the rows of the screens of
        the active row's window (zynthian_ctrl_paging.window_screens: two screens, two rows); on
        an Anton Mini page (GridPage.mini) while 8 are paged, the page's rows (the window of 8 is
        the 4 x 2 page: the source's ctrl_page_windows, the host pages' set)"""
        page = self.current_page
        slot = self.current_slot
        if self.detail is None and page is not None and page.mini and slot is not None \
                and slot.kind != SLOT_CHAIN and self.page_paging() > paging.SCREEN_SIZE:
            return list(range(max(1, page.rows)))
        if self.detail is not None or page is None or not page.row_screens or slot is None \
                or slot.kind == SLOT_CHAIN or not 0 <= self.row < len(page.row_screens):
            return [self.row]
        size = self.page_paging()
        if size <= paging.SCREEN_SIZE:
            return [self.row]
        window = set(paging.window_screens(page.row_screens[self.row], page.screen_count, size))
        return [r for r, scr in enumerate(page.row_screens) if scr in window] or [self.row]

    def cell_active(self, cell):
        """A place of the active row's encoder window is the cell's: a control the encoders turn,
        a widget spanning rows as a whole when the active row is one of its rows; the other rows
        of the active set whole (active_rows: the paging window of 8)"""
        if cell is None:
            return False
        if self.detail is not None and cell not in self.detail.page.cells:
            return False        # (the page under a detail page: dimmed)
        if any(cell.covers(self.row, col) for col in self.window_columns()):
            return True
        return any(cell.covers(r, col) for r in self.active_rows() if r != self.row
                   for col in range(self.columns))

    def active_cells(self):
        return [c for c in self.cells if self.cell_active(c)]

    def area_active(self, row, first, last, rows=1):
        """A group over rows row .. row + rows - 1 and columns first .. last frames an active cell
        (by geometry, as the Electra judges groups)"""
        return any(c.row < row + rows and row < c.row + c.rows and c.column <= last and first < c.column + c.span
                   for c in self.active_cells())

    def labels_active(self):
        """Per label of the current page (a native page's groups, else its labels): active"""
        page = self.current_page
        if page is None:
            return []
        if self.detail is not None:
            return [False] * len(page.groups if page.groups is not None else page.labels)
        if page.groups is not None:
            return [self.area_active(g["row"], g["column"], g["column"] + g["columns"] - 1, g["rows"])
                    for g in page.groups]
        return [self.area_active(row, first, last) for row, first, last, _text in page.labels]

    def _place_used(self, cell, row, col):
        if not cell.covers(row, col):
            return False
        if cell.is_widget:
            return cell.pot_at(row, col) is not None
        return row == cell.row and cell.zctrl_at(col) is not None

    def _window_used(self, page, row, window):
        cols = self.window_columns(window, page)
        return any(self._place_used(c, row, col) for c in page.cells for col in cols)

    def _stops(self):
        """Every (slot, page, row, window) row_step() visits, in order: rows and windows with
        cells; a page without cells its row 0"""
        if self.detail is not None:
            # a detail page shows: its rows only (back or a touch outside closes it)
            return [(self.slot, self.page, r, w) for r, w in self._page_stops(self.detail.page)]
        stops = []
        for s in range(len(self.slots)):
            for p, page in enumerate(self.pages_of(s)):
                stops.extend((s, p, r, w) for r, w in self._page_stops(page))
        return stops

    def _page_stops(self, page):
        """(row, window) of a page's stops (_stops)"""
        if page.empty:
            return [(0, 0)]
        stops = [(r, w) for r in range(page.rows) for w in range(self.page_windows(page))
                 if self._window_used(page, r, w)]
        # (widgets without knobs only: row 0)
        return stops or [(0, 0)]

    # State following zynthian (the owner's reports)

    def _set(self, slot, page, row, window, selected=None):
        """The state; "structure" when the page shown changed, else "state" when anything did"""
        structure = (slot, page) != (self.slot, self.page)
        changed = structure or (row, window) != (self.row, self.window)
        self.slot, self.page, self.row, self.window = slot, page, row, window
        if selected is None:
            if changed:
                selected = self._first_pos()
            else:
                selected = self.selected
        changed = changed or selected != self.selected
        self.selected = selected
        if structure:
            self._seen.clear()
            self.update_detail(notify=False)
            self._notify("structure")
        elif changed:
            self._notify("state")
        return changed

    # A detail page over the current page (an Anton source's, API 15; docs/qt-grid-layout.md
    # "Detail pages")

    def _detail_info(self):
        """(info, processor, engine) of the current slot's source's detail page (its engine's
        get_anton_detail()) when the current page is one of its native pages, else None"""
        slot, page = self.current_slot, self.current_page
        proc = slot.processor if slot is not None else None
        if proc is None or page is None or page.kind != PAGE_CONTROLS or not page.native:
            return None
        engine = getattr(proc, "engine", None)
        getter = getattr(engine, "get_anton_detail", None)
        if not callable(getter):
            return None
        try:
            info = getter()
        except Exception as e:
            logging.error(f"grid detail of {engine}: {e}")
            return None
        return (info, proc, engine) if info else None

    def _detail_first(self, detail):
        """The (row, window) the selection starts at in a detail page: the first stop in a row of its
        control set (on the mk2's grid two rows a set), else its first stop"""
        stops = self._page_stops(detail.page)
        if self.page_size(detail.page)[1] == ELECTRA_GRID[1]:
            rows = {2 * (detail.control_set - 1), 2 * (detail.control_set - 1) + 1}
            stop = next((st for st in stops if st[0] in rows), None)
            if stop is not None:
                return stop
        return stops[0]

    def update_detail(self, notify=True):
        """The detail page shown over the current page, from the current slot's engine
        (get_anton_detail): shown, the active row moves into its panel (the rows of its control
        set first); gone, it returns to the page's row where it was. True when it changed
        (notify: "structure")"""
        found = self._detail_info()
        columns, rows = self.page_size()
        new = build_detail(found[0], found[1], found[2], columns, rows) if found else None
        old = self.detail
        if new is None and old is None:
            return False
        self.detail = new
        self._seen.clear()
        if new is not None and (old is None or old.key() != new.key()):
            if old is None:
                self._detail_return = (self.row, self.window, self.selected)
            self.row, self.window = self._detail_first(new)
            self.selected = self._first_pos()
        elif new is not None:
            # (the same detail read again: the selection stays where it can)
            if (self.row, self.window) not in self._page_stops(new.page):
                self.row, self.window = self._detail_first(new)
            if self.cell_at(self.selected) is None:
                self.selected = self._first_pos()
        else:
            back, self._detail_return = self._detail_return, None
            page = self.current_page
            stops = self._page_stops(page) if page is not None else [(0, 0)]
            if back is not None and (back[0], back[1]) in stops:
                self.row, self.window, self.selected = back
            else:
                self.row, self.window = stops[0]
                self.selected = self._first_pos()
        if notify:
            self._notify("structure")
        return True

    def update_colors(self, engine):
        """An engine's controls changed colour (its get_anton_pages / get_anton_detail): its
        processor's native pages built take them in place (the cells stay: a held pad stays held).
        True when a cell or button of the page shown (or its detail) changed"""
        colors = {}
        for np in slot_native_pages(engine):
            for c in np.get("controls") or ():
                colors[c.get("control")] = c.get("color") or None
            for b in np.get("buttons") or ():
                if b is not None:
                    colors.setdefault(b.get("control"), b.get("color") or None)
        getter = getattr(engine, "get_anton_detail", None)
        info = getter() if callable(getter) else None
        if info and info.get("page"):
            for c in info["page"].get("controls") or ():
                colors[c.get("control")] = c.get("color") or None
            for b in info["page"].get("buttons") or ():
                if b is not None:
                    colors[b.get("control")] = b.get("color") or None

        def take(page):
            changed = False
            for x in list(page.cells) + [b for b in page.buttons or () if b is not None]:
                if x.control in colors and x.color != colors[x.control]:
                    x.color = colors[x.control]
                    changed = True
            return changed

        shown = False
        for s in self.slots:
            if s.pages is None or s.processor is None or getattr(s.processor, "engine", None) is not engine:
                continue
            for page in s.pages:
                if page.native and take(page) and page is self.current_page:
                    shown = True
        if self.detail is not None and self.detail.engine is engine and take(self.detail.page):
            shown = True
        return shown

    def _first_pos(self):
        """The active row's first controller in the window (the default selected cell)"""
        for i in range(self.encoders):
            pos = self.encoder_pos(i)
            if self.zctrl_at(pos) is not None or self.pot_at(pos)[0] is not None:
                return pos
        return -1

    def slot_of(self, proc=None, chain_page=False):
        """The index of a processor's slot (chain_page: the chain controllers'), -1"""
        for i, s in enumerate(self.slots):
            if (chain_page and s.kind == SLOT_CHAIN) or (not chain_page and proc is not None and s.processor is proc):
                return i
        return -1

    def follow(self, proc=None, screen=0, chain_page=None):
        """zynthian shows a screen: processor proc's screen index `screen`, or the chain
        controllers' page chain_page. The model shows the page and row holding the screen's
        first controller, unless the active row already holds one of the screen's controllers
        (a row the model chose, whose first controller is from that screen). True if the state
        changed"""
        is_chain = chain_page is not None
        s = self.slot_of(proc, is_chain)
        if s < 0:
            return False
        screen = chain_page if is_chain else screen
        hold = self._empty_hold
        if hold is not None and hold[:2] == (self.slot, self.page) and s == self.slot and (
                hold[2] is None or hold[2] == screen):
            return False
        pages = self.pages_of(s)
        if s == self.slot and 0 <= self.page < len(pages):
            page = pages[self.page]
            if self.detail is not None and any(screen in c.screens for c in page.cells):
                return False    # (a detail page shows over it: the row stays in its panel)
            if any(c.row <= self.row < c.row + c.rows and screen in c.screens for c in page.cells):
                return False
            if page.row_screens and 0 <= self.row < len(page.row_screens) and page.row_screens[self.row] == screen:
                return False
            # an empty row (a gap in a native page) of a page holding the screen: it stays
            # (selecting it showed the page's screen, _screen_of)
            if (not any(c.row <= self.row < c.row + c.rows for c in page.cells)
                    and any(screen in c.screens for c in page.cells)):
                return False
        place = self._screen_row(pages, screen)
        if place is not None:
            return self._set(s, *place)
        for p, page in enumerate(pages):
            for c in page.cells:
                if screen in c.screens:
                    column = c.column + min(c.span - 1, c.screens.index(screen))
                    return self._set(s, p, c.row, min(self.page_windows(page) - 1, column // self.page_encoders(page)))
        for p, page in enumerate(pages):
            # a screen of a Mini page's context buttons only: its page
            if any(b is not None and b.screen == screen for b in page.buttons or ()):
                if s == self.slot and p == self.page:
                    return False
                return self._set(s, p, self._first_row(page), 0)
        return self._set(s, 0, 0, 0)

    def follow_source_page(self, engine, page_id):
        """An Anton source switched its current page (ANTON_VIEW_PAGE_SWITCHED: its script, the
        preset's "< PAGE >" buttons): when the current slot is that engine's processor, show that
        page, through the owner's hooks as a page selection (zynthian shows its screen, the shared
        selection reports the row). The active row (and window) stays when the new page has a
        controller there, else the page's first row with one. Nothing moves when another slot is
        shown, on the slot's Lanes page, or when the page is shown already. A native page is the
        page with that id; packed pages: the first row holding a screen of the source's page
        (engine.page_screens), unless the active row holds one. True if the state changed"""
        slot = self.current_slot
        proc = slot.processor if slot is not None else None
        if proc is None or getattr(proc, "engine", None) is not engine:
            return False
        page = self.current_page
        if page is not None and page.kind == PAGE_LANES:
            return False
        pages = self.pages
        target = next((p for p, pg in enumerate(pages) if pg.page_id is not None and pg.page_id == page_id), None)
        if target is not None:
            if target == self.page:
                return False
            new = pages[target]
            row, window = self.row, self.window
            if not (row < new.rows and window < self.page_windows(new) and self._window_used(new, row, window)):
                row, window = self._page_stops(new)[0]
            return self._go(self.slot, target, row, window)
        if any(pg.native for pg in pages):
            return False        # (a page the native pages don't show: a hidden one)
        try:
            screens = set(engine.page_screens(page_id))
        except Exception:
            screens = set()
        if not screens:
            return False
        if page is not None and any(c.row <= self.row < c.row + c.rows and screens & set(c.screens)
                                    for c in page.cells):
            return False
        for p, pg in enumerate(pages):
            for c in pg.cells:
                hit = [i for i, scr in enumerate(c.screens) if scr in screens]
                if hit:
                    column = c.column + min(c.span - 1, hit[0])
                    return self._go(self.slot, p, c.row, min(self.page_windows(pg) - 1,
                                                             column // self.page_encoders(pg)))
        return False

    def _screen_row(self, pages, screen):
        """(page, row, window) of a screen on an unpacked page (row_screens), None"""
        for p, page in enumerate(pages):
            if page.row_screens and screen in page.row_screens:
                r = page.row_screens.index(screen)
                first = min((c.column for c in page.cells if c.row == r), default=0)
                return p, r, min(self.page_windows(page) - 1, first // self.page_encoders(page))
        return None

    def _first_row(self, page):
        """A page's first row with cells (0)"""
        return min((c.row for c in page.cells), default=0)

    # Selection as input (through the owner's hooks)

    def _screen_of(self, slot, page, row, window):
        """The zynthian screen of a row's window (its first controller's), None"""
        pages = self.pages_of(slot)
        if not 0 <= page < len(pages):
            return None
        if pages[page].row_screens:
            rs = pages[page].row_screens
            return rs[row] if 0 <= row < len(rs) else None
        cols = self.window_columns(window, pages[page])
        best = None
        for c in pages[page].cells:
            if not c.row <= row < c.row + c.rows:
                continue
            for i, scr in enumerate(c.screens):
                col = c.column + min(c.span - 1, i)
                if col in cols and (best is None or col < best[0]):
                    best = (col, scr)
        if best is None:
            # an empty row (a gap in a native page): the screen of the page's nearest row with
            # controllers (else, an empty page: the slot's first screen), so zynthian stays on
            # this page instead of jumping to the slot's first screen
            near = None
            for c in pages[page].cells:
                if not c.screens:
                    continue
                dist = 0 if c.row <= row < c.row + c.rows else min(abs(c.row - row), abs(c.row + c.rows - 1 - row))
                key = (dist, c.row, c.column)
                if near is None or key < near[0]:
                    near = (key, c.screens[0])
            if near is None:
                # a Mini page with only context buttons: their screen
                near = next(((None, b.screen) for b in pages[page].buttons or () if b is not None
                             and b.screen is not None), None)
            # an empty page (no controllers): None, no screen of its own (the caller keeps
            # zynthian's current one)
            return near[1] if near is not None else None
        return best[1]

    def _go(self, slot, page, row, window, selected=None):
        """Show a slot's page and row: the model's state, then the owner's screen (which calls
        follow(): the row holds a controller of the screen, so it stays). Within a detail page shown
        over the page: the state only (its controllers are on no zynthian screen)"""
        if self.detail is not None and (slot, page) == (self.slot, self.page):
            return self._set(slot, page, row, window, selected)
        changed = self._set(slot, page, row, window, selected)
        screen = self._screen_of(slot, page, row, window)
        s = self.slots[slot] if 0 <= slot < len(self.slots) else None
        # an empty page shows no screen of its own: zynthian keeps its current one, and follow()
        # doesn't take that one as a reason to leave the page
        self._empty_hold = None
        if screen is None and s is not None:
            try:
                self._empty_hold = (slot, page, s.processor.get_current_screen_index() if s.processor else None)
            except Exception:
                self._empty_hold = (slot, page, None)
        if s is not None and screen is not None:
            if self.on_screen is not None:
                self.on_screen(s, screen)
            elif s.processor is not None:
                try:
                    s.processor.set_current_screen_index(screen)
                except Exception:
                    pass
        return changed

    def group_select(self, i):
        """Activate group i's chain (the owner builds and follows)"""
        if not 0 <= i < len(self.groups) or i == self.group:
            return False
        chain_id = self.groups[i].chain_id
        if self.on_group is not None:
            self.on_group(chain_id)
        elif self.chain_manager is not None:
            self.chain_manager.set_active_chain_by_id(chain_id)
            self.build(self.groups[i].chain)
        return True

    def group_step(self, step):
        return self.group_select(max(0, min(len(self.groups) - 1, self.group + step)))

    def slot_select(self, i):
        """Show slot i where zynthian last was (a processor's current screen), else its first page"""
        slots = self.slots
        if not 0 <= i < len(slots):
            return False
        slot = slots[i]
        if slot.kind == SLOT_PROC or slot.kind == SLOT_MIXER:
            try:
                screen = max(0, slot.processor.get_current_screen_index())
            except Exception:
                screen = 0
            pages = self.pages_of(i)
            place = self._screen_row(pages, screen)
            if place is not None:
                return self._go(i, *place)
            for p, page in enumerate(pages):
                for c in page.cells:
                    if screen in c.screens:
                        column = c.column + min(c.span - 1, c.screens.index(screen))
                        return self._go(i, p, c.row, min(self.page_windows(page) - 1,
                                                         column // self.page_encoders(page)))
        return self._go(i, 0, 0, 0)

    def page_select(self, n):
        """Show page n of the current slot (its first row)"""
        if not 0 <= n < len(self.pages):
            return False
        return self._go(self.slot, n, 0, 0)

    def row_select(self, r, window=0):
        """Make row r of the current page the active row (window: the encoders' part of it)"""
        page = self.current_page
        if page is None or not 0 <= r < max(1, page.rows) or not 0 <= window < self.windows:
            return False
        if self.detail is not None and (r, window) not in self._page_stops(self.detail.page):
            return False
        return self._go(self.slot, self.page, r, window)

    def row_step(self, step):
        """The next / previous row (window by window with fewer encoders than columns), on to the
        next page and slot; the ends don't wrap"""
        stops = self._stops()
        if not stops:
            return False
        here = (self.slot, self.page, self.row, self.window)
        if here in stops:
            i = stops.index(here) + (1 if step > 0 else -1)
        else:
            i = next((k for k, st in enumerate(stops) if st[:2] == here[:2]), 0)
        i = max(0, min(len(stops) - 1, i))
        if stops[i] == here:
            return False
        return self._go(*stops[i])

    def _valid_row(self, slot, page, row, window):
        pages = self.pages_of(slot)
        return 0 <= page < len(pages) and 0 <= row < max(1, pages[page].rows) and \
            0 <= window < self.page_windows(pages[page])

    def show_row(self, slot, page, row, window=0):
        """Make row `row` of a slot's page the active row, through the owner's hooks (zynthian
        shows its screen): another consumer's request (a driver's, shared_selection)"""
        if not self._valid_row(slot, page, row, window):
            return False
        return self._go(slot, page, row, window)

    def place(self, slot, page, row, window=0):
        """The state set directly, without the owner's hooks: a copy of the model mirroring the
        selection of another one (a driver's model of the screen's Grid layout)"""
        if not self._valid_row(slot, page, row, window):
            return False
        return self._set(slot, page, row, window)

    def row_screen(self, slot, page, row, window=0):
        """The zynthian screen (processor screen index, or chain controller page) of a row's
        window: the one its first controller came from (an empty row: its page's nearest row's);
        None: an empty page (no screen of its own) or no such page"""
        return self._screen_of(slot, page, row, window)

    def select(self, pos):
        """Select a cell (its place): its row becomes the active row (the window holding it)"""
        c = self.cell_at(pos)
        if c is None:
            return False
        row = pos // self.columns
        window = min(self.windows - 1, (pos % self.columns) // self.encoders)
        if (row, window) == (self.row, self.window):
            if pos != self.selected:
                self.selected = pos
                self._notify("state")
                return True
            return False
        return self._go(self.slot, self.page, row, window, selected=pos)

    def select_encoder(self, i):
        """Encoder i touched or turned: its cell is the selected one"""
        pos = self.encoder_pos(i)
        if pos >= 0 and (self.zctrl_at(pos) is not None or self.pot_at(pos)[0] is not None) and pos != self.selected:
            self.selected = pos
            self._notify("state")

    # Values as input

    def _writable(self, pos):
        z = self.zctrl_at(pos)
        return z if z is not None and not getattr(z, "readonly", False) else None

    def turn(self, pos, delta, fine=False):
        """An encoder's detents on a place: zctrl.nudge (zynthian's own steps: log, enum, integer);
        the changed controller, or None"""
        z = self._writable(pos)
        if z is None or not delta or getattr(z, "is_path", False):
            return None
        z.nudge(delta, fine=fine)
        return z

    def encoder_turn(self, i, delta, fine=False):
        """Encoder i of the active row's window"""
        z = self.turn(self.encoder_pos(i), delta, fine)
        if z is not None:
            self.select_encoder(i)
        return z

    def set(self, pos, value):
        """Set absolutely: value 0..1 of the range (a touch fader; logarithmic controllers as their
        MIDI mapping), stepped controllers to the nearest step"""
        z = self._writable(pos)
        if z is None or getattr(z, "is_path", False) or z.is_trigger:
            return None
        value = max(0.0, min(1.0, float(value)))
        steps = gd.cell_steps(z)
        if steps is not None:
            z.set_value(steps[round(value * (len(steps) - 1))])
        elif getattr(z, "is_logarithmic", False):
            # (the inverse of get_ctrl_midi_val's curve)
            z.set_value(z.value_min + z.value_range * (math.pow(10, value) - 1) / 9)
        else:
            z.set_value(z.value_min + value * z.value_range)
        return z

    def press(self, pos):
        """Press a cell: a toggle switches, a trigger fires, a list steps to its next label
        (wrapping), a file controller opens its selector; the changed controller, or None"""
        z = self._writable(pos)
        if z is None:
            return None
        kind = gd.cell_kind(z)
        if kind == gd.KIND_TOGGLE:
            z.toggle()
            return z
        if kind in (gd.KIND_TRIGGER, gd.KIND_LIST) and z.ticks:
            n = len(z.ticks)
            try:
                i = z.get_value2index()
            except Exception:
                i = -1
            z.set_value(z.ticks[0] if kind == gd.KIND_TRIGGER else z.ticks[(i + 1) % n])
            return z
        if kind == gd.KIND_PATH:
            z.nudge(1)
        return None

    def release(self, pos):
        """A press ended (momentary controls: hold)"""
        return None

    def momentary_at(self, pos):
        """The momentary controller of a place (a pad held while pressed: zctrl.press), or None"""
        z = self._writable(pos)
        return z if z is not None and getattr(z, "is_momentary", False) else None

    def hold(self, pos, on):
        """A momentary controller pressed (touch or push down: on) or let go: zctrl.press; the
        controller, None (not momentary). Pressing selects it."""
        z = self.momentary_at(pos)
        if z is None:
            return None
        if on:
            self.select(pos)
        z.press(on)
        return z

    # Knob pushes and the context buttons (an Electra One Mini preset's; docs/qt-grid-layout.md
    # "Mini presets")

    def push_target(self, pos):
        """(engine, control, pot) a push on a place reaches (its control's setSwitchCallback: the
        page view's hasSwitchCallback), None. A widget: the knob of that place (else its first)"""
        c = self.cell_at(pos)
        if c is None or not c.switch or c.engine is None or not hasattr(c.engine, "switch_control"):
            return None
        pot = c.pot
        if c.is_widget:
            row, column = divmod(pos, self.columns)
            pot = c.pot_at(row, column) or pot
        return (c.engine, c.control, pot) if pot is not None else None

    @staticmethod
    def push_send(target, down):
        """A push (down) or its release to a push_target; True: sent"""
        engine, control, pot = target
        try:
            return bool(engine.switch_control(control, pot, down))
        except Exception as e:
            logging.warning(f"grid push on knob {pot} of control {control}: {e}")
            return False

    @property
    def buttons(self):
        """The current page's context buttons ([GridButton or None] x 4), [] (no Mini page)"""
        page = self.detail.page if self.detail is not None and self.detail.page.buttons else self.current_page
        return list(page.buttons) if page is not None and page.buttons else []

    def button(self, n):
        """Context button n (0-3) of the current page, None"""
        buttons = self.buttons
        return buttons[n] if 0 <= n < len(buttons) else None

    def button_press(self, n, down):
        """Context button n (0-3) pressed (down) or let go: its switch callback hears both
        (switch_control on its pot, 9-12); a momentary pad is held while pressed (zctrl.press), a
        toggle switches and a list steps on the press. The zctrl changed (None)."""
        return self.press_button(self.button(n), down)

    @classmethod
    def press_button(cls, b, down):
        """A context button (a GridButton of any Mini page, not only the current one's) pressed
        (down) or let go, as button_press; the zctrl changed (None). A button with a switch
        callback is only pushed: a Mini preset's buttons are pads with a switch callback, pushed
        or pressed as pads "the same either way" (anton-ctrl presets/README.md); both would act
        twice (Euclid Drums' Next two pages on, its Mute toggled back)"""
        if b is None:
            return None
        if b.switch and b.engine is not None and hasattr(b.engine, "switch_control"):
            cls.push_send((b.engine, b.control, b.pot), down)
            return None
        z = b.zctrl
        if z is None or getattr(z, "readonly", False):
            return None
        if getattr(z, "is_momentary", False):
            z.press(down)
            return z
        if not down:
            return None
        kind = gd.cell_kind(z)
        if kind == gd.KIND_TOGGLE:
            z.toggle()
            return z
        if kind in (gd.KIND_TRIGGER, gd.KIND_LIST) and z.ticks:
            try:
                i = z.get_value2index()
            except Exception:
                i = -1
            z.set_value(z.ticks[0] if kind == gd.KIND_TRIGGER else z.ticks[(i + 1) % len(z.ticks)])
            return z
        return None

    def touch(self, pos, on=True):
        """A cell touched (on) or let go: touching selects it"""
        if on:
            self.select(pos)
        return self.cell_at(pos)

    def selected_turn(self, delta, fine=False):
        return self.turn(self.selected, delta, fine)

    def selected_reset(self):
        """The selected controller to its default"""
        z = self._writable(self.selected)
        if z is None:
            return None
        z.reset_value()
        return z

    # Values

    def shown_positions(self):
        """(pos, zctrl) of every controller on the current page (a detail page's over it: pos +
        DETAIL_POS)"""
        out = []
        for offset, cells in ((0, self.page_cells), (DETAIL_POS, self.detail_cells)):
            for c in cells:
                for i, z in enumerate(c.zctrls):
                    out.append((offset + c.row * self.columns + c.column + i, z))
        return out

    def poll(self):
        """The cells whose values changed since the last poll (a snapshot of the shown values, not
        zctrl.is_dirty); notifies ("values", cells) when there are"""
        seen = self._seen
        changed = []
        for pos, z in self.shown_positions():
            # (the engine's text and a held pad change without the value: text_serial)
            v = None if z is None else (z.value, getattr(z, "text_serial", 0))
            old = seen.get(pos)
            if old is None or old[0] is not z:
                seen[pos] = (z, v)
            elif old[1] != v:
                seen[pos] = (z, v)
                c = self.cell_at(pos % DETAIL_POS, self.detail_cells if pos >= DETAIL_POS else self.page_cells)
                if c is not None and c not in changed:
                    changed.append(c)
        if changed:
            self._notify("values", changed)
        return changed

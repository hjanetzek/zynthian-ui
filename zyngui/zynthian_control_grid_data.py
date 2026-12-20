"""Chain control's controller pages and cells, UI independent (no Qt, no Tk): the page list, the
cells' kinds, values and value math, the section colours and the selection shared between chain
control's screen and other consumers (DrivenByMoss's host pages, which place the Grid layout's
pages on a controller's pads: zyngui.zynthian_grid_placement). docs/qt-control-grid.md

- a **page** (GridPage) is one zynthian controller page: up to 4 controllers, in order, with its
  title and section (the chain's controllers, or the processor it belongs to). A processor
  without pages is a page without controllers (`empty`), so it stays selectable;
- a **cell**'s kind, value text, fraction, steps (cell_kind, cell_value_text, ...): what a cell
  shows of its controller;
- **values** are watched by comparison (ValueWatcher: one per consumer), never through
  zctrl.is_dirty, which chain control's controller slots consume (two consumers of the flag
  would steal each other's updates). zynthian has no per-value signal, and some engines write
  zctrl.value directly;
- **the value math** (ValueMath): an encoder's detent (turn), a strip's travel (turn_travel), a
  press, a reset (set_default) on a controller.

Shared with other consumers (a controller driver, e.g. DrivenByMoss's host pages):

- **the page list without Qt**: chain_page_items() (chain control's page list: the chain
  controllers' named pages of 4, then each processor's controller screens, a processor without
  screens as one selectable header) and grid_pages() (its GridPages), chain_pages() both at once;
- **section colours** as RGB: page_color(page) / section_color(color_index), the chain
  controllers' own (controlGridChainColor), the processors' from the theme's controlGridColors
  (the Qt UI passes them with set_section_colors / set_chain_color; without it ThemeBase's
  defaults);
- **the shared selection** (shared_selection, a SharedSelection): chain control's page, selected
  cell and window, and the Grid layout's active row, readable and requestable from any thread,
  with a zynsigman signal for every change (SS_GUI_CONTROL_GRID_PAGE / _CELL / _WINDOW / _ROW);
- **turn_travel**: a strip's travel (delta / 127 of the range) next to turn (an encoder's detent).
"""

import functools
import logging
import math
import os
import threading
from collections import namedtuple

from zyngine.zynthian_signal_manager import zynsigman

CELLS_PER_PAGE = 4

# turn_travel: the travel of a whole range (a controller's strip or fader, as MIDI's 0..127) and
# the fine resolution's divisor
TRAVEL = 127.0
FINE = 10.0

# Cell kinds: what a cell shows and what a tap does
KIND_EMPTY = "empty"        # no controller
KIND_FLOAT = "float"        # continuous: a bar or arc
KIND_INTEGER = "integer"    # integer steps: a bar or arc
KIND_LIST = "list"          # more than two labelled values: the label and its position
KIND_TOGGLE = "toggle"      # two values: on / off
KIND_TRIGGER = "trigger"    # one value: a button
KIND_PATH = "path"          # a file: its name


def cell_kind(zctrl):
    if zctrl is None:
        return KIND_EMPTY
    if getattr(zctrl, "is_path", False):
        return KIND_PATH
    if zctrl.is_trigger:
        return KIND_TRIGGER
    if zctrl.is_toggle:
        return KIND_TOGGLE
    if zctrl.ticks or (isinstance(zctrl.labels, list) and len(zctrl.labels) > 2):
        return KIND_LIST
    if zctrl.is_integer:
        return KIND_INTEGER
    return KIND_FLOAT


def cell_value_text(zctrl):
    """The value as text: the controller's label for it (zynthian_controller.get_value2label)"""
    if zctrl is None:
        return ""
    try:
        label = zctrl.get_value2label()
    except Exception:
        label = zctrl.value
    if isinstance(label, float):
        return f"{label:.3g}" if abs(label) < 1000 else f"{label:.0f}"
    return str(label)


def cell_fraction(zctrl, value=None):
    """The value's position, 0..1 (logarithmic controllers as their MIDI mapping); value: another
    value of the controller (the effective value of a modulated one), default its value"""
    if zctrl is None:
        return 0.0
    if value is None:
        value = zctrl.value
    if isinstance(value, str):
        labels = getattr(zctrl, "labels", None) or []
        if value in labels and len(labels) > 1:
            return labels.index(value) / (len(labels) - 1)
        return 0.0
    try:
        return max(0.0, min(1.0, zctrl.get_ctrl_midi_val(value) / 127))
    except Exception:
        rng = zctrl.value_range or 1
        try:
            return max(0.0, min(1.0, (value - zctrl.value_min) / rng))
        except TypeError:
            return 0.0


def cell_origin(zctrl):
    """Where a bar starts, 0..1: the zero of a range across it (pan, detune), else 0"""
    try:
        if zctrl is None or zctrl.ticks or zctrl.is_logarithmic or not zctrl.value_range:
            return 0.0
        if zctrl.value_min < 0 < zctrl.value_max:
            return -zctrl.value_min / zctrl.value_range
    except (TypeError, AttributeError):
        pass
    return 0.0


def cell_list_index(zctrl):
    """(index, count) of a list's / toggle's value, (-1, 0) for others"""
    if zctrl is None or not zctrl.ticks:
        return -1, 0
    try:
        return zctrl.get_value2index(), len(zctrl.ticks)
    except Exception:
        return -1, len(zctrl.ticks)


def cell_items(zctrl):
    """A list's / toggle's values as [(label, value)], [] for others"""
    if zctrl is None or not zctrl.ticks or not isinstance(zctrl.labels, list):
        return []
    return list(zip((str(label) for label in zctrl.labels), zctrl.ticks))


def cell_name(zctrl):
    if zctrl is None:
        return ""
    return (zctrl.short_name or zctrl.name or "").replace("_", " ")


def cell_steps(zctrl):
    """The values of a stepped controller in order (a list's / toggle's ticks, a toggle's two
    values, the integers of an integer range), None for continuous ones"""
    if zctrl is None:
        return None
    ticks = getattr(zctrl, "ticks", None)
    if ticks and len(ticks) > 1:
        return list(ticks)
    lo, hi = zctrl.value_min, zctrl.value_max
    if not isinstance(lo, (int, float)) or not isinstance(hi, (int, float)) or hi <= lo:
        return None
    if zctrl.is_toggle:
        return [lo, hi]
    if zctrl.is_integer and not zctrl.is_logarithmic:
        return range(int(lo), int(hi) + 1) if hi - lo >= 1 else None
    return None


# Chain control's page list (zynthian_gui_control.fill_list), without Qt

PageItem = namedtuple("PageItem", "title separator header data")
"""A row of chain control's page list: a section title (separator: "CHAIN", the processor's
name), a page (data ("chain", None, (chain controller page, zctrls)) or ("proc", processor,
screen index)) or a processor without pages (header: a selectable section title, data
("empty", processor, 0))"""

CHAIN_SECTION = "CHAIN"


def chain_zctrl_pages(chain):
    """The chain's controller pages (zyngine.zynthian_zctrl_pages.ZctrlPages: the chain
    controllers), None without"""
    zpages = getattr(chain, "zctrl_pages", None) if chain is not None else None
    return zpages if zpages is not None and hasattr(zpages, "zctrls") else None


def zctrl_assign(chain, zctrl, slot, page=None):
    """Put a controller (None: clear the slot) into a chain controller slot: page None: flat
    slot `slot` counted from the current page (slots 0-3 the current page, 4-7 the next one:
    the JAM's row of 8 strips; the pages up to it created), else slot `slot` (0-3) of `page`;
    slot -1: remove the controller from all pages (empty default-named last pages go). The
    page's index (-1: nothing done). Call it in the GUI thread (drivers:
    shared_selection.request_zctrl_assign)"""
    zpages = chain_zctrl_pages(chain)
    if zpages is None:
        return -1
    if slot < 0:
        if zctrl is None or not zpages.remove(zctrl, prune=True):
            return -1
        zctrl_pages_changed(chain)
        return 0
    if page is None:
        page = zpages.assign_flat(zctrl, slot, max(0, zpages.current_page()))
    else:
        page = zpages.assign(zctrl, page, slot)
    if page >= 0:
        zctrl_pages_changed(chain)
    return page


def zctrl_pages_changed(chain):
    """A chain's controller pages changed (assigned, renamed, moved ...): SS_GUI_CONTROL_GRID_ZCTRL_PAGES,
    so consumers (DrivenByMoss's host pages) read the pages again"""
    zynsigman.send(zynsigman.S_GUI, zynsigman.SS_GUI_CONTROL_GRID_ZCTRL_PAGES, chain=getattr(chain, "chain_id", None))


def chain_page_items(chain, processors, current_processor=None):
    """Chain control's page list of a chain: the chain controllers' pages (CHAIN: named pages of
    4), then each processor's controller screens under its name, a processor without screens
    (no soundfont / preset loaded yet, the audio player without a file, a plugin without
    controllers) as a selectable header. Returns (items, selected): selected is the row of the
    chain controller page the screen shows (zctrl_pages.shown), else of the current processor's
    current screen (or of its header), else the first page, None without pages. chain None:
    only the processors (a special processor's screen)"""
    items = []
    selected = None
    zctrl_selected = None
    zpages = chain_zctrl_pages(chain)
    if zpages is not None and zpages.pages:
        # The chain controllers first (docs/chain-controller-pages.md)
        items.append(PageItem(CHAIN_SECTION, True, False, None))
        for i, page in enumerate(list(zpages.pages)):
            if zpages.shown == i:
                zctrl_selected = len(items)
            items.append(PageItem(page.name, False, False, ("chain", None, (i, zpages.zctrls(i)))))
    for proc in processors:
        screens = proc.get_ctrl_screens()
        name = proc.engine.name.split("/")[-1]
        if not screens:
            if proc == current_processor:
                selected = len(items)
            items.append(PageItem(name, False, True, ("empty", proc, 0)))
            continue
        items.append(PageItem(name, True, False, None))
        for j, title in enumerate(screens):
            if proc == current_processor and j == proc.get_current_screen_index():
                selected = len(items)
            items.append(PageItem(title, False, False, ("proc", proc, j)))
    if zctrl_selected is not None:
        selected = zctrl_selected
    if selected is None:
        selected = next((i for i, item in enumerate(items) if not item.separator), None)
    return items, selected


def _page_item(item):
    """A PageItem of a page list row (a PageItem, or the Qt UI's entry dict)"""
    if isinstance(item, dict):
        return PageItem(item["title"], item["separator"], item.get("header", False), item["data"])
    return item


def grid_pages(items):
    """The GridPages of a page list (chain_page_items' items, or the Qt UI's entries): one per
    page row, its key the row, sections counted from 0 (the chain controllers, then each
    processor); colours: the chain controllers' own (color_index -1), the processors' counted
    from 0 without them (a processor keeps its colour with or without chain controllers).
    Returns (pages, rows): rows[i] is page i's row"""
    pages = []
    rows = []
    section, section_index = "", -1
    chain_sections = 0
    for row, item in enumerate(items):
        item = _page_item(item)
        if item.separator:
            section = item.title
            section_index += 1
            continue
        kind, proc, arg = item.data
        if kind == "chain":
            zctrls = arg[1]
        elif kind == "empty":
            section = item.title
            section_index += 1
            zctrls = []
        else:
            try:
                zctrls = proc.get_ctrl_screen(item.title)
            except Exception:
                zctrls = []
        if kind == "chain":
            if not chain_sections:
                chain_sections = 1
            color_index = -1
        else:
            color_index = max(0, section_index - chain_sections)
        pages.append(GridPage(row, item.title, section.title() if section.isupper() else section,
                              max(0, section_index), zctrls, empty=(kind == "empty"),
                              kind=kind, color_index=color_index))
        rows.append(row)
    return pages, rows


def chain_pages(chain, processors, current_processor=None):
    """The GridPages of a chain's page list (chain_page_items + grid_pages) and the index of the
    selected one (-1: none)"""
    items, selected = chain_page_items(chain, processors, current_processor)
    pages, rows = grid_pages(items)
    return pages, rows.index(selected) if selected in rows else -1


# Section colours: the theme's controlGridColors (ThemeBase.qml's until the UI passes its theme's)

DEFAULT_SECTION_COLORS = ("#5a9ef0", "#f49500", "#03a598", "#c44795", "#f45c51")
_section_colors = [DEFAULT_SECTION_COLORS]
# The chain controllers' section: a fixed colour of its own (ThemeBase.qml's controlGridChainColor)
DEFAULT_CHAIN_COLOR = "#d8d8d8"
_chain_color = [DEFAULT_CHAIN_COLOR]


def _rgb(color):
    """(r, g, b) of "#rrggbb" / "#aarrggbb" / "rrggbb", None if it isn't one"""
    text = str(color).strip().lstrip("#")
    if len(text) == 8:
        text = text[2:]
    try:
        return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)) if len(text) == 6 else None
    except ValueError:
        return None


def set_section_colors(colors):
    """The theme's section colours (controlGridColors, "#rrggbb"); empty or None: the defaults"""
    rgb = [c for c in (_rgb(color) for color in (colors or ())) if c is not None]
    _section_colors[0] = tuple(f"#{r:02x}{g:02x}{b:02x}" for r, g, b in rgb) or DEFAULT_SECTION_COLORS


def section_colors():
    return list(_section_colors[0])


def set_chain_color(color):
    """The theme's colour of the chain controllers' section (controlGridChainColor); None: the
    default"""
    _chain_color[0] = color if _rgb(color) is not None else DEFAULT_CHAIN_COLOR


def chain_color():
    return _chain_color[0]


# The chains' own colours by MIDI channel: zynthian's launcher colours (zynthian_gui_config.
# LAUNCHER_COLOUR, the launcher pads' and the controller drivers' track colours) unless the Qt UI
# passes its theme's (Theme.launcherGroupColors, as the arranger's and note view's tracks)
_chain_colors = [None]


def set_chain_colors(colors):
    """The theme's colours of the chains by MIDI channel ("#rrggbb"); empty or None: zynthian's
    launcher colours"""
    rgb = [c for c in (_rgb(color) for color in (colors or ())) if c is not None]
    _chain_colors[0] = tuple(f"#{r:02x}{g:02x}{b:02x}" for r, g, b in rgb) or None


def chain_colors():
    """The chains' colours by MIDI channel ("#rrggbb"): the theme's, else zynthian's launcher
    colours (empty without zynthian_gui_config)"""
    if _chain_colors[0] is not None:
        return list(_chain_colors[0])
    try:
        from zyngui import zynthian_gui_config
        return [c["rgb"] for c in zynthian_gui_config.LAUNCHER_COLOUR[:16]]
    except Exception:
        return []


def chain_rgb(chain):
    """A chain's own colour as RGB, as its launcher pads and track: the colour of its MIDI
    channel (chain_colors), else (an audio chain, no chain) the chain controllers' section colour
    (chain_color)"""
    chan = getattr(chain, "midi_chan", None)
    colors = chain_colors()
    if isinstance(chan, int) and 0 <= chan < len(colors):
        rgb = _rgb(colors[chan])
        if rgb is not None:
            return rgb
    return _rgb(_chain_color[0])


def chain_hex(chain):
    """A chain's own colour (chain_rgb) as a #rrggbb string"""
    r, g, b = chain_rgb(chain)
    return f"#{r:02x}{g:02x}{b:02x}"


def section_color(index):
    """The RGB colour of a colour index (GridPage.color_index: -1 the chain controllers' own,
    processors from 0, wrapping as the Qt grid's accent)"""
    if int(index) < 0:
        return _rgb(_chain_color[0])
    colors = _section_colors[0]
    return _rgb(colors[int(index) % len(colors)])


def page_color(page):
    """The RGB colour of a GridPage (its section's)"""
    return section_color(page.color_index)


class GridPage:
    """A controller page: key (the UI's own reference, e.g. the page list entry), title, section
    (its section's title), section_index (the sections in order), zctrls (up to 4, None for
    gaps), empty (a processor without pages), kind ("chain": a chain controller page, "proc",
    "empty"), color_index (the colour: -1 the chain controllers', else the processor sections
    from 0)"""

    def __init__(self, key, title, section="", section_index=0, zctrls=(), empty=False, kind="proc",
                 color_index=None):
        self.key = key
        self.title = title
        self.section = section
        self.section_index = section_index
        self.zctrls = list(zctrls)[:CELLS_PER_PAGE]
        self.empty = empty
        self.kind = kind
        self.color_index = section_index if color_index is None else color_index

    def __repr__(self):
        return f"GridPage({self.section}/{self.title})"


class ValueMath:
    """The value math of cells on a controller's surface: an encoder's detent (turn), a strip's
    travel (turn_travel), a press (press) and a reset (set_default), each on a controller; the
    travel's rest is kept per controller (one ValueMath per consumer)"""

    def __init__(self):
        self._travel = {}           # turn_travel: id(zctrl) -> (zctrl, value, the rest)

    def turn(self, z, delta, fine=False):
        """Change a controller by delta steps (as an encoder: zctrl.nudge); the changed
        controller, or None"""
        if z is None or getattr(z, "readonly", False) or not delta or getattr(z, "is_path", False):
            return None
        z.nudge(delta, fine=fine)
        self._travel.pop(id(z), None)
        return z

    def turn_travel(self, z, delta, fine=False):
        """Change a controller by a strip's travel: the normalized value moves by delta / TRAVEL
        (fine: a tenth of it), so a swipe across a strip of TRAVEL is the whole range (logarithmic
        controllers in their logarithmic scale, as nudge). Stepped controllers (lists, toggles,
        integers) accumulate the travel and step by one value at every 1 / (values - 1); the rest
        is kept per controller (dropped when the direction turns or the value was changed
        elsewhere). The changed controller, or None"""
        if z is None or getattr(z, "readonly", False) or not delta or getattr(z, "is_path", False) or z.is_trigger:
            return None
        amount = delta / TRAVEL / (FINE if fine else 1.0)
        steps = cell_steps(z)
        if steps is not None:
            index = z.get_value2index() if z.ticks else min(range(len(steps)), key=lambda i: abs(steps[i] - z.value))
            last = self._travel.get(id(z))
            rest = last[2] if last is not None and last[0] is z and last[1] == z.value and last[2] * amount > 0 else 0.0
            rest += amount * (len(steps) - 1)
            move = int(rest + (1e-9 if rest > 0 else -1e-9))
            rest -= move
            target = max(0, min(len(steps) - 1, index + move))
            if target in (0, len(steps) - 1) and target != index + move:
                rest = 0.0      # at an end: no rest to turn back first
            if target != index:
                z.set_value(steps[target])
            self._travel[id(z)] = (z, z.value, rest)
            return z
        rng = z.value_range
        if not rng:
            return None
        if z.is_logarithmic:
            log_val = math.log10((9 * z.value - (10 * z.value_min - z.value_max)) / rng)
            log_val = min(1, max(0, log_val + amount))
            z.set_value((math.pow(10, log_val) * rng + (10 * z.value_min - z.value_max)) / 9)
        else:
            z.set_value(z.value + amount * rng)
        return z

    @staticmethod
    def press(z):
        """Press a controller: a toggle switches, a trigger fires, a list steps to the next label
        (wrapping), a file controller opens the file selector; the changed controller, or None"""
        if z is None or getattr(z, "readonly", False):
            return None
        kind = cell_kind(z)
        if kind == KIND_TOGGLE:
            z.toggle()
            return z
        if kind in (KIND_TRIGGER, KIND_LIST) and z.ticks:
            # (not zctrl.toggle(): it looks the value up in the ticks exactly, which fails for
            # float ticks, e.g. 0.3 against 0.30000001192092896)
            n = len(z.ticks)
            try:
                i = z.get_value2index()
            except Exception:
                i = -1
            z.set_value(z.ticks[0] if kind == KIND_TRIGGER else z.ticks[(i + 1) % n])
            return z
        if kind == KIND_TRIGGER:
            # A trigger without ticks (LV2 pprops:trigger since upstream 4a774b18: a one-shot
            # or a nudge, e.g. -1/0/+1) fires its maximum, as Tk's controller widget does
            z.set_value(z.value_max)
            return z
        if kind == KIND_PATH:
            z.nudge(1)
        return None

    @staticmethod
    def set_default(z):
        if z is None or getattr(z, "readonly", False):
            return None
        z.reset_value()
        return z


def _shown_state(z):
    """What a cell shows of its controller: the value and what labels and places it (an engine can
    change a controller's range and labels while the value stays, e.g. the jalv engine's dynamic
    range controllers, zynthian_controller.set_engine_range)"""
    if z is None:
        return None
    return (z.value,) + tuple(getattr(z, a, None) for a in ("value_min", "value_max", "labels", "is_toggle", "is_trigger",
                                                            "text_serial"))


class ValueWatcher:
    """One consumer's view of the cells' values: changed(cells) compares each cell's controller
    and value (with its range and labels) with what it saw last (never zctrl.is_dirty) and
    returns the changed cells; a cell that now shows another controller counts as seen, not
    changed (its consumer redraws it with the structure)"""

    def __init__(self):
        self._seen = {}     # cell id -> (zctrl, _shown_state(zctrl))

    def changed(self, cells):
        out = []
        seen = self._seen
        for c in cells:
            z = c.zctrl
            v = _shown_state(z)
            old = seen.get(c.id)
            if old is None or old[0] is not z:
                seen[c.id] = (z, v)
            elif old[1] != v:
                seen[c.id] = (z, v)
                out.append(c)
        return out

    def reset(self):
        self._seen.clear()


# The Grid layout's shapes (docs/qt-grid-layout.md "Shapes"): zynthian's controller screens one a
# row of 4 x 4 pages, an Anton source's pages in the layout its preset is loaded with: an mk2
# layout 6 x 6, a Mini layout 4 x 2 (a project has one or both: the Anton Pages option says which
# a project with both loads on Auto, "mk2" or "mini"; the engine's per-source choice wins; no
# repacking of one into the other). The layout's name as reported to the consumers
# (report_grid_layout) carries the option: GRID_NAMES (a DrivenByMoss host page doesn't mirror it:
# its own model follows zynthian's screen, as in v5)
ANTON_PAGES_VAR = "ZYNTHIAN_QT_GRID_ANTON"
ANTON_PAGES = ("mk2", "mini")
GRID_NAMES = {"mk2": "grid44", "mini": "grid44-mini"}


def anton_pages(value=None):
    """The Anton Pages option ("mk2", "mini"; value None: ZYNTHIAN_QT_GRID_ANTON), "mk2" when unknown"""
    if value is None:
        value = os.environ.get(ANTON_PAGES_VAR, "")
    value = str(value).strip().lower()
    return value if value in ANTON_PAGES else "mk2"


def reported_layout(layout, anton=None):
    """The name chain control reports for its layout: the Grid layout's with the Anton Pages option
    (GRID_NAMES), others as they are"""
    return GRID_NAMES[anton_pages(anton)] if layout == "grid" else layout


# The shared selection: chain control's, read and requested by other consumers

Selection = namedtuple("Selection", "chain page slot first_row rows layout")
"""A chain's selection: chain (its chain_id), page (the index in chain_pages' pages, -1: none),
slot (the selected cell's slot in that page, -1: none), first_row / rows / layout (the screen's
grid window; layout "" without a grid shown)"""

GridRow = namedtuple("GridRow", "chain slot page row layout")
"""The Grid layout's active row (zyngui.zynthian_grid_model.GridModel of chain control's Grid
layouts): chain (its chain_id), slot, page (of the slot), row; layout: the Grid layout's name
(reported_layout: "grid44", "grid44-mini"), "" when chain control shows no Grid layout (slot, page, row -1)"""


class SharedSelection:
    """Chain control's selection (the page the encoders turn, its selected cell, the grid's
    window), shared with other consumers, e.g. a controller driver showing the grid (DrivenByMoss's
    host pages). One instance: shared_selection.

    - **The owner** (the screen, set_owner) holds the selection and reports every change with
      report_page / report_cell / report_window, whatever its origin (touch, encoders, the page
      list, a driver's request). Each report that changes the state sends a zynsigman signal
      (S_GUI, SS_GUI_CONTROL_GRID_PAGE / _CELL / _WINDOW) with the new state as keywords: chain,
      page, slot (page and cell), first_row, rows, layout (window). Sent directly from the
      reporting thread (the GUI thread); receivers on other threads only take note.
    - **Requests** (request_page, request_cell, request_open, request_window), from any thread:
      passed to the owner (owner.grid_selection_request(kind, chain, page, slot, first_row)), which
      applies them on its thread (Qt: queued to the GUI thread) and reports the result; without
      an owner (no chain control screen, e.g. the Tk UI) applied here at once (an "open" only
      selects). A request names the chain it means: one for another chain than the owner's is
      dropped by it.
    - **Reading** (get(chain)), from any thread: the last reported state of that chain, None if
      the selection is another chain's (the consumer then uses chain_pages' default).

    Page indices are those of chain_pages(chain, chain.get_processors(), chain.current_processor),
    the same for the screen and the consumers.

    - **The Grid layout's active row** (report_grid_row, grid_row, request_grid_row): the row the
      encoders drive in chain control's Grid layouts (GridModel: slot, page of the slot, row),
      so a consumer building the same GridModel of the chain (the same size: the layout's name)
      shows and moves the same row; SS_GUI_CONTROL_GRID_ROW with chain, slot, page, row, layout.
    - **Chain control's layout** (report_grid_layout, grid_layout): the layout the owner uses
      (reported_layout: "grid44", "grid44-mini", "v5" ...), shown or not, so a consumer builds its Grid model of that
      size for any chain; without an owner's report the configured one
      (ZYNTHIAN_QT_CONTROL_LAYOUT); SS_GUI_CONTROL_GRID_LAYOUT with layout."""

    def __init__(self):
        self._lock = threading.Lock()
        self.owner = None
        self._state = Selection(None, -1, -1, 0, 0, "")
        self._grid_row = GridRow(None, -1, -1, -1, "")
        self._grid_layout = None

    def set_owner(self, owner):
        self.owner = owner

    def clear_owner(self, owner):
        if self.owner is owner:
            self.owner = None

    def owner_shown(self):
        """The owner (chain control) is on screen: its `shown` (False without an owner)"""
        return bool(getattr(self.owner, "shown", False))

    @property
    def state(self):
        with self._lock:
            return self._state

    def get(self, chain):
        """The selection of a chain (its chain_id), None if the shared one is another chain's"""
        state = self.state
        return state if state.chain is not None and state.chain == chain else None

    # The owner's reports (its thread)

    def _update(self, **changes):
        with self._lock:
            old = self._state
            new = old._replace(**changes)
            self._state = new
        return old, new

    def report_page(self, chain, page, slot=-1):
        """The selected page changed (and with it the cell: slot)"""
        old, new = self._update(chain=chain, page=page, slot=slot)
        if (old.chain, old.page) != (new.chain, new.page):
            zynsigman.send(zynsigman.S_GUI, zynsigman.SS_GUI_CONTROL_GRID_PAGE, chain=chain, page=page, slot=slot)
        if (old.chain, old.page, old.slot) != (new.chain, new.page, new.slot):
            zynsigman.send(zynsigman.S_GUI, zynsigman.SS_GUI_CONTROL_GRID_CELL, chain=chain, page=page, slot=slot)

    def report_cell(self, chain, page, slot):
        """The selected cell changed (a controller of the selected page touched or turned)"""
        self.report_page(chain, page, slot)

    def report_window(self, chain, first_row, rows, layout):
        """The screen's grid window changed (layout "": no grid shown)"""
        old, new = self._update(chain=chain, first_row=first_row, rows=rows, layout=layout)
        if (old.chain, old.first_row, old.rows, old.layout) != (new.chain, new.first_row, new.rows, new.layout):
            zynsigman.send(zynsigman.S_GUI, zynsigman.SS_GUI_CONTROL_GRID_WINDOW, chain=chain, first_row=first_row,
                           rows=rows, layout=layout)

    def report_grid_row(self, chain, slot, page, row, layout):
        """The Grid layout's active row changed (layout "": no Grid layout shown)"""
        new = GridRow(chain, slot, page, row, layout)
        with self._lock:
            old = self._grid_row
            self._grid_row = new
        if old != new and hasattr(zynsigman, "SS_GUI_CONTROL_GRID_ROW"):
            zynsigman.send(zynsigman.S_GUI, zynsigman.SS_GUI_CONTROL_GRID_ROW, chain=chain, slot=slot, page=page,
                           row=row, layout=layout)

    def report_grid_layout(self, layout):
        """Chain control's layout changed (its effective one: the user's choice, else the theme's)"""
        with self._lock:
            old = self._grid_layout
            self._grid_layout = layout
        if old != layout and hasattr(zynsigman, "SS_GUI_CONTROL_GRID_LAYOUT"):
            zynsigman.send(zynsigman.S_GUI, zynsigman.SS_GUI_CONTROL_GRID_LAYOUT, layout=layout)

    @property
    def grid_layout(self):
        """Chain control's layout as its owner reported it, else the configured one
        (ZYNTHIAN_QT_CONTROL_LAYOUT, "" unset: the theme's default)"""
        with self._lock:
            layout = self._grid_layout
        if layout is None:
            layout = reported_layout(os.environ.get("ZYNTHIAN_QT_CONTROL_LAYOUT", "").strip())
        return layout

    def grid_row(self, chain):
        """The Grid layout's active row of a chain (its chain_id), None if it is another chain's"""
        with self._lock:
            state = self._grid_row
        return state if state.chain is not None and state.chain == chain else None

    # Requests (any thread)

    def _request(self, kind, chain, page=-1, slot=-1, first_row=0):
        owner = self.owner
        if owner is not None:
            owner.grid_selection_request(kind, chain, page, slot, first_row)
        elif kind == "window":
            state = self.state
            self.report_window(chain, first_row, state.rows, state.layout)
        else:
            self.report_page(chain, page, slot)

    def request_page(self, chain, page):
        """Select a page (its first controller the selected cell)"""
        self._request("page", chain, page)

    def request_cell(self, chain, page, slot):
        """Select a page and a cell of it"""
        self._request("cell", chain, page, slot)

    def request_open(self, chain, page):
        """As a tap on the page's header: select the page; the selected page of a processor
        without pages (an empty page) opens its banks / presets (the owner's; without an owner
        only selected)"""
        self._request("open", chain, page)

    def request_window(self, chain, first_row):
        """Show the window from first_row (the selection stays)"""
        self._request("window", chain, first_row=first_row)

    def request_grid_row(self, chain, slot, page, row):
        """Make a row of the Grid layout the active one (GridModel: slot, page of the slot, row):
        the owner shows it (its zynthian screen with it) when it shows a Grid layout, else drops
        it; without an owner reported at once (layout "")"""
        owner = self.owner
        if owner is not None:
            owner.grid_selection_request("grid_row", chain, page, slot, row)
        else:
            self.report_grid_row(chain, slot, page, row, "")

    def request_show(self, chain):
        """Bring chain control of the active chain (chain: its chain_id; another one is dropped)
        to the front, if it isn't shown: a controller switched to the host's pages (the JAM's
        HostPageShow), or navigates them. The owner decides (not over a dialog, a menu or a
        move); it lands where its selection is, so a page / cell request right after it selects
        the driver's page. Without an owner (the Tk UI): nothing. True if the owner got it"""
        owner = self.owner
        if owner is not None and hasattr(owner, "grid_show_request"):
            owner.grid_show_request(chain)
            return True
        return False

    def request_zctrl_assign(self, chain, zctrl, slot, page=None):
        """zctrl_assign (a chain controller slot; page None: flat slot `slot` from the current
        page, 4-7 the next page) in the owner's thread, which then rebuilds its pages (chain: the
        chain object, not its id); without an owner at once"""
        owner = self.owner
        call = functools.partial(zctrl_assign, chain, zctrl, slot, page)
        if owner is not None and hasattr(owner, "grid_zctrl_request"):
            owner.grid_zctrl_request(chain, call)
        else:
            call()


shared_selection = SharedSelection()

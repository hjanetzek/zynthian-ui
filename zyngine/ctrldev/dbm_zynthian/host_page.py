# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Control Device Driver
#
# DrivenByMoss on zynthian: chain control's grid as the host's pages
#
# Copyright (C) 2026 Hannes Janetzek
#
# ******************************************************************************
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation; either version 2 of
# the License, or any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# For a full copy of the GNU General Public License see the LICENSE.txt file.
#
# ******************************************************************************

"""zynthian's chain control Grid as the host's parameter pages, **placed by zynthian** on the
surface (doc/HOST_PAGE_PLAN.md §12; zynthian-ui docs/qt-grid-layout.md "DrivenByMoss host
pages"): a controller with pads and encoders (the Maschine JAM, Mk2) shows the active chain's
pages of the Qt Grid layout, with the selection shared with zynthian's screen. zynthian puts
every cell on a pad (``HostCellPad``) and every encoder of a control set on a cell
(``HostSetSlot``); the core only draws and sends the input.

It needs zynthian-ui's grid modules (``zyngui.zynthian_control_grid_data``, ``.zynthian_grid_model``,
``.zynthian_grid_placement``: grid_module() / grid_model_module() / placement_module()); without
them the host-page commands stay undeclared (commands.py).

- **The surface** (``HostPageSurface``, after every ``HostPageShow`` on): pads x, y and encoders
  (the JAM's full surface 8 x 8 / 8, its strips 0 x 0 / 8, the Mk2's 4 x 4 / 8); the host pages
  are built for it (a new epoch).
- **The model**: a GridModel of its own on the tick thread (the model isn't thread safe), built
  as the screen's (``GridModel(pack=False)``: zynthian's controller screens unpacked, screen i on
  row i % 4 of a 4 x 4 page; an Anton source's mk2 pages 6 x 6, its Mini pages 4 x 2 with their
  context buttons), again when chain_pages' signature changes.
- **Control sets**: a row of a screen page (two rows, the paging window, while a surface pages 8:
  ``GridModel.page_paging``; the chain controllers one row), a row of an mk2 page, a Mini page.
- **Host pages and placement** (zyngui.zynthian_grid_placement): a section is a slot (the chain
  controllers, a processor, the mixer strip); its sets make host pages by the admin option
  "Surface Placement" (zynthian_ctrl_paging.placement): **mirror** a page of the screen's Grid,
  **pack** as many sets as fit the pads; an Anton source's pages are designed layouts, always
  mirrored. On a surface 8 x 8 or larger the top row is the section's host pages, the bottom row
  the sections (a Mini host page: pads 1-4 the active Mini page's context buttons): **navigation
  cells**, toggles (on: the selected one) in the page's / section's colour; a press selects it.
- **Cells**: ids by set (each set's places in reading order), then the Mini pages' context
  buttons (4 a set), the navigation cells at NAV_PAGES / NAV_SECTIONS; independent of where they
  are placed (a mirrored page taller than the pads scrolls with the active set, a Mini page's
  buttons follow the active page: only the pads change). All MAX_CELLS are reported (the unused
  ones empty), so no cell of an earlier host page stays.
- **The selection** is zynthian's: the active set is the Grid layout's active row (the shared
  ``grid_row`` while chain control shows the Grid layout followed, else the own model following
  zynthian's selected page, GridModel.follow); set / page / section commands become requests to
  the screen (``request_grid_row``), the result comes back as a zynsigman signal (bridge.py: a
  full pass). Without the Grid layout on the screen the selected cell is shared too (a press
  ``request_cell``).
- **Reports** (``collect_full``: structure, placement, values and selection; ``collect_fast``:
  the values and texts of the cells that changed, by ``ValueWatcher``), only while shown. The
  epoch counts the changes of which controller a cell holds.
- **Commands**: cell commands of another epoch are dropped (a release reaches the place its press
  did, whatever the epoch). Turns: a detent (zctrl.nudge) or a strip's travel; a Lua widget's
  cell turns and touches the widget's knob of its first column; a press by the cell's kind (a
  momentary controller held while pressed, a control with a switch callback pushed, both edges;
  a Mini page's context button as the Grid layout's), on another set it becomes the active one
  first. ``show`` on opens chain control of the active chain on zynthian's screen (not over a
  menu or dialog); navigation and presses bring it to the front again.
- **Chain controllers** (docs/chain-controller-pages.md): their pages are the first section;
  ``assign`` (the JAM's hold-a-row + touch-a-strip, slots 0-7) puts a cell's controller into slot
  n % 4 of page current + n // 4.
- **An Anton source's live colours and detail pages** (zynthian_engine_anton.view_listeners):
  the events are kept (any thread) and taken by the next pass into the own model; "colors" puts
  the shown cells' colours and on states again in the fast pass, "detail" asks for a full one. A
  cell's colour is its own (an Anton pad's page view colour: Step Seq's steps carry their state
  in it), else its section's (gd.section_color(cell.color_index); the chain's own controllers,
  the chain controller pages and the mixer strip: the chain's colour, gd.chain_rgb), a toggle that is off dimmed
  unless the core draws HostCellOn. While a detail page shows over a page, the places of its panel
  hold the detail page's cells (a Mini page: its 4 x 2 and its buttons), the others are disabled
  (a press there closes it, as do page and section commands).
- **Surface sections** (zynthian_engine.get_surface_sections: pads and encoders an engine gives a
  surface, e.g. a virtual grid and arc): host pages of the processor's section after its
  parameter pages, built here only (not GridModel pages: the screen's Grid is unchanged, it has
  the engine's own widget). A **pads** section: a page per window of the surface's pads (by rows,
  then columns), the whole pad surface without navigation cells (a grid's rows stay together: a
  16 x 8 grid on the JAM's 8 x 8 is two pages, "x1-8" / "x9-16" in their names, set names and
  the mapping notice); none on a surface without pads. Its cells are momentary (trigger: a press
  both edges → ``press(x, y, on)``, x, y in the whole section), coloured by the hue (white
  without) and lit by **HostCellLevel** (0-15; a "colors" section's cells their colour, no level;
  every other cell -1; reported only with a binding that has it). An **encoders** section: one
  page, a set of up to ``encoders`` items a row (on the pads and in the navigation frame as other
  pages), fader cells valued by the item; a turn → ``turn(delta, "detent" | "travel")`` (not the
  value math), a touch (or a press on its pad) → ``push(on)``. The shown section page is the host
  pages' own (``_section_page``), left once zynthian's selection moves from the place it was shown
  at (the screen, a page or section command, another chain). The fast pass polls the shown
  section: a moved ``gen`` reports only the cells that changed; another shape (columns, rows,
  item names) or the section gone: a full pass, a new epoch. ``surface_shown(processor, id, on)``
  says on while the shown host page holds a section, off when it no longer does (another page,
  section or chain, show off, close). The engine's callbacks run on the tick thread, their
  exceptions logged once, never failing a pass.
- **The pad mode** (``HostPageSurface``'s mode ``pads``, e.g. norns' grid next to the JAM's Play
  and Drum modes): the pads show only the active chain's pad section (a pads section flagged
  ``"pads"``, its name the mode's: ``ChannelPadSurface`` per track, reporter.py), its windows as
  host pages (the host-page navigation moves them), no navigation cells; it stays shown while
  zynthian's selection moves within the chain. A pad with a note (the section's ``"notes"``,
  ``channel << 8 | note``) reports **HostCellNote**: the core plays it on ``<client>:host_out``
  itself (no press command; the engine routes host_out, e.g. into norns' "grid in"); a pad without
  one presses as before.
- A widget cell without input (no knob or switch callback: a display, e.g. Euclid Drums' Ring)
  is reported disabled.
- **Counted lists** (host pages, sections, sets): the core drops the items past a smaller count
  (HostSetCount 0 on a page without sets, the Lanes); the reporter only sends changes, so the
  items past it are forgotten (``collect_full``'s ``forget``) and reported again when the count
  grows (else the next page's sets kept the values from before: the strips dark).
- **Errors**: a chain whose pages fail to read is reported as none (``exists`` false, logged
  once); a failing command is logged (commands.py), the driver goes on.

Cell kinds: empty 0, float/integer 1 (fader), list 2, toggle 3, trigger 4, relative 5 (a Lua
widget's knob), path 6 (action).
"""

import importlib
import logging
import sys
import threading
import weakref

from dbm_host.reporter import M
from zyngine import zynthian_ctrl_paging as paging
from zyngine.ctrldev.dbm_zynthian import notify

logger = logging.getLogger("dbm_zynthian")

KINDS = {"empty": 0, "float": 1, "integer": 1, "list": 2, "toggle": 3, "trigger": 4, "relative": 5, "path": 6}
EMPTY_COLOR = (0, 0, 0)

MAX_CELLS = 128             # the core's (all reported, the unused empty)
NAV_PAGES = 112             # the navigation cells: the page row's
NAV_SECTIONS = 120          # ... the section row's
NAV_SIZE = 8
SET_SLOTS = 8               # HostSetSlot's slots a set

# The counted lists: a count's items (index << 16; HostSetSlot also slot << 32), dropped by the
# core past a smaller count
COUNTED = {M.HOST_PAGE_COUNT: (M.HOST_PAGE_NAME,),
           M.HOST_SECTION_COUNT: (M.HOST_SECTION_NAME, M.HOST_SECTION_COLOR),
           M.HOST_SET_COUNT: (M.HOST_SET_NAME, M.HOST_SET_SECTION, M.HOST_SET_COLOR) +
           tuple(M.HOST_SET_SLOT | k << 32 for k in range(SET_SLOTS))}

# The keys of a cell's values (cell << 16), built once
CELL_VALUES = (M.HOST_CELL_KIND, M.HOST_CELL_NAME, M.HOST_CELL_COLOR, M.HOST_CELL_VALUE, M.HOST_CELL_TEXT,
               M.HOST_CELL_STEPS, M.HOST_CELL_ON, M.HOST_CELL_ENABLED, M.HOST_CELL_SET, M.HOST_CELL_PAD)


def _module(name, check):
    """A zynthian-ui module (the host pages' grid modules), None without it (a stock zynthian).
    zyngui is imported by name: zyngine doesn't import zyngui (tests/architecture)"""
    try:
        module = importlib.import_module(name)
    except Exception:
        return None
    return module if check(module) else None


def grid_module():
    """zynthian-ui's grid module with the shared page list, selection and value math, None
    without it"""
    needed = ("chain_page_items", "grid_pages", "shared_selection", "section_color", "chain_rgb", "ValueMath", "ValueWatcher")
    return _module("zyngui.zynthian_control_grid_data", lambda m: all(hasattr(m, n) for n in needed))


def grid_model_module():
    """zynthian-ui's Grid layout model (zyngui.zynthian_grid_model), None without it"""
    return _module("zyngui.zynthian_grid_model", lambda m: hasattr(m, "GridModel") and hasattr(m.GridModel, "place"))


def placement_module():
    """zynthian-ui's placement on a surface (zyngui.zynthian_grid_placement), None without it"""
    return _module("zyngui.zynthian_grid_placement", lambda m: hasattr(m, "place") and hasattr(m, "host_pages"))


GRID_LAYOUT = "grid44"      # the Grid layout's reported name followed without a report (gd.GRID_NAMES)
GRID_COLUMNS = GRID_ROWS = 6    # the model's grid: an Anton mk2 page's 6 x 6
KIND_RELATIVE = 5
# ANTON_POT_* (the Anton engine's widget knobs)
POT_TOUCH_DOWN, POT_CHANGE, POT_TOUCH_UP = 1, 2, 3


ANTON_ENGINE_MODULE = "zyngine.zynthian_engine_anton"   # its view_listeners: live colours, detail pages
DIM = 0.3                   # a toggle that is off: its colour at this brightness


def core_draws_cell_on():
    """True when the DrivenByMoss core draws HostCellOn itself (capability "hostCellOnDrawn":
    off switches one palette level down on every surface); then the host reports a toggle's real
    colour, else it dims an off toggle itself"""
    try:
        from drivenbymoss import protocol
    except Exception:
        return False
    return "hostCellOnDrawn" in getattr(protocol, "CORE_CAPABILITIES", ())


CORE_DRAWS_CELL_ON = core_draws_cell_on()


def dimmed(color):
    """A colour at DIM brightness (never black: black is "no cell" on the surfaces)"""
    out = tuple(int(round(v * DIM)) for v in color)
    return out if any(out) else (1, 1, 1)


def is_grey(color):
    """A grey (white, black): an Anton pad's colour that says "off" (Step Seq: 5A5A5A off,
    262626 past the length, FFFFFF a plain button; F49500 on, 03A598 picked)"""
    return max(color) - min(color) < 0x20


def hex_rgb(color):
    """(r, g, b) of "RRGGBB", None"""
    try:
        text = str(color).lstrip("#")
        return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)) if len(text) == 6 else None
    except ValueError:
        return None


def cell_steps(gd, zctrl, kind):
    """The values of a stepped cell (a list's items, a toggle's 2, an integer's range), else 0"""
    if kind not in ("list", "toggle", "integer") or zctrl is None:
        return 0
    steps = gd.cell_steps(zctrl) if hasattr(gd, "cell_steps") else None
    return len(steps) if steps is not None else 0


def surface_of(value, pl):
    """The placement's Surface of a HostPageSurface value (pads_x, pads_y, encoders, ...)"""
    try:
        return pl.Surface(max(0, int(value.pads_x)), max(0, int(value.pads_y)), max(0, int(value.encoders)))
    except Exception:
        return pl.NO_SURFACE


# An engine's surface sections (zynthian_engine.get_surface_sections)
PADS, ENCODERS = "pads", "encoders"
SECTION_KINDS = (PADS, ENCODERS)
HOST_CELL_LEVEL = M.HOST_CELL_LEVEL
"""HostCellLevel (cell << 16 => i32: -1 the role's drawing, 0-15 an explicit brightness)"""
# DEV-COMPAT(drivenbymoss<host-pad-mode cfa8055): use M.HOST_CELL_NOTE directly once the package has it
HOST_CELL_NOTE = getattr(M, "HOST_CELL_NOTE", None)
"""HostCellNote (cell << 16 => i32: channel << 8 | note the core plays on host_out for a press of
the cell's pad, -1 none), None with a binding without it: no notes reported"""
NO_NOTE = -1
SURFACE_PADS = 1            # HostPageSurface's mode: 0 controls (the host pages), 1 pads (a chain's pad section)
NO_LEVEL = -1
MAX_LEVEL = 15
WHITE = (255, 255, 255)
_logged = set()             # the engine failures logged (once each)


def _log_once(what, e):
    key = (what, type(e).__name__, str(e))
    if key not in _logged and len(_logged) < 256:
        _logged.add(key)
        logger.exception("host pages: %s: %s", what, e)


def call_engine(what, f, *args):
    """An engine's callback (the tick thread), its exception logged (once), never raised"""
    if f is None:
        return None
    try:
        return f(*args)
    except Exception as e:
        _log_once(what, e)
        return None


def section_rgb(color):
    """An engine's colour (an RGB tuple, "#rrggbb") as (r, g, b); None, unreadable: white"""
    if color is None:
        return WHITE
    if isinstance(color, str):
        return hex_rgb(color) or WHITE
    try:
        return tuple(max(0, min(255, int(v))) for v in tuple(color)[:3]) if len(color) >= 3 else WHITE
    except (TypeError, ValueError):
        return WHITE


def pad_surface_name(chain):
    """The name of a chain's pad section (a pads section flagged "pads": a controller's pad mode,
    e.g. "norns mlre"), "" none (ChannelPadSurface)"""
    try:
        processors = chain.get_processors() if chain is not None else []
    except Exception:
        return ""
    for processor in processors:
        for data in surface_sections(processor):
            if data.get("kind") == PADS and data.get("pads"):
                return str(data.get("pads"))
    return ""


def surface_sections(processor):
    """A processor's surface sections (its engine's get_surface_sections: "pads", "encoders"),
    [] without them"""
    engine = getattr(processor, "engine", None)
    sections = call_engine("get_surface_sections", getattr(engine, "get_surface_sections", None), processor)
    if not isinstance(sections, (list, tuple)):
        return []
    return [s for s in sections if isinstance(s, dict) and s.get("kind") in SECTION_KINDS]


def _int(value):
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def section_shape(data):
    """What a section's host pages are built from: id, kind, a pads section's columns and rows,
    an encoders section's item names (another shape: a structure change)"""
    if data.get("kind") == PADS:
        return data.get("id"), PADS, _int(data.get("columns")), _int(data.get("rows"))
    return data.get("id"), ENCODERS, tuple(str(item.get("name", "")) for item in data.get("items") or ())


def window_label(x0, y0, w, h, columns, rows):
    """The window of a pads section a host page shows, when it isn't all of it: "x9-16 y1-8"
    (columns and rows counted from 1)"""
    parts = []
    if w < columns:
        parts.append(f"x{x0 + 1}-{x0 + w}")
    if h < rows:
        parts.append(f"y{y0 + 1}-{y0 + h}")
    return " ".join(parts)


class SurfaceSection:
    """A host page's surface section: the processor, the engine's section dict (``data``, the last
    one applied, its ``gen``) and the part of it the page shows: a pads section's window (x0, y0,
    w, h), an encoders section all its items. ``key``: the page while it is the shown one"""

    def __init__(self, processor, data, window=(0, 0, 0, 0), label=""):
        self.processor = processor
        self.data = data
        self.gen = data.get("gen")
        self.id = data.get("id")
        self.kind = data.get("kind")
        self.name = str(data.get("name") or self.id or "")
        self.window = window
        self.label = label

    @property
    def key(self):
        return id(self.processor), self.id, self.window

    @property
    def shown_key(self):
        """(surface_shown): the processor's section"""
        return id(self.processor), self.id

    def item(self, index):
        items = self.data.get("items") or ()
        return items[index] if 0 <= index < len(items) else None

    def __repr__(self):
        return f"SurfaceSection({self.id} {self.kind} {self.window})"


class HostPage:
    """A host page: a slot's control sets (zynthian_grid_placement.SetShape, ``page`` the slot's
    model page index) as the placement put them together, mode MIRROR / PACK; a surface section's
    page (``section``: SurfaceSection) has no model pages"""

    def __init__(self, slot, sets, mode, pages=None, section=None):
        self.slot = slot
        self.sets = list(sets)
        self.mode = mode
        self.section = section
        self.pages = sorted({s.page for s in self.sets}) if pages is None else list(pages)
        self.rows = [sorted({r for r, _c in s.model}) for s in self.sets]

    @property
    def mini(self):
        return bool(self.sets) and self.sets[0].mini

    def set_of(self, page, row):
        """The set holding a model page's row (a Mini page: the page), -1"""
        for i, s in enumerate(self.sets):
            if s.page == page and (s.mini or row in self.rows[i]):
                return i
        return -1

    def __repr__(self):
        return f"HostPage({self.slot}, {self.pages}, {len(self.sets)} sets{' mini' if self.mini else ''})"


def button_kind(gd, b):
    """A context button's cell kind: "toggle" (a toggle pad), "trigger" (a momentary pad, a
    trigger, a switch callback), "list" (steps on the press), "empty" (none, or nothing happens
    on a press)"""
    if b is None:
        return "empty"
    z = b.zctrl
    if z is not None and not getattr(z, "readonly", False):
        if getattr(z, "is_momentary", False):
            return "trigger"
        kind = gd.cell_kind(z)
        if kind == "toggle" or kind == "list" and z.ticks:
            return kind
        if kind == "trigger" and z.ticks:
            return kind
    if b.switch and b.engine is not None and hasattr(b.engine, "switch_control"):
        return "trigger"
    return "empty"


def widget_has_input(gc):
    """A widget cell (an Anton source's Lua widget) a surface can play: its script has knob
    callbacks (a turn) or a switch callback (a press pushes); not a display only, e.g. Euclid
    Drums' Ring (no inputs, no callbacks: a press or turn has no effect). Without the page
    view's flags (an older Anton engine): playable"""
    w = gc.widget or {}
    if "pot_callback" not in w and "switch_callback" not in w:
        return True
    return bool(w.get("pot_callback") or w.get("switch_callback") or getattr(gc, "switch", False))


class HostGridCell:
    """A cell of the host page: a place of a set (``set``, ``place``: its index in the set; the
    model's ``page``, ``mrow`` and ``pos``: row * columns + column), holding the Grid model's cell
    starting there (an envelope: the cell of each of its columns, with that column's controller),
    else empty (``covered``: a spanning cell's other places); a Mini page's context button
    (``button``, ``place`` -1 - k); a navigation cell (``nav``: ("page", host page) / ("section",
    slot), ``nav_on``, ``nav_color``); ``detail``: a place of a detail page's panel, ``dimmed``: a
    place under a detail page (disabled; a press closes it); ``base``: the colour of a cell
    without its own; ``pad``: where the placement put it, None; a surface section's cell
    (``surface``: SurfaceSection): a pad of a pads section (``sx``, ``sy``: its place in the whole
    section; ``level`` its brightness 0-15, -1 a "colors" section's), an item of an encoders
    section (``item``), ``sec_color`` / ``sec_value`` as last applied"""

    def __init__(self, id_, gd):
        self.id = id_
        self.gd = gd
        self.cell = None
        self.zctrl = None
        self.button = None
        self.covered = False
        self.set = -1
        self.place = None
        self.name = ""
        self.page = -1
        self.mrow = -1
        self.mcol = -1
        self.pos = -1
        self.detail = False
        self.dimmed = False
        self.base = EMPTY_COLOR
        self.nav = None
        self.nav_on = False
        self.nav_color = EMPTY_COLOR
        self.pad = None
        self.surface = None
        self.sx = self.sy = self.item = -1
        self.level = NO_LEVEL
        self.note = NO_NOTE
        self.sec_color = None
        self.sec_value = 0.0

    def clear(self):
        """The place without a cell (a detail page's panel over it)"""
        self.cell = self.zctrl = self.button = None
        self.covered = False
        self.name = ""

    @property
    def is_widget(self):
        return self.cell is not None and self.cell.is_widget

    @property
    def is_button(self):
        return self.button is not None

    @property
    def is_empty(self):
        return self.cell is None and self.button is None and self.nav is None and self.surface is None

    @property
    def kind(self):
        if self.surface is not None:
            return "trigger" if self.surface.kind == PADS else "float"
        if self.nav is not None:
            return "toggle"
        if self.is_button:
            return button_kind(self.gd, self.button)
        if self.is_widget:
            return "relative"
        return self.gd.cell_kind(self.zctrl)

    @property
    def enabled(self):
        if self.nav is not None or self.surface is not None:
            return True
        if self.dimmed:
            return False
        if self.is_button:
            return self.kind != "empty"
        if self.is_widget:
            return widget_has_input(self.cell)
        return self.zctrl is not None and not getattr(self.zctrl, "readonly", False)

    @property
    def fraction(self):
        if self.surface is not None:
            return self.sec_value
        if self.nav is not None:
            return 1.0 if self.nav_on else 0.0
        if self.is_widget or self.zctrl is None:
            return 0.0
        return self.gd.cell_fraction(self.zctrl)

    @property
    def value_text(self):
        if self.is_widget or self.nav is not None or self.surface is not None:
            return ""
        return self.gd.cell_value_text(self.zctrl)

    @property
    def own_color(self):
        """The cell's own colour (an Anton source's control's: the page view's, live; a surface
        section's), None"""
        if self.surface is not None:
            return self.sec_color
        x = self.button if self.is_button else self.cell
        return hex_rgb(x.color) if x is not None and x.color else None

    @property
    def on(self):
        """Lit: a toggle on, a momentary pad held; a momentary pad of an Anton source's grid (not
        a context button: Tap, Clear, Close are actions) also when its page view colour isn't a
        grey: its script keeps its state there (Step Seq's steps: F49500 on, 03A598 picked,
        5A5A5A off, 262626 past the length; their value is only the press); a navigation cell:
        the selected one; a surface section's: never (a pad's level says how lit)"""
        if self.surface is not None:
            return False
        if self.nav is not None:
            return self.nav_on
        z = self.zctrl
        try:
            if getattr(z, "is_momentary", False):
                if getattr(z, "pressed", False):
                    return True
                own = None if self.is_button else self.own_color
                return own is not None and not is_grey(own)
            return self.kind == "toggle" and z.value != z.value_min
        except Exception:
            return False

    @property
    def color(self):
        """The cell's colour as the surface shows it: its own colour (an Anton pad's state colour as
        it is), else its section's (``base``); a toggle that is off dimmed unless the core draws
        HostCellOn itself (core_draws_cell_on: then the off level is the core's)"""
        color = self.nav_color if self.nav is not None else (self.own_color or self.base)
        if self.kind == "toggle" and not self.on and not CORE_DRAWS_CELL_ON:
            return dimmed(color)
        return color

    def __repr__(self):
        what = self.nav or self.name or ("button" if self.is_button else "-")
        return f"HostGridCell({self.id} set {self.set} {what} at {self.pad})"


class ZynHostPages:
    """The host's pages of one controller (one per bridge)"""

    def __init__(self, chain_manager, gd, em=None, pl=None):
        self.chain_manager = chain_manager
        self.gd = gd
        self.em = em if em is not None else grid_model_module()
        self.pl = pl if pl is not None else placement_module()
        self.surface = self.pl.NO_SURFACE
        self._layout = GRID_LAYOUT  # the Grid layout's reported name followed (_grid_layout)
        self.gm = None
        """The Grid layout's model (zyngui.zynthian_grid_model.GridModel) of the active chain, the
        host pages' own (the tick thread)"""
        self.g_pages = []           # the host's pages: HostPage
        self.g_cells = []           # HostGridCell, MAX_CELLS
        self.placement = None       # the shown host page's (zynthian_grid_placement.Placement)
        self._layout_key = None     # what the host pages were built for
        self._items = []            # chain_page_items' items and grid_pages' rows: the screen's pages
        self._rows = []
        self._followed = None       # the screen's page (chain_pages index) the own row followed last
        self._followed_cell = None  # the screen's (page, slot) the selected cell followed last
        self._zpages = []           # grid_pages' pages of the screen (their zctrls: the slots)
        self._pot_rest = {}         # (id(engine), control, pot) => a strip's travel not yet a detent
        self.math = gd.ValueMath()  # the value math of the cells (turn, turn_travel, press, set_default)
        self.on_change = None
        """Called when the reports changed without a signal of zynthian's (the own row): the
        bridge's next pass is a full one"""
        self.watcher = gd.ValueWatcher()
        self.shown = False
        self.epoch = 0
        self.chain = None
        self._signature = None
        self._structure = None
        self._keys = [tuple(k | cell << 16 for k in CELL_VALUES) for cell in range(MAX_CELLS)]
        self.dropped = 0
        self._counts = {}           # a counted list's count => the count reported last (COUNTED)
        self._forget = None         # the pass's forget (collect_full)
        """Cell commands of another epoch (tests)."""
        self._failed_chain = None
        self._held = {}             # (cell, epoch) => the HostGridCell pressed: its release reaches it
        self._colors_dirty = False  # the shown cells' colours and on states again in the next pass
        self._filled_detail = None  # the model's detail page the places were filled with
        self.notices = notify.Notices()
        """The notifications on zynthian's screen (notify.py): the mapping, a touched value"""
        self._mapping_key = None    # (surface, chain, text) of the mapping notified last
        self._touched = {}          # cell id => (HostGridCell, its value text at the touch)
        self._turned = {}           # cell id => (value text before the turns, time of the last)
        # An Anton source's view changes (zynthian_engine_anton.view_listeners: "colors",
        # "detail"), from its worker thread: kept until the tick thread's next pass
        self._view_lock = threading.Lock()
        self._view_events = {}      # id(engine) => (engine, {what})
        ref = weakref.ref(self)

        def view_listener(engine, what):
            pages = ref()
            if pages is not None:
                pages.view_changed(engine, what)
        self._view_listener = view_listener
        # The surface sections (engines' get_surface_sections)
        self._sections = {}         # slot index => its processor's sections (the last full pass's)
        self._section_page = None   # the shown section page's SurfaceSection.key, None: a model page
        self._section_at = None     # the model's (slot, page, row) it was shown from (moved: left)
        self._section_chain = None  # ... and the chain
        self._section_set = 0       # its active set (an encoders section of more items than encoders)
        self._surface_shown = {}    # SurfaceSection.shown_key => (processor, section id): told on
        self._section_touched = {}  # cell id => the section's HostGridCell touched (its release reaches it)
        # The pad mode (HostPageSurface's mode pads): the pads show the selected chain's pad section
        # (a pads section flagged "pads": a controller's pad mode, e.g. norns' grid) and nothing else
        self.pad_mode = False

    # The model

    @property
    def chain_id(self):
        return self.chain.chain_id if self.chain is not None else None

    def update(self):
        """Read the active chain's pages and the shared selection into the own model"""
        chain = self.chain_manager.get_active_chain()
        self.chain = chain
        self._listen_views()
        self._grid_update(chain)

    # Reports

    def collect_full(self, put, forget=None):
        """Everything (the full pass): the structure, the placement, the values, the selection. A
        chain whose pages can't be read (an exception from zynthian's objects) is reported as none
        (``exists`` false) and logged once per chain, never failing the pass. ``forget(key)``: the
        reporter's (the items of a counted list past a smaller count reported again later)"""
        if not self.shown:
            return
        self._forget = forget
        put = self._counting(put)
        try:
            self.update()
        except Exception as e:
            chain = self.chain_id
            if self._failed_chain != chain:
                self._failed_chain = chain
                logger.exception("host pages of chain %s: %s", chain, e)
                # No cell of the pages before stays addressable
                self.epoch = (self.epoch + 1) & 0xFFFF
            self.chain = None
            self._signature = None
            self._layout_key = None
            self.g_pages = []
            self.g_cells = self._empty_cells()
            self._structure = None
            self._section_page = None
            self._sync_shown()
            put(M.HOST_PAGE_EPOCH, self.epoch)
            put(M.HOST_PAGE_EXISTS, False)
            return
        self._failed_chain = None
        chain = self.chain
        put(M.HOST_PAGE_EPOCH, self.epoch)
        put(M.HOST_PAGE_EXISTS, chain is not None)
        title = ""
        if chain is not None:
            try:
                title = chain.get_title()
            except Exception:
                title = ""
        put(M.HOST_PAGE_TITLE, f"zynthian · {title}" if title else "zynthian")
        self._grid_collect(put)
        self.notices.flush()

    def _counting(self, put):
        """put, with the items of a counted list past a smaller count forgotten (COUNTED: the core
        dropped them; reported again once the count grows)"""
        def counted(k, value):
            items = COUNTED.get(k)
            if items is not None:
                old = self._counts.get(k, 0)
                self._counts[k] = value
                if value < old and self._forget is not None:
                    for i in range(max(0, value), old):
                        for item in items:
                            self._forget(item | i << 16)
            put(k, value)
        return counted

    def put_value(self, put, cell, kind=None):
        _, _, color, value, text, _, on, _, _, _ = self._keys[cell.id]
        put(value, float(cell.fraction))
        put(text, cell.value_text)
        put(on, cell.on)
        put(color, cell.color)
        put(HOST_CELL_LEVEL | cell.id << 16, cell.level)
        if HOST_CELL_NOTE is not None:
            put(HOST_CELL_NOTE | cell.id << 16, cell.note)

    def collect_fast(self, put):
        """The values and texts of the cells that changed (the fast pass); also the colours and
        on states of all of them after an Anton source's colours changed or a pad was pressed
        (only the changes reach the core: the reporter's put); a shown surface section's cells
        whose level, colour or value changed (its gen moved)"""
        if not self.shown:
            return
        self._take_view_events(full=False)
        changed = self.watcher.changed(self.g_cells) + self._poll_section()
        if self._colors_dirty:
            self._colors_dirty = False
            changed = [c for c in self.g_cells if not c.is_empty]
        for cell in changed:
            self.put_value(put, cell)
        self.notices.flush()

    # An Anton source's live colours and detail page (zynthian_engine_anton.view_listeners)

    def _listen_views(self):
        """The view listener in the Anton engine's list once its module is loaded"""
        listeners = getattr(sys.modules.get(ANTON_ENGINE_MODULE), "view_listeners", None)
        if isinstance(listeners, list) and self._view_listener not in listeners:
            listeners.append(self._view_listener)

    def close(self):
        listeners = getattr(sys.modules.get(ANTON_ENGINE_MODULE), "view_listeners", None)
        if isinstance(listeners, list) and self._view_listener in listeners:
            listeners.remove(self._view_listener)
        self._release_sections()
        self._sync_shown(hidden=True)

    def view_changed(self, engine, what):
        """An Anton source's controls changed colour ("colors") or its detail page opened or
        closed ("detail"; any thread): kept for the tick thread's next pass, a detail asks for a
        full one (the host page's places change)"""
        with self._view_lock:
            entry = self._view_events.setdefault(id(engine), (engine, set()))
            entry[1].add(what)
        if what == "detail" and self.on_change is not None:
            self.on_change()

    def _take_view_events(self, full=True):
        """(the tick thread) The view events since the last pass into the own Grid model: a
        detail page shown or gone (update_detail, the current slot's source), the colours of its
        native pages and detail (update_colors, in place); the shown cells' colours and on states
        are put again. The fast pass leaves a detail event to the full pass"""
        with self._view_lock:
            if not self._view_events:
                return
            if not full and any("detail" in whats for _, whats in self._view_events.values()):
                return
            events, self._view_events = list(self._view_events.values()), {}
        gm = self.gm
        if gm is None:
            return
        for engine, whats in events:
            slot = gm.current_slot
            if "detail" in whats and slot is not None and getattr(slot.processor, "engine", None) is engine:
                gm.update_detail(notify=False)
            try:
                gm.update_colors(engine)
            except Exception as e:
                logger.warning("host pages: the colours of %s: %s", engine, e)
        self._colors_dirty = True

    # Commands (the tick thread)

    def show(self, on):
        """``hostpage show``: True when the reports start (the caller forgets the old ones: a
        dump); the surface comes with HostPageSurface (set_surface)"""
        self.shown = bool(on)
        if not on:
            self._release_all()
            self._release_sections()
            self._sync_shown()
            return False   # the screen stays where it is
        self._mapping_key = None
        self._signature = None
        self._followed = None
        self._followed_cell = None
        self._structure = None
        self.watcher.reset()
        self.open_screen()
        return True

    def set_surface(self, value):
        """``hostpage surface`` (after every show on): the surface the host pages are placed on;
        True: the reports start again (a dump)"""
        surface = surface_of(value, self.pl)
        pad_mode = _int(getattr(value, "mode", 0)) == SURFACE_PADS
        if surface != self.surface or pad_mode != self.pad_mode:
            self.surface = surface
            self.pad_mode = pad_mode
            self._structure = None
            self._section_page = None
            self.watcher.reset()
        self._mapping_key = None    # (a surface switch: show off, show on, the surface)
        return True

    def _front(self):
        """Chain control of the active chain to the front of zynthian's screen if it isn't shown
        (shared_selection.request_show; no screen: nothing); True if the screen got the request"""
        request_show = getattr(self.gd.shared_selection, "request_show", None)
        if request_show is None or self.chain_id is None:
            return False
        return bool(request_show(self.chain_id))

    def open_screen(self):
        """The surface switched to the host's pages: zynthian's screen opens chain control of the
        active chain, on the page the surface shows when it wasn't shown"""
        try:
            self.update()
        except Exception as e:
            logger.warning("host pages: the active chain's pages: %s", e)
            return
        owner_shown = getattr(self.gd.shared_selection, "owner_shown", None)
        was_shown = owner_shown() if owner_shown is not None else True
        if self._front() and not was_shown and self.gm is not None and self._grid_shared() is None:
            self._grid_request_screen(self.gm.slot, self.gm.page, self.gm.row)

    def _cell(self, cell, epoch):
        if epoch != self.epoch:
            self.dropped += 1
            return None
        return self._grid_cell(cell)

    def turn(self, cell, epoch, travel, fine, delta):
        c = self._cell(cell, epoch)
        if c is not None and c.surface is not None:
            self._section_turn(c, travel, delta)
            return
        if c is None or c.is_button or c.dimmed or c.nav is not None:
            return
        if c.is_widget:
            self._widget_turn(c, travel, fine, delta)
            return
        start = self._turn_start(c)
        if travel:
            self.math.turn_travel(c.zctrl, delta, fine)
        else:
            self.math.turn(c.zctrl, delta, fine)
        self._notify_value(c, start, held=c.id in self._touched)

    def press(self, cell, epoch, pressed):
        # A release reaches the place its press did, of whatever epoch: a pad held while the host
        # page changed (a long press opening a detail page) is let go
        held = None if pressed else self._held.pop((cell, epoch), None)
        c = held if held is not None else self._cell(cell, epoch)
        if c is None:
            return
        if pressed:
            self._held[(cell, epoch)] = c
        self._grid_press(c, pressed)

    def reset(self, cell, epoch):
        c = self._cell(cell, epoch)
        if c is not None and not (c.is_button or c.dimmed or c.nav is not None or c.is_widget
                                  or c.surface is not None):
            self.math.set_default(c.zctrl)

    def touch(self, cell, epoch, on):
        """``hostpage cell/{cell}/touch``: a Lua widget's knob touched; another cell's value
        notified while it is held (a release reaches the cell its touch did, whatever the
        epoch); an encoders section's item pushed while touched"""
        if not on and cell in self._section_touched:
            self._section_push(self._section_touched.pop(cell), False)
            return
        if not on and cell in self._touched:
            c, start = self._touched.pop(cell)
            self._notify_value(c, start, held=False, ms=notify.RELEASE_MS)
            if not c.is_widget:
                return
        c = self._cell(cell, epoch)
        if c is not None and c.surface is not None:
            if on and c.surface.kind == ENCODERS:
                self._section_touched[cell] = c
                self._section_push(c, True)
            return
        if c is not None and on and not c.is_widget and c.zctrl is not None and not c.dimmed \
                and c.nav is None and not c.is_button:
            start = c.value_text
            self._touched[cell] = (c, start)
            self._turned.pop(cell, None)
            self._notify_value(c, start, held=True)
            return
        if c is None or not c.is_widget or c.dimmed:
            return
        target = self._widget_pot(c)
        if target is not None:
            engine, control, pot = target
            engine.widget_pot(control, pot, POT_TOUCH_DOWN if on else POT_TOUCH_UP, 0)
            if not on:
                self._pot_rest.pop((id(engine), control, pot), None)

    # Notifications (notify.py): a value, the mapping

    def _turn_start(self, c):
        """A cell's value text before this turn: at its touch while held, else at the first of
        turns closer than TURN_BURST (the Mk2: no touch)"""
        touched = self._touched.get(c.id)
        if touched is not None:
            return touched[1]
        now = self.notices.clock()
        turned = self._turned.get(c.id)
        start = turned[0] if turned is not None and now - turned[1] < notify.TURN_BURST else c.value_text
        self._turned[c.id] = (start, now)
        return start

    def _cell_processor(self, c):
        """The name a cell's controller is shown with: its section's (the processor, "Chain")"""
        hp = self._host_page()
        gm = self.gm
        if hp is None or gm is None or not 0 <= hp.slot < len(gm.slots):
            return ""
        return gm.slots[hp.slot].name

    def _notify_value(self, c, start, held, ms=None):
        """A cell's value notice: its value text now (start → now once it changed)"""
        if c.zctrl is None:
            return
        notice = notify.value_notice(self._cell_processor(c), c.name, start, c.value_text, held)
        if notice is not None and ms is not None:
            notice = (notice[0], ms)
        self.notices.post(notice)

    def _release_all(self):
        """The host pages hidden: a held strip's notice goes (no release follows)"""
        for c, start in self._touched.values():
            self._notify_value(c, start, held=False, ms=notify.RELEASE_MS)
        self._touched.clear()
        self._turned.clear()
        self.notices.flush(force=True)

    def _notify_mapping(self, hp, names, active):
        """What the strips / encoders control now, when it changed (the active set, host page,
        section, chain or surface), e.g. Strips: Helm · Osc 1 / Osc 2"""
        gm = self.gm
        slot = gm.slots[hp.slot] if 0 <= hp.slot < len(gm.slots) else None
        if slot is None:
            return
        processor = "Chain controls" if slot.kind == self.em.SLOT_CHAIN else slot.name
        set_name = names[active] if 0 <= active < len(names) else ""
        notice = notify.mapping_notice(notify.surface_label(self.surface), processor, set_name)
        key = (self.surface, self.chain_id, notice[0] if notice is not None else None)
        if key != self._mapping_key:
            self._mapping_key = key
            self.notices.post(notice)

    def assign(self, cell, epoch, slot):
        """``hostpage cell/{cell}/assign/{epoch}`` (zynthian-ui docs/chain-controller-pages.md §6):
        the cell's controller to chain controller slot ``slot`` (0-7, the JAM's strips 1-8):
        zynthian's pages have 4 slots, so slot n is slot n % 4 of page current + n // 4 (strips
        5-8 the page after the current one; the pages up to it created; an empty cell clears the
        slot; on that page already: moved); slot -1: removed from all pages. Applied in
        zynthian's GUI thread (the screen's pages are rebuilt there); the change signal
        (SS_GUI_CONTROL_GRID_ZCTRL_PAGES) brings the new pages"""
        c = self._cell(cell, epoch)
        selection = self.gd.shared_selection
        if c is None or c.nav is not None or c.surface is not None or self.chain is None \
                or not hasattr(selection, "request_zctrl_assign"):
            return False
        if not -1 <= slot < 8 or slot < 0 and c.zctrl is None:
            return False
        selection.request_zctrl_assign(self.chain, c.zctrl, slot)
        return True

    def show_processor_screen(self, processor, screen):
        """The core selected a device page (``DeviceParameterPage``: the JAM's < > in CONTROL):
        while chain control is shown, its page of that processor's controller screen (the
        device page's first screen, device.py) is selected through the shared selection, so the
        screen's selection follows. True if requested"""
        gd = self.gd
        selection = gd.shared_selection
        owner_shown = getattr(selection, "owner_shown", None)
        chain = self.chain_manager.get_active_chain()
        if owner_shown is None or not owner_shown() or chain is None or screen is None:
            return False
        try:
            processors = chain.get_processors()
            items, _ = gd.chain_page_items(chain, processors, getattr(chain, "current_processor", None))
            _, rows = gd.grid_pages(items)
        except Exception as e:
            logger.warning("chain control's page of %s: %s", processor, e)
            return False
        for i, row in enumerate(rows):
            kind, proc, arg = items[row].data
            if kind == "proc" and proc is processor and arg == screen:
                selection.request_page(chain.chain_id, i)
                return True
        return False

    # Navigation (the core's set / page / section commands, the navigation cells)

    def select_row(self, row):
        """``HostPageRow``: the rows are the sets (HostPageRows their count)"""
        self.select_set(row)

    def select_set(self, index):
        """A set of the host page the active one (while a detail page shows: a set of its panel)"""
        hp = self._host_page()
        if hp is None or not 0 <= index < len(hp.sets):
            return
        if hp.section is not None:
            if index != self._section_set:
                self._section_set = index
                self._changed()
            return
        self._go_set(hp, index)

    def _go_set(self, hp, index, last_row=False):
        gm = self.gm
        shape = hp.sets[index]
        rows = hp.rows[index]
        d = self._detail()
        if d is not None:
            # a detail page shows: its panel's rows only (a Mini detail: one set)
            if not shape.mini and shape.page == gm.page:
                inside = [r for r in rows if d.row <= r < d.row + d.rows]
                if inside:
                    self._grid_go(gm.slot, gm.page, gm.row if gm.row in inside else inside[0])
            return
        if shape.mini:
            self._grid_go(hp.slot, shape.page, self._mini_row(hp.slot, shape.page))
            return
        if (hp.slot, shape.page) == (gm.slot, gm.page) and gm.row in rows:
            row = gm.row
        else:
            row = rows[-1] if last_row else rows[0] if rows else 0
        self._grid_go(hp.slot, shape.page, row)

    def select_window(self, window, last=False):
        """Show a host page: its first set, with ``last`` its last one (the main encoder stepping
        back from a page's first set)"""
        if not 0 <= window < len(self.g_pages):
            return
        self.close_detail()
        hp = self.g_pages[window]
        if hp.section is not None:
            self._show_section(hp, len(hp.sets) - 1 if last else 0)
            return
        self._leave_section()
        if not hp.sets:
            if hp.pages:
                self._grid_go(hp.slot, hp.pages[0], 0)
            return
        self._go_set(hp, len(hp.sets) - 1 if last else 0, last_row=last)

    def select_section(self, section):
        if self.gm is not None and 0 <= section < len(self.gm.slots):
            self.close_detail()
            self._leave_section()
            self._grid_go(section, 0, self._mini_row(section, 0))

    # Surface sections (an engine's get_surface_sections: host pages after its processor's)

    def _changed(self):
        if self.on_change is not None:
            self.on_change()

    def _read_sections(self):
        """The surface sections of the model's processor slots: slot index => [section dict]"""
        out = {}
        for s, slot in enumerate(self.gm.slots):
            if slot.kind == self.em.SLOT_PROC and slot.processor is not None:
                sections = surface_sections(slot.processor)
                if sections:
                    out[s] = sections
        return out

    def _section_shapes(self):
        return tuple((s, section_shape(d)) for s in sorted(self._sections) for d in self._sections[s])

    def _section_pages(self, s):
        """The host pages of slot s's surface sections: a pads section a page per window of the
        surface's pads (by rows, then columns; none without pads), an encoders section one page,
        a set of up to ``encoders`` items a row"""
        pl, surface = self.pl, self.surface
        processor = self.gm.slots[s].processor
        out = []
        for data in self._sections.get(s, ()):
            sid = data.get("id")
            if data.get("kind") == PADS:
                _, _, columns, rows = section_shape(data)
                px, py = surface.pads_x, surface.pads_y
                if px <= 0 or py <= 0 or columns <= 0 or rows <= 0:
                    continue
                for y0 in range(0, rows, py):
                    for x0 in range(0, columns, px):
                        w, h = min(px, columns - x0), min(py, rows - y0)
                        places = [(x, y) for y in range(h) for x in range(w)]
                        shape = pl.SetShape(("section", sid), places, [(y0 + y, x0 + x) for x, y in places])
                        section = SurfaceSection(processor, data, (x0, y0, w, h),
                                                 window_label(x0, y0, w, h, columns, rows))
                        out.append(HostPage(s, [shape], pl.MIRROR, pages=[], section=section))
                continue
            items = data.get("items") or ()
            if not items:
                continue
            per = max(1, surface.encoders)
            sets = []
            for n, first in enumerate(range(0, len(items), per)):
                count = min(per, len(items) - first)
                sets.append(pl.SetShape(("section", sid), [(k, 0) for k in range(count)],
                                        [(n, first + k) for k in range(count)], origin=(0, n)))
            out.append(HostPage(s, sets, pl.MIRROR, pages=[], section=SurfaceSection(processor, data)))
        return out

    def _fresh(self, hp):
        """The latest dict of a host page's section (the last full pass's), None"""
        sid = hp.section.id
        return next((d for d in self._sections.get(hp.slot, ()) if d.get("id") == sid), None)

    def _fill_section(self, hp):
        """A surface section's cells: its sets' places (a pad of the window, an item), the
        values of its latest dict; an encoders section's page the navigation cells too (a pads
        section's window is all the pads)"""
        sec = hp.section
        cells = self.g_cells
        base = self.slot_color(hp.slot)
        n = 0
        for s, shape in enumerate(hp.sets):
            for i, (r, k) in enumerate(shape.model):
                if n >= NAV_PAGES:
                    break
                c = cells[n]
                n += 1
                c.set, c.place, c.surface, c.base = s, i, sec, base
                if sec.kind == PADS:
                    c.sx, c.sy = k, r
                    c.name = f"{k + 1}/{r + 1}"
                else:
                    c.item = k
                    c.name = str((sec.item(k) or {}).get("name", ""))
        self._apply_section(sec, self._fresh(hp) or sec.data, cells[:n])
        if sec.kind == ENCODERS:
            self._fill_nav(hp)

    @staticmethod
    def _apply_section(sec, data, cells):
        """A section dict's levels, colours, values into its cells; the cells that changed"""
        sec.data, sec.gen = data, data.get("gen")
        changed = []
        if sec.kind == PADS:
            columns = _int(data.get("columns"))
            levels = data.get("levels") or ()
            colors = data.get("colors")
            notes = data.get("notes") or ()
            hue = section_rgb(data.get("hue"))
            for c in cells:
                i = c.sy * columns + c.sx
                note = _int(notes[i]) if i < len(notes) and notes[i] is not None else NO_NOTE
                if note != c.note:
                    c.note = note
                    if c not in changed:
                        changed.append(c)
                if colors is not None:
                    color, level = (section_rgb(colors[i]) if i < len(colors) else EMPTY_COLOR), NO_LEVEL
                else:
                    color = hue
                    try:
                        level = max(0, min(MAX_LEVEL, int(levels[i]))) if i < len(levels) else 0
                    except (TypeError, ValueError):
                        level = 0
                if (color, level) != (c.sec_color, c.level):
                    c.sec_color, c.level = color, level
                    changed.append(c)
            return changed
        for c in cells:
            item = sec.item(c.item) or {}
            try:
                value = min(1.0, max(0.0, float(item.get("value", 0.0))))
            except (TypeError, ValueError):
                value = 0.0
            if value != c.sec_value:
                c.sec_value = value
                changed.append(c)
        return changed

    def _shown_section(self):
        hp = self._host_page()
        return hp if hp is not None and hp.section is not None else None

    def _refresh_section(self):
        """(the full pass, the same structure) The shown section's latest dict into its cells"""
        hp = self._shown_section()
        data = self._fresh(hp) if hp is not None else None
        if data is not None and data.get("gen") != hp.section.gen:
            self._apply_section(hp.section, data, [c for c in self.g_cells if c.surface is hp.section])

    def _poll_section(self):
        """(the fast pass) The shown section's cells that changed since its last gen; another shape
        or the section gone: a full pass (a structure change)"""
        hp = self._shown_section()
        if hp is None:
            return []
        sec = hp.section
        data = next((d for d in surface_sections(sec.processor) if d.get("id") == sec.id), None)
        if data is None:
            self._changed()
            return []
        if data.get("gen") == sec.gen:
            return []
        if section_shape(data) != section_shape(sec.data):
            self._changed()
            return []
        return self._apply_section(sec, data, [c for c in self.g_cells if c.surface is sec])

    def _section_set_names(self, hp):
        sec = hp.section
        if sec.kind == PADS:
            return [" ".join(t for t in (sec.name, sec.label) if t)]
        if len(hp.sets) <= 1:
            return [sec.name]
        return [f"{sec.name} {shape.model[0][1] + 1}-{shape.model[-1][1] + 1}" for shape in hp.sets]

    def _show_section(self, hp, index):
        """A section's host page the shown one (another slot's: the model goes to that slot
        first); left when zynthian's selection moves away from where it was shown"""
        gm = self.gm
        if gm is None or self.chain_id is None:
            return
        if hp.slot != gm.slot:
            row = self._mini_row(hp.slot, 0)
            at = (hp.slot, 0, row)
            self._grid_go(hp.slot, 0, row)
        else:
            at = (gm.slot, gm.page, gm.row)
            self._front()
        self._section_page, self._section_at, self._section_chain = hp.section.key, at, self.chain_id
        self._section_set = max(0, index)
        self._changed()

    def _leave_section(self):
        if self._section_page is not None:
            self._section_page = None
            self._section_set = 0
            self._changed()

    def _section_turn(self, c, travel, delta):
        """An encoders section's item turned: the delta and its unit (a detent, a strip's travel)"""
        item = c.surface.item(c.item) if c.surface.kind == ENCODERS else None
        if item is not None and delta:
            call_engine(f"turning {c.name}", item.get("turn"), delta, "travel" if travel else "detent")

    def _section_press(self, c, pressed):
        """A pads section's pad (both edges: its x, y in the whole section), an item's pad (a push)"""
        sec = c.surface
        if sec.kind == PADS:
            call_engine(f"a press on {sec.name}", sec.data.get("press"), c.sx, c.sy, bool(pressed))
        else:
            self._section_push(c, pressed)

    @staticmethod
    def _section_push(c, on):
        item = c.surface.item(c.item)
        if item is not None:
            call_engine(f"pushing {c.name}", item.get("push"), bool(on))

    def _release_sections(self):
        """The host pages hidden or closed: the section pads held and the items touched let go (no
        release follows)"""
        for key, c in list(self._held.items()):
            if c.surface is not None:
                del self._held[key]
                self._section_press(c, False)
        touched, self._section_touched = list(self._section_touched.values()), {}
        for c in touched:
            self._section_push(c, False)

    def _sync_shown(self, hidden=False):
        """surface_shown to the engines: on for the section the shown host page holds, off for the
        one it no longer does (another page, section or chain, hidden, closed)"""
        want = {}
        hp = self._shown_section() if self.shown and not hidden else None
        if hp is not None:
            want[hp.section.shown_key] = (hp.section.processor, hp.section.id)
        for key in [k for k in self._surface_shown if k not in want]:
            self._tell_shown(*self._surface_shown.pop(key), False)
        for key, (processor, sid) in want.items():
            if key not in self._surface_shown:
                self._surface_shown[key] = (processor, sid)
                self._tell_shown(processor, sid, True)

    @staticmethod
    def _tell_shown(processor, section_id, on):
        engine = getattr(processor, "engine", None)
        call_engine(f"surface_shown of {processor}", getattr(engine, "surface_shown", None), processor, section_id, on)

    # The host pages (the tick thread)

    def _host_index(self):
        """The index of the host page showing the model's page and row (a surface section's page
        while it is the shown one), -1"""
        gm = self.gm
        if gm is None:
            return -1
        if self._section_page is not None:
            for i, hp in enumerate(self.g_pages):
                if hp.section is not None and hp.section.key == self._section_page:
                    return i
        found = -1
        for i, hp in enumerate(self.g_pages):
            if hp.slot != gm.slot or gm.page not in hp.pages:
                continue
            if hp.set_of(gm.page, gm.row) >= 0:
                return i
            if found < 0:
                found = i
        return found

    def _host_page(self):
        i = self._host_index()
        return self.g_pages[i] if i >= 0 else None

    def _active_set(self, hp=None):
        hp = hp or self._host_page()
        if hp is None or self.gm is None:
            return -1
        if hp.section is not None:
            return min(self._section_set, len(hp.sets) - 1)
        return hp.set_of(self.gm.page, self.gm.row)

    def _mini_row(self, slot, page):
        """The model's row to show a page with: a Mini page its first row with cells (the active
        one when the page is shown already), another page 0"""
        gm = self.gm
        pages = gm.pages_of(slot)
        if not 0 <= page < len(pages) or not self._row_page(pages[page]):
            return 0
        if (slot, page) == (gm.slot, gm.page):
            return gm.row
        return gm._first_row(pages[page])

    def _grid_update(self, chain):
        """The active chain's Grid pages (built again when chain_pages' signature changes), the
        row (the Grid layout's, shared; else the own one following zynthian's page) and the host
        pages (built again for another surface, placement, paging size or detail page)"""
        gd = self.gd
        shared = state = None
        if chain is None:
            self._signature = None
            self.g_pages = []
            self._sections = {}
            self._section_page = None
            structure = (None, "grid")
        else:
            try:
                processors = chain.get_processors()
            except Exception:
                processors = []
            items, selected = gd.chain_page_items(chain, processors, getattr(chain, "current_processor", None))
            pages, rows = gd.grid_pages(items)
            self._items, self._rows, self._zpages = items, rows, pages
            # (another Grid layout: the pages built again, a new epoch, a full dump)
            self._layout = self._grid_layout()
            signature = (self._layout, chain.chain_id,
                         tuple((p.title, p.section, p.section_index, tuple(id(z) for z in p.zctrls)) for p in pages))
            if signature != self._signature:
                self._signature = signature
                self._grid_build(chain, processors)
            gm = self.gm
            self._take_view_events()
            shared = self._grid_shared()
            if shared is not None:
                gm.place(shared.slot, shared.page, shared.row)
            else:
                state = gd.shared_selection.get(chain.chain_id)
                page = state.page if state is not None and 0 <= state.page < len(pages) else \
                    (rows.index(selected) if selected in rows else -1)
                if page != self._followed:
                    self._followed = page
                    if 0 <= page < len(rows):
                        kind, proc, arg = items[rows[page]].data
                        if kind == "chain":
                            gm.follow(chain_page=arg[0])
                        else:
                            gm.follow(proc, arg if kind == "proc" else 0)
            self._sections = self._read_sections()
            if self._section_page is not None and not self.pad_mode and \
                    (chain.chain_id != self._section_chain or (gm.slot, gm.page, gm.row) != self._section_at):
                self._section_page = None   # zynthian's selection moved: the surface follows
            layout_key = (signature, self._detail_key(), gm.page_paging(), self.surface, paging.placement(),
                          self._section_shapes(), self.pad_mode)
            if layout_key != self._layout_key:
                self._layout_key = layout_key
                self._layout_pages()
            if self._section_page is not None and not any(
                    hp.section is not None and hp.section.key == self._section_page for hp in self.g_pages):
                self._section_page = None   # (its window is gone: another surface)
            if self.pad_mode and self._section_page is None and self.g_pages:
                # (the pad mode shows the pad section: its first window)
                first = self.g_pages[0].section
                self._section_page, self._section_chain, self._section_set = first.key, chain.chain_id, 0
                self._section_at = (gm.slot, gm.page, gm.row)
            structure = (chain.chain_id, layout_key, self._host_index())
        if structure != self._structure:
            self._structure = structure
            self.epoch = (self.epoch + 1) & 0xFFFF
            self.watcher.reset()
            self._grid_fill()
        elif self.gm is not None and self.gm.detail is not self._filled_detail:
            # (the same detail page read again: new cells of the same controllers)
            self._grid_fill()
        else:
            self._refresh_section()
        if chain is not None and shared is None:
            self._grid_follow_cell(state)
        self._sync_shown()

    def _grid_build(self, chain, processors):
        """The model of the chain's pages, as the screen's Grid layout builds it (GridModel
        6 x 6, pack=False: zynthian's screens unpacked on 4 x 4 pages, an Anton source's own
        pages)"""
        em = self.em
        if self.gm is None:
            self.gm = em.GridModel(None, GRID_COLUMNS, GRID_ROWS, pack=False)
        self.gm.build(chain, processors)
        self._layout_key = None
        self._followed = None
        self._followed_cell = None

    def _layout_pages(self):
        """The host pages of every slot: its pages' sets (a screen page's paging windows, an mk2
        page's rows, a Mini page), runs of one kind made host pages by the placement (mirror /
        pack; an Anton source's always mirror); a page without cells (no controllers, the Lanes)
        a host page without sets"""
        gm, pl = self.gm, self.pl
        surface = self.surface
        out = []
        for s in range(len(gm.slots)):
            pages = gm.pages_of(s)
            # (an Anton source's pages are designed layouts: mirrored)
            mode = pl.MIRROR if self.em.has_own_pages(gm.slots[s]) else paging.placement()
            run, kind = [], None

            def flush():
                for group in pl.host_pages(run, surface, mode):
                    out.append(HostPage(s, [run[i] for i in group], mode))
            for p, page in enumerate(pages):
                sets, k = self._page_sets(s, p, page, mode)
                if k != kind or not sets:
                    flush()
                    run, kind = [], k
                if not sets:
                    out.append(HostPage(s, [], mode, pages=[p]))
                    continue
                run.extend(sets)
            flush()
            out.extend(self._section_pages(s))
        if self.pad_mode:
            # (the pad mode: only the pad section's windows; the host-page navigation moves them)
            out = [hp for hp in out if hp.section is not None and hp.section.kind == PADS
                   and hp.section.data.get("pads")]
        self.g_pages = out

    def _page_sets(self, slot, p, page, mode):
        """A model page's sets and their kind ("mini", "screens", "rows"); [] for a page without
        cells (no controllers, the Lanes). ``mode``: the placement (a paging window packed on the
        JAM: one pad row)"""
        pl = self.pl
        if self._row_page(page):
            return [pl.mini_set(p, self.surface)], "mini"
        if page.row_screens:
            sets = []
            row_sets = self._row_sets(slot, page)
            for w in range(max(row_sets) + 1 if row_sets else 0):
                sets.append(pl.screen_set(p, [r for r, rs in enumerate(row_sets) if rs == w], surface=self.surface,
                                          mode=mode))
            return sets, "screens"
        if page.empty and not self._detail_on(slot, p):
            return [], None
        rows = max(1, page.rows)
        d = self._detail_on(slot, p)
        if d is not None:
            rows = max(rows, d.row + d.rows)
        columns = self.gm.page_size(page)[0]
        return [pl.native_set(p, r, columns) for r in range(rows)], "rows"

    def _detail_on(self, slot, p):
        gm = self.gm
        return gm.detail if gm.detail is not None and (slot, p) == (gm.slot, gm.page) else None

    def _row_sets(self, slot, page):
        """The set of each row of a screen page: the paging window of the row's screen
        (zynthian_ctrl_paging.window_screens with the model's paging size: two rows while a
        surface pages 8; the chain controllers aren't paged: a row a set), counted from 0"""
        gm = self.gm
        chain = gm.slots[slot].kind == self.em.SLOT_CHAIN
        size = paging.SCREEN_SIZE if chain else gm.page_paging()
        windows = []
        out = []
        for screen in page.row_screens:
            window = tuple(paging.window_screens(screen, page.screen_count, size)) or (screen,)
            if window not in windows:
                windows.append(window)
            out.append(windows.index(window))
        return out

    def _active_cells(self):
        """The cells of the active set"""
        hp = self._host_page()
        active = self._active_set(hp)
        return [c for c in self.g_cells if c.set == active and c.place is not None and c.place >= 0] if active >= 0 else []

    def _grid_follow_cell(self, state):
        """Without the Grid layout on the screen: zynthian's selected cell (its page and slot,
        when it changed) is the selected cell if the active set holds its controller"""
        cell = (state.page, state.slot) if state is not None else None
        if cell == self._followed_cell:
            return
        self._followed_cell = cell
        if cell is None or not 0 <= state.page < len(self._zpages):
            return
        zctrls = self._zpages[state.page].zctrls
        z = zctrls[state.slot] if 0 <= state.slot < len(zctrls) else None
        gm = self.gm
        pos = next((c.pos for c in self._active_cells() if z is not None and c.zctrl is z and c.page == gm.page), -1)
        if pos >= 0:
            gm.select(pos)

    def _detail(self):
        """The detail page shown over the host page's page (an Anton source's, the model's
        GridDetail), None"""
        gm = self.gm
        if gm is None or gm.detail is None:
            return None
        hp = self._host_page()
        return gm.detail if hp is not None and hp.section is None else None

    def _detail_key(self):
        gm = self.gm
        d = gm.detail if gm is not None else None
        return (gm.slot, gm.page, d.key(), d.row, d.column, d.columns, d.rows) if d is not None else None

    @staticmethod
    def in_panel(d, row, column):
        return d.row <= row < d.row + d.rows and d.column <= column < d.column + d.columns

    def _place_cells(self, page_cells, at, detail=False):
        """A page's cells (GridCell) into the host cells: each on its first place (an envelope on
        each of its columns), the places it covers empty; at(row, column): the host cell of a
        model place, None"""
        for gc in page_cells:
            for r in range(gc.row, gc.row + gc.rows):
                for k in range(gc.column, gc.column + gc.span):
                    c = at(r, k)
                    if c is not None:
                        c.covered = True
            if gc.kind == self.em.KIND_ENVELOPE:
                places = [(gc.column + i, z) for i, z in enumerate(gc.zctrls)]
            else:
                places = [(gc.column, gc.zctrl)]
            for column, z in places:
                c = at(gc.row, column)
                if c is not None:
                    c.cell, c.zctrl, c.covered, c.detail = gc, z, False, detail
                    c.name = self.gd.cell_name(z) if gc.kind == self.em.KIND_ENVELOPE else gc.name

    def _empty_cells(self):
        return [HostGridCell(i, self.gd) for i in range(MAX_CELLS)]

    def _grid_fill(self):
        """The cells of the host page shown: its sets' places (ids in set order), each holding the
        model's cell starting there, its Mini pages' context buttons, the navigation cells. A
        detail page shown over a page (an Anton source's): the places of its panel hold the
        detail page's cells, the others are dimmed"""
        gm = self.gm
        hp = self._host_page() if gm is not None else None
        self._filled_detail = gm.detail if gm is not None else None
        cells = self._empty_cells()
        self.g_cells = cells
        self.placement = None
        if hp is None:
            return
        if hp.section is not None:
            self._fill_section(hp)
            return
        pages = gm.pages_of(hp.slot)
        d = self._detail()
        by_place = {}           # (page, row, column) => HostGridCell
        n = 0
        for s, shape in enumerate(hp.sets):
            columns = gm.page_size(pages[shape.page])[0]
            for i, (r, k) in enumerate(shape.model):
                if n >= NAV_PAGES:
                    break
                c = cells[n]
                n += 1
                c.set, c.place, c.page, c.mrow, c.mcol, c.pos = s, i, shape.page, r, k, r * columns + k
                by_place[(shape.page, r, k)] = c
        for p in hp.pages:
            self._place_cells(pages[p].cells, lambda r, k, p=p: by_place.get((p, r, k)))
        if d is not None:
            for (p, r, k), c in by_place.items():
                if p == gm.page and self.in_panel(d, r, k):
                    c.clear()
                    c.detail = True
                else:
                    c.dimmed = True
            self._place_cells(d.page.cells, lambda r, k: by_place.get((gm.page, r, k)), detail=True)
        # A Mini page's context buttons (a detail page's over it while one shows)
        for s, shape in enumerate(hp.sets):
            if not shape.buttons:
                continue
            page = pages[shape.page]
            shows = d is not None and shape.page == gm.page
            buttons = d.page.buttons if shows and d.page.buttons else page.buttons
            for k in range(shape.buttons):
                if n >= NAV_PAGES:
                    break
                c = cells[n]
                n += 1
                c.set, c.place, c.page = s, -1 - k, shape.page
                c.detail = shows and buttons is d.page.buttons
                c.dimmed = d is not None and not c.detail
                b = buttons[k] if buttons is not None and k < len(buttons) else None
                if b is not None:
                    c.button, c.zctrl, c.name = b, b.zctrl, b.name
        base = self.slot_color(hp.slot)
        for c in cells[:n]:
            # as the screen's Grid (GridPages.qml accent(cell.colorIndex)): a cell's colour is its
            # section's in the theme's grid colours (gd.section_color), the chain's own controllers'
            # the chain's colour (gd.chain_rgb); the slot's without a cell
            index = getattr(c.cell, "color_index", None)
            c.base = self.index_color(index) if index is not None else base
        self._fill_nav(hp)

    def _fill_nav(self, hp):
        """The navigation cells (a surface with a page row and a section row): the section's
        host pages (the window of NAV_SIZE holding the shown one), the sections"""
        f = self.pl.frame(self.surface, hp.mini)
        gm = self.gm
        index = self._host_index()
        own = [i for i, p in enumerate(self.g_pages) if p.slot == hp.slot]
        shown = own.index(index) if index in own else 0
        for n, i in enumerate(self.pl.nav_window(len(own), shown, min(len(f.page_row), NAV_SIZE))):
            c = self.g_cells[NAV_PAGES + n]
            c.nav, c.nav_on, c.pad = ("page", own[i]), own[i] == index, f.page_row[n]
            c.nav_color = self.slot_color(hp.slot)
            c.name = self.host_page_name(self.g_pages[own[i]])
        size = min(len(f.section_row), NAV_SIZE)
        for n, s in enumerate(self.pl.nav_window(len(gm.slots), gm.slot, size)):
            c = self.g_cells[NAV_SECTIONS + n]
            c.nav, c.nav_on, c.pad = ("section", s), s == gm.slot, f.section_row[n]
            c.nav_color = self.slot_color(s)
            c.name = gm.slots[s].name

    def _place(self):
        """The shown host page's cells on the surface (zynthian_grid_placement.place: the active
        set decides a tall mirrored page's rows and the Mini buttons shown): each cell's pad"""
        hp = self._host_page()
        if hp is None:
            self.placement = None
            return None
        if hp.section is not None and hp.section.kind == PADS:
            # a pads section's window: the whole pad surface, no strips
            pl = self.pl
            placement = pl.Placement([list(hp.sets[0].places)], [[]], [[None] * self.surface.encoders],
                                     pl.frame(self.surface))
        else:
            placement = self.pl.place(hp.sets, self.surface, hp.mode, max(0, self._active_set(hp)))
        self.placement = placement
        for c in self.g_cells:
            if c.nav is not None or c.place is None:
                continue
            if c.place >= 0:
                c.pad = placement.pads[c.set][c.place]
            else:
                k = -1 - c.place
                c.pad = placement.buttons[c.set][k] if k < len(placement.buttons[c.set]) else None
        return placement

    def _grid_cell(self, cell):
        return self.g_cells[cell] if 0 <= cell < len(self.g_cells) else None

    def _grid_shared(self):
        """The Grid layout's row of the active chain (shared_selection.grid_row) while chain
        control shows the Grid layout this mode mirrors, else None (the row is the own one)"""
        grid_row = getattr(self.gd.shared_selection, "grid_row", None)
        state = grid_row(self.chain_id) if grid_row is not None and self.chain_id is not None else None
        return state if state is not None and state.layout == self._layout else None

    def _grid_layout(self):
        """The Grid layout the host pages follow, by its reported name (gd.GRID_NAMES: the Anton
        Pages option in it): the one chain control shows for the chain (its reported row), else
        chain control's chosen layout, shown or not (the configured one without a screen:
        shared_selection.grid_layout); else (another layout) the Grid's default name"""
        names = tuple(self.gd.GRID_NAMES.values())
        selection = self.gd.shared_selection
        grid_row = getattr(selection, "grid_row", None)
        state = grid_row(self.chain_id) if grid_row is not None and self.chain_id is not None else None
        if state is not None and state.layout in names:
            return state.layout
        layout = getattr(selection, "grid_layout", "")
        return layout if layout in names else GRID_LAYOUT

    @staticmethod
    def _row_page(page):
        """A page shown as one set (its 4 x 2 places): a Mini page"""
        return getattr(page, "mini", False)

    def index_color(self, index):
        """A cell's colour index as RGB: the chain's colour (the chain's own controllers:
        gd.chain_rgb), else the section's (gd.section_color)"""
        if index < 0:
            return self.gd.chain_rgb(self.chain)
        return self.gd.section_color(index)

    def slot_color(self, slot):
        """A slot's colour: the chain's own controllers' (the chain controller pages, the mixer
        strip) the chain's colour, the processors counted from 0 without them"""
        slots = self.gm.slots
        chain_slots = self.em.CHAIN_SLOTS
        if slots[slot].kind in chain_slots:
            return self.gd.chain_rgb(self.chain)
        return self.gd.section_color(sum(1 for s in slots[:slot] if s.kind not in chain_slots))

    @staticmethod
    def set_name(page, row):
        """A row's name: its group labels (a native page's groups starting on it, else the
        packed page's labels), else the page's name"""
        if page.groups is not None:
            names = [g["name"] for g in page.groups if g["row"] == row and g["name"].strip()]
        else:
            names = [text for r, _first, _last, text in page.labels if r == row and text.strip()]
        return " / ".join(names) if names else page.name

    def host_page_name(self, hp):
        """A host page's name: its slot's and its pages' (joined); a surface section's: its slot's,
        the section's and the window it shows"""
        slot = self.gm.slots[hp.slot].name
        if hp.section is not None:
            return " ".join(t for t in (slot, hp.section.name, hp.section.label) if t)
        pages = self.gm.pages_of(hp.slot)
        name = "/".join(pages[p].name for p in hp.pages if pages[p].name)
        return f"{slot} {name}" if name and name != slot else slot

    def _set_names(self, hp):
        if hp.section is not None:
            return self._section_set_names(hp)
        gm = self.gm
        pages = gm.pages_of(hp.slot)
        d = self._detail()
        names = []
        for s, shape in enumerate(hp.sets):
            page = pages[shape.page]
            if shape.mini:
                names.append(d.name if d is not None and shape.page == gm.page else page.name)
                continue
            over = d is not None and shape.page == gm.page
            names.append(" / ".join(self.set_name(d.page if over and d.row <= r < d.row + d.rows else page, r)
                                    for r in hp.rows[s]))
        return names

    def _grid_collect(self, put):
        gm = self.gm
        pages = self.g_pages
        hp = self._host_page()
        placement = self._place()
        put(M.HOST_PAGE_COLUMNS, max(1, self.surface.encoders))
        put(M.HOST_PAGE_COUNT, len(pages))
        if not pages or hp is None:
            put(M.HOST_PAGE_ROWS, 1)
            put(M.HOST_PAGE_SELECTED, -1)
            put(M.HOST_SECTION_COUNT, 0)
            put(M.HOST_SET_COUNT, 0)
            put(M.HOST_SET_SELECTED, -1)
            put(M.HOST_SECTION_SELECTED, -1)
            for cell in self.g_cells:
                self.put_grid_cell(put, cell)
            put(M.HOST_PAGE_ROW, 0)
            put(M.HOST_CELL_SELECTED, -1)
            return
        for i, p in enumerate(pages):
            put(M.HOST_PAGE_NAME | i << 16, self.host_page_name(p))
        put(M.HOST_PAGE_SELECTED, self._host_index())
        slots = gm.slots
        put(M.HOST_SECTION_COUNT, len(slots))
        for s, slot in enumerate(slots):
            put(M.HOST_SECTION_NAME | s << 16, slot.name)
            put(M.HOST_SECTION_COLOR | s << 16, self.slot_color(s))
        color = self.slot_color(gm.slot)
        names = self._set_names(hp)
        active = max(0, self._active_set(hp))
        put(M.HOST_PAGE_ROWS, max(1, len(names)))
        put(M.HOST_SET_COUNT, len(names))
        first = {}          # (set, place) => cell id
        for c in self.g_cells:
            if c.place is not None and c.place >= 0 and c.nav is None:
                first[(c.set, c.place)] = c.id
        for s, name in enumerate(names):
            put(M.HOST_SET_NAME | s << 16, name)
            put(M.HOST_SET_SECTION | s << 16, gm.slot)
            put(M.HOST_SET_COLOR | s << 16, color)
            slots_of = placement.slots[s] if placement is not None else []
            for k in range(SET_SLOTS):
                place = slots_of[k] if k < len(slots_of) else None
                put(M.HOST_SET_SLOT | s << 16 | k << 32, first.get((s, place), -1) if place is not None else -1)
        put(M.HOST_SET_SELECTED, active)
        put(M.HOST_SECTION_SELECTED, gm.slot)
        self._notify_mapping(hp, names, active)
        for cell in self.g_cells:
            if cell.nav is not None:
                cell.set = active       # (drawn as the active set's: not a level lower)
            self.put_grid_cell(put, cell)
        self.watcher.changed(self.g_cells)
        put(M.HOST_PAGE_ROW, active)
        # The selected cell: the model's, else the active set's first with a cell
        active_cells = [c for c in self.g_cells if c.set == active and c.place is not None and c.place >= 0
                        and c.nav is None]
        selected = None
        if gm.selected is not None and gm.selected >= 0:
            selected = next((c for c in active_cells if c.page == gm.page and c.pos == gm.selected), None)
        if selected is None or selected.cell is None:
            selected = next((c for c in active_cells if c.cell is not None), None)
        put(M.HOST_CELL_SELECTED, selected.id if selected is not None else -1)

    def put_grid_cell(self, put, cell):
        kind_key, name, color_key, value, text, steps, on, enabled, set_key, pad_key = self._keys[cell.id]
        pad = cell.pad
        put(pad_key, pad[1] << 8 | pad[0] if pad is not None else -1)
        if cell.is_empty:
            put(kind_key, 0)
            put(name, "")
            put(enabled, False)
            put(set_key, cell.set)
            put(color_key, EMPTY_COLOR)
            put(HOST_CELL_LEVEL | cell.id << 16, NO_LEVEL)
            if HOST_CELL_NOTE is not None:
                put(HOST_CELL_NOTE | cell.id << 16, NO_NOTE)
            return
        kind = cell.kind
        put(kind_key, KINDS.get(kind, 1))
        put(name, cell.name)
        self.put_value(put, cell, kind)
        put(steps, 2 if cell.nav is not None else cell_steps(self.gd, cell.zctrl, kind))
        put(enabled, cell.enabled)
        put(set_key, cell.set)

    def _grid_go(self, slot, page, row, cell=None):
        """A navigation command: the row of a slot's page. With the Grid layout on the screen a
        request to it (its report moves the surface); else the own row, and the screen shows the
        row's zynthian page (a press: its cell, _grid_select_cell)"""
        gm = self.gm
        if gm is None or self.chain_id is None:
            return
        pages = gm.pages_of(slot)
        if not 0 <= page < len(pages) or not 0 <= row < max(1, pages[page].rows):
            return
        self._front()
        if self._grid_shared() is not None:
            self.gd.shared_selection.request_grid_row(self.chain_id, slot, page, row)
            return
        if gm.place(slot, page, row) and self.on_change is not None:
            self.on_change()
        if cell is None or not self._grid_select_cell(cell):
            self._grid_request_screen(slot, page, row)

    def _grid_select_cell(self, c):
        """A pressed cell of the active row (the own row: no Grid layout on the screen) the
        selected one, on the screen too (its controller's page and slot); False if the screen
        has no page with it (a widget)"""
        if c.zctrl is None or self._grid_shared() is not None:
            return False
        index, slot = self._chain_cell_of(c.zctrl, self._chain_page_of(self.gm.slot, self.gm.row_screen(
            self.gm.slot, c.page, c.mrow)))
        if index < 0:
            return False
        if c.page == self.gm.page and self.gm.select(c.pos) and self.on_change is not None:
            self.on_change()
        self._followed = index
        self.gd.shared_selection.request_cell(self.chain_id, index, slot)
        return True

    def _chain_cell_of(self, z, preferred=-1):
        """(chain_pages index, slot) of a controller on the screen's pages (the preferred page
        first), (-1, -1)"""
        pages = self._zpages
        order = ([preferred] if 0 <= preferred < len(pages) else []) + list(range(len(pages)))
        for i in order:
            if z in pages[i].zctrls:
                return i, pages[i].zctrls.index(z)
        return -1, -1

    def _grid_request_screen(self, slot, page, row):
        """zynthian's page (chain_pages) of a row's screen: the screen follows the own row"""
        index = self._chain_page_of(slot, self.gm.row_screen(slot, page, row))
        if index >= 0:
            self._followed = index
            self.gd.shared_selection.request_page(self.chain_id, index)

    def _chain_page_of(self, slot, screen):
        """The chain_pages index of a Grid slot's zynthian screen (a processor's screen index, the
        chain controllers' page), -1"""
        gslot = self.gm.slots[slot] if 0 <= slot < len(self.gm.slots) else None
        if gslot is None or screen is None:
            return -1
        for i, row in enumerate(self._rows):
            kind, proc, arg = self._items[row].data
            if gslot.processor is None:
                if kind == "chain" and arg[0] == screen:
                    return i
            elif proc is gslot.processor and (kind == "empty" or (kind == "proc" and arg == screen)):
                return i
        return -1

    def _grid_press(self, c, pressed):
        """A press: a navigation cell (its page / section); a Mini page's context button
        (_button_press); a push to a control's switch callback (a Mini page's pot), both edges; a
        momentary controller held while pressed; else on press its row becomes the active one,
        then by its kind"""
        gm = self.gm
        if c.surface is not None:
            self._section_press(c, pressed)
            return
        if c.nav is not None:
            if pressed:
                what, index = c.nav
                if what == "page":
                    self.select_window(index)
                else:
                    self.select_section(index)
            return
        if c.dimmed:
            # the page under a detail page: as a touch outside its panel, it closes
            if pressed:
                self.close_detail()
            return
        if c.detail:
            self._detail_press(c, pressed)
            return
        if c.is_button:
            self._button_press(c, pressed)
            return
        if c.page < 0 or c.mrow < 0:
            return      # an empty context button slot, no place
        other_row = (c.page, c.mrow) != (gm.page, gm.row)
        target = self._push_target(c)
        if target is not None:
            if pressed and other_row:
                self._grid_go(gm.slot, c.page, c.mrow)
            self.em.GridModel.push_send(target, bool(pressed))
            return
        z = c.zctrl
        if z is not None and getattr(z, "is_momentary", False) and not getattr(z, "readonly", False):
            if pressed and other_row:
                self._grid_go(gm.slot, c.page, c.mrow)
            z.press(bool(pressed))
            self._colors_dirty = True       # (lit while held)
            return
        if not pressed:
            return
        if c.cell is None:
            page = gm.pages[c.page] if 0 <= c.page < len(gm.pages) else None
            if page is not None and self._row_page(page) and c.page != gm.page:
                # an empty place of a 4 x 2 page: its page the active set
                self._grid_go(gm.slot, c.page, self._mini_row(gm.slot, c.page))
            return
        if other_row:
            self._grid_go(gm.slot, c.page, c.mrow, cell=c)
        else:
            self._front()
            self._grid_select_cell(c)
        if not c.is_widget:
            self.math.press(c.zctrl)

    def _push_target(self, c):
        """(engine, control, pot) a press on a cell pushes: its control's switch callback (a Mini
        page's knob; a widget: its first column's knob), None"""
        gc = c.cell
        if gc is None or not getattr(gc, "switch", False) or gc.engine is None \
                or not hasattr(gc.engine, "switch_control"):
            return None
        pot = gc.pot
        if gc.is_widget:
            pot = gc.pot_at(gc.row, gc.column) or pot
        return (gc.engine, gc.control, pot) if pot is not None else None

    def _detail_press(self, c, pressed):
        """A place of a detail page's panel: its context buttons as a Mini page's (no page
        change); a cell's row the active row (the panel's), the cell the selected one, then a push
        (its switch callback), a momentary pad held while pressed, else by its kind. Its
        controllers are on no zynthian screen: the screen's page stays"""
        gm = self.gm
        if c.is_button:
            self.em.GridModel.press_button(c.button, bool(pressed))
            self._colors_dirty = True
            return
        if c.cell is None:
            return
        if pressed:
            if self._grid_shared() is not None:
                if c.mrow != gm.row:
                    self._front()
                    self.gd.shared_selection.request_grid_row(self.chain_id, gm.slot, gm.page, c.mrow)
            elif gm.select(c.pos) and self.on_change is not None:
                self.on_change()
        target = self._push_target(c)
        if target is not None:
            self.em.GridModel.push_send(target, bool(pressed))
            return
        z = c.zctrl
        if z is not None and getattr(z, "is_momentary", False) and not getattr(z, "readonly", False):
            z.press(bool(pressed))
            self._colors_dirty = True
            return
        if pressed and not c.is_widget:
            self.math.press(c.zctrl)

    def close_detail(self):
        """The detail page shown closed (its source's anton_detail_close, as the Qt Grid's back
        or a touch outside the panel): its close comes back as a "detail" view event. False:
        none shows"""
        d = self.gm.detail if self.gm is not None else None
        if d is None or d.engine is None or not hasattr(d.engine, "detail_close"):
            return False
        try:
            return bool(d.engine.detail_close())
        except Exception as e:
            logger.warning("host pages: closing the detail page: %s", e)
            return False

    def _button_press(self, c, pressed):
        """A Mini page's context button: on the press its page the active set (another page),
        then as the Grid layout's button (GridModel.press_button: its switch callback both edges,
        a momentary pad held, a toggle switches, a list steps)"""
        gm = self.gm
        if pressed and c.page != gm.page:
            self._grid_go(gm.slot, c.page, self._mini_row(gm.slot, c.page))
        self.em.GridModel.press_button(c.button, bool(pressed))
        self._colors_dirty = True       # (a toggle's, a held pad's light)

    def _widget_pot(self, c):
        """(engine, control, pot) of a widget cell's knob on its first column, None"""
        gc = c.cell
        engine = gc.engine
        pot = gc.pot_at(gc.row, gc.column)
        if engine is None or pot is None or not hasattr(engine, "widget_pot"):
            return None
        return engine, gc.widget["control"], pot

    def _widget_turn(self, c, travel, fine, delta):
        """A widget's knob: detents, or a strip's travel (a whole strip one knob turn, 24
        detents; the rest kept)"""
        target = self._widget_pot(c)
        if target is None or not delta:
            return
        engine, control, pot = target
        if travel:
            key = (id(engine), control, pot)
            rest = self._pot_rest.get(key, 0.0) + delta * 24 / self.gd.TRAVEL / (self.gd.FINE if fine else 1.0)
            detents = int(rest)
            self._pot_rest[key] = rest - detents
            if not detents:
                return
            delta = detents
        engine.widget_pot(control, pot, POT_CHANGE, int(delta), fine)

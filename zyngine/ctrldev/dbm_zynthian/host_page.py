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

"""zynthian's chain control grid as the host's parameter pages (doc/HOST_PAGE_PLAN.md §12): a
controller with a grid and encoders (the Maschine JAM) shows the active chain's controller pages
as zynthian-ui's grid layouts do, with the selection shared with zynthian's screen.

It needs zynthian-ui's grid module (``zyngui.zynthian_control_grid_data`` with ``chain_pages``
and ``shared_selection``, the ``electra-grid`` branch): ``grid_module()``. Without it (a stock
zynthian) the host-page commands stay undeclared (commands.py) and the controller has no host
source.

- **The grid**: a ``ControlGrid`` of its own (``grid8x6`` for an 8-column surface, else
  ``grid4x6``; paged: windows of whole 6 rows), on the driver's tick thread (the grid model is
  not thread safe). Its pages are ``chain_pages`` of the active chain, the same as the screen's;
  they are read again with every full pass while shown and set when they differ.
- **The selection** is zynthian's (``shared_selection``, owned by chain control's screen): the
  grid shows the shared page and cell of the active chain (or, if the screen's selection is
  another chain's, chain_pages' default: the current processor's current screen). Selecting
  commands become requests to the screen (applied in its GUI thread); the result comes back as a
  zynsigman signal (bridge.py: a full pass). The core never shows a selection that was not
  reported.
- **Reports** (``collect_full``: structure, values and selection; ``collect_fast``: the values
  and texts of the shown cells that changed, by ``ValueWatcher``), only while a surface shows
  them (``HostPageShow`` on). The epoch (first) counts the changes of which controller a cell
  holds (chain, pages, window, layout).
- **Commands** (``show``, ``turn``, ``press``, ``reset``, ``assign``, ``select_row``/``page``/
  ``set``/``section``): cell commands of another epoch are dropped. The value math is the grid's:
  a detent ``turn`` (zctrl.nudge), a strip's travel ``turn_travel``. A press on a page without
  controllers (a processor without pages) is the screen's tap on its header
  (``shared_selection.request_open``: selects it, the selected one opens its banks / presets).
- **zynthian's screen follows the surface**: ``show`` on opens chain control of the active chain
  (``shared_selection.request_show``; not over a menu or dialog, the screen decides), on the
  surface's selected page when it wasn't shown; the navigation commands and a press bring it to
  the front again if the user went elsewhere; turns and ``show`` off don't change the screen.
- **Chain controllers** (zynthian-ui docs/chain-controller-pages.md): the chain controllers'
  pages (named pages of 4 slots) are the first section of ``chain_pages`` ("Chain"), so they are
  reported as any other pages, in a colour of their own (zynthian-ui's ``page_color``, through
  the existing colour fields); ``assign`` (``HostPageCellAssign``, the JAM's hold-a-row +
  touch-a-strip, slots 0-7) puts a cell's controller into slot n % 4 of page current + n // 4
  (strips 5-8 the next page, created as needed).
- **Errors**: a chain whose pages fail to read is reported as none (``exists`` false, logged
  once); a failing command is logged (commands.py), the driver goes on.

- **Grid mode** (``show`` with ``grid``: commands.py's ``host_grid_layout``, the core's
  ``HostPageShow`` layout "grid"; the Maschine JAM's strips, the Maschine mk2; the field
  ``layout``, ``HostPageLayout`` DEFAULT / GRID, text ``show/6/1/6/1/grid``, is DBM's since
  fb16b47 and alone decides; a binding without it: a surface of 6 columns): the pages are the
  Qt **Grid layout**'s, the shape by the processor: a GridModel of its own on the tick thread
  built as the screen's (``zyngui.zynthian_grid_model.GridModel(pack=False)``; the model isn't
  thread safe; built again when chain_pages' signature changes): zynthian's controller screens
  unpacked (the chain controllers, every processor but an Anton source, the mixer strip: screen i
  on row i % 4 of a 4 x 4 page, controller k in column k), an Anton source's mk2 pages 6 x 6 and
  its Mini pages (below):

  - a host page is a page of a slot (the chain controllers, each processor, the mixer strip; in
    the model's order), its name the slot's and the page's; a section is a slot;
  - **a 6 x 6 page** (an Anton mk2 page, a page without screens): ``HostPageColumns`` 6, **a set
    is a row of 6** (``HostSetCount`` the page's rows, at least 1), named after the row's group
    labels (else the page's name); the cells of a row are cells row * 6 + column, ``HostCellSet``
    the row; a cell spanning columns (a Lua widget, a control of a native page) is reported on its
    first column, the columns it covers are empty and dark (an envelope: a fader per stage, its
    columns' controllers);
  - **a 4 x 4 page of screens** (``GridPage.row_screens``): ``HostPageColumns`` 4,
    ``HostPageRows`` its screens (4 or fewer), cell row * 4 + column (a short screen's gaps
    empty); **a set is the paging window** (``zynthian_ctrl_paging.window_screens`` of the row's
    screen with the model's paging size, ``GridModel.page_paging``: two rows while a surface
    pages 8, else one; the chain controllers one row), named after its screens; ``HostCellSet``
    the window of the cell's row (the empty places too), ``HostPageRow`` the active row. So the
    surfaces light and turn the rows the screen lights (``GridModel.active_rows``);
  - **the active row is shared with the Grid layout** (``shared_selection.grid_row``, reported
    by chain control while it shows the Grid layout followed): set / page / section commands become
    ``request_grid_row`` (the screen moves its row, reports it, the core follows); without the
    Grid layout on the screen (another layout, no screen) the row is this model's, following
    zynthian's selected page (GridModel.follow) and requesting the page of the row's screen;
    there the selected cell is shared too: a press selects its cell on the screen
    (``request_cell``), zynthian's selected cell (page and slot) is the selected cell when the
    active row holds its controller;
  - cells: turns (detent, travel), resets and presses as in the other layouts; a momentary
    controller is held while pressed (zctrl.press); a Lua widget's cell turns and touches the
    widget's knob of its first column (engine.widget_pot).

  - **Mini sections** (a Lua source with an Electra One Mini preset: its pages are 4 x 2 with
    four context buttons, GridPage.mini): the source's Mini pages become host pages of **8
    columns, one row per Mini page** (``HostPageColumns`` 8, ``HostPageRows`` the Mini pages on
    it, at most ``MINI_ROWS`` 6, the rest on the next host page; the show's columns and rows
    don't cap it, the main encoder steps the rows):

    - cell row * 8 + column: pots 1-4 (the Mini page's upper row) columns 0-3, pots 5-8 columns
      4-7; a set a row = a Mini page (``HostSetName`` the page's name, ``HostCellSet`` the row);
      a spanning cell (a wide control, a tall widget) on its first place, the places it covers
      empty and dark;
    - **the context buttons** after the grid block: cell ``8 * rows + row * 4 + k`` (k 0-3, the
      buttons 1-4 of the row's page), ``HostCellSet`` the row; kinds: toggle 3 (a toggle pad;
      on: its value), trigger 4 (a momentary pad, held while pressed, on while held; a button
      with a switch callback, both edges to it), list 2 (steps on the press); an empty slot (or
      a button whose control does nothing on a press) kind 0, disabled;
    - turns, touches and resets act on the cell's controller (or widget knob) of whichever page
      it is on, the source's current page or not; a press on a pot cell whose control has a
      switch callback is its push (switch_control, both edges, held while pressed), other pot
      cells press as in the other pages; a press on another row makes it the active row first;
    - **the selection**: the active set is the Mini page shown in the Qt Grid layout (its
      (slot, page)); selecting a set selects that page there (``request_grid_row`` with the
      page's first row with cells, the row kept when it is the page shown), and the Qt Grid's
      page (either of its pot rows) is the active set. Without the Grid layout as above (the
      own model following zynthian's screen);
    - the surfaces keep a Mini page a row of 8 (not the screen's 4 x 2); section and page
      commands cross between the kinds of host pages.

  - **The layout followed** (``_grid_layout``: the name chain control reports for its Grid
    layout, ``grid44`` / ``grid44-mini`` with the Anton Pages option, ``gd.GRID_NAMES``; else
    ``grid44``): the shared row is the Grid layout's; a change builds the pages again (a new
    epoch; an Anton source on Auto loads the other layout).
  - a widget cell without input (no knob or switch callback: a display, e.g. Euclid Drums'
    Ring) is reported disabled.

  - **An Anton source's live colours and detail pages** (zynthian_engine_anton.view_listeners,
    zynthian-ui docs/qt-grid-layout.md "DrivenByMoss host pages: live colours and detail
    pages"): the events are kept (any thread) and taken by the next pass into the own model;
    "colors" puts the shown cells' colours and on states again in the fast pass, "detail" asks
    for a full one. A cell's colour (``HostGridCell.color``) is its own (an Anton pad's page view
    colour as it is: Step Seq's steps carry their state in it), else its slot's, a toggle that is
    off dimmed (the JAM draws only the colour). While a detail page shows over the host page's
    page its panel's places hold the detail page's cells (a Mini row: its 4 x 2 and its context
    buttons), the other places are disabled ("dimmed"; a press there closes it, as do page and
    section commands: engine.detail_close()); the active row stays in the panel. A release goes
    to the place its press went to, whatever the epoch (a long press opening the detail).

Cell kinds: empty 0, float/integer 1 (fader), list 2, toggle 3, trigger 4, relative 5 (a Lua
widget's knob), path 6 (action).
"""

import importlib
import logging
import sys
import threading
import weakref

from dbm_host.reporter import M
from zyngine.ctrldev.dbm_zynthian.device import paging

logger = logging.getLogger("dbm_zynthian")

KINDS = {"empty": 0, "float": 1, "integer": 1, "list": 2, "toggle": 3, "trigger": 4, "relative": 5, "path": 6}
EMPTY_COLOR = (0, 0, 0)

# The keys of a cell's values (cell << 16), built once
CELL_VALUES = (M.HOST_CELL_KIND, M.HOST_CELL_NAME, M.HOST_CELL_COLOR, M.HOST_CELL_VALUE, M.HOST_CELL_TEXT,
               M.HOST_CELL_STEPS, M.HOST_CELL_ON, M.HOST_CELL_ENABLED, M.HOST_CELL_SET)


def grid_module():
    """zynthian-ui's grid module with the shared page list and selection, None without it"""
    try:
        gd = importlib.import_module("zyngui.zynthian_control_grid_data")
    except Exception:
        return None
    needed = ("chain_pages", "shared_selection", "section_color", "first_slot", "ControlGrid", "ValueWatcher")
    if not all(hasattr(gd, name) for name in needed) or not hasattr(gd.ControlGrid, "turn_travel"):
        return None
    return gd


def grid_model_module():
    """zynthian-ui's Grid layout model (zyngui.zynthian_grid_model with show_row / place), None
    without it"""
    try:
        em = importlib.import_module("zyngui.zynthian_grid_model")
    except Exception:
        return None
    return em if hasattr(em, "GridModel") and hasattr(em.GridModel, "place") else None


GRID_LAYOUT = "grid44"      # the Grid layout's reported name followed without a report (gd.GRID_NAMES)
GRID_COLUMNS = GRID_ROWS = 6    # the model's grid: an Anton mk2 page's 6 x 6
SCREEN_COLUMNS = 4          # a page of zynthian's screens: a screen of 4 controllers a row
MINI_COLUMNS = 8            # a Mini page's 4 x 2 pots in one row of a Mini section's host page
MINI_ROWS = 6               # Mini pages a host page holds at most
MINI_BUTTONS = 4            # context buttons a Mini page
GRID_CELLS = MINI_COLUMNS * MINI_ROWS + MINI_BUTTONS * MINI_ROWS    # places reported in Grid mode
KIND_RELATIVE = 5
# ANTON_POT_* (the Anton engine's widget knobs)
POT_TOUCH_DOWN, POT_CHANGE, POT_TOUCH_UP = 1, 2, 3
POT_STEPS_PER_TURN = 72     # a knob's steps of one turn: a whole strip's travel


ANTON_ENGINE_MODULE = "zyngine.zynthian_engine_anton"   # its view_listeners: live colours, detail pages
DIM = 0.3                   # a toggle that is off: its colour at this brightness


def core_draws_cell_on():
    """True when the DrivenByMoss core draws HostCellOn itself (capability "hostCellOnDrawn",
    drivenbymoss 418a57c: off switches one palette level down on every surface); then the host
    reports a toggle's real colour, else it dims an off toggle itself. Binding and library come
    from one package, so the binding's answer is the library's."""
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
    if kind not in ("list", "toggle", "integer"):
        return 0
    steps = gd.cell_steps(zctrl) if hasattr(gd, "cell_steps") else None
    return len(steps) if steps is not None else 0


class GridHostPage:
    """A host page of Grid mode: a page of a slot (6 columns, a set a row), a page of zynthian's
    screens (``screens``: its rows, 4 columns, a set the paging window), or a run of up to
    MINI_ROWS 4 x 2 pages of a slot (``mini``: 8 columns, a set a page): a Mini section's pages;
    pages: the slot's page indices"""

    def __init__(self, slot, pages, mini=False, screens=0):
        self.slot = slot
        self.pages = list(pages)
        self.mini = mini
        self.screens = screens

    @property
    def columns(self):
        return MINI_COLUMNS if self.mini else SCREEN_COLUMNS if self.screens else GRID_COLUMNS

    @property
    def rows(self):
        return len(self.pages) if self.mini else self.screens or GRID_ROWS

    def __repr__(self):
        kind = " mini" if self.mini else f" screens {self.screens}" if self.screens else ""
        return f"GridHostPage({self.slot}, {self.pages}{kind})"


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
    """A place of Grid mode's host page (id: row * columns + column, a Mini section's context
    buttons after the grid): the Grid model's cell starting there (an envelope: the cell of each
    of its columns, with that column's controller), a context button (``button``), else empty
    (``covered``: a spanning cell's other places); ``set`` its row, -1 below the page's rows;
    ``page``, ``mrow`` and ``pos``: the model's page, row and place (row * columns + column) of
    the place (-1: none); ``detail``: a place of a detail page's panel (its cell from the detail
    page), ``dimmed``: a place of the page under a detail page (disabled; a press closes the
    detail); ``base``: the colour of a cell without its own (its slot's)"""

    def __init__(self, id_, gd, columns=GRID_COLUMNS):
        self.id = id_
        self.gd = gd
        self.row, self.column = divmod(id_, columns)
        self.cell = None
        self.zctrl = None
        self.button = None
        self.covered = False
        self.set = -1
        self.name = ""
        self.page = -1
        self.mrow = -1
        self.pos = -1
        self.detail = False
        self.dimmed = False
        self.base = EMPTY_COLOR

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
    def kind(self):
        if self.is_button:
            return button_kind(self.gd, self.button)
        if self.is_widget:
            return "relative"
        return self.gd.cell_kind(self.zctrl)

    @property
    def enabled(self):
        if self.dimmed:
            return False
        if self.is_button:
            return self.kind != "empty"
        if self.is_widget:
            return widget_has_input(self.cell)
        return self.zctrl is not None and not getattr(self.zctrl, "readonly", False)

    @property
    def fraction(self):
        if self.is_widget or self.zctrl is None:
            return 0.0
        return self.gd.cell_fraction(self.zctrl)

    @property
    def value_text(self):
        return "" if self.is_widget else self.gd.cell_value_text(self.zctrl)

    @property
    def own_color(self):
        """The cell's own colour (an Anton source's control's: the page view's, live), None"""
        x = self.button if self.is_button else self.cell
        return hex_rgb(x.color) if x is not None and x.color else None

    @property
    def on(self):
        """Lit: a toggle on, a momentary pad held; a momentary pad of an Anton source's grid (not
        a context button: Tap, Clear, Close are actions) also when its page view colour isn't a
        grey: its script keeps its state there (Step Seq's steps: F49500 on, 03A598 picked,
        5A5A5A off, 262626 past the length; their value is only the press)"""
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
        it is), else its slot's (``base``); a toggle that is off dimmed unless the core draws
        HostCellOn itself (core_draws_cell_on: then the off level is the core's)"""
        color = self.own_color or self.base
        if self.kind == "toggle" and not self.on and not CORE_DRAWS_CELL_ON:
            return dimmed(color)
        return color


class ZynHostPages:
    """The host's pages of one controller (one per bridge)"""

    def __init__(self, chain_manager, gd, em=None):
        self.chain_manager = chain_manager
        self.gd = gd
        self.em = em if em is not None else grid_model_module()
        self.grid = gd.ControlGrid("grid8x6", paged=True)
        # Grid mode (the Qt Grid layout's pages: a set a row of 6)
        self.grid_mode = False
        self._layout = GRID_LAYOUT  # the Grid layout's reported name followed (_grid_layout)
        self.gm = None
        """The Grid layout's model (zyngui.zynthian_grid_model.GridModel) of the active chain,
        Grid mode's own (the tick thread)"""
        self.g_pages = []           # the host's pages: GridHostPage
        self.g_cells = []           # HostGridCell, GRID_CELLS
        self._items = []            # chain_page_items' items and grid_pages' rows: the screen's pages
        self._rows = []
        self._followed = None       # the screen's page (chain_pages index) the own row followed last
        self._followed_cell = None  # the screen's (page, slot) the selected cell followed last
        self._zpages = []           # grid_pages' pages of the screen (their zctrls: the slots)
        self._pot_rest = {}         # (id(engine), control, pot) => a strip's travel not yet a detent
        # The value math of Grid cells: ControlGrid's (turn, turn_travel, press, set_default) on them
        self._math = gd.ControlGrid("grid4x6")
        self._math.cell = self._grid_cell
        self.on_change = None
        """Called when the reports changed without a signal of zynthian's (Grid mode's own row):
        the bridge's next pass is a full one"""
        self.watcher = gd.ValueWatcher()
        self.shown = False
        self.epoch = 0
        self.chain = None
        self._signature = None
        self._structure = None
        self._keys = [tuple(k | cell << 16 for k in CELL_VALUES) for cell in range(max(64, GRID_CELLS))]
        self.dropped = 0
        """Cell commands of another epoch (tests)."""
        self._failed_chain = None
        self._held = {}             # (cell, epoch) => the HostGridCell pressed: its release reaches it
        self._colors_dirty = False  # the shown cells' colours and on states again in the next pass
        self._filled_detail = None  # the model's detail page the places were filled with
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

    # The model

    @property
    def chain_id(self):
        return self.chain.chain_id if self.chain is not None else None

    def update(self):
        """Read the active chain's pages and the shared selection into the grid"""
        gd = self.gd
        chain = self.chain_manager.get_active_chain()
        self.chain = chain
        if self.grid_mode:
            self._listen_views()
            self._grid_update(chain)
            return
        if chain is None:
            if self.grid.pages:
                self.grid.set_pages([])
            self._signature = None
        else:
            try:
                processors = chain.get_processors()
            except Exception:
                processors = []
            pages, default = gd.chain_pages(chain, processors, getattr(chain, "current_processor", None))
            signature = (chain.chain_id, tuple((p.title, p.section, p.section_index, tuple(id(z) for z in p.zctrls)) for p in pages))
            selection = gd.shared_selection.get(chain.chain_id)
            page, slot = (selection.page, selection.slot) if selection is not None and 0 <= selection.page < len(pages) else (default, -1)
            slot = slot if slot >= 0 else None
            if signature != self._signature:
                self._signature = signature
                self.grid.set_pages(pages, page, slot)
            elif page != self.grid.selected:
                self.grid.select(page, slot)
            elif slot is not None:
                self.grid.select_slot(slot)
            elif self.grid.selected >= 0:
                first = gd.first_slot(self.grid.pages[self.grid.selected])
                if first >= 0:
                    self.grid.select_slot(first)
        structure = (self.chain_id, self._signature, self.grid.first_row, self.grid.layout.name)
        if structure != self._structure:
            self._structure = structure
            self.epoch = (self.epoch + 1) & 0xFFFF
            self.watcher.reset()

    # Reports

    def collect_full(self, put):
        """Everything (the full pass): the structure, the values, the selection. A chain whose
        pages can't be read (an exception from zynthian's objects) is reported as none
        (``exists`` false) and logged once per chain, never failing the pass"""
        if not self.shown:
            return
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
            if self.grid.pages:
                self.grid.set_pages([])
            self.g_pages, self.g_cells = [], []
            self._structure = None
            put(M.HOST_PAGE_EPOCH, self.epoch)
            put(M.HOST_PAGE_EXISTS, False)
            return
        self._failed_chain = None
        gd = self.gd
        grid = self.grid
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
        if self.grid_mode:
            self._grid_collect(put)
            return
        put(M.HOST_PAGE_COLUMNS, grid.columns)
        put(M.HOST_PAGE_ROWS, grid.rows)
        pages = grid.pages
        windows = grid.window_count if pages else 0
        put(M.HOST_PAGE_COUNT, windows)
        per_window = grid.rows * grid.pages_per_row
        for w in range(windows):
            first = pages[w * per_window]
            put(M.HOST_PAGE_NAME | w << 16, f"{first.section} {first.title}" if first.section != first.title else first.title)
        put(M.HOST_PAGE_SELECTED, grid.window)
        # The sections: the chain controllers, the processors (by section_index); colours as
        # the screen's (page_color: the chain controllers' own, the processors' from 0)
        sections = {}
        colors = {}
        for page in pages:
            sections.setdefault(page.section_index, page.section)
            colors.setdefault(page.section_index, self.page_color(page))
        count = max(sections) + 1 if sections else 0
        put(M.HOST_SECTION_COUNT, count)
        for s in range(count):
            put(M.HOST_SECTION_NAME | s << 16, sections.get(s, ""))
            put(M.HOST_SECTION_COLOR | s << 16, colors.get(s) or gd.section_color(s))
        shown = grid.shown_pages
        put(M.HOST_SET_COUNT, len(shown))
        for i, p in enumerate(shown):
            page = pages[p]
            put(M.HOST_SET_NAME | i << 16, page.title)
            put(M.HOST_SET_SECTION | i << 16, page.section_index)
            put(M.HOST_SET_COLOR | i << 16, self.page_color(page))
        first_page = grid.first_page
        put(M.HOST_SET_SELECTED, grid.selected - first_page if grid.selected in shown else -1)
        put(M.HOST_SECTION_SELECTED, pages[grid.selected].section_index if 0 <= grid.selected < len(pages) else -1)
        for cell in grid.cells:
            self.put_cell(put, cell, first_page)
        self.watcher.changed(grid.cells)
        put(M.HOST_PAGE_ROW, max(0, grid.selected_row))
        put(M.HOST_CELL_SELECTED, grid.selected_cell)

    def page_color(self, page):
        """A page's colour as the screen's: zynthian-ui's page_color (the chain controllers' own
        colour, the processors' from 0), else (an older zynthian-ui) its section's"""
        page_color = getattr(self.gd, "page_color", None)
        return page_color(page) if page_color is not None else self.gd.section_color(page.section_index)

    def put_cell(self, put, cell, first_page):
        kind_key, name, color, value, text, steps, on, enabled, set_key = self._keys[cell.id]
        z = cell.zctrl
        page = cell.page
        if z is None:
            put(kind_key, 0)
            put(name, "")
            put(enabled, False)
            put(set_key, page - first_page if page >= 0 else -1)
            put(color, self.page_color(self.grid.pages[page]) if page >= 0 else EMPTY_COLOR)
            return
        kind = cell.kind
        put(kind_key, KINDS.get(kind, 1))
        put(name, cell.name)
        put(color, self.page_color(self.grid.pages[page]))
        self.put_value(put, cell, kind)
        put(steps, cell_steps(self.gd, z, kind))
        put(enabled, cell.enabled)
        put(set_key, page - first_page)

    def put_value(self, put, cell, kind=None):
        _, _, _, value, text, _, on, _, _ = self._keys[cell.id]
        z = cell.zctrl
        kind = kind or cell.kind
        put(value, float(cell.fraction))
        put(text, cell.value_text)
        if isinstance(cell, HostGridCell):
            put(on, cell.on)
            put(self._keys[cell.id][2], cell.color)
            return
        try:
            put(on, kind == "toggle" and z.value != z.value_min)
        except Exception:
            put(on, False)

    def collect_fast(self, put):
        """The values and texts of the shown cells that changed (the fast pass); in Grid mode
        also the colours and on states of all of them after an Anton source's colours changed
        or a pad was pressed (only the changes reach the core: the reporter's put)"""
        if not self.shown:
            return
        if not self.grid_mode:
            for cell in self.watcher.changed(self.grid.cells):
                self.put_value(put, cell)
            return
        self._take_view_events(full=False)
        changed = self.watcher.changed(self.g_cells)
        if self._colors_dirty:
            self._colors_dirty = False
            changed = [c for c in self.g_cells if c.cell is not None or c.button is not None]
        for cell in changed:
            self.put_value(put, cell)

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

    def show(self, columns, on, grid=False):
        """``hostpage show``: the layout for the surface's shape (grid: Grid mode, the Qt Grid
        layout's rows of 6, with zynthian-ui's Grid model; else 8 columns: grid8x6, else
        grid4x6); True when the reports start (the caller forgets the old ones: a dump)"""
        self.shown = bool(on)
        if not on:
            return False   # the screen stays where it is
        grid = bool(grid) and self.em is not None
        if grid != self.grid_mode:
            self.grid_mode = grid
            self._signature = None
            self._followed = None
            self._followed_cell = None
        if not grid:
            self.grid.set_layout("grid8x6" if columns >= 8 else "grid4x6")
        self._structure = None
        self.watcher.reset()
        self.open_screen()
        return True

    def _front(self):
        """Chain control of the active chain to the front of zynthian's screen if it isn't shown
        (shared_selection.request_show; an older zynthian-ui or no screen: nothing); True if the
        screen got the request"""
        request_show = getattr(self.gd.shared_selection, "request_show", None)
        if request_show is None or self.chain_id is None:
            return False
        return bool(request_show(self.chain_id))

    def open_screen(self):
        """The surface switched to the host's pages: zynthian's screen opens chain control of the
        active chain, on the page the surface shows (its selection: the shared one, else the
        chain's default) when it wasn't shown"""
        try:
            self.update()
        except Exception as e:
            logger.warning("host pages: the active chain's pages: %s", e)
            return
        selection = self.gd.shared_selection
        owner_shown = getattr(selection, "owner_shown", None)
        was_shown = owner_shown() if owner_shown is not None else True
        if self.grid_mode:
            if self._front() and not was_shown and self.gm is not None and self._grid_shared() is None:
                self._grid_request_screen(self.gm.slot, self.gm.page, self.gm.row)
            return
        if self._front() and not was_shown and 0 <= self.grid.selected < len(self.grid.pages):
            selection.request_page(self.chain_id, self.grid.selected)

    def _cell(self, cell, epoch):
        if epoch != self.epoch:
            self.dropped += 1
            return None
        if self.grid_mode:
            return self._grid_cell(cell)
        return self.grid.cell(cell)

    def turn(self, cell, epoch, travel, fine, delta):
        c = self._cell(cell, epoch)
        if c is None:
            return
        if self.grid_mode:
            if c.is_button or c.dimmed:
                return
            if c.is_widget:
                self._widget_turn(c, travel, fine, delta)
            elif travel:
                self._math.turn_travel(cell, delta, fine)
            else:
                self._math.turn(cell, delta, fine)
            return
        if travel:
            self.grid.turn_travel(cell, delta, fine)
        else:
            self.grid.turn(cell, delta, fine)

    def press(self, cell, epoch, pressed):
        if self.grid_mode:
            # A release reaches the place its press did, of whatever epoch: a pad held while the
            # host page changed (a long press opening a detail page) is let go
            held = None if pressed else self._held.pop((cell, epoch), None)
            c = held if held is not None else self._cell(cell, epoch)
            if c is None:
                return
            if pressed:
                self._held[(cell, epoch)] = c
            self._grid_press(c, pressed)
            return
        c = self._cell(cell, epoch)
        if c is None:
            return
        if not pressed:
            self.grid.release(cell)
            return
        if c.page < 0:
            return
        # Its page and the cell on the screen, then by its kind (a toggle switches, a trigger
        # fires, a list steps, a file opens the file selector; a continuous one only selects).
        # A page without controllers (a processor without pages) as a tap on its header on the
        # screen: selects it, the selected one opens its banks / presets
        selection = self.gd.shared_selection
        self._front()
        if c.zctrl is not None:
            selection.request_cell(self.chain_id, c.page, c.slot)
        elif self.grid.pages[c.page].empty and hasattr(selection, "request_open"):
            selection.request_open(self.chain_id, c.page)
        else:
            selection.request_page(self.chain_id, c.page)
        self.grid.press(cell)

    def reset(self, cell, epoch):
        c = self._cell(cell, epoch)
        if c is not None and not (self.grid_mode and (c.is_button or c.dimmed)):
            (self._math if self.grid_mode else self.grid).set_default(cell)

    def touch(self, cell, epoch, on):
        """``hostpage cell/{cell}/touch``: a Lua widget's knob touched (Grid mode); other cells:
        nothing"""
        c = self._cell(cell, epoch)
        if c is None or not self.grid_mode or not c.is_widget or c.dimmed:
            return
        target = self._widget_pot(c)
        if target is not None:
            engine, control, pot = target
            engine.widget_pot(control, pot, POT_TOUCH_DOWN if on else POT_TOUCH_UP, 0)
            if not on:
                self._pot_rest.pop((id(engine), control, pot), None)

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
        if c is None or self.chain is None or not hasattr(selection, "request_zctrl_assign"):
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

    def _select(self, page):
        """A navigation command (row, window, set, section): the page, chain control to the front
        (Grid mode: _grid_go)"""
        if 0 <= page < len(self.grid.pages):
            self._front()
            self.gd.shared_selection.request_page(self.chain_id, page)

    def select_row(self, row):
        """The page in that row of the window (with two a row: the same half as before, the left
        one if there is none); Grid mode: that row of the page"""
        if self.grid_mode:
            hp = self._host_page()
            if hp is None:
                return
            d = self._detail()
            if d is not None:
                # a detail page shows: its panel's rows only (a Mini detail: one set)
                if not hp.mini and d.row <= row < d.row + d.rows:
                    self._grid_go(self.gm.slot, self.gm.page, row)
                return
            if hp.mini:
                if 0 <= row < len(hp.pages):
                    self._grid_go(hp.slot, hp.pages[row], self._mini_row(hp.slot, hp.pages[row]))
            else:
                self._grid_go(self.gm.slot, self.gm.page, row)
            return
        grid = self.grid
        page = grid.page_at(row, grid.selected_half)
        self._select(page if page >= 0 else grid.page_at(row, 0))

    def select_window(self, window, last=False):
        """Show that window: select its first page, or with ``last`` its last one (``<`` from a
        window's first set: ``HostPagePage`` with ``PageEnd.LAST``); Grid mode: the page's first
        row, with ``last`` its last one (the main encoder stepping back from a page's first row)"""
        if self.grid_mode:
            if 0 <= window < len(self.g_pages):
                self.close_detail()
                hp = self.g_pages[window]
                if hp.mini:
                    page = hp.pages[-1 if last else 0]
                    self._grid_go(hp.slot, page, self._mini_row(hp.slot, page))
                    return
                slot, page = hp.slot, hp.pages[0]
                rows = self.gm.pages_of(slot)[page].rows
                self._grid_go(slot, page, max(0, rows - 1) if last else 0)
            return
        grid = self.grid
        if 0 <= window < grid.window_count:
            first = window * grid.rows * grid.pages_per_row
            if last:
                first = min(first + grid.rows * grid.pages_per_row, len(grid.pages)) - 1
            self._select(first)

    def select_set(self, index):
        if self.grid_mode:
            # a set is a row (a Mini page), on a page of screens the paging window: its first row
            hp = self._host_page()
            if hp is not None and not hp.mini and self._detail() is None:
                row_sets = self._row_sets(hp)
                index = row_sets.index(index) if index in row_sets else -1
            self.select_row(index)
            return
        shown = self.grid.shown_pages
        if 0 <= index < len(shown):
            self._select(shown[index])

    def select_section(self, section):
        if self.grid_mode:
            if self.gm is not None and 0 <= section < len(self.gm.slots):
                self.close_detail()
                self._grid_go(section, 0, self._mini_row(section, 0))
            return
        self._select(next((i for i, p in enumerate(self.grid.pages) if p.section_index == section), -1))

    # Grid mode (the tick thread)

    def _host_index(self):
        """The index of the host page showing the model's page, -1"""
        gm = self.gm
        if gm is None:
            return -1
        return next((i for i, hp in enumerate(self.g_pages) if hp.slot == gm.slot and gm.page in hp.pages), -1)

    def _host_page(self):
        i = self._host_index()
        return self.g_pages[i] if i >= 0 else None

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
        """The active chain's Grid pages (built again when chain_pages' signature changes) and
        the row: the Grid layout's (shared), else the own one following zynthian's page"""
        gd = self.gd
        if chain is None:
            self._signature = None
            self.g_pages, self.g_cells = [], []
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
            # (a host page holds the same places whichever of its sets is active: a Mini
            # section's sets are its pages; a detail page over its page changes them)
            # (the paging size: the sets of a page of screens)
            structure = (chain.chain_id, signature, self._host_index(), self._detail_key(), gm.page_paging())
        if structure != self._structure:
            self._structure = structure
            self.epoch = (self.epoch + 1) & 0xFFFF
            self.watcher.reset()
            self._grid_fill()
        elif self.gm is not None and self.gm.detail is not self._filled_detail:
            # (the same detail page read again: new cells of the same controllers)
            self._grid_fill()
        if chain is not None and shared is None:
            self._grid_follow_cell(state)

    def _active_cells(self):
        """The places of the active set (a row of 6, a Mini page's 8 pots, a page of screens'
        paging window)"""
        gm = self.gm
        hp = self._host_page()
        if hp is None:
            return []
        if hp.mini:
            r = hp.pages.index(gm.page)
            return self.g_cells[r * MINI_COLUMNS:(r + 1) * MINI_COLUMNS]
        row_sets = self._row_sets(hp)
        if not 0 <= gm.row < len(row_sets):
            return []
        return [c for c in self.g_cells[:hp.columns * hp.rows] if c.set == row_sets[gm.row]]

    def _row_sets(self, hp):
        """The set of each row of a host page (not a Mini one): a row a set on a 6 x 6 page (its
        rows, at least 1); on a page of screens the paging window of the row's screen
        (zynthian_ctrl_paging.window_screens with the model's paging size: two rows while a
        surface pages 8; the chain controllers aren't paged: a row a set), the windows counted
        from 0 on the page"""
        gm = self.gm
        page = gm.pages_of(hp.slot)[hp.pages[0]]
        if not hp.screens:
            return list(range(max(1, page.rows)))
        chain = gm.slots[hp.slot].kind == self.em.SLOT_CHAIN
        size = paging.SCREEN_SIZE if chain else gm.page_paging()
        windows = []
        out = []
        for screen in page.row_screens:
            window = tuple(paging.window_screens(screen, page.screen_count, size)) or (screen,)
            if window not in windows:
                windows.append(window)
            out.append(windows.index(window))
        return out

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

    def _grid_build(self, chain, processors):
        """The model of the chain's pages, as the screen's Grid layout builds it (GridModel
        6 x 6, pack=False: zynthian's screens unpacked on 4 x 4 pages, an Anton source's own
        pages), and the host pages: a page of a slot each (a page of screens with its rows), 4 x 2
        pages (a Mini section's) MINI_ROWS a host page"""
        em = self.em
        if self.gm is None:
            self.gm = em.GridModel(None, GRID_COLUMNS, GRID_ROWS, pack=False)
        gm = self.gm
        gm.build(chain, processors)
        hps = []
        for s in range(len(gm.slots)):
            run = []
            for p, page in enumerate(gm.pages_of(s)):
                if self._row_page(page):
                    run.append(p)
                    if len(run) == MINI_ROWS:
                        hps.append(GridHostPage(s, run, mini=True))
                        run = []
                    continue
                if run:
                    hps.append(GridHostPage(s, run, mini=True))
                    run = []
                hps.append(GridHostPage(s, [p], screens=len(page.row_screens) if page.row_screens else 0))
            if run:
                hps.append(GridHostPage(s, run, mini=True))
        self.g_pages = hps
        self._followed = None
        self._followed_cell = None

    def _detail(self):
        """The detail page shown over the host page's page (an Anton source's, the model's
        GridDetail), None"""
        gm = self.gm
        if gm is None or gm.detail is None or self._host_page() is None:
            return None
        return gm.detail

    def _detail_key(self):
        d = self._detail()
        return (d.key(), d.row, d.column, d.columns, d.rows) if d is not None else None

    @staticmethod
    def in_panel(d, row, column):
        return d.row <= row < d.row + d.rows and d.column <= column < d.column + d.columns

    def _place_cells(self, cells, page_cells, columns, rows, place, detail=False):
        """A page's cells (GridCell) into the places: each on its first place (an envelope on each
        of its columns), the places it covers empty; place(row, column) the index of a place"""
        for gc in page_cells:
            for r in range(gc.row, min(rows, gc.row + gc.rows)):
                for k in range(gc.column, min(columns, gc.column + gc.span)):
                    cells[place(r, k)].covered = True
            if gc.kind == self.em.KIND_ENVELOPE:
                places = [(gc.column + i, z) for i, z in enumerate(gc.zctrls)]
            else:
                places = [(gc.column, gc.zctrl)]
            for column, z in places:
                if 0 <= gc.row < rows and 0 <= column < columns:
                    c = cells[place(gc.row, column)]
                    c.cell, c.zctrl, c.covered, c.detail = gc, z, False, detail
                    c.name = self.gd.cell_name(z) if gc.kind == self.em.KIND_ENVELOPE else gc.name

    def _grid_fill(self):
        """The places of the host page shown: a cell on its first place (an envelope on each of
        its columns), the places it covers empty; a Mini section's context buttons after its
        rows. A detail page shown over the page (an Anton source's): the places of its panel
        hold the detail page's cells, the others are dimmed (the page under it)"""
        gm = self.gm
        hp = self._host_page() if gm is not None else None
        self._filled_detail = gm.detail if gm is not None else None
        base = self.slot_color(gm.slot) if hp is not None else EMPTY_COLOR
        if hp is not None and hp.mini:
            self.g_cells = self._mini_fill(hp)
        else:
            page = gm.current_page if hp is not None else None
            columns, grid_rows = (hp.columns, hp.rows) if hp is not None else (GRID_COLUMNS, GRID_ROWS)
            cells = [HostGridCell(i, self.gd, columns) for i in range(GRID_CELLS)]
            row_sets = self._row_sets(hp) if hp is not None else []
            for c in cells:
                if c.row < grid_rows:
                    c.set = row_sets[c.row] if c.row < len(row_sets) else -1
                    if page is not None:
                        c.page, c.mrow, c.pos = gm.page, c.row, c.id
            place = lambda r, k: r * columns + k     # noqa: E731
            self._place_cells(cells, page.cells if page is not None else (), columns, grid_rows, place)
            d = self._detail()
            if d is not None:
                for c in cells[:columns * grid_rows]:
                    if self.in_panel(d, c.row, c.column):
                        c.clear()
                        c.detail = True
                        c.set = c.row
                    else:
                        c.dimmed = True
                self._place_cells(cells, d.page.cells, columns, grid_rows, place, detail=True)
            self.g_cells = cells
        for c in self.g_cells:
            # as the screen's Grid (GridPages.qml accent(cell.colorIndex)): a cell's colour is its
            # section's in the theme's grid colours (gd.section_color, the same table the Qt UI
            # passes with set_section_colors); the slot's colour where there's no cell
            index = getattr(getattr(c, "cell", None), "color_index", None)
            c.base = self.gd.section_color(index) if index is not None and hp is not None else base

    def _mini_fill(self, hp):
        """A Mini section's places: row r the Mini page hp.pages[r] (its upper row of pots in
        columns 0-3, its lower row in 4-7), its context buttons at 8 * rows + r * 4 + k. A detail
        page shown over the active page (a Mini page itself: 4 x 2 and its buttons): its row's
        places in the panel and its buttons the detail page's, the other places dimmed"""
        gm = self.gm
        pages = gm.pages_of(hp.slot)
        cells = [HostGridCell(i, self.gd, MINI_COLUMNS) for i in range(GRID_CELLS)]
        nrows = len(hp.pages)
        half = MINI_COLUMNS // 2
        d = self._detail()
        for r, p in enumerate(hp.pages):
            page = pages[p]
            base = r * MINI_COLUMNS
            for k in range(MINI_COLUMNS):
                c = cells[base + k]
                c.set, c.page, c.mrow, c.pos = r, p, k // half, k
            place = lambda mr, k, base=base: base + mr * half + k     # noqa: E731
            self._place_cells(cells, page.cells, half, 2, place)
            shows = d is not None and p == gm.page
            if d is not None:
                for k in range(MINI_COLUMNS):
                    c = cells[base + k]
                    if shows and self.in_panel(d, k // half, k % half):
                        c.clear()
                        c.detail = True
                    else:
                        c.dimmed = True
                if shows:
                    self._place_cells(cells, d.page.cells, half, 2, place, detail=True)
            buttons = d.page.buttons if shows and d.page.buttons else page.buttons
            for k in range(MINI_BUTTONS):
                c = cells[MINI_COLUMNS * nrows + r * MINI_BUTTONS + k]
                c.set, c.page = r, p
                c.detail = shows and buttons is d.page.buttons
                c.dimmed = d is not None and not c.detail
                b = buttons[k] if buttons is not None and k < len(buttons) else None
                if b is not None:
                    c.button, c.zctrl, c.name = b, b.zctrl, b.name
        return cells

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
        """A page shown as one row of 8 (its 4 x 2 places): a Mini page"""
        return getattr(page, "mini", False)

    def slot_color(self, slot):
        """A slot's colour as chain_pages' sections: the chain controllers' own, the processors
        counted from 0"""
        slots = self.gm.slots
        if slots[slot].kind == self.em.SLOT_CHAIN:
            return self.gd.section_color(-1)
        return self.gd.section_color(sum(1 for s in slots[:slot] if s.kind != self.em.SLOT_CHAIN))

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
        """A host page's name: its slot's and its page's (a Mini section's: its pages' joined)"""
        pages = self.gm.pages_of(hp.slot)
        name = "/".join(pages[p].name for p in hp.pages if pages[p].name)
        slot = self.gm.slots[hp.slot].name
        return f"{slot} {name}" if name and name != slot else slot

    def _grid_collect(self, put):
        gm = self.gm
        pages = self.g_pages
        hp = self._host_page()
        put(M.HOST_PAGE_COLUMNS, hp.columns if hp is not None else GRID_COLUMNS)
        put(M.HOST_PAGE_ROWS, hp.rows if hp is not None else GRID_ROWS)
        put(M.HOST_PAGE_COUNT, len(pages))
        if not pages or hp is None:
            put(M.HOST_PAGE_SELECTED, -1)
            put(M.HOST_SECTION_COUNT, 0)
            put(M.HOST_SET_COUNT, 0)
            put(M.HOST_SET_SELECTED, -1)
            put(M.HOST_SECTION_SELECTED, -1)
            for cell in self.g_cells:
                self.put_grid_cell(put, cell, EMPTY_COLOR)
            put(M.HOST_PAGE_ROW, 0)
            put(M.HOST_CELL_SELECTED, -1)
            return
        slots = gm.slots
        for i, p in enumerate(pages):
            put(M.HOST_PAGE_NAME | i << 16, self.host_page_name(p))
        put(M.HOST_PAGE_SELECTED, self._host_index())
        put(M.HOST_SECTION_COUNT, len(slots))
        colors = [self.slot_color(s) for s in range(len(slots))]
        for s, slot in enumerate(slots):
            put(M.HOST_SECTION_NAME | s << 16, slot.name)
            put(M.HOST_SECTION_COLOR | s << 16, colors[s])
        color = colors[gm.slot]
        d = self._detail()
        if hp.mini:
            # a set a Mini page (the active one's name the detail page's while one shows)
            spages = gm.pages_of(hp.slot)
            names = [spages[p].name for p in hp.pages]
            active = hp.pages.index(gm.page)
            first = active * MINI_COLUMNS
            if d is not None:
                names[active] = d.name
            row = active
        else:
            # a set a row, on a page of screens the paging window (_row_sets)
            page = gm.current_page
            row_sets = self._row_sets(hp)
            names = [" / ".join(self.set_name(d.page if d is not None and d.row <= r < d.row + d.rows else page, r)
                                for r, rs in enumerate(row_sets) if rs == s) for s in range(max(row_sets) + 1)]
            active = row_sets[gm.row] if 0 <= gm.row < len(row_sets) else 0
            row = gm.row
            first = gm.row * hp.columns
        put(M.HOST_SET_COUNT, len(names))
        for r, name in enumerate(names):
            put(M.HOST_SET_NAME | r << 16, name)
            put(M.HOST_SET_SECTION | r << 16, gm.slot)
            put(M.HOST_SET_COLOR | r << 16, color)
        put(M.HOST_SET_SELECTED, active)
        put(M.HOST_SECTION_SELECTED, gm.slot)
        for cell in self.g_cells:
            self.put_grid_cell(put, cell, color)
        self.watcher.changed(self.g_cells)
        put(M.HOST_PAGE_ROW, row)
        # The selected cell: the model's, else the active row's first
        selected = None
        if gm.selected is not None and gm.selected >= 0:
            selected = self._grid_cell(first + gm.selected if hp.mini else gm.selected)
        if selected is None or selected.cell is None or not first <= selected.id < first + hp.columns:
            selected = next((c for c in self.g_cells[first:first + hp.columns] if c.cell is not None), None)
        put(M.HOST_CELL_SELECTED, selected.id if selected is not None else -1)

    def put_grid_cell(self, put, cell, color):
        kind_key, name, color_key, value, text, steps, on, enabled, set_key = self._keys[cell.id]
        if cell.cell is None and cell.button is None:
            put(kind_key, 0)
            put(name, "")
            put(enabled, False)
            put(set_key, cell.set)
            put(color_key, EMPTY_COLOR)
            return
        kind = cell.kind
        put(kind_key, KINDS.get(kind, 1))
        put(name, cell.name)
        self.put_value(put, cell, kind)
        put(steps, cell_steps(self.gd, cell.zctrl, kind))
        put(enabled, cell.enabled)
        put(set_key, cell.set)

    def _grid_go(self, slot, page, row, cell=None):
        """A navigation command in Grid mode: the row of a slot's page. With the Grid layout on
        the screen a request to it (its report moves the surface); else the own row, and the
        screen shows the row's zynthian page (a press: its cell, _grid_select_cell)"""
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
        """A press in Grid mode: a Mini page's context button (_button_press); a push to a
        control's switch callback (a Mini page's pot), both edges; a momentary controller held
        while pressed; else on press its row becomes the active one, then by its kind (as the
        other layouts); a page without controllers (a processor without pages) as the screen's
        tap on its header"""
        gm = self.gm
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
        if c.page >= 0 and c.mrow < 0:
            return      # an empty context button slot
        other_row = c.page >= 0 and (c.page, c.mrow) != (gm.page, gm.row)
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
            if page is not None and self._row_page(page):
                # an empty place of a 4 x 2 page: its page the active set
                if c.page != gm.page:
                    self._grid_go(gm.slot, c.page, self._mini_row(gm.slot, c.page))
            elif page is not None and page.empty and page.kind == self.em.PAGE_CONTROLS:
                index = self._chain_page_of(gm.slot, 0)
                selection = self.gd.shared_selection
                if index >= 0 and hasattr(selection, "request_open"):
                    self._front()
                    selection.request_open(self.chain_id, index)
            return
        if other_row:
            self._grid_go(gm.slot, c.page, c.mrow, cell=c)
        else:
            self._front()
            self._grid_select_cell(c)
        if not c.is_widget:
            self._math.press(c.id)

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
            self._math.press(c.id)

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
        """A Mini page's context button: on the press its page the active set (another row), then
        as the Grid layout's button (GridModel.press_button: its switch callback both edges, a
        momentary pad held, a toggle switches, a list steps)"""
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

# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# The Grid pages placed on a control surface's pads and encoders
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

"""The Grid layout's pages (zyngui.zynthian_grid_model) placed on a control surface: which pad
each cell is on, which cell each encoder turns. UI independent, no zynthian objects: shapes and
coordinates only. DrivenByMoss's host pages (zyngine/ctrldev/dbm_zynthian/host_page.py) report
the result (HostCellPad, HostSetSlot); the core only draws it. docs/qt-grid-layout.md
"DrivenByMoss host pages".

- **The surface** (Surface): ``pads_x`` x ``pads_y`` pads (0 x 0: none, the JAM's strips) and
  ``encoders`` (the strips / knobs of a control set): the JAM's full surface 8 x 8 / 8, its strips
  0 x 0 / 8, the Maschine Mk2 4 x 4 / 8.
- **A control set** (SetShape): the places the encoders turn together, a block of the surface:
  a row of a screen page (``screen_set``: 4 places; while 8 are paged two rows, the paging
  window: packed on a surface 8 pads wide one pad row of 8, the first screen's 4 then the
  second's, so each strip is under its pad), a row of an Anton mk2 page (``native_set``: 6), an Anton Mini page (``mini_set``: its
  4 x 2 pots, on a surface 8 pads wide one row of 8, else 4 x 2 with its 4 context buttons
  below). Each place stands for a place of the model page (``model``: (row, column)).
- **The frame** (frame): a surface 8 x 8 or larger has a **page row** (the top row: the section's
  host pages) and a **section row** (the bottom row: the sections; on a Mini page pads 1-4 the
  active Mini page's context buttons, the sections after them); the rows between hold the sets.
  Smaller surfaces (the Mk2's 4 x 4) give all pads to the sets (their buttons page and step).
- **The modes** (zynthian_ctrl_paging.placement):

  - **mirror**: a host page is a page of the screen's Grid; its sets at their places of the page
    (a page wider than half the area centred: an mk2 page's 6 columns on the JAM's pads 2-7). A
    page taller than the area shows the rows from the active set's (as many as fit);
  - **pack**: a host page holds as many sets of the slot as fit, its pages one after the other
    (the screen's pages not shown included): the sets flow left to right in shelves. The JAM: a
    pad row two screens (paging 8: a window of two screens one row of 8; paging 4 and the chain
    controllers: two sets of 4 side by side), 12 screens a host page, each strip under its pad;
    the Mk2: a window 4 x 2 (encoders 1-4 its upper row, 5-8 the lower), two a host page;
  - **Mini pages** keep their own design in both: on 8 columns one row of 8 per Mini page, up to
    the area's rows a host page, the active one's context buttons in the section row; on fewer
    columns one Mini page a host page, 4 x 2 with its buttons below.

- **Encoders** (Placement.slots): the places of the active set by encoder. A set on one pad row
  of a surface with an encoder per pad column: the encoder under the pad (the JAM's strips under
  the pads); else in reading order (two rows of 4: encoders 1-4 the upper row, 5-8 the lower), a
  single row wider than half the encoders centred (an mk2 page's row of 6 on encoders 2-7).
"""

from collections import namedtuple

from zyngine import zynthian_ctrl_paging as paging

MIRROR, PACK = paging.MIRROR, paging.PACK

Surface = namedtuple("Surface", "pads_x pads_y encoders")
NO_SURFACE = Surface(0, 0, 8)       # before the core announces one: encoders only

SCREEN_COLUMNS = 4      # a screen page's row: a zynthian screen of 4 controllers
NATIVE_COLUMNS = 6      # an Anton mk2 page's row
MINI_POTS = 8           # an Anton Mini page's 4 x 2 pots
MINI_COLUMNS = 4
MINI_BUTTONS = 4        # its context buttons
MINI_ROWS = 6           # Mini pages a host page holds without pads (the JAM's strips)
NAV_MIN = 8             # a surface this wide and tall has a page row and a section row


class SetShape:
    """A control set's block: ``places`` [(x, y)] in the block (reading order), ``model`` the
    model page's place each stands for [(row, column)], ``page`` the model page (any key),
    ``origin`` the block's place on the model page (mirror), ``buttons`` the context buttons of a
    Mini page (``button_row``: their row in the block, None: the frame's section row)"""

    def __init__(self, page, places, model, origin=(0, 0), buttons=0, button_row=None, mini=False):
        self.page = page
        self.places = list(places)
        self.model = list(model)
        self.origin = origin
        self.buttons = buttons
        self.button_row = button_row
        self.mini = mini
        self.width = max((x for x, _ in self.places), default=-1) + 1
        self.height = max((y for _, y in self.places), default=-1) + 1
        if button_row is not None and buttons:
            self.width = max(self.width, buttons)
            self.height = max(self.height, button_row + 1)

    def __repr__(self):
        return f"SetShape({self.page}, {self.width}x{self.height} at {self.origin}{' mini' if self.mini else ''})"


def screen_set(page, rows, columns=SCREEN_COLUMNS, surface=None, mode=MIRROR):
    """A screen page's set: its rows (the paging window: one, or two while 8 are paged), each of
    ``columns`` places; packed on a surface with pads wide enough for all its rows (the JAM's 8)
    one pad row, the rows side by side (the strips under their pads)"""
    rows = list(rows)
    if mode == PACK and surface is not None and surface.pads_y > 0 and 0 < len(rows) * columns <= surface.pads_x:
        places = [(i * columns + c, 0) for i, _r in enumerate(rows) for c in range(columns)]
    else:
        places = [(c, i) for i, _r in enumerate(rows) for c in range(columns)]
    model = [(r, c) for r in rows for c in range(columns)]
    return SetShape(page, places, model, origin=(0, rows[0] if rows else 0))


def native_set(page, row, columns=NATIVE_COLUMNS):
    """An Anton mk2 page's set: one row of ``columns`` places"""
    return SetShape(page, [(c, 0) for c in range(columns)], [(row, c) for c in range(columns)], origin=(0, row))


def mini_wide(surface):
    """A Mini page is one row of 8 on this surface (8 pads wide, or no pads)"""
    return surface.pads_x >= MINI_POTS or surface.pads_x <= 0


def mini_set(page, surface):
    """An Anton Mini page's set: its pots 1-8 (model rows 0-1, columns 0-3) as one row of 8 (pots
    1-4 then 5-8) on a surface 8 wide, else 4 x 2 with the 4 context buttons below"""
    model = [(k // MINI_COLUMNS, k % MINI_COLUMNS) for k in range(MINI_POTS)]
    if mini_wide(surface):
        return SetShape(page, [(k, 0) for k in range(MINI_POTS)], model, buttons=MINI_BUTTONS, mini=True)
    places = [(c, r) for r, c in model]
    return SetShape(page, places, model, buttons=MINI_BUTTONS, button_row=2, mini=True)


Frame = namedtuple("Frame", "x y width height page_row section_row button_row")
"""The area of the sets (x, y, width, height) and the navigation: page_row, section_row and
button_row: lists of pads ([(x, y)]) for the host pages, the sections and a Mini page's context
buttons"""


def frame(surface, mini=False):
    """The sets' area and the navigation rows of a surface (a Mini host page: the context buttons
    in the section row's first 4 pads)"""
    px, py = surface.pads_x, surface.pads_y
    if px <= 0 or py <= 0:
        return Frame(0, 0, 0, 0, [], [], [])
    if px >= NAV_MIN and py >= NAV_MIN:
        bottom = [(x, py - 1) for x in range(px)]
        buttons = bottom[:MINI_BUTTONS] if mini and mini_wide(surface) else []
        return Frame(0, 1, px, py - 2, [(x, 0) for x in range(px)], bottom[len(buttons):], buttons)
    return Frame(0, 0, px, py, [], [], [])


def host_pages(sets, surface, mode):
    """The host pages of a run of sets (one slot's, one kind): lists of set indices. Mirror: a
    page of the model a host page; pack: as many as fit the area (in order); Mini pages their own
    rule (one a host page on a narrow surface, else the area's rows of them)"""
    if not sets:
        return []
    if sets[0].mini:
        if not mini_wide(surface):
            per = 1
        elif surface.pads_x > 0:
            per = max(1, frame(surface, True).height)
        else:
            per = MINI_ROWS
        return [list(range(i, min(i + per, len(sets)))) for i in range(0, len(sets), per)]
    if mode != PACK or surface.pads_x <= 0 or surface.pads_y <= 0:
        out = []
        for i, s in enumerate(sets):
            if out and sets[out[-1][-1]].page == s.page:
                out[-1].append(i)
            else:
                out.append([i])
        return out
    f = frame(surface)
    out = []
    current = []
    for i, s in enumerate(sets):
        if current and _flow([sets[j] for j in current] + [s], f.width, f.height) is None:
            out.append(current)
            current = []
        current.append(i)
    if current:
        out.append(current)
    return out


def _flow(sets, width, height):
    """The block origins of sets flowed in shelves (left to right, then the next shelf), a
    shelf's only block wider than half the area centred; None if they don't fit (a single set
    always fits: at 0, 0, clipped)"""
    origins = []
    shelves = []            # [first index, height]
    x = y = shelf = 0
    for i, s in enumerate(sets):
        if x and x + s.width > width:
            y += shelf
            x = shelf = 0
        if x == 0:
            shelves.append(i)
        origins.append([x, y])
        x += s.width
        shelf = max(shelf, s.height)
        if i and (y + s.height > height or s.width > width):
            return None
    for n, first in enumerate(shelves):
        last = shelves[n + 1] if n + 1 < len(shelves) else len(sets)
        if last - first == 1 and width // 2 < sets[first].width < width:
            origins[first][0] = (width - sets[first].width) // 2
    return [tuple(o) for o in origins]


Placement = namedtuple("Placement", "pads buttons slots frame")
"""pads[s][i]: the pad (x, y) of set s's place i, None; buttons[s][k]: the pad of set s's context
button k, None; slots[s][e]: the place index on encoder e while set s is active, None; frame"""


def place(sets, surface, mode, active=0):
    """The sets of a host page on the surface's pads and encoders (``active``: the active set's
    index: a page taller than the area shows the rows from it, a Mini page's buttons are its)"""
    mini = bool(sets) and sets[0].mini
    f = frame(surface, mini)
    origins = _origins(sets, f, mode, active, mini)
    pads = []
    buttons = []
    for s, shape in enumerate(sets):
        ox, oy = origins[s] if origins is not None else (None, None)

        def pad(x, y):
            if ox is None:
                return None
            px, py = ox + x, oy + y
            return (f.x + px, f.y + py) if 0 <= px < f.width and 0 <= py < f.height else None
        pads.append([pad(x, y) for x, y in shape.places])
        if shape.buttons and shape.button_row is not None:
            buttons.append([pad(k, shape.button_row) for k in range(shape.buttons)])
        elif shape.buttons and s == active and f.button_row:
            buttons.append([f.button_row[k] if k < len(f.button_row) else None for k in range(shape.buttons)])
        else:
            buttons.append([None] * shape.buttons)
    slots = [_slots(shape, pads[s], surface) for s, shape in enumerate(sets)]
    return Placement(pads, buttons, slots, f)


def _origins(sets, f, mode, active, mini):
    """Each set's block origin in the area (None: no pads)"""
    if f.width <= 0 or f.height <= 0 or not sets:
        return None
    if mini or mode == PACK:
        return _flow(sets, f.width, f.height) or [(0, 0)] * len(sets)
    # mirror: the model page's places, centred when wider than half the area; the rows from the
    # active set's when the page is taller than the area
    width = max(s.origin[0] + s.width for s in sets)
    height = max(s.origin[1] + s.height for s in sets)
    x = (f.width - width) // 2 if f.width // 2 < width < f.width else 0
    top = 0
    if height > f.height and 0 <= active < len(sets):
        top = max(0, min(sets[active].origin[1], height - f.height))
    return [(x + s.origin[0], s.origin[1] - top) for s in sets]


def _slots(shape, pads, surface):
    """The place on each encoder while the set is active"""
    encoders = surface.encoders
    slots = [None] * encoders
    placed = [p for p in pads if p is not None]
    if placed and surface.pads_x == encoders and len({y for _, y in placed}) == 1 and len(placed) == len(pads):
        for i, (x, _y) in enumerate(pads):
            if 0 <= x < encoders:
                slots[x] = i
        return slots
    shift = (encoders - shape.width) // 2 if shape.height == 1 and encoders // 2 < shape.width < encoders else 0
    for i, (x, y) in enumerate(shape.places):
        e = y * shape.width + x + shift
        if 0 <= e < encoders:
            slots[e] = i
    return slots


def nav_window(count, active, size):
    """The indices a navigation row of ``size`` pads shows: the window of ``size`` holding the
    active one"""
    if size <= 0 or count <= 0:
        return []
    first = (max(0, active) // size) * size
    return list(range(first, min(first + size, count)))

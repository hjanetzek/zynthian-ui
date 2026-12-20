"""Chain control's "Grid" layout (ZYNTHIAN_QT_CONTROL_LAYOUT grid, modelled on the Electra One's
screen): the page model (zyngui.zynthian_grid_model) for QML. docs/qt-grid-layout.md

The shape goes by the processor: zynthian's controller screens one a row of 4 x 4 pages (no
packing), an Anton source's pages in its preset's layout (an mk2 layout 6 x 6, a Mini layout
4 x 2; ZYNTHIAN_QT_GRID_ANTON: which one a project with both loads). While a control surface pages
8 controllers (zynthian_ctrl_paging) the active set is two rows: the window's two screens.

GridPagesModel is the model as QML sees it: the group bar (chains), the slot tiles (the chain
controllers, the processors, the mixer strip), the page tabs of the current slot, the grid's
cells (GridPagesCellProxy, a controller slot like the four of the controller column, so the grid
layouts' themed ControlCell draws them) and the active row with the encoders' window.

The selection is chain control's: a tap on a group activates its chain, a tap on a slot, page or
row selects the zynthian controller screen of its first controller (ChainControl.setPage), and
chain control's page changes move the model there (GridModel.follow). Chain control's four
controller slots (ChainControl.controllers: the encoders, MIDI learn by knob push, the options)
hold the active row's window: zynthian's 4 encoders turn columns 0-3 of a row of 6, then 4-5
(ARROW_UP / ARROW_DOWN walk the windows, rows, pages and slots); ZYNPOT 4 and 5 turn columns 4
and 5 directly (an encoder row of 6).
"""

import importlib
import logging
import math
import time

from PySide6.QtCore import QByteArray, QObject, QTimer, Property, Signal, Slot

from zyngui import zynthian_control_grid_data as gd
from zyngui import zynthian_gui_config
from zyngui import zynthian_grid_model as em
from zynqt.screens.control import ControllerProxy

# The layouts: name -> (columns, rows) of the model's grid: an Anton mk2 preset's 6 x 6 (zynthian's
# screens on 4 x 4 pages, a Mini preset's on 4 x 2 ones: GridPage.grid)
LAYOUTS = {
    "grid": (6, 6),
}
# (an Electra One Mini preset's pages keep their own 4 x 2 grid and context buttons in either
# layout: GridPage.grid / .buttons, docs/qt-grid-layout.md "Mini presets")
KIT_ENCODERS = 4                # a V4 / V5 kit's encoders: chain control's controller slots


def encoders():
    """How many columns of the active row the encoders drive: a V4 / V5 kit's 4 (windows of 4
    columns), else None: the whole row (touch, desktop; no window stepping)"""
    return KIT_ENCODERS if zynthian_gui_config.check_kit_version(["V4", "V5"]) else None

MAX_CELLS = max(c * r for c, r in LAYOUTS.values())
POT_TOUCH_MS = 600              # an encoder on a widget is "touched" until this long after its last turn
# ANTON_TOUCH_* / ANTON_POT_* (electra-one include/anton.h)
TOUCH_DOWN, TOUCH_MOVE, TOUCH_UP, TOUCH_LONG, TOUCH_CLICK, TOUCH_DOUBLECLICK = 1, 2, 3, 4, 5, 6
POT_TOUCH_DOWN, POT_CHANGE, POT_TOUCH_UP = 1, 2, 3
# A widget cell's touch points (WidgetGestures; docs/qt-grid-layout.md "Widget cells"), in
# logical px (Qt's device-independent pixels: the device pixel ratio is applied)
TAP_SLOP_PX = 8                 # a press moving less than this before its release is a tap
TAP_MS = 500                    # ... released within this
LONG_MS = 500                   # held this long (moved less than TAP_SLOP_PX): ANTON_TOUCH_LONG (API 15)
DOUBLE_TAP_MS = 400             # a second tap this soon after the first, ...
DOUBLE_TAP_PX = 24              # ... this near it: DoubleClick
DRAG_PX_PER_TURN = 150          # a drag this long turns a widget's knob one encoder turn:
DRAG_STEPS_PER_TURN = 72        # 24 detents x 3 knob steps (1/64 turn each)
DRAG_STEPS_PER_PX = DRAG_STEPS_PER_TURN / DRAG_PX_PER_TURN


class _Point:
    __slots__ = ("x", "y", "t", "dragging", "moved", "pot", "pos", "rest", "lx", "ly", "long", "timer")

    def __init__(self, x, y, t):
        self.x, self.y, self.t = x, y, t
        self.dragging = False   # past TAP_SLOP_PX
        self.moved = False      # it moved since its press (a resting finger hasn't)
        self.pot = None         # (cell, potId) it turns (a drag on a widget with knob callbacks)
        self.pos = -1           # the place it was pressed at
        self.rest = 0.0         # px not yet turned into steps
        self.lx = self.ly = 0.0     # where it is, in the widget's logical coordinates
        self.long = False       # ANTON_TOUCH_LONG sent (no Click after it)
        self.timer = None       # the long press's timer (stop())


class WidgetGestures:
    """The touch points of a widget cell, each on its own (ids 0-9): Down, Move and Up go to the
    widget's touch callback as they come (anton_touch_control); a press released within TAP_MS that
    moved less than TAP_SLOP_PX is a tap: Click, or DoubleClick for a second tap within
    DOUBLE_TAP_MS and DOUBLE_TAP_PX. Past TAP_SLOP_PX it's a drag (no Click): on a widget whose
    script has knob callbacks (hasPotCallback) a virtual knob, the knob of the place it was
    pressed at (GridModel.pot_at): ANTON_POT_TOUCH_DOWN, ANTON_POT_TURN steps (DRAG_STEPS_PER_PX;
    up = more, and right = more on a cell wider than tall: the larger of the two movements), then
    ANTON_POT_TOUCH_UP. Fine (ANTON_POT_TURN_FINE) while another finger rests on the cell (pressed, not
    moved past TAP_SLOP_PX). A long press (API 15) on a widget whose script has a touch callback
    (hasTouchCallback): held LONG_MS without moving past TAP_SLOP_PX, ANTON_TOUCH_LONG once while
    the finger is down (Down, Move..., Long, Move..., Up), and no Click after it.
    schedule(ms, fn): a timer calling fn after ms, its handle has stop() (the proxy's QTimer)."""

    def __init__(self, proxy, clock=None, schedule=None):
        self.proxy = proxy      # GridPagesCellProxy
        self.clock = clock or (lambda: time.monotonic() * 1000.0)
        self.schedule = schedule
        self.points = {}        # touch id -> _Point
        self.last_tap = (-1e9, 0.0, 0.0)    # (t, x, y)

    def point(self, event, tid, x, y, lx, ly, w, h):
        """A touch point (TOUCH_DOWN / MOVE / UP, or UP with cancel = TOUCH_UP + 100) at x, y px
        of the cell (w x h px), lx, ly in the widget's logical coordinates"""
        proxy = self.proxy
        cancel = event == TOUCH_UP + 100
        if cancel:
            event = TOUCH_UP
        now = self.clock()
        p = self.points.get(tid)
        if event == TOUCH_DOWN:
            if p is not None:
                self._end(tid, p)
            p = self.points[tid] = _Point(x, y, now)
            p.lx, p.ly = lx, ly
            p.pos = proxy.place_at(x / w if w > 0 else 0, y / h if h > 0 else 0)
            proxy.widgetTouched(TOUCH_DOWN, lx, ly, tid)
            proxy.push(p.pos, True, tid)
            if self.schedule is not None and proxy.widget_long():
                p.timer = self.schedule(LONG_MS, lambda: self.long_press(tid, p))
            return
        if p is None:
            return
        p.lx, p.ly = lx, ly
        proxy.widgetTouched(event, lx, ly, tid)
        if event == TOUCH_MOVE:
            if not p.dragging:
                if math.hypot(x - p.x, y - p.y) < TAP_SLOP_PX:
                    return
                p.dragging = p.moved = True
                self._stop_long(p)
                p.pot = proxy.knob_down(p.pos)
                p.x, p.y = x, y         # turning from here: no jump at the threshold
                return
            if p.pot is None:
                return
            up, right = p.y - y, x - p.x
            p.x, p.y = x, y
            d = right if w > h and abs(right) > abs(up) else up
            p.rest += d * DRAG_STEPS_PER_PX
            steps = math.trunc(round(p.rest, 6))
            if steps:
                p.rest -= steps
                fine = any(o is not p and not o.dragging for o in self.points.values())
                proxy.knob_turn(p.pos, p.pot, steps, fine)
            return
        if event != TOUCH_UP:
            return
        self._end(tid, p)
        if cancel or p.dragging or p.long or now - p.t > TAP_MS:
            return
        t0, x0, y0 = self.last_tap
        second = now - t0 < DOUBLE_TAP_MS and math.hypot(x - x0, y - y0) < DOUBLE_TAP_PX
        proxy.widgetTouched(TOUCH_DOUBLECLICK if second else TOUCH_CLICK, lx, ly, tid)
        self.last_tap = (-1e9, 0.0, 0.0) if second else (now, x, y)

    def long_press(self, tid, p=None):
        """The long press's time came for touch tid (its timer): ANTON_TOUCH_LONG while that touch
        is still down, not dragged, and its widget's script has a touch callback. True: sent"""
        q = self.points.get(tid)
        if q is None or (p is not None and q is not p) or q.dragging or q.long or not self.proxy.widget_long():
            return False
        q.timer = None
        q.long = True
        self.proxy.widgetTouched(TOUCH_LONG, q.lx, q.ly, tid)
        return True

    @staticmethod
    def _stop_long(p):
        if p.timer is not None:
            try:
                p.timer.stop()
            except Exception:
                pass
            p.timer = None

    def _end(self, tid, p):
        self._stop_long(p)
        self.points.pop(tid, None)
        self.proxy.push(p.pos, False, tid)
        if p.pot is not None:
            self.proxy.knob_up(p.pot)
            p.pot = None

    def reset(self):
        """The cell changed (another widget): the knobs held let go"""
        for tid, p in list(self.points.items()):
            self._end(tid, p)


def _electra_engine_module():
    """zyngine.zynthian_engine_anton, the module (zyngine's star import shadows its name)"""
    try:
        return importlib.import_module("zyngine.zynthian_engine_anton")
    except Exception as e:
        logging.debug(f"no Electra engine module: {e}")
        return None


class _FrameRelay(QObject):
    """Widget frames from the Anton runtime's poller thread to the UI thread (a queued signal)"""
    frame = Signal(object, int)

    def __call__(self, engine, control):
        self.frame.emit(engine, control)


class _ViewRelay(QObject):
    """A source's view changes (its colours, its detail page: zynthian_engine_anton.view_listeners)
    from the runtime's worker thread to the UI thread"""
    view = Signal(object, str)

    def __call__(self, engine, what):
        self.view.emit(engine, what)


class _PageRelay(QObject):
    """A source's page switches (ANTON_VIEW_PAGE_SWITCHED) from the poller thread to the UI thread"""
    page = Signal(object, int)

    def __call__(self, engine, page):
        self.page.emit(engine, page)


class GridPagesCellProxy(ControllerProxy):
    """A place of the grid (row * columns + column): the cell starting there (its first
    controller; an envelope's stages in `fractions`), or none (`covered` by a wider cell to its
    left, or empty). Touch as the grid layouts' cells: a drag or the wheel turns it, a tap selects
    its row (and presses a toggle, trigger, list or file), a long press its options"""

    stateChanged = Signal()
    cellChanged = Signal()
    frameChanged = Signal()     # a widget cell's new frame

    def __init__(self, index, control, owner, detail=False):
        super().__init__(0, control)
        self.changed.connect(self.cellChanged)
        self.pos = index
        self.owner = owner      # GridPagesModel
        self.detail = detail    # a place of the detail page's panel (over the page's)
        self.cell = None        # the model's GridCell starting here, None
        self._frame = QByteArray()
        self._generation = 0
        self._long_timers = set()
        self.gestures = WidgetGestures(self, schedule=self._schedule)
        self._held = None       # the momentary controller this cell's touch holds (pressAt)
        self._pushed = {}       # touch id => push_target its touch pushes (a switch callback)

    @property
    def model(self):
        return self.owner.model

    def _schedule(self, ms, fn):
        """A single shot timer (WidgetGestures' long press), stop() ends it"""
        timer = QTimer(self, singleShot=True, interval=ms)

        def fire():
            self._long_timers.discard(timer)
            timer.deleteLater()
            fn()
        timer.timeout.connect(fire)
        self._long_timers.add(timer)
        timer.start()
        return timer

    def widget_long(self):
        """A long press on it is ANTON_TOUCH_LONG: a widget whose script has a touch callback"""
        c = self.cell
        return c is not None and c.is_widget and c.engine is not None and bool(c.widget.get("touch_callback"))

    def set_cell(self, cell):
        was = self.cell
        self.cell = cell
        if self._held is not None and (cell is None or self._held not in cell.zctrls):
            # the cell went (a preset change, another page) while held: let go
            self.release_held()
        if self._pushed and cell is not was:
            self.release_pushes()
        if cell is None or not cell.is_widget or was is None or not was.is_widget \
                or (was.engine, was.widget["control"]) != (cell.engine, cell.widget["control"]):
            self.gestures.reset()
            self.set_frame(b"", 0)
        zctrl = cell.zctrl if cell is not None else None
        self.stateChanged.emit()
        if zctrl is not self.zctrl:
            self.set_zctrl(zctrl)
        else:
            self.changed.emit()

    def _column(self, dx=0):
        """The column a touch at dx (0..1 of the cell's width) is in"""
        c = self.cell
        if c is None:
            return self.pos % self.model.columns
        return c.column + max(0, min(c.span - 1, int(dx * c.span)))

    @Property(bool, notify=stateChanged)
    def valid(self):
        return self.cell is not None

    @Property(bool, notify=stateChanged)
    def covered(self):
        """Part of a wider cell to its left (not drawn)"""
        m = self.model
        return self.cell is None and m.cell_at(self.pos, m.detail_cells if self.detail else m.page_cells) is not None

    @Property(int, notify=stateChanged)
    def span(self):
        return self.cell.span if self.cell is not None else 1

    @Property(int, notify=stateChanged)
    def rowSpan(self):
        return self.cell.rows if self.cell is not None else 1

    # A widget cell (kind "widget"): its frame for the AntonWidget item, touch and knobs

    @property
    def widget_key(self):
        c = self.cell
        return (c.engine, c.widget["control"]) if c is not None and c.is_widget and c.engine is not None else None

    def set_frame(self, data, generation):
        if generation == self._generation and len(data) == self._frame.size() and \
                (not data or bytes(self._frame.data()) == data):
            return
        self._frame = QByteArray(data)
        self._generation = generation
        self.frameChanged.emit()

    @Property(bool, notify=stateChanged)
    def isWidget(self):
        return self.cell is not None and self.cell.is_widget

    @Property(QByteArray, notify=frameChanged)
    def widgetFrame(self):
        return self._frame

    @Property(int, notify=frameChanged)
    def widgetGeneration(self):
        return self._generation

    @Slot(int, float, float, int)
    def widgetTouched(self, event, x, y, touch_id):
        """A touch point on the widget (its logical coordinates, as the AntonWidget item maps
        them): to the widget's touch callback (anton_touch_control, queued)"""
        key = self.widget_key
        if key is not None:
            key[0].widget_touch(key[1], event, x, y, touch_id)

    @Slot(int, int, float, float, float, float, float, float)
    def widgetPoint(self, event, touch_id, x, y, lx, ly, w, h):
        """A touch point on the widget cell (WidgetGestures): x, y px of the cell (w x h px), lx,
        ly in the widget's logical coordinates (as the AntonWidget item maps them)"""
        self.gestures.point(event, touch_id, x, y, lx, ly, w, h)

    @Property(bool, notify=stateChanged)
    def widgetKnob(self):
        """A drag on it turns a knob (its script has knob callbacks: page view hasPotCallback)"""
        c = self.cell
        return c is not None and c.is_widget and c.engine is not None and bool(c.widget.get("pot_callback"))

    def place_at(self, fx, fy):
        """The place (row * columns + column) at (fx, fy) of the cell (0..1), -1"""
        c = self.cell
        if c is None:
            return -1
        row = c.row + max(0, min(c.rows - 1, int(fy * c.rows)))
        column = c.column + max(0, min(c.span - 1, int(fx * c.span)))
        return row * self.model.columns + column

    def knob_down(self, pos):
        """A drag starting at a place: its widget knob touched (ANTON_POT_TOUCH_DOWN), (cell,
        potId); None: no knob there (or the script has no knob callbacks)"""
        if not self.widgetKnob:
            return None
        cell, pot = self.model.pot_at(pos)
        if cell is not self.cell or pot is None:
            return None
        self.owner.pot_hold(cell, pot, True)
        return cell, pot

    def push(self, pos, down, tid=0):
        """A touch down (down) / up on a place: a control with a switch callback there hears it as
        a knob push (GridModel.push_target; a widget's only when its script has no touch
        callback: then the touch is its own); its release goes where the push went"""
        if not down:
            target = self._pushed.pop(tid, None)
            if target is not None:
                self.model.push_send(target, False)
            return
        c = self.cell
        if c is None or tid in self._pushed or (c.is_widget and c.widget.get("touch_callback")):
            return
        target = self.model.push_target(pos)
        if target is not None and self.model.push_send(target, True):
            self._pushed[tid] = target

    def release_pushes(self):
        for tid in list(self._pushed):
            self.push(-1, False, tid)

    @Property(bool, notify=stateChanged)
    def switch(self):
        """Its script hears knob pushes (a press on the cell is one)"""
        return self.cell is not None and self.cell.switch

    def knob_turn(self, pos, held, steps, fine):
        cell, pot = held
        cell.engine.widget_pot(cell.widget["control"], pot, POT_CHANGE, 0, fine, steps=steps)
        if cell is self.cell and pos != self.model.selected:
            self.model.select(pos)

    def knob_up(self, held):
        self.owner.pot_hold(held[0], held[1], False)

    @Slot(float, float)
    def widgetPressed(self, fx, fy):
        """A widget touched first at (fx, fy) of the cell (0..1): the row under the finger becomes
        the active row, so the encoders turn its knobs there"""
        pos = self.place_at(fx, fy)
        if pos >= 0:
            self.model.select(pos)

    @Property(int, notify=stateChanged)
    def colorIndex(self):
        return self.cell.color_index if self.cell is not None else 0

    @Property(str, notify=stateChanged)
    def paletteColor(self):
        """An Electra source's control colour on its native pages ("RRGGBB"), "": the section's
        (Theme.paletteColor maps it)"""
        return (self.cell.color or "") if self.cell is not None else ""

    @Property(bool, notify=stateChanged)
    def selected(self):
        """In the active set: the active row's encoders drive it (a widget spanning rows as a
        whole); GridPages dims the others"""
        return self.model.cell_active(self.cell)

    @Property(bool, notify=stateChanged)
    def current(self):
        """It is the selected cell"""
        c = self.cell
        sel = self.model.cell_at(self.model.selected)
        return c is not None and c is sel

    @Property(str, notify=cellChanged)
    def kind(self):
        return self.cell.kind if self.cell is not None else "empty"

    @Property(str, notify=cellChanged)
    def envelope(self):
        return (self.cell.envelope or "") if self.cell is not None else ""

    @Property("QVariantList", notify=cellChanged)
    def fractions(self):
        return self.cell.fractions if self.cell is not None else []

    @Property("QVariantList", notify=cellChanged)
    def stageTexts(self):
        """An envelope's stages: their value texts"""
        return [gd.cell_value_text(z) for z in self.cell.zctrls] if self.cell is not None else []

    @Property(bool, notify=cellChanged)
    def enabled(self):
        return self.cell is not None and self.cell.enabled

    @Property(float, notify=cellChanged)
    def origin(self):
        return gd.cell_origin(self.zctrl)

    @Property(int, notify=cellChanged)
    def listIndex(self):
        return gd.cell_list_index(self.zctrl)[0]

    @Property(int, notify=cellChanged)
    def listCount(self):
        return gd.cell_list_index(self.zctrl)[1]

    @Property(str, notify=cellChanged)
    def gridName(self):
        return self.cell.name if self.cell is not None else ""

    @Property(str, notify=cellChanged)
    def valueText(self):
        if self.cell is not None and self.cell.kind in (em.KIND_ENVELOPE, em.KIND_WIDGET):
            return ""
        return gd.cell_value_text(self.zctrl)

    # Touch

    def _place(self, column):
        return self.cell.row * self.model.columns + column

    def _encoder(self, column):
        """The controller slot (encoder) of a column of the active row's window, -1"""
        cols = self.model.window_columns()
        return cols.index(column) if column in cols else -1

    def _select(self, column):
        """Select the cell's column (its row active, its window shown): chain control's
        controller slot of it, -1"""
        if self.cell is None:
            return -1
        self.model.select(self._place(column))
        return self._encoder(column)

    @Slot(bool, float)
    def pressAt(self, on, dx):
        """Touch down (on) / up at dx of the cell: a momentary controller there (a pad) is held
        down while touched (zctrl.press: its press and its release separately, not a trigger)"""
        if not on:
            self.release_held()
            self.push(-1, False)
            return
        if self.cell is None or self._held is not None:
            return
        c = self.control
        if c.midi_learning or c.note_learn or getattr(c, "mod_learning", False):
            return
        self.push(self._place(self._column(dx)), True)
        z = self.model.hold(self._place(self._column(dx)), True)
        if z is not None:
            self._held = z
            c.zctrl_changed(z)

    def release_held(self):
        z, self._held = self._held, None
        if z is not None:
            z.press(False)
            self.control.zctrl_changed(z)

    @Slot()
    def tapped(self):
        self.tappedAt(0.0)

    @Slot(float)
    def tappedAt(self, dx):
        """Select its row; then a press (toggle, trigger, list step, file selector), or while MIDI
        learning: learn it"""
        column = self._column(dx)
        i = self._select(column)
        if i < 0:
            return
        c = self.control
        if c.midi_learning or c.note_learn or getattr(c, "mod_learning", False):
            self._learn(i, column)
            return
        if self.model.momentary_at(self._place(column)) is not None:
            return      # (held while touched: pressAt)
        z = self.model.press(self._place(column))
        if z is not None:
            c.zctrl_changed(z)

    @Slot(int)
    def nudge(self, steps):
        self.nudgeAt(steps, 0.0)

    @Slot(int, float)
    def nudgeAt(self, steps, dx):
        """A drag or the wheel: zctrl.nudge, without moving the active row (as the grid's cells)"""
        if self.cell is None:
            return
        column = self._column(dx)
        z = self.model.turn(self._place(column), steps)
        if z is not None:
            self.control.zctrl_changed(z)

    @Slot()
    def options(self):
        self.optionsAt(0.0)

    @Slot(float)
    def optionsAt(self, dx):
        """A long press: the controller's detail view (its modulation, its MIDI learn and the
        options; docs/qt-grid-layout.md "Modulation"); not on a momentary pad (its press and
        release pass through as they happen: a script may time the hold, Step Seq's steps)"""
        column = self._column(dx)
        if self._held is not None or (self.cell is not None and self.model.momentary_at(self._place(column))):
            return      # a pad held for long: still held, no options
        if self._select(column) >= 0:
            z = self.model.zctrl_at(self._place(column))
            if z is not None:
                self.control.show_modulation(z)

    @Slot()
    def touched(self):
        self.touchedAt(0.0)

    @Slot(float)
    def touchedAt(self, dx):
        """A drag started: while MIDI learning, learn it (its row selected first)"""
        c = self.control
        if (c.midi_learning or getattr(c, "mod_learning", False)) and self.cell is not None:
            column = self._column(dx)
            i = self._select(column)
            if i >= 0:
                self._learn(i, column)

    def _learn(self, i, column):
        """While learning: chain control's controller slot i learns it (MIDI, modulation); a column
        beyond the slots (a 6-column window without a kit's encoders): modulation learn only, MIDI
        learn needs a slot (the 4-encoder mapping comes later)"""
        c = self.control
        if i < len(c.controllers):
            c.controllers[i].touched()
            return
        from zynqt.screens.control import _mod
        z = self.model.zctrl_at(self._place(column))
        if z is not None and _mod(c).learn.active:
            _mod(c).target(z)
        else:
            logging.debug(f"Grid: no controller slot for column {column} (MIDI learn needs one)")


class GridPagesModel(QObject):
    """The Grid layouts for QML; owned by ChainControl"""

    layoutChanged = Signal()    # groups, slots, pages, the page shown
    stateChanged = Signal()     # the active row, window, selected cell
    lanesChanged = Signal()     # the lanes page's lanes (and their bindings)
    lanesValuesChanged = Signal()   # their live values
    buttonsChanged = Signal()   # a Mini page's context buttons: their values, held

    def __init__(self, control):
        super().__init__(control)
        self.control = control
        self.name = "grid"
        columns, rows = LAYOUTS[self.name]
        self.model = em.GridModel(control.chain_manager, columns, rows, encoders(), pack=False)
        self.model.on_group = self._on_group
        self.model.on_screen = self._on_screen
        self.model.add_listener(self._event)
        self._cells = [GridPagesCellProxy(i, control, self) for i in range(MAX_CELLS)]
        # the places of a detail page's panel, over the page's (docs/qt-grid-layout.md "Detail pages")
        self._detail_cells = [GridPagesCellProxy(i, control, self, detail=True) for i in range(MAX_CELLS)]
        self._shown_page = None     # (engine, page id) the layout last showed (its colours read again)
        self._following = False
        self._watched = set()       # (engine, control) of the widgets in the runtime's visible set
        self._pot_touch = {}        # (engine, control, pot) => QTimer: an encoder touching a widget
        self._pot_holds = {}        # (engine, control, pot) => fingers dragging it (WidgetGestures)
        self._buttons_held = {}     # context button (0-3) => (its zctrl, push target) while held
        self._buttons_seen = None   # the buttons' values last shown
        self._active_rows = None    # the active set's rows last shown (the paging size may change)
        self._relay = _FrameRelay(self)
        self._relay.frame.connect(self._on_frame)
        module = _electra_engine_module()
        self._page_relay = _PageRelay(self)
        self._page_relay.page.connect(self.source_page_switched)
        self._view_relay = _ViewRelay(self)
        self._view_relay.view.connect(self.source_view_changed)
        if module is not None:
            module.frame_listeners.append(self._relay)
            module.page_listeners.append(self._page_relay)
            if hasattr(module, "view_listeners"):
                module.view_listeners.append(self._view_relay)

    # The owner (ChainControl)

    def set_layout(self, name):
        if name in LAYOUTS and name != self.name:
            self.name = name
            columns, rows = LAYOUTS[name]
            self.model.set_size(columns, rows, encoders(), pack=False)
            self._sync()
            self.layoutChanged.emit()

    def build(self, chain, processors, special):
        self.model.build(chain, processors, special)

    def follow_entry(self, data):
        """chain control shows a page list entry (data: ("proc", proc, screen), ("chain", None,
        (page, zctrls)), ("empty", proc, 0)): the model follows"""
        kind, proc, arg = data
        self._following = True
        try:
            if kind == "chain":
                self.model.follow(chain_page=arg[0])
            else:
                self.model.follow(proc, arg if kind == "proc" else 0)
        finally:
            self._following = False

    def encoder_zctrls(self):
        return self.model.encoder_zctrls()

    # A source's own page switches (docs/qt-grid-layout.md "Following the source's page")

    def source_page_switched(self, engine, page):
        """An Anton source's current page changed (its script, the preset's "< PAGE >" buttons; UI
        thread). The Grid layout shows its processor (the current slot): the model shows that page
        (follow_source_page, as a page selection: zynthian's screen and the shared selection
        follow). Another layout shows the processor: nothing. Else (another slot, another chain,
        another screen): the processor's current screen becomes the page's first (unless it is one
        of the page's already), so opening it later starts on the source's page."""
        proc = getattr(engine, "processor", None)
        if proc is None:
            return
        cc = self.control
        if cc.shown and cc._is_grid_pages():
            slot = self.model.current_slot
            if slot is not None and slot.processor is proc:
                self.model.follow_source_page(engine, page)
                return
        elif cc.shown and proc is (cc.special_processor or cc.ui.current_processor):
            return
        try:
            screens = engine.page_screens(page)
            if screens and proc.get_current_screen_index() not in screens:
                proc.set_current_screen_index(screens[0])
        except Exception as e:
            logging.debug(f"source page {page} of {proc}: {e}")

    # A source's live colours and its detail page (docs/qt-grid-layout.md "Detail pages", "Live
    # colours")

    def source_view_changed(self, engine, what):
        """A source's controls changed colour ("colors") or its detail page opened or closed
        ("detail"; UI thread): the cells take the colours in place, the model shows or hides the
        panel (the selection moves into it and back)"""
        # (a "detail" event may bring colours too: the page's pads mark the steps picked)
        if what == "detail":
            slot = self.model.current_slot
            if slot is not None and getattr(slot.processor, "engine", None) is engine:
                self.model.update_detail()
        if self.model.update_colors(engine):
            for p in self._cells + self._detail_cells:
                p.stateChanged.emit()
            self._buttons_seen = None
            self.buttonsChanged.emit()

    def _page_shown(self):
        """The page shown is a source's native page: its view is read again (its colours) once"""
        m = self.model
        slot, page = m.current_slot, m.current_page
        engine = getattr(slot.processor, "engine", None) if slot is not None and slot.processor else None
        key = (engine, page.page_id) if page is not None and page.native and engine is not None else None
        if key == self._shown_page:
            return
        self._shown_page = key
        if key is not None and self.control.shown and hasattr(engine, "page_shown"):
            try:
                engine.page_shown(page.page_id)
            except Exception as e:
                logging.debug(f"page shown {page.page_id} of {engine}: {e}")

    def close_detail(self):
        """A detail page shows: closed (the source's anton_detail_close; the panel goes when its
        ANTON_VIEW_OVERLAY comes back). False: none shows (back does what it does without one)"""
        d = self.model.detail
        if d is None or d.engine is None or not hasattr(d.engine, "detail_close"):
            return False
        try:
            return bool(d.engine.detail_close())
        except Exception as e:
            logging.warning(f"grid detail close: {e}")
            return False

    @Slot()
    def closeDetail(self):
        """A touch outside the detail page's panel"""
        self.close_detail()

    @Property(bool, notify=layoutChanged)
    def detailShown(self):
        return self.model.detail is not None

    @Property("QVariantMap", notify=layoutChanged)
    def detail(self):
        """The detail page's panel: name, row, column, columns, rows (its cells on the page's grid),
        {} without one"""
        d = self.model.detail
        if d is None:
            return {}
        return {"name": d.name, "row": d.row, "column": d.column, "columns": d.columns, "rows": d.rows}

    @Property("QVariantList", constant=True)
    def detailCellList(self):
        return self._detail_cells

    # Widget cells: the visible set, frames, knobs

    def sync_watch(self):
        """The runtime's visible set: the widgets of the page shown (while chain control shows the
        layout), anton_widget_watch 1 for the new ones, 0 for those gone"""
        shown = self.control.shown and self.control._is_grid_pages()
        want = set()
        if shown:
            for c in self.model.widget_cells():
                if c.engine is not None and hasattr(c.engine, "widget_watch"):
                    want.add((c.engine, c.widget["control"]))
        for engine, control in self._watched - want:
            engine.widget_watch(control, False)
        for engine, control in want - self._watched:
            engine.widget_watch(control, True)
        self._watched = want
        for p in self._cells + self._detail_cells:
            key = p.widget_key
            if key is not None:
                p.set_frame(*key[0].widget_frame(key[1]))

    def _on_frame(self, engine, control):
        """A widget's new frame (UI thread): the latest one into its cell"""
        if (engine, control) not in self._watched:
            return
        for p in self._cells + self._detail_cells:
            if p.widget_key == (engine, control):
                p.set_frame(*engine.widget_frame(control))

    def pot_turn(self, pos, delta, fine=False):
        """An encoder's detents on a place: a widget's knob there gets them (anton_pot_control, the
        encoder touched before and let go POT_TOUCH_MS after its last turn). False: no widget
        knob at pos"""
        cell, pot = self.model.pot_at(pos)
        if cell is None or cell.engine is None or not delta:
            return False
        self._pot_touch_on(cell, pot)
        cell.engine.widget_pot(cell.widget["control"], pot, POT_CHANGE, int(delta), fine)
        if pos != self.model.selected:
            self.model.select(pos)
        return True

    def encoder_turn(self, i, delta, fine=False):
        """Encoder i of the active row's window on a widget's knob (False: none there)"""
        return self.pot_turn(self.model.encoder_pos(i), delta, fine)

    def encoder_touch(self, i):
        """Encoder i touched (Z2): the widget's knob touched (False: none there)"""
        cell, pot = self.model.encoder_widget(i)
        if cell is None or cell.engine is None:
            return False
        self._pot_touch_on(cell, pot)
        return True

    def pot_hold(self, cell, pot, on):
        """A finger's drag on a widget's knob begins (on) or ends: the knob touched while any
        finger or encoder holds it (one ANTON_POT_TOUCH_DOWN, one ANTON_POT_TOUCH_UP)"""
        key = (cell.engine, cell.widget["control"], pot)
        n = self._pot_holds.get(key, 0)
        if on:
            self._pot_holds[key] = n + 1
            if n == 0 and key not in self._pot_touch:
                cell.engine.widget_pot(key[1], pot, POT_TOUCH_DOWN, 0)
        elif n > 0:
            if n > 1:
                self._pot_holds[key] = n - 1
                return
            del self._pot_holds[key]
            if key not in self._pot_touch:
                cell.engine.widget_pot(key[1], pot, POT_TOUCH_UP, 0)

    def _pot_touch_on(self, cell, pot):
        key = (cell.engine, cell.widget["control"], pot)
        timer = self._pot_touch.get(key)
        if timer is None:
            if key not in self._pot_holds:
                cell.engine.widget_pot(key[1], pot, POT_TOUCH_DOWN, 0)
            timer = QTimer(self, singleShot=True, interval=POT_TOUCH_MS)
            timer.timeout.connect(lambda k=key: self._pot_touch_off(k))
            self._pot_touch[key] = timer
        timer.start()

    def _pot_touch_off(self, key):
        timer = self._pot_touch.pop(key, None)
        if timer is not None:
            timer.deleteLater()
        if key not in self._pot_holds:
            key[0].widget_pot(key[1], key[2], POT_TOUCH_UP, 0)

    def poll(self):
        if self.control.mod.lanes_poll():
            self.lanesChanged.emit()
        rows = tuple(self.model.active_rows())
        if rows != self._active_rows:
            # (the paging size changed: a driver announced it, the admin option)
            self._active_rows = rows
            for p in self._cells + self._detail_cells:
                p.stateChanged.emit()
            self.stateChanged.emit()
        seen = self._buttons_state()
        if seen != self._buttons_seen:
            self._buttons_seen = seen
            self.buttonsChanged.emit()
        return self.model.poll()

    def _buttons_state(self):
        return tuple(None if b is None or b.zctrl is None else
                     (b.zctrl.value, getattr(b.zctrl, "text_serial", 0), bool(getattr(b.zctrl, "pressed", False)))
                     for b in self.model.buttons)

    # A Mini page's context buttons (touch, the V5's F1-F4: ChainControl.switch)

    def button_press(self, n, down):
        """Context button n (0-3) of the page shown pressed (down) or let go: GridModel.button_press
        (its switch callback, a pad held, a toggle switched); the release goes to the button the
        press reached, even when the page changed meanwhile. True: a button took it."""
        if not down:
            held = self._buttons_held.pop(n, None)
            if held is None:
                return False
            b = held
            # (as GridModel.press_button: a button with a switch callback only pushed)
            z = self.model.press_button(b, False)
            if z is not None:
                self.control.zctrl_changed(z)
            self.buttonsChanged.emit()
            return True
        b = self.model.button(n)
        if b is None or n in self._buttons_held:
            return b is not None
        c = self.control
        if c.midi_learning or getattr(c, "mod_learning", False):
            if b.zctrl is not None:
                c.show_modulation(b.zctrl)
            return True
        self._buttons_held[n] = b
        z = self.model.button_press(n, True)
        if z is not None:
            self.control.zctrl_changed(z)
        self.buttonsChanged.emit()
        return True

    def release_buttons(self):
        for n in list(self._buttons_held):
            self.button_press(n, False)

    def button_labels(self):
        """The context buttons' names ("" for an empty slot), [] without a Mini page"""
        return [(b.name or f"B{i + 1}") if b is not None else "" for i, b in enumerate(self.model.buttons)]

    @Property("QVariantList", notify=buttonsChanged)
    def buttons(self):
        """The page's context buttons (an Electra One Mini preset's, below its grid): [] or four
        {valid, name, valueText, color ("RRGGBB" or ""), kind, on (a toggle on, a pad held), switch}"""
        out = []
        for i, b in enumerate(self.model.buttons):
            if b is None:
                out.append({"valid": False, "name": "", "valueText": "", "color": "", "kind": "", "on": False,
                            "switch": False})
                continue
            z = b.zctrl
            on = i in self._buttons_held
            if z is not None:
                kind = gd.cell_kind(z)
                if getattr(z, "pressed", False) or (kind == gd.KIND_TOGGLE and z.value == z.value_max):
                    on = True
            show_value = z is not None and b.kind not in (gd.KIND_TOGGLE, gd.KIND_TRIGGER)
            out.append({"valid": True, "name": b.name, "valueText": b.value_text if show_value else "",
                        "color": b.color or "", "kind": b.kind, "on": on, "switch": b.switch})
        return out

    @Slot(int, bool)
    def pressButton(self, n, down):
        self.button_press(n, down)

    def proxies_of(self, zctrl):
        return [p for p in self._cells + self._detail_cells if p.cell is not None and zctrl in p.cell.zctrls]

    def cells_shown(self):
        """The cells with a controller (the modulation indicator polls them)"""
        return [p for p in self._cells + self._detail_cells if p.zctrl is not None]

    def _sync_lanes(self):
        """The lanes page shown: the modulation view lists the processor's lanes"""
        page = self.model.current_page
        proc = page.processor if page is not None and page.kind == em.PAGE_LANES else None
        self.control.mod.set_lanes(proc)
        self.lanesChanged.emit()
        self.lanesValuesChanged.emit()

    @property
    def cells(self):
        """The page's places and the detail panel's"""
        return self._cells + self._detail_cells

    # The model's hooks: zynthian selects, then follows

    def _on_group(self, chain_id):
        self.control.chain_manager.set_active_chain_by_id(chain_id)

    def _on_screen(self, slot, screen):
        self.control.grid_pages_show_screen(slot, screen)

    def _event(self, event, data):
        if event == "structure":
            self._active_rows = tuple(self.model.active_rows())
            self._buttons_seen = None
            self.buttonsChanged.emit()
            self._sync()
            self.sync_watch()
            self._sync_lanes()
            self._page_shown()
            self.layoutChanged.emit()
            self.stateChanged.emit()
            self.control.grid_pages_state_changed()
            self._can_back_changed()
        elif event == "state":
            self._active_rows = tuple(self.model.active_rows())
            for p in self._cells + self._detail_cells:
                p.stateChanged.emit()
            self.stateChanged.emit()
            self.control.grid_pages_state_changed()
        elif event == "values":
            for z in {z for cell in data for z in cell.zctrls}:
                self.control.zctrl_changed(z)

    def _sync(self):
        m = self.model
        for cells, proxies in ((m.page_cells, self._cells), (m.detail_cells, self._detail_cells)):
            starts = {}
            for c in cells:
                starts[c.row * m.columns + c.column] = c
            for i, p in enumerate(proxies):
                p.set_cell(starts.get(i) if i < m.columns * m.rows else None)

    def _can_back_changed(self):
        """The detail page shown or gone: the daw bar's back button (zyn.canGoBack) may change"""
        shown = self.model.detail is not None
        if shown != getattr(self, "_detail_was", False):
            self._detail_was = shown
            signal = getattr(self.control.ui, "canGoBackChanged", None)
            if signal is not None:
                try:
                    signal.emit()
                except Exception:
                    pass

    # QML

    @Property(int, notify=layoutChanged)
    def columns(self):
        return self.model.columns

    @Property(int, notify=layoutChanged)
    def rows(self):
        return self.model.rows

    @Property("QVariantList", constant=True)
    def cellList(self):
        return self._cells

    @Property("QVariantList", notify=layoutChanged)
    def groups(self):
        """The group bar: name, colorIndex, current, midi (the MIDI channel from 1, 0: none)"""
        m = self.model
        return [{"name": g.name, "colorIndex": g.color_index, "current": i == m.group,
                 "midi": (g.midi_chan + 1) if g.midi_chan is not None else 0} for i, g in enumerate(m.groups)]

    @Property(str, notify=layoutChanged)
    def chainColor(self):
        """The colour of the chain's own controllers (cells with colorIndex -1: the chain
        controller pages, the mixer strip): the chain's colour (gd.chain_hex, its MIDI channel's
        launcher colour as the theme has it), as the controller drivers' host pages show them"""
        g = self.model.current_group
        return gd.chain_hex(g.chain if g is not None else None)

    @Property("QVariantList", notify=layoutChanged)
    def slots(self):
        """The slot tiles: name, kind ("chain", "proc", "mixer"), current, pages (how many)"""
        m = self.model
        return [{"name": s.name, "kind": s.kind, "current": i == m.slot, "pages": len(m.pages_of(i))}
                for i, s in enumerate(m.slots)]

    @Property("QVariantList", notify=layoutChanged)
    def pages(self):
        """The current slot's page tabs: name, current"""
        m = self.model
        return [{"name": p.name, "current": i == m.page} for i, p in enumerate(m.pages)]

    @Property(str, notify=layoutChanged)
    def pageName(self):
        p = self.model.current_page
        return p.name if p is not None else ""

    @Property(bool, notify=layoutChanged)
    def pageEmpty(self):
        p = self.model.current_page
        return p is None or (p.empty and p.kind != em.PAGE_LANES)

    @Property(str, notify=layoutChanged)
    def pageKind(self):
        """"controls", or "lanes" (a source processor's lanes)"""
        p = self.model.current_page
        return p.kind if p is not None else em.PAGE_CONTROLS

    @Property("QVariantList", notify=lanesChanged)
    def lanes(self):
        """The lanes page: id, name, bipolar, bindings (how many)"""
        return self.control.mod.lane_entries()

    @Property("QVariantList", notify=lanesValuesChanged)
    def lanesValues(self):
        """Their live values (-1..1 / 0..1)"""
        return self.control.mod.lane_values()

    @Slot(int)
    def tapLane(self, i):
        """A lane: "bind to..." (touch a control, or one of the chain's controllers)"""
        lanes = self.control.mod.lane_entries()
        if 0 <= i < len(lanes):
            self.control.mod.bind_from(lanes[i]["id"])

    @Property(int, notify=layoutChanged)
    def pageRows(self):
        p = self.model.current_page
        return p.rows if p is not None else 0

    @Property("QVariantList", notify=layoutChanged)
    def labels(self):
        """The page's labels: row, first, last (columns), text, colorIndex (the section's); on an
        Electra source's native page its groups: also color (the group's, "RRGGBB"), rows (> 1:
        a frame over that many rows) and variant (default, highlighted, buttonlike)"""
        m = self.model
        p = m.current_page
        if p is None:
            return []
        if p.groups is not None:
            return [{"row": g["row"], "first": g["column"], "last": g["column"] + g["columns"] - 1,
                     "text": g["name"], "colorIndex": 0, "color": g["color"], "rows": g["rows"],
                     "variant": g.get("variant", "default")}
                    for g in p.groups]
        out = []
        for row, first, last, text in p.labels:
            c = m.cell_at(row * m.columns + first)
            out.append({"row": row, "first": first, "last": last, "text": text,
                        "colorIndex": c.color_index if c is not None else 0})
        return out

    @Property("QVariantList", notify=stateChanged)
    def labelsActive(self):
        """Per label (labels): it frames a cell of the active set (else dimmed)"""
        return self.model.labels_active()

    @Property(int, notify=stateChanged)
    def activeRow(self):
        return self.model.row

    @Property("QVariantList", notify=stateChanged)
    def activeRows(self):
        """The rows of the active set: the active row, the paging window's rows (8 paged: two)"""
        return list(self.model.active_rows())

    @Property(int, notify=stateChanged)
    def windowFirst(self):
        cols = self.model.window_columns()
        return cols[0] if cols else 0

    @Property(int, notify=stateChanged)
    def windowCount(self):
        return len(self.model.window_columns())

    @Property(int, notify=layoutChanged)
    def windows(self):
        return self.model.windows

    @Slot(int)
    def tapGroup(self, i):
        self.model.group_select(i)

    @Slot(int)
    def tapSlot(self, i):
        if i == self.model.slot and self.model.current_page is not None and self.model.current_page.empty:
            # the selected processor without controllers: its banks / presets (as the page list)
            self.control.ui.cuia_bank_preset()
            return
        self.model.slot_select(i)

    @Slot(int)
    def tapPage(self, i):
        self.model.page_select(i)

    @Slot(int)
    def tapRow(self, r):
        self.model.row_select(r)

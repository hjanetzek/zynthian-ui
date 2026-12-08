"""Lua widget cells in chain control's electra layout (zyngui.zynthian_grid_model,
zynqt.screens.control_grid_pages, zynqt.anton_widget; docs/qt-grid-layout.md "Widget cells"):
the span from an Electra control's bounds (6 x 6, 4 x 2), the placement (the shared rules' row
packing with spans: a wide widget on a row with room, a tall one from column 0 with its rows
reserved), the knob of each place
and the encoder windows; in the Qt layout the visible set (anton_widget_watch as cells come and go),
the frames handed from the poller thread to the cells, touch and encoder forwarding; the Python
fallback's rendering. Page views and frames recorded with electra-one ccda557
(tests/unit/data/anton/*-l3.json, frames/)."""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from zyngine.zynthian_controller import zynthian_controller as Controller
import zyngine.zynthian_engine_anton  # noqa: F401 (the module)
from zyngui import zynthian_grid_model as em

DATA = Path(__file__).parent / "data" / "anton"
FRAMES = DATA / "frames"
REPO = Path(__file__).resolve().parents[2]


def ee():
    return sys.modules["zyngine.zynthian_engine_anton"]


def views(name):
    return json.loads((DATA / f"{name}-pages-l3.json").read_text())


class FakeEngine:
    """An Anton engine as the layout sees it: the widgets of recorded page views, the calls
    recorded"""

    def __init__(self, name):
        pages = views(name)
        self.params, self.screens = ee().params_from_pages(pages)
        self.widgets = ee().widgets_from_pages(pages, self.params)
        self.name = name
        self.watches = []
        self.touches = []
        self.pots = []
        self.frames = {}

    def get_anton_widgets(self):
        return self.widgets

    def widget_watch(self, control, on=True):
        self.watches.append((control, bool(on)))
        return True

    def widget_frame(self, control):
        return self.frames.get(control, (b"", 0))

    def widget_touch(self, control, event, x, y, touch_id=0):
        self.touches.append((control, event, round(x, 1), round(y, 1), touch_id))

    def widget_pot(self, control, pot, event, delta=0, fine=False, steps=None):
        if steps is not None:
            self.pots.append((control, pot, event, "steps", steps, fine))
        else:
            self.pots.append((control, pot, event, delta))


class Proc:
    type = "MIDI Tool"
    eng_code = "AT"

    def __init__(self, name, chain=None, pid=1):
        self.engine = FakeEngine(name)
        self.engine.custom_gui_fpath = None
        self.engine.refresh_custom_gui = lambda: None
        self.id = pid
        self.chain = chain
        self.screen = 0
        self.controllers_dict = {p.symbol: Controller(None, p.symbol, dict(p.options)) for p in self.engine.params}
        for z in self.controllers_dict.values():
            z.processor = self

    def get_ctrl_screens(self):
        return {t: [self.controllers_dict[s] for s in syms] for t, syms in self.engine.screens}

    def get_ctrl_screen(self, title):
        return self.get_ctrl_screens()[title]

    def get_current_screen_index(self):
        return self.screen

    def set_current_screen_index(self, i):
        self.screen = i

    def get_name(self):
        return self.engine.name


def pages_of(name, columns=6, rows=6):
    proc = Proc(name)
    return em.build_pages(em.GridSlot(em.SLOT_PROC, proc, name), None, columns, rows), proc


def cell(page, name):
    return next(c for c in page.cells if c.name == name)


# --- the span -----------------------------------------------------------------

@pytest.mark.parametrize("bounds,mk2,mini", [
    ([20, 28, 981, 416], (6, 5), (4, 2)),       # Euclidean's PATTERNS: rows 1-5 (90 px pitch)
    ([20, 28, 146, 56], (1, 1), (1, 1)),        # a one-cell control
    ([354, 118, 647, 56], (4, 1), (3, 1)),      # Cartesian's A GROOVE
    ([0, 0, 1024, 600], (6, 6), (4, 2)),
    ([0, 0, 5000, 5000], (6, 6), (4, 2)),       # held to the grid
    ([0, 0, 10, 10], (1, 1), (1, 1)),           # at least 1 x 1
    ([0, 0, 255, 150], (2, 2), (1, 1)),         # 1.53 / 1.67 rounded
])
def test_span_from_bounds(bounds, mk2, mini):
    assert em.widget_span(bounds, 6, 6) == mk2
    assert em.widget_span(bounds, 4, 2) == mini


def test_span_from_the_page_view_wins():
    # the firmware's own span (electra-one: authoritative), scaled to the grid
    assert em.widget_span([0, 0, 10, 10], 6, 6, {"columns": 6, "rows": 5}) == (6, 5)
    assert em.widget_span([0, 0, 10, 10], 4, 2, {"columns": 6, "rows": 5}) == (4, 2)
    assert em.widget_span(None, 6, 6, {"columns": 2, "rows": 1}) == (2, 1)


def test_span_of_bad_bounds():
    assert em.widget_span(None) == (1, 1) and em.widget_span([0, 0]) == (1, 1)


# --- placement ----------------------------------------------------------------

def test_euclidean_patterns_spans_rows_and_its_values_arent_cells():
    pages, proc = pages_of("euclidean")
    patterns = pages[0]
    assert patterns.name == "Patterns" and patterns.rows == 6
    w = cell(patterns, "PATTERNS")
    # the page view's span: rows 1-5 of the Electra (90 px pitch)
    assert (w.kind, w.row, w.column, w.span, w.rows) == (em.KIND_WIDGET, 0, 0, 6, 5)
    assert w.widget["control"] == 1 and w.zctrls == [] and w.engine is proc.engine
    # a section of its own: the rest of the page starts below it, in the Electra page's order
    assert [(c.row, c.column, c.name, c.kind) for c in patterns.cells[1:]] == [
        (5, 0, "TEMPO", "integer"), (5, 1, "LOOP", "trigger"), (5, 2, "HUMANIZE", "integer"),
        (5, 3, "QUICK MODE", em.KIND_WIDGET), (5, 4, "RUN", em.KIND_WIDGET), (5, 5, "RESET", "trigger")]
    shown = {z.symbol for p in pages for c in p.cells for z in c.zctrls if z is not None}
    assert not any(s.startswith("e1_") for s in shown)       # PATTERNS' 16 values
    assert (0, 0, 5, "PATTERNS") in patterns.labels
    # Ch 1-3: one-cell widgets in the flow
    ch = pages[1]
    assert ch.name == "Ch 1-3" and (cell(ch, "MESSAGE").row, cell(ch, "MESSAGE").column) == (0, 4)


def test_cartesian_steps_and_a_one_row_widget_in_the_flow():
    pages, _ = pages_of("cartesian")
    seq = pages[0]
    assert seq.name == "SEQ A"
    steps = [c for c in seq.cells if c.name.startswith("STEP")]
    assert len(steps) == 16 and all((c.span, c.rows, c.kind) == (1, 1, em.KIND_WIDGET) for c in steps)
    assert [(c.row, c.column) for c in steps[:5]] == [(0, 0), (0, 1), (0, 2), (0, 3), (1, 0)]
    groove = next(p for p in pages if p.name == "GROOVE")
    a = cell(groove, "A GROOVE")
    assert (a.row, a.column, a.span, a.rows) == (1, 2, 4, 1)    # after RND, LENGTH: as on the Electra


def test_a_wide_widget_that_doesnt_fit_moves_to_the_next_row_whole():
    widget = {"control": 9, "name": "WIDE", "page_name": "P", "group_symbol": "page1", "bounds": [0, 0, 650, 56],
              "cell": {"row": 1, "column": 1}, "span": {"columns": 4, "rows": 1},
              "inputs": [{"potId": 1, "valueId": "value"}], "symbols": [], "before": None, "after": "c4"}
    zs = [Controller(None, f"c{i}", {"value_min": 0, "value_max": 127, "value": 1}) for i in range(8)]
    for z in zs:
        z.group_symbol, z.group_name = "page1", "P"

    class P:
        engine = SimpleNamespace(get_anton_widgets=lambda: [widget])
        eng_code = "AT"

        def get_ctrl_screens(self):
            return {"P": zs[:4], "P 2": zs[4:]}

        def get_ctrl_screen(self, t):
            return self.get_ctrl_screens()[t]

    pages = em.build_pages(em.GridSlot(em.SLOT_PROC, P(), "P"), None, 6, 6)
    page = pages[0]
    w = cell(page, "WIDE")
    # c0..c4 fill row 0 (5 columns): WIDE (4) doesn't fit beside them, so it moves to row 1
    # whole (never wraps), and the flow goes on beside it (the shared rules: like an envelope)
    assert (w.row, w.column, w.span, w.rows) == (1, 0, 4, 1)
    assert [(c.row, c.column, c.name) for c in page.cells if not c.is_widget][4:8] == [
        (0, 4, "c4"), (1, 4, "c5"), (1, 5, "c6"), (2, 0, "c7")]


def test_the_mini_grid():
    pages, _ = pages_of("euclidean", 4, 2)
    w = cell(pages[0], "PATTERNS")
    assert (w.row, w.column, w.span, w.rows) == (0, 0, 4, 2)    # 6 x 5 scaled to 4 x 2
    # the first four knobs, one for one
    assert [w.pot_at(0, c) for c in range(4)] == [1, 2, 3, 4]


def test_a_widget_too_tall_for_the_rest_of_the_page_starts_a_new_one():
    widgets = [{"control": 1, "name": "BIG", "page_name": "P", "group_symbol": "page1", "bounds": [0, 0, 1000, 400],
                "cell": {"row": 1, "column": 1}, "span": {"columns": 6, "rows": 4}, "inputs": [], "symbols": [],
                "before": None, "after": "c9"}]
    zs = [Controller(None, f"c{i}", {"value_min": 0, "value_max": 127, "value": 1}) for i in range(12)]
    for z in zs:
        z.group_symbol, z.group_name = "page1", "P"

    class P:
        engine = SimpleNamespace(get_anton_widgets=lambda: widgets)
        eng_code = "AT"

        def get_ctrl_screens(self):
            return {"P": zs[:4], "P 2": zs[4:8], "P 3": zs[8:]}

        def get_ctrl_screen(self, t):
            return self.get_ctrl_screens()[t]

    pages = em.build_pages(em.GridSlot(em.SLOT_PROC, P(), "P"), None, 6, 3)
    assert [p.name for p in pages] == ["P", "P 2"]
    # c0..c9 on two rows of three; BIG (2 rows of this grid's 200 px) doesn't fit the one left:
    # a new page, c10, c11 below it
    assert pages[0].rows == 2
    big = cell(pages[1], "BIG")
    assert (big.row, big.rows, pages[1].rows) == (0, 2, 3)
    assert [(c.row, c.name) for c in pages[1].cells[1:]] == [(2, "c10"), (2, "c11")]


# --- knobs and encoder windows --------------------------------------------------

def test_the_knobs_of_a_tall_widget_and_one_cell_widgets():
    pages, _ = pages_of("euclidean")
    w = cell(pages[0], "PATTERNS")
    assert [[w.pot_at(r, c) for c in range(6)] for r in range(5)] == [
        [1, 2, 3, 4, 5, 6], [7, 8, None, None, None, None], [None] * 6, [None] * 6, [None] * 6]
    assert cell(pages[0], "QUICK MODE").pot_at(5, 3) == 10
    seq = pages_of("cartesian")[0][0]
    # STEP 5 (Electra row 2: the control set's lower row) has pot 7
    assert cell(seq, "STEP 5").pot_at(1, 0) == 7
    groove = next(p for p in pages_of("cartesian")[0] if p.name == "GROOVE")
    a = cell(groove, "A GROOVE")
    assert [a.pot_at(1, c) for c in range(2, 6)] == [9, None, None, None]


def model_of(name, columns=6, rows=6):
    proc = Proc(name)
    chain = SimpleNamespace(chain_id=1, get_processors=lambda: [proc], get_title=lambda: "Seq", midi_chan=0,
                            zctrl_pages=None)
    proc.chain = chain
    m = em.GridModel(None, columns, rows, 4)
    m.build(chain, [proc])
    return m, proc


def test_encoder_windows_on_a_widget_and_the_rows_they_stop_at():
    m, proc = model_of("euclidean")
    assert m.cell_at(2 * 6 + 3).name == "PATTERNS"          # rows 0-4 are the widget's
    assert m.encoder_zctrls() == [None, None, None, None]
    assert [m.encoder_widget(i)[1] for i in range(4)] == [1, 2, 3, 4]
    assert m._first_pos() == 0      # the default selected place: its first knob's
    # zynthian showing a screen of the widget's values (PATTERNS quick1-4) shows the widget
    assert 0 in m.cell_at(0).screens
    m.row_step(1)
    assert (m.row, m.window) == (0, 1) and [m.encoder_widget(i)[1] for i in range(4)] == [5, 6, None, None]
    m.row_step(1)
    assert (m.row, m.window) == (1, 0) and [m.encoder_widget(i)[1] for i in range(4)] == [7, 8, None, None]
    m.row_step(1)               # rows 2-4 have no knobs: on to TEMPO's row
    assert (m.row, m.window) == (5, 0) and m.encoder_zctrls()[0].symbol == "e3"
    assert m.encoder_widget(3)[1] == 10      # QUICK MODE
    # a place inside the widget below its first row selects that row
    m.select(1 * 6 + 2)
    assert (m.row, m.window, m.selected) == (1, 0, 8)
    assert m.cell_at(m.selected).name == "PATTERNS"


# --- the Qt layout ----------------------------------------------------------------

QtCore = pytest.importorskip("PySide6.QtCore")


@pytest.fixture(scope="module")
def app():
    return QtCore.QCoreApplication.instance() or QtCore.QCoreApplication([])


def screen_for(app, monkeypatch, names):
    pytest.importorskip("zynqt.ui")
    from tests.unit.test_qt_grid_layout import UI, ChainManager
    from zynqt.screens import control
    from zynqt.screens import control_grid_pages
    monkeypatch.setenv(control.LAYOUT_VAR, "grid")
    monkeypatch.setattr(control_grid_pages, "POT_TOUCH_MS", 20)
    from zyngui import zynthian_gui_config
    monkeypatch.setattr(zynthian_gui_config, "kit_version", "V5")   # a V5 kit: windows of 4 columns

    class Chain:
        title = ""
        audio_thru = False
        zynmixer_proc = None
        zctrl_pages = None
        midi_chan = 0

        def __init__(self, chain_id, procs):
            self.chain_id = chain_id
            self.name = f"Chain {chain_id}"
            self.procs = procs
            for i, p in enumerate(procs):
                p.chain = self
                p.id = chain_id * 10 + i
            self.current_processor = procs[0]

        def get_processors(self):
            return self.procs

        def set_current_processor(self, p):
            self.current_processor = p

        def get_title(self):
            return self.name

        def get_name(self):
            return self.name

        def is_midi(self):
            return True

        def is_audio(self):
            return False

    chains = [Chain(i + 1, [Proc(n)]) for i, n in enumerate(names)]
    cm = ChainManager(chains)
    ui = UI(cm)
    cc = control.ChainControl(ui)
    cc.build()
    return cc, chains


@pytest.fixture
def screen(app, monkeypatch):
    from zyngui import zynthian_control_grid_data as gd
    cc, chains = screen_for(app, monkeypatch, ["euclidean"])
    yield cc, chains[0].procs[0]
    gd.shared_selection.clear_owner(cc)
    cc._timer.stop()
    cc.hide()


def proxy(cc, name):
    return next(p for p in cc.grid_pages.cells if p.cell is not None and p.cell.name == name)


def test_widget_cells_and_the_visible_set(screen):
    cc, proc = screen
    eng = proc.engine
    p = proxy(cc, "PATTERNS")
    assert p.isWidget and (p.span, p.rowSpan, p.kind) == (6, 5, "widget") and p.valueText == ""
    # the page's three widgets watched, once
    assert sorted(eng.watches) == [(1, True), (6, True), (264, True)]
    # the next page: those out, Ch 1-3's in
    eng.watches.clear()
    cc.grid_pages.tapPage(1)
    out = sorted(c for c, on in eng.watches if not on)
    ins = sorted(c for c, on in eng.watches if on)
    assert out == [1, 6, 264] and ins == sorted(w.widget["control"] for w in cc.grid_pages.model.widget_cells())
    assert 19 in ins
    # chain control hidden: all out
    eng.watches.clear()
    cc.hide()
    assert eng.watches and all(not on for _, on in eng.watches)
    assert cc.grid_pages._watched == set()


def test_frames_from_the_poller_thread_reach_the_cell(screen):
    cc, proc = screen
    eng = proc.engine
    data = (FRAMES / "euclidean-1-patterns.ed").read_bytes()
    eng.frames[1] = (data, 7)
    relay = cc.grid_pages._relay
    t = threading.Thread(target=lambda: relay(eng, 1), name="anton poller")
    t.start()
    t.join()
    p = proxy(cc, "PATTERNS")
    assert p.widgetGeneration == 0          # queued to the UI thread
    QtCore.QCoreApplication.processEvents()
    assert p.widgetGeneration == 7 and bytes(p.widgetFrame.data()) == data
    # another widget's frame doesn't touch this cell
    eng.frames[264] = ((FRAMES / "euclidean-264-quick-mode.ed").read_bytes(), 2)
    relay(eng, 264)
    QtCore.QCoreApplication.processEvents()
    assert p.widgetGeneration == 7 and proxy(cc, "QUICK MODE").widgetGeneration == 2


def test_touch_points_and_encoders_go_to_the_widget(screen):
    cc, proc = screen
    eng = proc.engine
    p = proxy(cc, "PATTERNS")
    p.widgetTouched(1, 30.4, 40.6, 0)
    p.widgetTouched(1, 500.0, 200.0, 1)      # a second finger
    p.widgetTouched(3, 500.0, 200.0, 1)
    assert eng.touches == [(1, 1, 30.4, 40.6, 0), (1, 1, 500.0, 200.0, 1), (1, 3, 500.0, 200.0, 1)]
    # the first finger's row (0..1 of the cell): its row becomes the active row
    p.widgetPressed(0.1, 0.3)
    assert cc.grid_pages.model.row == 1
    p.widgetPressed(0.1, 0.1)
    assert cc.grid_pages.model.row == 0
    # encoder 2 of the active row's window: PATTERNS' pot 3, touched first, let go after a pause
    cc.zynpot(2, 3)
    assert eng.pots == [(1, 3, 1, 0), (1, 3, 2, 3)]
    cc.zynpot(2, -1)
    assert eng.pots[-1] == (1, 3, 2, -1) and len(eng.pots) == 3
    assert cc.grid_pages.model.selected == 2
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(80, loop.quit)
    loop.exec()
    assert eng.pots[-1] == (1, 3, 3, 0)      # TOUCH_UP
    # ZYNPOT 5 (an encoder row of 6): column 5, pot 6
    cc.zynpot(5, 1)
    assert eng.pots[-1] == (1, 6, 2, 1)
    # (that selected column 5: the window of columns 4-5) a Z2 encoder touch on a widget's knob
    assert cc.grid_pages.model.window == 1
    n = len(eng.pots)
    cc.controllers[0].touched()
    assert eng.pots[n] == (1, 5, 1, 0)


def gestures(p, t):
    """p's touch points at clock t[0] (ms): send(event, id, x, y) in px of a 600 x 500 cell, the
    logical coordinates half of that"""
    p.gestures.clock = lambda: t[0]
    return lambda event, tid, x, y: p.widgetPoint(event, tid, x, y, x / 2, y / 2, 600.0, 500.0)


def test_a_tap_on_a_widget_is_a_click_and_a_drag_none(screen):
    cc, proc = screen
    eng = proc.engine
    p = proxy(cc, "PATTERNS")
    p.cell.widget["pot_callback"] = False       # taps only: a drag turns nothing
    t = [1000.0]
    send = gestures(p, t)
    send(1, 0, 100.0, 100.0)
    send(2, 0, 104.0, 103.0)                    # under the slop (8 px): still a tap
    t[0] += 100
    send(3, 0, 104.0, 103.0)
    assert [e for _, e, *_ in eng.touches] == [1, 2, 3, 5]      # Down Move Up Click
    assert eng.touches[-1] == (1, 5, 52.0, 51.5, 0)
    t[0] += 200                                 # a second tap there: DoubleClick
    send(1, 0, 105.0, 104.0)
    send(3, 0, 105.0, 104.0)
    assert eng.touches[-1][1] == 6
    # a drag: the Move stream still goes to the widget, no Click, no knob without callbacks
    eng.touches.clear()
    t[0] += 1000
    send(1, 0, 100.0, 100.0)
    for y in range(95, 40, -5):
        send(2, 0, 100.0, float(y))
    send(3, 0, 100.0, 45.0)
    assert [e for _, e, *_ in eng.touches] == [1] + [2] * 11 + [3]
    assert eng.pots == []
    # a long press isn't a tap; a canceled one neither
    eng.touches.clear()
    send(1, 0, 100.0, 100.0)
    t[0] += 600
    send(3, 0, 100.0, 100.0)
    send(1, 1, 100.0, 100.0)
    send(103, 1, 100.0, 100.0)
    assert [e for _, e, *_ in eng.touches] == [1, 3, 1, 3]


def test_a_drag_on_a_widget_with_knob_callbacks_turns_its_knob(screen):
    cc, proc = screen
    eng = proc.engine
    p = proxy(cc, "PATTERNS")
    p.cell.widget["pot_callback"] = True
    assert p.widgetKnob
    t = [1000.0]
    send = gestures(p, t)
    # pressed at column 1 of row 0 (pot 2): under the slop nothing, past it touched (no steps
    # yet), then 150 px up = one encoder turn, 72 knob steps
    send(1, 0, 150.0, 50.0)
    send(2, 0, 150.0, 46.0)
    assert eng.pots == []
    send(2, 0, 150.0, 40.0)
    assert eng.pots == [(1, 2, 1, 0)]
    for y in range(40, -111, -10):              # 150 px up
        send(2, 0, 150.0, float(y))
    turned = [x for x in eng.pots if x[2] == 2]
    assert sum(x[4] for x in turned) == 72 and all(not x[5] for x in turned)
    assert cc.grid_pages.model.selected == 1
    send(2, 0, 150.0, -60.0)                    # down = less
    assert eng.pots[-1][4] == -24
    send(3, 0, 150.0, -60.0)
    assert eng.pots[-1] == (1, 2, 3, 0)         # TOUCH_UP
    assert 5 not in [e for _, e, *_ in eng.touches] and eng.touches[-1][1] == 3
    # a row of the widget without knobs (its third row on): nothing to turn
    eng.pots.clear()
    send(1, 0, 150.0, 350.0)
    send(2, 0, 150.0, 300.0)
    send(3, 0, 150.0, 300.0)
    assert eng.pots == []
    # wider than tall: right counts when it's the larger movement
    eng.pots.clear()
    send(1, 0, 450.0, 50.0)                     # column 4: pot 5
    send(2, 0, 460.0, 50.0)
    send(2, 0, 485.0, 52.0)
    assert eng.pots == [(1, 5, 1, 0), (1, 5, 2, "steps", 12, False)]
    send(3, 0, 485.0, 52.0)
    # fine while another finger rests on the cell; two dragging fingers turn their own knobs
    eng.pots.clear()
    send(1, 1, 50.0, 50.0)                      # resting on column 0
    send(1, 0, 250.0, 50.0)                     # column 2: pot 3
    send(2, 0, 250.0, 40.0)
    send(2, 0, 250.0, 15.0)
    assert eng.pots[-1] == (1, 3, 2, "steps", 12, True)
    send(2, 1, 50.0, 30.0)                      # the other one drags too: pot 1, both coarse
    send(2, 1, 50.0, 5.0)
    send(2, 0, 250.0, -10.0)
    assert (1, 1, 2, "steps", 12, False) in eng.pots and eng.pots[-1] == (1, 3, 2, "steps", 12, False)
    send(3, 0, 250.0, -10.0)
    send(3, 1, 50.0, 5.0)
    assert eng.pots[-2:] == [(1, 3, 3, 0), (1, 1, 3, 0)]
    # a tap still taps
    eng.touches.clear()
    t[0] += 1000
    send(1, 0, 250.0, 50.0)
    send(3, 0, 250.0, 50.0)
    assert [e for _, e, *_ in eng.touches] == [1, 3, 5]


def test_a_drag_and_an_encoder_on_one_knob_touch_it_once(screen):
    cc, proc = screen
    eng = proc.engine
    p = proxy(cc, "PATTERNS")
    p.cell.widget["pot_callback"] = True
    send = gestures(p, [0.0])
    p.widgetPressed(0.1, 0.1)
    send(1, 0, 450.0, 50.0)                     # column 4 (pot 5)
    send(2, 0, 450.0, 30.0)
    cc.zynpot(4, 1)                             # ZYNPOT 4: column 4, the same knob
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(80, loop.quit)
    loop.exec()
    send(3, 0, 450.0, 30.0)
    assert [x for x in eng.pots if x[2] != 2] == [(1, 5, 1, 0), (1, 5, 3, 0)]


def test_a_widget_without_callbacks_shows_no_grip_and_takes_no_drag(screen):
    cc, proc = screen
    p = proxy(cc, "QUICK MODE")
    p.cell.widget["pot_callback"] = False
    assert not p.widgetKnob
    send = gestures(p, [0.0])
    send(1, 0, 10.0, 10.0)
    send(2, 0, 10.0, 60.0)
    send(3, 0, 10.0, 60.0)
    assert proc.engine.pots == []


# --- the Python fallback ------------------------------------------------------------

def test_fallback_mapping_and_palette():
    from zynqt import anton_widget as ew
    from PySide6.QtGui import QColor
    assert ew.mapping(300, 120, 981, 416, False)[:2] == (300 / 981, 120 / 416)
    sx, sy, ox, oy = ew.mapping(300, 300, 100, 50, True)
    assert sx == sy == 3.0 and (ox, oy) == (0.0, 75.0)
    palette = ew.palette_of({"16": QColor("#123456"), "3": "#ff0000", "x": "#000000"})
    assert set(palette) == {16, 3} and palette[3].name() == "#ff0000"


def test_qml_dir_follows_the_setting(tmp_path, monkeypatch):
    from zynqt import anton_widget as ew
    (tmp_path / "qml" / "AntonWidget").mkdir(parents=True)
    (tmp_path / "qml" / "AntonWidget" / "qmldir").write_text("module AntonWidget\n")
    monkeypatch.setenv("ZYNTHIAN_ANTON_QML", str(tmp_path / "qml"))
    assert ew.qml_dir() == str(tmp_path / "qml")
    monkeypatch.setenv("ZYNTHIAN_ANTON_QML", str(tmp_path / "empty"))
    assert ew.qml_dir() is None     # set: only it
    monkeypatch.delenv("ZYNTHIAN_ANTON_QML")
    monkeypatch.setenv("ZYNTHIAN_ANTON_LIB", str(tmp_path / "libanton.so"))
    assert ew.qml_dir() == str(tmp_path / "qml")    # beside the library


RENDER = r"""
import sys
from PySide6 import QtGui
app = QtGui.QGuiApplication([])
sys.path.insert(0, sys.argv[1])
from zynlibs.anton import anton_widget as zw
from zynqt.anton_widget import AntonWidgetPy
data = open(sys.argv[2], "rb").read()
dl = zw.decode(data)
img = zw.render(data, 300, 120, 2.0, background="black")
themed = zw.render(data, 300, 120, 2.0, palette={3: QtGui.QColor("#ff00ff")}, background="black")
def count(image, rgb):
    n = 0
    for y in range(0, image.height(), 2):
        for x in range(0, image.width(), 2):
            c = image.pixelColor(x, y)
            if abs(c.red() - rgb[0]) < 8 and abs(c.green() - rgb[1]) < 8 and abs(c.blue() - rgb[2]) < 8:
                n += 1
    return n
item = AntonWidgetPy()
item.setFrame(data)
item.setWidth(300)
item.setHeight(120)
item.setPreserveAspect(True)
p = item.toLogical(150, 60)
print(dl.width, dl.height, len(dl.ops), img.width(), img.height(),
      count(img, (0x52, 0x9d, 0xec)), count(themed, (0x52, 0x9d, 0xec)), count(themed, (255, 0, 255)),
      item.logicalWidth, item.logicalHeight, item.valid, round(p.x()), round(p.y()))
"""


def test_the_python_fallback_renders_a_recorded_frame(tmp_path):
    pytest.importorskip("PySide6.QtGui")
    script = tmp_path / "render.py"
    script.write_text(RENDER)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, str(script), str(REPO), str(FRAMES / "euclidean-1-patterns.ed")],
                         capture_output=True, text=True, env=env, timeout=60)
    assert out.returncode == 0, out.stderr[-2000:]
    w, h, ops, iw, ih, blue, blue_themed, magenta, lw, lh, valid, lx, ly = out.stdout.split()[-13:]
    assert (int(w), int(h)) == (981, 416) and int(ops) > 20
    assert (int(iw), int(ih)) == (600, 240)                  # 300 x 120 at DPR 2
    assert int(blue) > 50                                    # Electra's BLUE in the frame
    assert int(blue_themed) < int(blue) // 4 and int(magenta) > 50   # the theme replaced it
    assert (int(lw), int(lh), valid) == (981, 416, "True")
    assert abs(int(lx) - 490) <= 1 and int(ly) == 208       # the middle, aspect kept

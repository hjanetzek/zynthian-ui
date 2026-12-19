"""The Grid layout's shapes (docs/qt-grid-layout.md "Shapes"): zynthian's controller screens
unpacked, one a row of 4 x 4 pages at fixed places; an Anton source's pages in its preset's layout
(mk2 6 x 6, Mini 4 x 2); the active set of one or two rows from the controller paging window
(zyngine.zynthian_ctrl_paging)."""

from types import SimpleNamespace

import pytest

from zyngine.zynthian_controller import zynthian_controller as Controller
from zyngui import zynthian_control_grid_data as gd
from zyngine import zynthian_ctrl_paging as paging
from zyngui import zynthian_grid_model as em

from tests.unit.test_anton_mini import Proc as AntonProc, MK2


def ctrl(symbol, **options):
    c = Controller(None, symbol, options or {"value_min": 0, "value_max": 127, "value": 64})
    c.is_dirty = False
    return c


class Proc:
    type = "MIDI Synth"
    eng_code = "XX"

    def __init__(self, name, screens):
        self.engine = SimpleNamespace(name=name)
        self.screens = dict(screens)
        self.screen = 0

    def get_ctrl_screens(self):
        return self.screens

    def get_ctrl_screen(self, title):
        return self.screens[title]

    def get_current_screen_index(self):
        return self.screen

    def set_current_screen_index(self, i):
        self.screen = i

    def get_name(self):
        return self.engine.name


def drums(n=6):
    """A synth of n screens: screen 1 short (2), screen 3 empty, screen 4 with a gap (None) in
    column 1, screen 2 an envelope, the rest 4 controllers"""
    screens = []
    for i in range(n):
        if i == 1:
            zs = [ctrl(f"s{i}_{k}") for k in range(2)]
        elif i == 2:
            zs = [ctrl(s, value_min=0.0, value_max=1.0, value=0.5) for s in ("attack", "decay", "sustain", "release")]
            for z in zs:
                z.group_symbol, z.group_name = "env", "Amp Env"
        elif i == 3:
            zs = []
        elif i == 4:
            zs = [ctrl("s4_0"), None, ctrl("s4_2")]
        else:
            zs = [ctrl(f"s{i}_{k}") for k in range(4)]
        screens.append((f"Page {i}", zs))
    return Proc("Drums", screens)


@pytest.fixture
def size(monkeypatch):
    """The controller paging size (the admin option; no driver announced)"""
    monkeypatch.setattr(paging, "_announced", {})

    def set_size(n):
        monkeypatch.setattr(paging, "_configured", n)
    set_size(4)
    return set_size


def model_with(proc, encoders=4):
    m = em.GridModel(None, 6, 6, encoders=encoders, pack=False)
    m._slots, m._chain = [em.GridSlot(em.SLOT_PROC, proc, proc.get_name())], None
    m.slot, m.page, m.row, m.window = 0, 0, 0, 0
    return m


def cells_of(page):
    """{(row, column): (symbols, span)} of a page's cells"""
    return {(c.row, c.column): ([z.symbol for z in c.zctrls], c.span) for c in page.cells}


# ---------------------------------------------------------------------------
# Rows: a screen a row, fixed places, no packing
# ---------------------------------------------------------------------------

def test_a_screen_a_row_four_rows_a_page():
    m = model_with(drums())
    pages = m.pages_of(0)
    assert len(pages) == 2
    assert [p.row_screens for p in pages] == [[0, 1, 2, 3], [4, 5]]
    assert [p.grid for p in pages] == [(4, 4), (4, 4)]
    assert [p.rows for p in pages] == [4, 2]
    assert all(p.screen_count == 6 for p in pages)


def test_short_screens_leave_gaps():
    m = model_with(drums())
    p0, p1 = m.pages_of(0)
    c0 = cells_of(p0)
    assert [c0[(0, k)][0] for k in range(4)] == [[f"s0_{k}"] for k in range(4)]
    # screen 1 (2 controllers) is not followed by screen 2's: columns 2, 3 stay empty
    assert (1, 2) not in c0 and (1, 3) not in c0 and c0[(1, 1)] == (["s1_1"], 1)
    # the envelope screen: one cell spanning its stages
    assert c0[(2, 0)] == (["attack", "decay", "sustain", "release"], 4)
    assert next(c for c in p0.cells if c.row == 2).kind == em.KIND_ENVELOPE
    # the empty screen: an empty row (no cells), still a row of the page
    assert not any(c.row == 3 for c in p0.cells)
    # a gap inside a screen keeps the places: column 1 empty, column 2 the screen's third
    c1 = cells_of(p1)
    assert c1[(0, 0)] == (["s4_0"], 1) and (0, 1) not in c1 and c1[(0, 2)] == (["s4_2"], 1)
    # labels: a row each, the screen's title
    assert [(r, t) for r, _f, _l, t in p0.labels] == [(0, "Page 0"), (1, "Page 1"), (2, "Page 2")]


def test_packing_is_the_default():
    m = em.GridModel(None, 6, 6, encoders=4)
    proc = drums()
    m._slots, m._chain = [em.GridSlot(em.SLOT_PROC, proc, "Drums")], None
    assert all(p.row_screens is None for p in m.pages_of(0))


def test_follow_and_screens_by_row():
    proc = drums()
    m = model_with(proc)
    m.follow(proc, 5)
    assert (m.page, m.row) == (1, 1)
    # the empty screen: its row (no cells)
    m.follow(proc, 3)
    assert (m.page, m.row) == (0, 3)
    assert m.row_screen(0, 0, 3) == 3 and m.row_screen(0, 1, 0) == 4 and m.row_screen(0, 1, 3) is None
    # a selection shows the row's screen
    m.row_select(1)
    assert proc.screen == 1
    m.slot_select(0)
    assert (m.page, m.row) == (0, 1)


def test_no_screens_one_empty_page():
    m = model_with(Proc("Empty", []))
    pages = m.pages_of(0)
    assert len(pages) == 1 and pages[0].empty


# ---------------------------------------------------------------------------
# Anton sources keep their preset's shape
# ---------------------------------------------------------------------------

def test_anton_mini_preset_4x2():
    m = model_with(AntonProc())
    pages = [p for p in m.pages_of(0) if p.kind == em.PAGE_CONTROLS]
    assert pages and all(p.native and p.grid == (4, 2) and p.row_screens is None for p in pages)


def test_anton_mk2_preset_6x6():
    m = model_with(AntonProc(views_file=MK2))
    pages = [p for p in m.pages_of(0) if p.kind == em.PAGE_CONTROLS]
    assert pages and all(p.native and p.grid is None and p.row_screens is None for p in pages)
    m.page = 0
    assert (m.columns, m.rows) == (6, 6)


# ---------------------------------------------------------------------------
# The active set: one row (paging 4), the window's two rows (paging 8)
# ---------------------------------------------------------------------------

def active_rows_of(m):
    return sorted({c.row for c in m.page_cells if m.cell_active(c)})


def test_paging_4_one_row(size):
    proc = drums()
    m = model_with(proc)
    m.follow(proc, 1)
    assert m.active_rows() == [1] and active_rows_of(m) == [1]


def test_paging_8_two_rows(size):
    size(8)
    proc = drums()
    m = model_with(proc)
    m.follow(proc, 1)
    assert m.active_rows() == [0, 1] and active_rows_of(m) == [0, 1]
    m.follow(proc, 2)
    # (the empty screen 3 has no cells: only the envelope's row lights)
    assert m.active_rows() == [2, 3] and active_rows_of(m) == [2]
    # the labels of both rows are active
    assert m.labels_active() == [False, False, True]


def test_paging_8_window_moves(size):
    size(8)
    proc = drums()
    m = model_with(proc)
    m.follow(proc, 0)
    assert paging.move_window(proc, 1) and proc.screen == 2
    m.follow(proc, proc.screen)
    assert (m.page, m.row, m.active_rows()) == (0, 2, [2, 3])
    # the window leaves the screen: the next 4 x 4 page
    assert paging.move_window(proc, 1) and proc.screen == 4
    m.follow(proc, proc.screen)
    assert (m.page, m.row, m.active_rows()) == (1, 0, [0, 1])
    assert not paging.move_window(proc, 1)      # the last window
    assert paging.move_window(proc, -2) and proc.screen == 0
    m.follow(proc, proc.screen)
    assert (m.page, m.row, m.active_rows()) == (0, 0, [0, 1])


def test_paging_8_odd_screen_count(size):
    size(8)
    proc = drums(5)
    m = model_with(proc)
    m.follow(proc, 4)
    assert (m.page, m.row, m.active_rows()) == (1, 0, [0])


def test_paging_size_from_a_driver(size):
    proc = drums()
    m = model_with(proc)
    m.follow(proc, 0)
    assert m.active_rows() == [0]
    paging.announce("jam", 8)
    try:
        assert m.active_rows() == [0, 1]
    finally:
        paging.withdraw("jam")
    assert m.active_rows() == [0]


def test_anton_pages_with_paging_8(size):
    """An mk2 page: one active row; a Mini page: the whole 4 x 2 (the window of 8, test_anton_mini)"""
    size(8)
    m = model_with(AntonProc(views_file=MK2))
    m.page = 0
    assert m.active_rows() == [m.row]
    m = model_with(AntonProc())
    m.page = 0
    assert m.active_rows() == [0, 1]


# ---------------------------------------------------------------------------
# The reported layout name (the Anton Pages option)
# ---------------------------------------------------------------------------

def test_reported_layout(monkeypatch):
    monkeypatch.delenv(gd.ANTON_PAGES_VAR, raising=False)
    assert gd.anton_pages() == "mk2" and gd.reported_layout("grid") == "grid44"
    monkeypatch.setenv(gd.ANTON_PAGES_VAR, "mini")
    assert gd.reported_layout("grid") == "grid44-mini"
    assert gd.reported_layout("v5") == "v5"
    assert gd.anton_pages("bogus") == "mk2"

"""Anton sources in their own placement (docs/qt-grid-layout.md "Native placement"): the
electra layout shows an Anton source's pages as the Electra does: each control at its mk2 grid
cell with its span, empty places empty, one zynthian page an Electra page, the controls' colours
and the page views' groups. Page views recorded with electra-one 6d0fe2e (Euclidean 1.2, every
page, with their groups: tests/unit/data/anton/euclidean-pages-native.json)."""

import json
import sys
from pathlib import Path

import pytest

from zyngine.zynthian_controller import zynthian_controller as Controller
import zyngine.zynthian_engine_anton  # noqa: F401 (the module)
from zyngui import zynthian_grid_model as em

DATA = Path(__file__).parent / "data" / "anton"


def ee():
    return sys.modules["zyngine.zynthian_engine_anton"]


class FakeEngine:
    def __init__(self, views_file="euclidean-pages-native.json", native=True):
        pages = json.loads((DATA / views_file).read_text())
        self.params, self.screens = ee().params_from_pages(pages)
        self.widgets = ee().widgets_from_pages(pages, self.params)
        self.native = ee().native_pages(pages, self.params, self.widgets) if native else []
        self.name = "Euclidean"

    def get_anton_widgets(self):
        return self.widgets

    def get_anton_pages(self):
        return self.native


class Proc:
    type = "MIDI Tool"
    eng_code = "AT"

    def __init__(self, **kw):
        self.engine = FakeEngine(**kw)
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


def pages_of(columns=6, rows=6, **kw):
    proc = Proc(**kw)
    return em.build_pages(em.GridSlot(em.SLOT_PROC, proc, "Euclidean"), None, columns, rows), proc


def grid(page):
    """{(row, column): name} of a page's cells"""
    return {(c.row, c.column): c.name for c in page.cells}


def test_one_page_an_anton_page():
    pages, _ = pages_of()
    assert [p.name for p in pages] == ["Patterns", "Config", "Ch 1-3", "Ch 4-6", "Ch 7-8", "Modulation"]
    assert all(p.native for p in pages)


def test_config_page_keeps_the_native_cells_and_gaps():
    pages, _ = pages_of()
    config = pages[1]
    g = grid(config)
    assert [g.get((0, k)) for k in range(6)] == ["CLK SRC", "OUT IFACE", "OUT PORT", "CLK OUT", "CLK IFACE", "CLK PORT"]
    # SNAPSHOTS ends after UNDO SAVE: the row's last place stays empty
    assert [g.get((4, k)) for k in range(6)] == ["BANK", "SLOT", "SAVE", "LOAD", "UNDO SAVE", None]
    # DIVISOR (a widget) at row 6 column 1; column 3 empty
    assert [g.get((5, k)) for k in range(6)] == ["DIVISOR", "DRUM PATTERN", None, "EXT RESET", "CLR OVR", "PANIC"]
    assert config.rows == 6 and len(config.cells) == 34


def test_colours_from_the_page_view():
    pages, _ = pages_of()
    config = pages[1]
    by = {c.name: c.color for c in config.cells}
    assert (by["SAVE"], by["LOAD"], by["UNDO SAVE"], by["PANIC"], by["CLR OVR"]) == \
        ("03A598", "F45C51", "F49500", "F45C51", "F45C51")
    assert [by[f"{i}: MIDI CH"] for i in range(1, 9)] == \
        ["529DEC", "03A598", "F49500", "C44795", "F45C51", "8BC34A", "FFC107", "9C27B0"]


def test_page_groups_from_the_page_view():
    view = {"groups": [
        {"id": 1, "name": "SHOWN", "color": "f45c51", "variant": "highlighted", "visible": True,
         "bounds": [181, 6, 325, 16], "cell": {"row": 1, "column": 2}, "span": {"columns": 2, "rows": 1}},
        {"id": 2, "name": "HIDDEN", "visible": False, "cell": {"row": 1, "column": 1}, "span": {"columns": 1, "rows": 1}},
        {"id": 3, "name": " ", "visible": True, "cell": {"row": 2, "column": 1}, "span": {"columns": 1, "rows": 1}},
        {"id": 4, "name": "FRAME", "variant": "odd", "bounds": [14, 186, 659, 171]},   # no cell: from the bounds
    ]}
    assert ee().page_groups(view) == [
        {"name": "SHOWN", "color": "F45C51", "variant": "highlighted", "row": 0, "column": 1, "columns": 2, "rows": 1},
        {"name": "FRAME", "color": "FFFFFF", "variant": "default", "row": 2, "column": 0, "columns": 4, "rows": 2}]
    assert ee().page_groups({}) == []


def test_groups_on_the_config_page():
    pages, _ = pages_of()
    groups = {g["name"]: (g["row"], g["column"], g["columns"], g["rows"]) for g in pages[1].groups}
    assert groups["CLOCK IN"] == (0, 1, 2, 1)
    assert groups["MIDI OUT"] == (0, 4, 2, 1)
    assert groups["SNAPSHOTS"] == (4, 0, 5, 1)
    assert groups["GLOBAL DIVISOR"] == (5, 0, 1, 1)
    # a label spanning rows: a frame around the MIDI channels (rows 3 and 4)
    assert groups["PATTERN MIDI CHANNELS"] == (2, 0, 4, 2)
    assert (5, 0, 0, "GLOBAL DIVISOR") in pages[1].labels


@pytest.mark.parametrize("bounds,place", [
    ([181, 6, 325, 16], (0, 1, 2, 1)),
    ([14, 456, 158, 16], (5, 0, 1, 1)),
    ([14, 186, 659, 171], (2, 0, 4, 2)),
    ([14, 366, 826, 16], (4, 0, 5, 1)),
    (None, None),
])
def test_group_place(bounds, place):
    assert ee().group_place(bounds) == place


def test_patterns_widget_at_its_cell():
    pages, proc = pages_of()
    patterns = pages[0]
    w = next(c for c in patterns.cells if c.is_widget and c.name == "PATTERNS")
    assert (w.row, w.column, w.span, w.rows) == (0, 0, 6, 5)
    assert w.engine is proc.engine and w.color == "FFFFFF"
    g = grid(patterns)
    assert [g.get((5, k)) for k in range(6)] == ["TEMPO", "LOOP", "HUMANIZE", "QUICK MODE", "RUN", "RESET"]


def test_ch_page_cells_and_gaps():
    pages, _ = pages_of()
    ch = pages[2]
    g = grid(ch)
    assert g.get((1, 5)) is None and g.get((3, 5)) is None and g.get((1, 0)) == "DIVISOR"
    assert {c.color for c in ch.cells if c.row in (0, 1) and c.name != "LOGIC"} == {"529DEC"}


def test_encoders_skip_empty_places_and_rows():
    pages, proc = pages_of()
    m = em.GridModel(None, 6, 6, encoders=4)
    slot = em.GridSlot(em.SLOT_PROC, proc, "Euclidean")
    slot.pages = pages
    m._slots, m._chain = [slot], None
    m.slot, m.page, m.row, m.window = 0, 1, 4, 1
    # the SNAPSHOTS row's second window: UNDO SAVE, then nothing
    zs = m.encoder_zctrls()
    assert zs[0] is proc.controllers_dict["e69"] and zs[1] is None
    # row stepping on the Config page visits rows and windows with controllers
    stops = [st[2:] for st in m._stops() if st[:2] == (0, 1)]
    assert stops == [(r, w) for r in range(6) for w in range(2)]


def test_tall_cells_have_their_knob_on_the_first_row():
    pages, proc = pages_of(views_file="sendlfo-pages.json")
    m = em.GridModel(None, 6, 6)
    slot = em.GridSlot(em.SLOT_PROC, proc, "Send LFO")
    slot.pages = pages
    m._slots, m._chain = [slot], None
    m.slot, m.page = 0, 0
    rate = next(c for c in pages[0].cells if c.name == "RATE Hz")
    assert (rate.row, rate.column, rate.rows) == (0, 0, 2)
    assert m.zctrl_at(0) is rate.zctrl and m.zctrl_at(6) is None
    # rows of the page: 0 (tall controls, the scope widget), 3, 5
    assert sorted({st[2] for st in m._stops()}) == [0, 3, 5]


def test_other_grids_and_engines_keep_the_packing():
    pages, _ = pages_of(4, 2)
    assert not any(p.native for p in pages)
    pages, _ = pages_of(native=False)
    assert not any(p.native for p in pages)


def model_on(page, row, window=0, encoders=4, views_file="euclidean-pages-native.json", name="Euclidean"):
    pages, proc = pages_of(views_file=views_file)
    m = em.GridModel(None, 6, 6, encoders=encoders)
    slot = em.GridSlot(em.SLOT_PROC, proc, name)
    slot.pages = pages
    m._slots, m._chain = [slot], None
    m.slot, m.page, m.row, m.window = 0, page, row, window
    return m


def test_active_set_on_a_native_page():
    m = model_on(1, 0)                      # Config, row 1, columns 0-3
    assert {c.name for c in m.active_cells()} == {c.name for c in m.cells if c.row == 0 and c.column < 4}
    groups = dict(zip([g["name"] for g in m.current_page.groups], m.labels_active()))
    assert groups["CLOCK IN"] and not groups["MIDI OUT"] and not groups["SNAPSHOTS"]
    # the frame over rows 3-4: active on either row, not elsewhere
    assert not groups["PATTERN MIDI CHANNELS"]
    for row in (2, 3):
        m.row = row
        assert dict(zip([g["name"] for g in m.current_page.groups], m.labels_active()))["PATTERN MIDI CHANNELS"]
    m.row, m.window = 0, 1
    groups = dict(zip([g["name"] for g in m.current_page.groups], m.labels_active()))
    assert groups["MIDI OUT"] and not groups["CLOCK IN"]


def test_tall_widget_is_active_as_a_whole_on_its_rows():
    m = model_on(0, 0)                      # Patterns: PATTERNS spans rows 0-4
    patterns = next(c for c in m.cells if c.is_widget and c.name == "PATTERNS")
    for row in range(5):
        for window in (0, 1):
            m.row, m.window = row, window
            assert m.cell_active(patterns)
            assert m.active_cells() == [patterns]
    m.row, m.window = 5, 0
    assert not m.cell_active(patterns)
    assert [c.name for c in m.active_cells()] == ["TEMPO", "LOOP", "HUMANIZE", "QUICK MODE"]


def test_tall_controls_of_send_lfo():
    m = model_on(0, 0, encoders=6, views_file="sendlfo-pages.json", name="Send LFO")
    rate = next(c for c in m.cells if c.name == "RATE Hz")
    m.row = 1                               # the tall cells' second row: still lit as a whole
    assert m.cell_active(rate)
    m.row = 3
    assert not m.cell_active(rate)


def test_selecting_an_empty_row_stays_on_its_page():
    """A gap row of a native page (no cells): selecting it shows the page's screen (its nearest
    row's), not the slot's first one, and following that screen keeps the empty row: the Grid
    doesn't jump back to the first page (the user's Acid Machine setup page)"""
    m = model_on(0, 0)
    pages = m.pages
    # a later page with controllers on several rows; the cells of one middle row taken out: a gap
    # like the Acid Machine setup page's empty rows
    p = next(k for k, pg in enumerate(pages) if k > 0 and len({c.row for c in pg.cells}) >= 3)
    page = pages[p]
    rows = sorted({c.row for c in page.cells if c.rows == 1})
    row = rows[len(rows) // 2]
    page.cells = [c for c in page.cells if not c.row <= row < c.row + c.rows]
    hit = (p, row, page)
    p, row, page = hit
    shown = []
    m.on_screen = lambda slot, screen: shown.append(screen)
    m.page_select(p)
    assert m.page == p
    shown.clear()
    assert m.row_select(row)
    assert m.page == p and m.row == row
    assert shown and any(shown[-1] in c.screens for c in page.cells)
    # zynthian then shows that screen: the empty row stays active
    assert not m.follow(m.slots[0].processor, shown[-1])
    assert m.page == p and m.row == row

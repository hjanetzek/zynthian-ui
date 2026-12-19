"""Electra One Mini presets in the Lua Sources (Anton) engine and the Grid layouts (API 11;
docs/anton-engine.md "Mini presets", docs/qt-grid-layout.md "Mini presets"): a Mini preset's
pages in their own 4 x 2 grid in either layout (cells, spans, a tall widget, empty rows, an empty
page), its four context buttons below the grid, knob pushes to its switch callbacks
(anton_switch_control, API 12), the Grid following the source's own page switches
(ANTON_VIEW_PAGE_SWITCHED, API 12), the layout option (auto / mk2 / mini, applied with anton_source_layout before
each load, kept in the snapshot; Auto following chain control's Grid with Anton Pages "mini"), and mk2 presets unchanged. Page views: anton-ctrl's
Grid_Test_Mini and Grid_Test (tests/unit/data/anton, GPL-3.0-only test data, README); the
library is tests/unit/test_anton_engine.py's fake."""

import json
import sys
import threading
from pathlib import Path

import pytest

from zyngine.zynthian_controller import zynthian_controller as Controller
from zyngui import zynthian_control_grid_data as gd
from zyngui import zynthian_grid_model as em
from tests.unit.test_anton_engine import add_processor, drain_worker, el, lib, poll, preset, wait_for  # noqa: F401 (fixture)

DATA = Path(__file__).parent / "data" / "anton"
MINI = "grid-test-mini-pages-native.json"
MK2 = "grid-test-pages-native.json"


def ee():
    return sys.modules["zyngine.zynthian_engine_anton"]


class FakeEngine:
    """The engine as the Grid model sees it: recorded page views, pushes recorded"""

    def __init__(self, views_file=MINI, name="Grid Test Mini"):
        pages = json.loads((DATA / views_file).read_text())
        self.params, self.screens = ee().params_from_pages(pages)
        self.widgets = ee().widgets_from_pages(pages, self.params)
        self.native = ee().native_pages(pages, self.params, self.widgets)
        self.name = name
        self.widget_lock = threading.Lock()
        self.switches = []      # (control, pot, down)
        self.watches = []
        self.touches = []
        self.pots = []
        self.custom_gui_fpath = None

    def refresh_custom_gui(self):
        pass

    def get_anton_widgets(self):
        return self.widgets

    def get_anton_pages(self):
        return self.native

    def ctrl_page_windows(self, processor, size):
        return ee().zynthian_engine_anton.ctrl_page_windows(self, processor, size)

    def page_screens(self, page):
        by_symbol = {p.symbol: p for p in self.params}
        return [i for i, (_t, syms) in enumerate(self.screens) if any(by_symbol[x].page_id == page for x in syms)]

    def switch_control(self, control, pot, down):
        self.switches.append((control, pot, bool(down)))
        return True

    def widget_watch(self, control, on=True):
        self.watches.append((control, bool(on)))
        return True

    def widget_frame(self, control):
        return b"", 0

    def widget_touch(self, control, event, x, y, touch_id=0):
        self.touches.append((control, event))

    def widget_pot(self, control, pot, event, delta=0, fine=False, steps=None):
        self.pots.append((control, pot, event, delta))


class Proc:
    type = "MIDI Tool"
    eng_code = "AT"

    def __init__(self, name="mini", chain=None, pid=1, views_file=None):
        views_file = views_file or (MK2 if name == "mk2" else MINI)
        self.engine = FakeEngine(views_file, "Grid Test" if views_file == MK2 else "Grid Test Mini")
        self.engine.processor = self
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


def model_of(columns=6, rows=6, encoders=4, views_file=MINI):
    proc = Proc(views_file=views_file)
    m = em.GridModel(None, columns, rows, encoders=encoders)
    slot = em.GridSlot(em.SLOT_PROC, proc, proc.engine.name)
    m._slots, m._chain = [slot], None
    m.slot, m.page, m.row, m.window = 0, 0, 0, 0
    return m, proc


def places(page):
    """{(row, column): (name, span, rows)} of a page's cells"""
    return {(c.row, c.column): (c.name, c.span, c.rows) for c in page.cells}


# ---------------------------------------------------------------------------
# The engine's native pages: grid and buttons
# ---------------------------------------------------------------------------

def test_native_pages_carry_the_mini_grid_and_its_buttons():
    eng = FakeEngine()
    main = eng.native[0]
    assert main["grid"] == {"columns": 4, "rows": 2, "device": "mini"}
    # the context buttons are not grid controls; the hidden control is left out
    assert [c["name"] for c in main["controls"]] == ["Wide", "Wave", "Scope", "Tune", "Depth"]
    assert [b["name"] if b else None for b in main["buttons"]] == ["Run", "Tap", "Mode", "Next"]
    assert [b["pot"] for b in main["buttons"]] == [9, 10, 11, 12]
    assert [b["switch"] for b in main["buttons"]] == [False, False, True, False]
    scope = next(c for c in main["controls"] if c["name"] == "Scope")
    assert scope["switch"] and scope["pot"] == 4 and scope["widget"]
    # the label band over the buttons is no group of the grid
    assert [g["name"] for g in main["groups"]] == ["Osc"]
    assert eng.native[2]["buttons"][0]["name"] == "L Pad" and eng.native[2]["buttons"][1:] == [None] * 3
    assert eng.native[3]["buttons"] == [None] * 4 and eng.native[3]["controls"] == []


def test_mk2_native_pages_have_no_buttons():
    eng = FakeEngine(MK2, "Grid Test")
    assert all(p["grid"]["device"] == "mk2" and p["buttons"] is None for p in eng.native)
    assert all(not c["switch"] for p in eng.native for c in p["controls"])


def test_project_layouts(tmp_path):
    dual = tmp_path / "dual.eproj"
    dual.write_text(json.dumps({"schemaVersion": 3, "layouts": [
        {"targetDevice": "mini", "slots": [{"id": 1}]}, {"targetDevice": "mk2", "slots": [{"id": 1}]},
        {"targetDevice": "keyboard", "slots": []}]}))
    mini = tmp_path / "mini.eproj"
    mini.write_text(json.dumps({"schemaVersion": 3, "layouts": [
        {"targetDevice": "mini", "slots": [{"id": 1}]}, {"targetDevice": "mk2", "slots": []}]}))
    old = tmp_path / "old.eproj"
    old.write_text(json.dumps({"schemaVersion": 2, "layout": {"tagetDevice": "mini"}}))
    epr = tmp_path / "x.epr"
    epr.write_text(json.dumps({"version": 2, "name": "x"}))
    assert ee().project_layouts(str(dual)) == ["mk2", "mini"]
    assert ee().project_layouts(str(mini)) == ["mini"]
    assert ee().project_layouts(str(old)) == ["mini"]
    assert ee().project_layouts(str(epr)) == ["mk2"]
    assert ee().project_layouts(str(tmp_path / "none.eproj")) == []


# ---------------------------------------------------------------------------
# The Grid model: Mini pages in their own 4 x 2 grid in both layouts
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("size", [(6, 6), (4, 2)])
def test_mini_pages_in_their_own_grid(size):
    m, _ = model_of(*size)
    pages = m.pages
    assert [p.name for p in pages] == ["Main", "Upper", "Lower", "Empty", "Lanes"][:len(pages)]
    assert all(p.grid == (4, 2) and p.mini for p in pages[:4])
    main, upper, lower, empty = pages[:4]
    assert places(main) == {(0, 0): ("Wide", 2, 1), (0, 2): ("Wave", 1, 1), (0, 3): ("Scope", 1, 2),
                            (1, 0): ("Tune", 1, 1), (1, 1): ("Depth", 1, 1)}
    assert next(c for c in main.cells if c.name == "Scope").is_widget
    assert [b.name if b else None for b in main.buttons] == ["Run", "Tap", "Mode", "Next"]
    assert [b.kind for b in main.buttons] == [gd.KIND_TOGGLE, gd.KIND_TRIGGER, "integer", gd.KIND_TRIGGER]
    assert [c.name for c in upper.cells] == ["U1", "U2", "U3", "U4"] and {c.row for c in upper.cells} == {0}
    assert {c.row for c in lower.cells} == {1} and [b.name if b else None for b in lower.buttons] == \
        ["L Pad", None, None, None]
    # a Mini page shows its whole grid (an empty row too); the empty page none
    assert (main.rows, upper.rows, lower.rows) == (2, 2, 2)
    assert empty.empty and not empty.cells and empty.rows == 0
    # the model's geometry is the page's
    assert (m.columns, m.rows, m.encoders, m.windows) == (4, 2, 4, 1)


def test_encoders_on_a_mini_page_and_the_rows_they_stop_at():
    m, _ = model_of(6, 6, encoders=4)
    assert [m.encoder_pos(i) for i in range(4)] == [0, 1, 2, 3]
    names = [m.zctrl_at(m.encoder_pos(i)) for i in range(4)]
    assert names[0].name == "Wide" and names[1] is None and names[2].name == "Wave"
    # the tall widget's knob: pot 4 on its upper row, none on the lower (pot 8 isn't its input)
    cell, pot = m.encoder_widget(3)
    assert cell.name == "Scope" and pot == 4
    m.row = 1
    assert m.encoder_widget(3) == (None, None)
    m.row = 0
    stops = [(s[1], s[2], s[3]) for s in m._stops()]
    assert stops[:5] == [(0, 0, 0), (0, 1, 0), (1, 0, 0), (2, 1, 0), (3, 0, 0)]
    # no encoder window past the Mini's 4 columns, without a kit (an encoder a column) too
    m2, _ = model_of(6, 6, encoders=None)
    assert (m2.encoders, m2.windows) == (4, 1)


def test_mk2_presets_keep_the_6x6_grid():
    m, _ = model_of(6, 6, views_file=MK2)
    assert all(p.grid is None and p.buttons is None for p in m.pages)
    assert (m.columns, m.rows, m.encoders, m.windows) == (6, 6, 4, 2)
    assert m.buttons == []
    # an mk2 preset in the 4 x 2 layout: packed rows, as before
    m4, _ = model_of(4, 2, views_file=MK2)
    assert not any(p.native for p in m4.pages)


# ---------------------------------------------------------------------------
# Controller paging 8: a Mini page is the window of 8
# ---------------------------------------------------------------------------

@pytest.fixture
def size(monkeypatch):
    """The controller paging size (the admin option; no driver announced)"""
    from zyngine import zynthian_ctrl_paging as paging
    monkeypatch.setattr(paging, "_announced", {})

    def set_size(n):
        monkeypatch.setattr(paging, "_configured", n)
    set_size(4)
    return set_size


def test_paging_4_lights_one_row_of_a_mini_page(size):
    m, proc = model_of()
    assert m.active_rows() == [0]
    m.row_select(1)
    assert m.active_rows() == [1]


def test_paging_8_lights_the_whole_mini_page(size):
    size(8)
    m, proc = model_of()
    assert m.active_rows() == [0, 1]
    assert {c.row for c in m.active_cells()} == {c.row for c in m.page_cells}
    m.row_select(1)         # the encoders' row moves, the window stays the page
    assert m.active_rows() == [0, 1] and m.row == 1


def test_paging_8_windows_are_the_mini_pages(size):
    from zyngine import zynthian_ctrl_paging as paging
    m, proc = model_of()
    eng = proc.engine
    pages = [eng.page_screens(np["page_id"]) for np in eng.native]
    count = len(eng.screens)
    # paging 4: a screen a window, as before
    assert paging.processor_windows(proc) == [[i] for i in range(count)]
    size(8)
    expected = sorted([w for w in pages if w], key=lambda w: w[0])
    assert paging.processor_windows(proc) == expected
    # (the Main page holds more than two screens: its pots and its context buttons)
    assert len(expected[0]) > 2
    proc.screen = expected[0][-1]
    assert paging.processor_window(proc) == expected[0]
    zs = paging.window_zctrls(proc)
    screens = list(proc.get_ctrl_screens().values())
    assert zs == [z for i in expected[0] for z in screens[i]]


def test_paging_8_ctrl_page_steps_the_mini_pages(size):
    from zyngine import zynthian_ctrl_paging as paging
    size(8)
    m, proc = model_of()
    windows = paging.processor_windows(proc)
    assert paging.move_window(proc, 1) and proc.screen == windows[1][0]
    m.follow(proc, proc.screen)
    assert m.pages[m.page].page_id == m.pages[1].page_id and m.active_rows() == [0, 1]
    assert paging.move_window(proc, index=len(windows) - 1) and proc.screen == windows[-1][0]
    assert not paging.move_window(proc, 1)
    assert paging.move_window(proc, -len(windows)) and proc.screen == 0
    m.follow(proc, 0)
    assert m.page == 0


def test_an_mk2_source_keeps_the_aligned_windows(size):
    from zyngine import zynthian_ctrl_paging as paging
    size(8)
    m, proc = model_of(views_file=MK2)
    count = len(proc.engine.screens)
    assert paging.processor_windows(proc) == paging.aligned_windows(count, 8)
    assert m.active_rows() == [m.row]


def test_following_a_screen_of_buttons_only_shows_their_page():
    m, proc = model_of()
    main = m.pages[0]
    next_screen = next(b.screen for b in main.buttons if b is not None and b.name == "Next")
    assert not any(next_screen in c.screens for p in m.pages for c in p.cells)
    m.page_select(1)
    assert m.follow(proc, next_screen) and m.page == 0


# ---------------------------------------------------------------------------
# Following the source's own page switches (ANTON_VIEW_PAGE_SWITCHED, API 12)
# ---------------------------------------------------------------------------

def test_the_grid_follows_a_page_switch_of_the_shown_source():
    m, proc = model_of()
    eng = proc.engine
    assert [p.page_id for p in m.pages][:4] == [1, 2, 3, 4]
    # Main row 1 -> Lower: Lower has row 1, the row stays
    m.row_select(1)
    assert m.follow_source_page(eng, 3) and (m.page, m.row) == (2, 1)
    assert proc.screen == m.row_screen(0, 2, 1)       # zynthian shows the page's screen
    # -> Upper: no row 1 there, its first row
    assert m.follow_source_page(eng, 2) and (m.page, m.row) == (1, 0)
    # the page shown already: nothing
    assert not m.follow_source_page(eng, 2)
    # the empty page, then back to Main
    assert m.follow_source_page(eng, 4) and m.page == 3
    assert m.follow_source_page(eng, 1) and (m.page, m.row) == (0, 0)
    # a page the model hasn't (hidden): nothing
    assert not m.follow_source_page(eng, 9) and m.page == 0


def test_the_grid_doesnt_follow_another_source_or_on_the_lanes_page():
    m, proc = model_of()
    other = FakeEngine()
    assert not m.follow_source_page(other, 2) and m.page == 0
    m.pages.append(em.GridPage("Lanes", kind=em.PAGE_LANES, processor=proc))
    m.page_select(len(m.pages) - 1)
    lanes = m.page
    assert not m.follow_source_page(proc.engine, 2) and m.page == lanes


def test_packed_pages_follow_to_the_rows_of_the_source_page():
    """An mk2 preset in the 4 x 2 layout (packed rows): the first row holding a screen of the page"""
    m, proc = model_of(4, 2, views_file=MK2)
    eng = proc.engine
    screens = eng.page_screens(3)
    assert screens and not any(p.native for p in m.pages)
    assert m.follow_source_page(eng, 3)
    assert any(set(c.screens) & set(screens) for c in m.cells if c.row == m.row)
    # the active row holds the page already: it stays
    here = (m.page, m.row)
    assert not m.follow_source_page(eng, 3) and (m.page, m.row) == here


# ---------------------------------------------------------------------------
# Pushes and the context buttons
# ---------------------------------------------------------------------------

def test_push_targets_are_the_controls_with_switch_callbacks():
    m, proc = model_of()
    eng = proc.engine
    assert m.push_target(3) == (eng, 3, 4)          # Scope's upper row: its knob
    assert m.push_target(7) == (eng, 3, 4)          # its lower row: its only knob
    assert m.push_target(0) is None                 # Wide: no switch callback
    assert m.push_send(m.push_target(3), True) and m.push_send(m.push_target(3), False)
    assert eng.switches == [(3, 4, True), (3, 4, False)]


def test_context_buttons_press_pads_toggles_and_switches():
    m, proc = model_of()
    eng = proc.engine
    presses = []
    for z in proc.controllers_dict.values():
        z.engine = eng
    eng.send_controller_press = lambda z, on: presses.append((z.symbol, on))
    eng.send_controller_value = lambda z: None
    run, tap, mode, nxt = m.buttons
    # a toggle switches on the press, not on the release
    assert run.zctrl.value == 0
    assert m.button_press(0, True) is run.zctrl and run.zctrl.value == 1
    assert m.button_press(0, False) is None and run.zctrl.value == 1
    # a momentary pad is held while pressed
    m.button_press(1, True)
    m.button_press(1, False)
    assert presses == [(tap.zctrl.symbol, True), (tap.zctrl.symbol, False)]
    # a switch callback hears the press and the release on its pot (11); its value stays
    value = mode.zctrl.value
    m.button_press(2, True)
    m.button_press(2, False)
    assert eng.switches == [(8, 11, True), (8, 11, False)] and mode.zctrl.value == value
    # no button there
    m.page_select(2)
    assert m.button(1) is None and m.button_press(1, True) is None


def test_context_button_pad_with_switch_callback_only_pushed():
    """A pad with a switch callback (Euclid Drums' Mute, Prev, Next; Step Seq's Multi...): only
    pushed, not pressed as a pad too (the preset acts on either: both would act twice)"""
    m, proc = model_of()
    eng = proc.engine
    presses = []
    eng.send_controller_press = lambda z, on: presses.append((z.symbol, on))
    eng.send_controller_value = lambda z: None
    run, tap, _mode, _next = m.buttons
    for z in (run.zctrl, tap.zctrl):
        z.engine = eng
    for b, pot in ((run, 9), (tap, 10)):
        pushed = em.GridButton(b.slot, pot, b.control, b.name, b.zctrl, b.kind, switch=True, engine=eng)
        assert em.GridModel.press_button(pushed, True) is None
        assert em.GridModel.press_button(pushed, False) is None
    assert eng.switches == [(6, 9, True), (6, 9, False), (7, 10, True), (7, 10, False)]
    assert run.zctrl.value == 0 and presses == []


# ---------------------------------------------------------------------------
# The engine: device, pushes (anton_switch_control), the layout option
# ---------------------------------------------------------------------------

def mini_project(tmp_path, name="Dual", layouts=("mk2", "mini")):
    fpath = tmp_path / f"{name}.eproj"
    fpath.write_text(json.dumps({"schemaVersion": 3, "layouts": [
        {"targetDevice": d, "slots": [{"id": 1}] if d in layouts else []} for d in ("mini", "mk2")]}))
    return [str(fpath), 0, name, "eproj", fpath.name]


def calls(lib, name):
    return [c[2] for c in lib["ze"].calls if c[0] == name]


def test_a_mini_presets_device_and_pushes_by_control_id(lib, tmp_path):
    engine = lib["make"]()
    processor = add_processor(engine)
    assert engine.set_preset(processor, preset(tmp_path, "Grid_Test_Mini"))
    assert engine.device == "mini" and engine.current_page == 1
    assert engine.get_anton_pages()[0]["grid"]["device"] == "mini"
    # a push: anton_switch_control (API 12) with the control's id and its pot, queued
    assert engine.switch_control(8, 11, True) and engine.switch_control(8, 11, False)
    slot = engine.lib_slot
    ze = lib["ze"]
    assert ze.control_switches == [(slot, 8, 11, True, 0), (slot, 8, 11, False, 0)]
    assert ze.switches == []                    # (no anton_switch_pot any more)
    # a pot out of range: not sent
    assert not engine.switch_control(8, 13, True) and len(ze.control_switches) == 2


def test_a_push_reaches_a_control_of_another_page(lib, tmp_path):
    """The script switched to page 2: Mode (page 1, its context button pot 11) still gets the
    push by its id, and the current page stays"""
    engine = lib["make"]()
    processor = add_processor(engine)
    assert engine.set_preset(processor, preset(tmp_path, "Grid_Test_Mini"))
    ze, slot = lib["ze"], engine.lib_slot
    ze.script_switch_page(slot, 2)
    poll()
    assert engine.switch_control(8, 11, True) and engine.switch_control(8, 11, False)
    assert ze.control_switches == [(slot, 8, 11, True, 0), (slot, 8, 11, False, 0)]
    assert ze.pages(slot)["current"] == 2 and not [v for v in ze.views if v[1] == 2]


@pytest.mark.parametrize("code", [-1, -6])
def test_a_refused_push_is_logged_not_raised(lib, tmp_path, caplog, code):
    engine = lib["make"]()
    processor = add_processor(engine)
    assert engine.set_preset(processor, preset(tmp_path, "Grid_Test_Mini"))
    lib["ze"].switch_error = code               # EINVAL, EREFUSED
    with caplog.at_level("DEBUG"):
        assert engine.switch_control(8, 11, True) is False
    assert "refused" in caplog.text


def test_page_switches_reach_the_engine_and_its_listeners(lib, tmp_path, monkeypatch):
    heard = []
    monkeypatch.setattr(ee(), "page_listeners", [lambda eng, page: heard.append((eng, page))])
    engine = lib["make"]()
    processor = add_processor(engine)
    assert engine.set_preset(processor, preset(tmp_path, "Grid_Test_Mini"))
    ze, slot = lib["ze"], engine.lib_slot
    poll()
    drain_worker()
    assert heard == []                          # (a load gives none)
    ze.script_switch_page(slot, 3)
    poll()
    assert engine.current_page == 3 and heard == [(engine, 3)]
    # the screens of a page: Lower's controllers
    lower = engine.page_screens(3)
    assert lower and all(t.startswith("Lower") for t in [engine._ctrl_screens[i][0] for i in lower])
    assert engine.page_screens(9) == []
    # a ring overflow (the event lost): the resync reads anton_pages and reports the page
    ze.sources[slot]["current"] = 2
    ze.overflow["view"] = True
    poll()
    drain_worker()
    assert engine.current_page == 2 and heard[-1] == (engine, 2)


def test_zynthians_own_page_selection_switches_no_source_page(lib, tmp_path, monkeypatch):
    """The Grid's page selection shows zynthian screens and reads page views: the source's current
    page stays, no PAGE_SWITCHED comes back (no loop)"""
    heard = []
    monkeypatch.setattr(ee(), "page_listeners", [lambda eng, page: heard.append(page)])
    engine = lib["make"]()
    processor = add_processor(engine)
    assert engine.set_preset(processor, preset(tmp_path, "Grid_Test_Mini"))
    poll()
    ze, slot = lib["ze"], engine.lib_slot
    m = em.GridModel(None, 4, 2, encoders=4)
    m._slots, m._chain = [em.GridSlot(em.SLOT_PROC, processor, "mini")], None
    m.slot, m.page = 0, 0
    before = len(ze.calls)
    for n in (1, 2, 3, 0):
        m.page_select(n)
    poll()
    assert {c[0] for c in ze.calls[before:]} <= {"pages", "page_view"}
    assert ze.pages(slot)["current"] == 1 and not [v for v in ze.views if v[1] == 2] and heard == []


def test_the_layout_is_set_before_every_load(lib, tmp_path):
    engine = lib["make"]()
    processor = add_processor(engine)
    dual = mini_project(tmp_path)
    assert engine.set_preset(processor, dual)
    processor.preset_info = dual
    slot = engine.lib_slot
    assert calls(lib, "source_layout")[-1] == (slot, "auto") and lib["ze"].loaded_layouts[slot] == "mk2"
    assert engine.device == "mk2"
    assert [k for k, _, ok in engine.get_layout_options() if ok] == ["auto", "mk2", "mini"]
    # Mini: loaded again with its Mini layout
    assert engine.set_source_layout(processor, "mini") == ""
    assert calls(lib, "source_layout")[-1] == (slot, "mini") and lib["ze"].loaded_layouts[slot] == "mini"
    assert engine.device == "mini" and engine.get_anton_pages()[0]["buttons"] is not None
    names = [c[0] for c in lib["ze"].calls if c[0] in ("source_layout", "source_load")]
    assert names[-2:] == ["source_layout", "source_load"]
    # a layout the preset hasn't: refused, nothing loaded
    mini_only = mini_project(tmp_path, "MiniOnly", ("mini",))
    assert engine.set_preset(processor, mini_only)
    processor.preset_info = mini_only
    assert engine.set_source_layout(processor, "mk2") == "the preset has no mk2 layout"
    assert engine.source_layout == "mini"
    assert engine.set_source_layout(processor, "nonsense").startswith("no layout")


def test_a_layout_the_project_lacks_falls_back_to_its_own(lib, tmp_path):
    engine = lib["make"]()
    processor = add_processor(engine)
    engine.source_layout = "mk2"        # (a snapshot's, the preset since changed)
    assert engine.set_preset(processor, mini_project(tmp_path, "MiniOnly", ("mini",)))
    slot = engine.lib_slot
    assert calls(lib, "source_layout")[-2:] == [(slot, "mk2"), (slot, "auto")]
    assert lib["ze"].loaded_layouts[slot] == "mini" and engine.lib_loaded


def test_the_layout_round_trips_in_the_snapshot(lib, tmp_path):
    engine = lib["make"]()
    processor = add_processor(engine)
    dual = mini_project(tmp_path)
    assert engine.set_preset(processor, dual)
    processor.preset_info = dual
    assert "zynthian_layout" not in engine.get_plugin_state(processor)    # auto: the default
    engine.set_source_layout(processor, "mini")
    state = json.loads(json.dumps(engine.get_plugin_state(processor)))
    assert state["zynthian_layout"] == "mini"

    # another processor restores it: the layout is its own again, applied to its loads
    other = lib["make"]("anton-02")
    proc2 = add_processor(other, 8)
    assert other.set_plugin_state(proc2, state)
    assert other.source_layout == "mini"
    assert calls(lib, "source_layout")[-1] == (other.lib_slot, "mini")
    written = json.loads(Path(other.instance_dir, "state.json").read_text())
    assert "zynthian_layout" not in written
    assert other.set_preset(proc2, dual)
    assert lib["ze"].loaded_layouts[other.lib_slot] == "mini"
    # a snapshot without one: auto
    state.pop("zynthian_layout")
    assert other.set_plugin_state(proc2, state) and other.source_layout == "auto"


# Auto follows chain control's layout: the Grid with Anton Pages "mini" loads a project's Mini layout

@pytest.fixture
def grid_layout(monkeypatch):
    """Chain control's layout as its screen reports it (shared_selection, the signal); none
    reported at first, nothing configured"""
    monkeypatch.setattr(gd.shared_selection, "_grid_layout", None)
    monkeypatch.delenv("ZYNTHIAN_QT_CONTROL_LAYOUT", raising=False)
    return gd.shared_selection.report_grid_layout


def loads(lib, slot):
    return [a for name, _t, a in lib["ze"].calls if name == "source_load" and a[0] == slot]


def auto_title(engine):
    return engine.get_layout_options()[0][1]


@pytest.mark.parametrize("layout, dual, mk2_only", [
    ("grid44-mini", ("mini", "mini", "Auto (Mini)"), ("auto", "mk2", "Auto (mk2)")),
    ("grid44", ("auto", "mk2", "Auto (mk2)"), ("auto", "mk2", "Auto (mk2)")),
    ("v5", ("auto", "mk2", "Auto (mk2)"), ("auto", "mk2", "Auto (mk2)")),
])
def test_auto_resolves_per_chain_controls_layout(lib, tmp_path, grid_layout, layout, dual, mk2_only):
    grid_layout(layout)
    engine = lib["make"]()
    processor = add_processor(engine)
    slot = engine.lib_slot
    for preset, (passed, loaded, title) in ((mini_project(tmp_path), dual),
                                            (mini_project(tmp_path, "Mk2Only", ("mk2",)), mk2_only)):
        assert engine.set_preset(processor, preset)
        assert calls(lib, "source_layout")[-1] == (slot, passed)
        assert lib["ze"].loaded_layouts[slot] == loaded and engine.device == loaded
        assert auto_title(engine) == title
    # a Mini-only project: Mini in any layout
    assert engine.set_preset(processor, mini_project(tmp_path, "MiniOnly", ("mini",)))
    assert lib["ze"].loaded_layouts[slot] == "mini" and auto_title(engine) == "Auto (Mini)"


def test_without_a_screen_the_configured_layout(grid_layout, monkeypatch):
    assert ee().control_grid_layout() == ""
    monkeypatch.setenv("ZYNTHIAN_QT_CONTROL_LAYOUT", "grid")
    monkeypatch.setenv("ZYNTHIAN_QT_GRID_ANTON", "mini")
    assert ee().control_grid_layout() == "grid44-mini"
    grid_layout("grid44")                       # the screen's report wins
    assert ee().control_grid_layout() == "grid44"
    monkeypatch.delitem(sys.modules, "zyngui.zynthian_control_grid_data")    # no Qt UI (Tk, headless)
    assert ee().control_grid_layout() == "grid44-mini"
    monkeypatch.delenv("ZYNTHIAN_QT_GRID_ANTON")
    assert ee().control_grid_layout() == "grid44"


def test_an_explicit_choice_stays_with_mini_preferred(lib, tmp_path, grid_layout):
    grid_layout("grid44-mini")
    engine = lib["make"]()
    processor = add_processor(engine)
    dual = mini_project(tmp_path)
    assert engine.set_preset(processor, dual)
    processor.preset_info = dual
    slot = engine.lib_slot
    assert engine.set_source_layout(processor, "mk2") == ""
    assert calls(lib, "source_layout")[-1] == (slot, "mk2") and lib["ze"].loaded_layouts[slot] == "mk2"
    assert auto_title(engine) == "Auto (Mini)"      # what Auto would give
    n = len(loads(lib, slot))
    grid_layout("grid44")
    grid_layout("grid44-mini")
    assert len(loads(lib, slot)) == n               # a chosen layout: no reload
    # back to Auto: Mini
    assert engine.set_source_layout(processor, "auto") == ""
    assert calls(lib, "source_layout")[-1] == (slot, "mini") and lib["ze"].loaded_layouts[slot] == "mini"
    assert "zynthian_layout" not in engine.get_plugin_state(processor)     # Auto stays Auto


def test_a_layout_switch_reloads_the_auto_sources_whose_layout_changes(lib, tmp_path, grid_layout):
    grid_layout("grid44")
    dual = mini_project(tmp_path)
    auto = lib["make"]()
    p1 = add_processor(auto, 7)
    chosen = lib["make"]("anton-02")
    p2 = add_processor(chosen, 8)
    mk2_only = lib["make"]("anton-03")
    p3 = add_processor(mk2_only, 9)
    only = mini_project(tmp_path, "Mk2Only", ("mk2",))
    for engine, processor, preset in ((auto, p1, dual), (chosen, p2, dual), (mk2_only, p3, only)):
        assert engine.set_preset(processor, preset)
        processor.preset_info = preset
    assert chosen.set_source_layout(p2, "mk2") == ""
    counts = {e: len(loads(lib, e.lib_slot)) for e in (auto, chosen, mk2_only)}

    grid_layout("grid44-mini")
    assert wait_for(lambda: lib["ze"].loaded_layouts[auto.lib_slot] == "mini")
    assert wait_for(lambda: auto.device == "mini" and auto.loaded_layout == "mini")
    assert len(loads(lib, auto.lib_slot)) == counts[auto] + 1
    assert calls(lib, "source_layout")[-1] == (auto.lib_slot, "mini")
    # an explicit mk2, a project without a Mini layout: unchanged, not reloaded
    assert len(loads(lib, chosen.lib_slot)) == counts[chosen]
    assert len(loads(lib, mk2_only.lib_slot)) == counts[mk2_only]

    # Mini preferred -> V5: the mk2 layout again; V5 -> Grid: Auto's layout stays mk2, no reload
    grid_layout("v5")
    assert wait_for(lambda: lib["ze"].loaded_layouts[auto.lib_slot] == "mk2" and auto.loaded_layout == "auto")
    n = len(loads(lib, auto.lib_slot))
    assert n == counts[auto] + 2
    grid_layout("grid44")
    assert len(loads(lib, auto.lib_slot)) == n


def test_a_restored_auto_state_reloads_on_a_layout_switch(lib, tmp_path, grid_layout):
    """A snapshot's Auto source keeps the layout its state carries; a switch that changes Auto's
    layout loads the preset file again with it"""
    grid_layout("grid44")
    engine = lib["make"]()
    processor = add_processor(engine)
    dual = mini_project(tmp_path)
    assert engine.set_preset(processor, dual)
    processor.preset_info = dual
    state = json.loads(json.dumps(engine.get_plugin_state(processor)))
    other = lib["make"]("anton-02")
    proc2 = add_processor(other, 8)
    proc2.preset_info = dual
    assert other.set_plugin_state(proc2, state) and other.source_layout == "auto"
    assert other.loaded_layout == "auto"
    n = len(loads(lib, other.lib_slot))
    grid_layout("grid44-mini")
    assert wait_for(lambda: lib["ze"].loaded_layouts[other.lib_slot] == "mini" and other.loaded_layout == "mini")
    assert len(loads(lib, other.lib_slot)) == n + 1


# ---------------------------------------------------------------------------
# Qt: the button row, cell presses, V5 knob pushes and F1-F4
# ---------------------------------------------------------------------------

QtCore = pytest.importorskip("PySide6.QtCore")


@pytest.fixture(scope="module")
def app():
    return QtCore.QCoreApplication.instance() or QtCore.QCoreApplication([])


@pytest.fixture
def screen(app, monkeypatch):
    from tests.unit import test_anton_widgets as tw
    from zyngui import zynthian_gui_config
    monkeypatch.setattr(tw, "Proc", Proc)
    monkeypatch.setattr(zynthian_gui_config, "touch_navigation", "v5_keypad_left")  # F1-F4
    cc, chains = tw.screen_for(app, monkeypatch, ["mini"])
    proc = chains[0].procs[0]
    presses = []
    proc.engine.send_controller_press = lambda z, on: presses.append((z.symbol, on))
    proc.engine.send_controller_value = lambda z: None
    for z in proc.controllers_dict.values():
        z.engine = proc.engine
    yield cc, proc, presses
    gd.shared_selection.clear_owner(cc)
    cc._timer.stop()
    cc.hide()


def proxy(cc, name):
    return next(p for p in cc.grid_pages.cells if p.cell is not None and p.cell.name == name)


def test_the_qt_model_shows_the_mini_grid_and_buttons(screen):
    cc, proc, _ = screen
    gp = cc.grid_pages
    assert (gp.columns, gp.rows) == (4, 2)
    buttons = gp.buttons
    assert [b["name"] for b in buttons] == ["Run", "Tap", "Mode", "Next"]
    assert [b["switch"] for b in buttons] == [False, False, True, False]
    assert buttons[2]["valueText"] != "" and buttons[0]["valueText"] == ""
    p = proxy(cc, "Wide")
    assert (p.span, p.rowSpan) == (2, 1)
    gp.tapPage(3)                               # the empty page
    assert gp.pageEmpty and gp.buttons == [{"valid": False, "name": "", "valueText": "", "color": "",
                                            "kind": "", "on": False, "switch": False}] * 4


def test_touching_a_button_presses_it(screen):
    cc, proc, presses = screen
    gp = cc.grid_pages
    gp.pressButton(1, True)
    assert gp.buttons[1]["on"]
    gp.pressButton(1, False)
    tap = proc.controllers_dict[gp.model.buttons[1].zctrl.symbol]
    assert presses == [(tap.symbol, True), (tap.symbol, False)] and not gp.buttons[1]["on"]
    gp.pressButton(2, True)
    gp.tapPage(1)                               # the page changes while held: the release still reaches it
    gp.pressButton(2, False)
    assert proc.engine.switches == [(8, 11, True), (8, 11, False)]


def test_a_widget_touch_and_a_knob_push_reach_the_switch_callback(screen):
    cc, proc, _ = screen
    eng = proc.engine
    scope = proxy(cc, "Scope")
    assert scope.switch and scope.isWidget
    from zynqt.screens.control_grid_pages import TOUCH_DOWN, TOUCH_UP
    scope.widgetPoint(TOUCH_DOWN, 0, 10, 10, 1, 1, 100, 200)
    scope.widgetPoint(TOUCH_UP, 0, 10, 10, 1, 1, 100, 200)
    assert eng.switches == [(3, 4, True), (3, 4, False)]
    # the V5 knob 4 (the active row's fourth column): its push, not MIDI learn
    eng.switches.clear()
    assert cc.zynpot_push(3, True)
    assert cc.zynpot_push(3, False)
    assert eng.switches == [(3, 4, True), (3, 4, False)]
    # knob 1 (Wide): no switch callback, not taken
    assert not cc.zynpot_push(0, True)


def test_v5_f_keys_press_the_context_buttons(screen, monkeypatch):
    cc, proc, presses = screen
    from zynqt.screens import control
    autolong = []
    monkeypatch.setattr(cc.ui, "zynswitch_disable_autolong", lambda: autolong.append(False), raising=False)
    monkeypatch.setattr(cc.ui, "zynswitch_enable_autolong", lambda: autolong.append(True), raising=False)
    eng = proc.engine
    f3 = control.MINI_BUTTON_SWITCHES[2]
    assert cc.fkey_labels() == dict(zip(control.MINI_BUTTON_SWITCHES, ["Run", "Tap", "Mode", "Next"]))
    assert cc.switch(f3, "P") and eng.switches == [(8, 11, True)]
    assert cc.switch(f3, "S") and eng.switches == [(8, 11, True), (8, 11, False)]
    assert autolong == [False, True]            # no long press while held
    # ALT: F1-F4 stay the wiring's (program change)
    monkeypatch.setattr(cc.ui, "alt_mode", True, raising=False)
    assert not cc.switch(f3, "P") and cc.fkey_labels() == {}
    monkeypatch.setattr(cc.ui, "alt_mode", False, raising=False)
    # an empty slot keeps its F key: the Lower page has only button 1
    cc.grid_pages.tapPage(2)
    assert not cc.switch(control.MINI_BUTTON_SWITCHES[1], "P")
    assert list(cc.fkey_labels().values()) == ["L Pad"]
    # the empty page: none
    cc.grid_pages.tapPage(3)
    assert cc.fkey_labels() == {}


def test_the_shown_grid_follows_the_sources_page(screen):
    cc, proc, _ = screen
    gp = cc.grid_pages
    gd.shared_selection.clear_owner(cc)
    assert gp.model.page == 0
    gp.source_page_switched(proc.engine, 3)
    assert gp.model.page == 2 and gp.pageName == "Lower"
    # zynthian's screen and the shared selection (DrivenByMoss host pages) follow
    assert proc.screen == gp.model.row_screen(gp.model.slot, 2, gp.model.row)
    state = gd.shared_selection.grid_row(proc.chain.chain_id)
    assert state is not None and (state.page, state.row) == (2, gp.model.row)
    # the user's own choice stays free
    gp.tapPage(1)
    assert gp.model.page == 1


def test_the_grid_doesnt_move_for_a_hidden_processor_but_opens_on_its_page(screen):
    cc, proc, _ = screen
    gp = cc.grid_pages
    cc.hide()
    gp.source_page_switched(proc.engine, 3)
    assert gp.model.page == 0
    assert proc.screen == proc.engine.page_screens(3)[0]
    cc.build()
    assert gp.model.page == 2


def test_another_layout_showing_the_processor_doesnt_move(screen, monkeypatch):
    cc, proc, _ = screen
    import zynconf
    monkeypatch.setattr(zynconf, "save_config", lambda *a, **k: None, raising=False)
    cc.set_layout_setting("v5")
    assert not cc._is_grid_pages()
    screen_before = proc.screen
    cc.grid_pages.source_page_switched(proc.engine, 3)
    assert proc.screen == screen_before

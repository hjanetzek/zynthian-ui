"""Detail pages and the long press of the Lua Sources (Anton) engine and the Grid layouts (API 15,
anton-ctrl S1b; docs/anton-engine.md "Detail pages", "Live colours", docs/qt-grid-layout.md "Detail
pages", "Long press"): detail pages have zctrls but are no pages of the navigation, the overlay
opens and closes (ANTON_VIEW_OVERLAY), the encoders' row moves into the panel and back, a touch
outside it and back close it (anton_detail_close), ANTON_TOUCH_LONG on widgets with a touch
callback after 500 ms, momentary pads pass their press and release through without the
controller options, and the pads' colours update live (ANTON_VIEW_CHANGED) without new zctrls.
Page views: anton-ctrl's Step_Seq with its Steps pages and "Step" detail page (32be8e9,
tests/unit/data/anton/step-seq-*.json, GPL-3.0-only test data, README); pages are found by their
"detail" flag and by name here, never by number."""

import json
import sys
import threading
from pathlib import Path

import pytest

from zyngine.zynthian_controller import zynthian_controller as Controller
from zyngui import zynthian_control_grid_data as gd
from tests.unit import test_anton_engine as te
from tests.unit.test_anton_engine import add_processor, drain_worker, lib, poll, preset  # noqa: F401 (fixture)

DATA = Path(__file__).parent / "data" / "anton"


def ee():
    return sys.modules["zyngine.zynthian_engine_anton"]


def load(name):
    return json.loads((DATA / name).read_text())


def detail_ids(views):
    return {p["id"] for p in views[0]["pages"] if p.get("detail")}


def page_id(views, name):
    return next(p["id"] for p in views[0]["pages"] if p["name"] == name)


def control_id(views, page, name):
    view = next(v for v in views if v["page"]["id"] == page)
    return next(c["id"] for c in view["controls"] if c.get("name") == name)


MK2 = load("step-seq-mk2-pages-native.json")
MK2_OPEN = load("step-seq-mk2-detail-native.json")
MINI = load("step-seq-mini-pages-native.json")
MINI_OPEN = load("step-seq-mini-detail-native.json")


# --- the engine (the fake library of test_anton_engine) ---------------------------------------

@pytest.fixture
def step_seq(lib, tmp_path, monkeypatch):
    monkeypatch.setitem(te.PAGES, "Step Seq", MK2)
    monkeypatch.setattr(ee(), "VIEW_REREAD_MIN", 0.0)
    heard = []
    monkeypatch.setattr(ee(), "view_listeners", [lambda engine, what: heard.append(what)])
    engine = lib["make"]()
    processor = add_processor(engine)
    assert engine.set_preset(processor, preset(tmp_path, "Step_Seq"))
    poll()
    drain_worker()
    heard.clear()
    return engine, processor, lib["ze"], heard


def settle():
    poll()
    drain_worker()


def test_detail_pages_have_zctrls_but_are_no_pages_of_the_navigation(step_seq):
    engine, processor, ze, _ = step_seq
    (detail,) = detail_ids(MK2)
    assert engine.detail_ids == {detail}
    note = control_id(MK2, detail, "Note")
    assert (note, "value") in engine.params_by_id
    assert engine.params_by_id[(note, "value")].symbol in processor.controllers_dict
    # no screen, no native page, no page follow
    assert all(engine.params_by_symbol[s].page_id != detail for _t, syms in engine._ctrl_screens for s in syms)
    assert detail not in [n["page_id"] for n in engine.get_anton_pages()]
    assert engine.page_screens(detail) == []
    before = engine.current_page
    engine.page_switched(detail)
    assert engine.current_page == before
    # its widget is known (touch, frames) but not laid out with the pages
    steps = control_id(MK2, detail, "Steps")
    assert steps in engine.widgets_by_control and steps not in [w["control"] for w in engine.get_anton_widgets()]
    assert engine.get_anton_detail() is None


def test_the_overlay_opens_and_closes(step_seq):
    engine, processor, ze, heard = step_seq
    overlay = MK2_OPEN[0]["overlay"]
    ze.script_detail(0, overlay)
    settle()
    d = engine.get_anton_detail()
    assert d is not None and heard[-1] == "detail"
    assert d["page_id"] in detail_ids(MK2) and d["name"] == "Step"
    # the panel on the page's grid (from 0) and the control set whose knobs it takes
    assert (d["row"], d["column"], d["columns"], d["rows"]) == (
        overlay["cell"]["row"] - 1, overlay["cell"]["column"] - 1, overlay["span"]["columns"], overlay["span"]["rows"])
    assert d["control_set"] == overlay["controlSetId"]
    assert {c["name"] for c in d["page"]["controls"]} >= {"Note", "Velocity", "Close", "Steps"}
    # the detail page's view was read again on the open
    assert d["page_id"] in [c[2][1] for c in ze.calls if c[0] == "page_view"]
    # anton_detail_close, queued; the close comes back as an event
    assert engine.detail_close()
    assert [c[2] for c in ze.calls if c[0] == "detail_close"] == [(0, 0)]
    settle()
    assert engine.get_anton_detail() is None and heard[-1] == "detail"
    # none shows: nothing to close (back does what it does without one)
    assert not engine.detail_close()
    assert len([c for c in ze.calls if c[0] == "detail_close"]) == 1


def test_colours_update_on_changed_without_new_zctrls(step_seq):
    engine, processor, ze, heard = step_seq
    steps = page_id(MK2, "Steps")
    pad = control_id(MK2, steps, "4")
    refreshed = []
    processor.refresh_controllers = lambda *a, **k: refreshed.append(1)
    # a pad held (its script times the hold)
    z = processor.controllers_dict[engine.params_by_id[(pad, "value")].symbol]
    assert z.press(True) and engine.held
    view = next(v for v in ze.sources[0]["views"] if v["page"]["id"] == steps)
    c = next(c for c in view["controls"] if c["id"] == pad)
    old = c["color"]
    c["color"] = "03A598" if old != "03A598" else "F49500"
    ze.views.append((0, 1, steps, 0))           # ANTON_VIEW_CHANGED
    settle()
    colors = {x["control"]: x["color"] for n in engine.get_anton_pages() for x in n["controls"]}
    assert colors[pad] == c["color"] and heard == ["colors"]
    assert refreshed == [] and engine.held      # the same zctrls: the pad is still held
    # a CONTROLS_CHANGED for it (a recolour) regenerates nothing either
    c["color"] = old
    ze.views.append((0, 3, 0, 0))
    settle()
    assert refreshed == [] and engine.held
    assert {x["control"]: x["color"] for n in engine.get_anton_pages() for x in n["controls"]}[pad] == old
    z.press(False)


def view_reads(ze, n=0):
    return [c[2][1] for c in ze.calls if c[0] == "page_view"][n:]


def recolor(ze, page, name, color):
    """The library's page view recoloured by the script, without an event (as up to API 15 for a
    page that isn't the source's current one)"""
    view = next(v for v in ze.sources[0]["views"] if v["page"]["id"] == page)
    c = next(c for c in view["controls"] if c.get("name") == name)
    old, c["color"] = c["color"], color
    return c["id"], old


def colors(engine):
    return {x["control"]: x["color"] for n in engine.get_anton_pages() for x in n["controls"]}


@pytest.fixture
def settled(step_seq, monkeypatch):
    """Step_Seq with the settle read on (VIEW_SETTLE 0: at once), the source's current page another
    than its Steps page (no CHANGED comes for the Steps page then)"""
    monkeypatch.setattr(ee(), "VIEW_SETTLE", 0.0)
    monkeypatch.setattr(ee(), "settle_reads_needed", lambda: True)
    engine, processor, ze, heard = step_seq
    notes = page_id(MK2, "Notes")
    engine.page_switched(notes)
    return step_seq


def test_a_value_event_reads_the_pages_with_pads_again(settled):
    """A step toggled while the source's current page is another: the script recolours the pad
    without an event; the value event's settle read finds it"""
    engine, processor, ze, heard = settled
    steps, notes = page_id(MK2, "Steps"), page_id(MK2, "Notes")
    (detail,) = detail_ids(MK2)
    pad, _ = recolor(ze, steps, "4", "F49500")
    n = len(view_reads(ze))
    ze.values.append((0, pad, "value", 1.0, 127, 2, "1"))
    settle()
    assert colors(engine)[pad] == "F49500" and heard == ["colors"]
    nav = {n["page_id"] for n in engine.get_anton_pages()}
    assert sorted(view_reads(ze, n)) == sorted(nav - {notes} | {detail}), \
        "every page of the navigation and the detail page with pads, not the current one"
    # an indirect recolour (Clear, a length change): any value event of the source, a fader's too
    pad5, _ = recolor(ze, steps, "5", "262626")
    note = control_id(MK2, detail, "Note")
    ze.values.append((0, note, "value", 64.0, 64, 2, "64"))
    settle()
    assert colors(engine)[pad5] == "262626" and heard == ["colors", "colors"]


def test_a_view_event_of_another_page_reads_the_pages_with_pads_too(settled):
    """Clear on a Mini page recolours the Steps pages but gives CHANGED for its own page only"""
    engine, processor, ze, heard = settled
    steps, notes = page_id(MK2, "Steps"), page_id(MK2, "Notes")
    pad, _ = recolor(ze, steps, "1", "5A5A5A")
    n = len(view_reads(ze))
    ze.views.append((0, 1, notes, 0))           # ANTON_VIEW_CHANGED of the current page
    settle()
    assert notes in view_reads(ze, n) and steps in view_reads(ze, n)
    assert colors(engine)[pad] == "5A5A5A" and heard == ["colors"]


def test_changed_for_a_page_that_isnt_current_reads_that_page(step_seq):
    """API 16 (anton-ctrl's per-page view hashes): CHANGED with any page's id reads that page"""
    engine, processor, ze, heard = step_seq
    steps, notes = page_id(MK2, "Steps"), page_id(MK2, "Notes")
    engine.page_switched(notes)
    pad, _ = recolor(ze, steps, "4", "F49500")
    n = len(view_reads(ze))
    ze.views.append((0, 1, steps, 0))
    settle()
    assert steps in view_reads(ze, n) and colors(engine)[pad] == "F49500"


def test_view_rereads_are_unthrottled_from_api_17(monkeypatch):
    """API 17 pushes CHANGED about 1 ms after the change and coalesces per page itself (5 ms):
    no throttle of zynthian's own; API 16 (polled) keeps VIEW_REREAD_MIN per page"""
    monkeypatch.setattr(ee().anton_runtime.anton, "ANTON_API_VERSION", 17)
    assert ee().view_reread_min() == 0.0
    monkeypatch.setattr(ee().anton_runtime.anton, "ANTON_API_VERSION", 16)
    assert ee().view_reread_min() == ee().VIEW_REREAD_MIN == 0.1


@pytest.mark.parametrize("api, throttled", [(17, False), (16, True)])
def test_a_second_changed_soon_after_a_read(step_seq, monkeypatch, api, throttled):
    """A CHANGED 20 ms after the page's last read: read at once from API 17, below it after
    VIEW_REREAD_MIN (a timer)"""
    monkeypatch.setattr(ee(), "VIEW_REREAD_MIN", 0.1)
    monkeypatch.setattr(ee().anton_runtime.anton, "ANTON_API_VERSION", api)
    engine, processor, ze, heard = step_seq
    steps = page_id(MK2, "Steps")
    clock = [100.0]
    monkeypatch.setattr(ee(), "monotonic", lambda: clock[0])
    timers = []

    class FakeTimer:
        def __init__(self, delay, fn):
            timers.append(round(delay, 3))
            self.daemon = False

        def start(self):
            pass
    monkeypatch.setattr(ee(), "Timer", FakeTimer)
    n = len(view_reads(ze))
    engine.request_view(steps)
    drain_worker()
    assert view_reads(ze, n) == [steps] and timers == []
    clock[0] += 0.02
    engine.request_view(steps)
    drain_worker()
    if throttled:
        assert view_reads(ze, n) == [steps] and timers == [0.08]
    else:
        assert view_reads(ze, n) == [steps, steps] and timers == []


def test_changed_of_one_burst_merge_and_a_duplicate_is_harmless(step_seq, monkeypatch):
    """The CHANGED events of one poll for a page are one read (queued once); the window's duplicate
    of the hook's CHANGED (API 17: on screen up to 50 ms later) is one more read that changes
    nothing: no second "colors", no new zctrls"""
    monkeypatch.setattr(ee().anton_runtime.anton, "ANTON_API_VERSION", 17)
    engine, processor, ze, heard = step_seq
    steps = page_id(MK2, "Steps")
    refreshed = []
    processor.refresh_controllers = lambda *a, **k: refreshed.append(1)
    pad, _ = recolor(ze, steps, "4", "F49500")
    n = len(view_reads(ze))
    ze.views += [(0, 1, steps, 0)] * 3
    settle()
    assert view_reads(ze, n) == [steps] and colors(engine)[pad] == "F49500" and heard == ["colors"]
    ze.views.append((0, 1, steps, 0))           # the duplicate
    settle()
    assert view_reads(ze, n) == [steps, steps] and heard == ["colors"] and refreshed == []


def test_no_settle_read_once_the_library_reports_every_page(step_seq, monkeypatch):
    monkeypatch.setattr(ee(), "VIEW_SETTLE", 0.0)
    monkeypatch.setattr(ee(), "settle_reads_needed", lambda: False)
    engine, processor, ze, heard = step_seq
    steps, notes = page_id(MK2, "Steps"), page_id(MK2, "Notes")
    engine.page_switched(notes)
    pad = control_id(MK2, steps, "4")
    n = len(view_reads(ze))
    ze.values.append((0, pad, "value", 1.0, 127, 2, "1"))
    settle()
    assert view_reads(ze, n) == []


def test_a_source_without_pads_settles_the_shown_page_only(settled, monkeypatch):
    """A source without pads: the settle read reads the page a layout shows only (not the current
    one)"""
    engine, processor, ze, heard = settled
    notes, velocity = page_id(MK2, "Notes"), page_id(MK2, "Velocity")
    monkeypatch.setattr(engine, "params", [p for p in engine.params if p.kind not in ("trigger", "toggle")])
    assert engine.settle_pages() == []
    engine.shown_page = velocity
    assert engine.settle_pages() == [velocity]
    engine.shown_page = notes                   # the current page: its CHANGED comes
    assert engine.settle_pages() == []


def test_the_settle_read_waits_for_the_last_event(step_seq, monkeypatch):
    """Events coalesce: one read VIEW_SETTLE after the last event (the script's recolour comes after
    the value event), VIEW_SETTLE_MAX after the first at most (a stream of events)"""
    monkeypatch.setattr(ee(), "settle_reads_needed", lambda: True)
    engine, processor, ze, heard = step_seq
    clock = [100.0]
    monkeypatch.setattr(ee(), "monotonic", lambda: clock[0])
    timers = []
    monkeypatch.setattr(engine, "_settle_after", lambda delay: timers.append(round(delay, 3)))
    reads = []
    monkeypatch.setattr(engine, "request_view", reads.append)
    engine.page_switched(page_id(MK2, "Notes"))
    engine.request_settle()
    assert timers == [ee().VIEW_SETTLE] and reads == []
    clock[0] += 0.1
    engine.request_settle()                     # coalesced: no second timer
    assert timers == [ee().VIEW_SETTLE]
    clock[0] += 0.05
    engine._settle()                            # the timer: 0.1 s more after the last event
    assert timers[-1] == 0.1 and reads == []
    clock[0] += 0.1
    engine._settle()
    assert page_id(MK2, "Steps") in reads
    # a stream: read after VIEW_SETTLE_MAX, a new window after it
    reads.clear()
    timers.clear()
    engine.request_settle()
    for _ in range(30):
        clock[0] += 0.1
        engine.request_settle()
        engine._settle()
        if reads:
            break
    assert reads and clock[0] - 100.25 <= ee().VIEW_SETTLE_MAX + 1e-6
    reads.clear()
    engine.request_settle()
    assert len(timers) >= 2 and timers[-1] == ee().VIEW_SETTLE


# --- the Grid layout ----------------------------------------------------------------------------

class StepEngine:
    """Step_Seq's engine as the Grid sees it: the recorded page views (the detail page from the
    detail-open recording), get_anton_detail the engine's own, the calls recorded"""

    get_anton_detail = ee().zynthian_engine_anton.get_anton_detail

    def __init__(self, device="mk2"):
        pages, opened = (MK2, MK2_OPEN) if device == "mk2" else (MINI, MINI_OPEN)
        ids = detail_ids(pages)
        nav = [v for v in pages if v["page"]["id"] not in ids]
        self.params, self.screens = ee().params_from_pages(pages, ids)
        self.widgets_all = ee().widgets_from_pages(pages, self.params)
        self.widgets = [w for w in self.widgets_all if w["page_id"] not in ids]
        self.native = ee().native_pages(nav, self.params, self.widgets_all)
        self.detail_native = {v["page"]["id"]: ee().native_pages([v], self.params, self.widgets_all)[0]
                              for v in opened if v["page"]["id"] in ids}
        self.opened = opened[0]["overlay"]
        self.overlay = None
        self.widget_lock = threading.Lock()
        self.name = "Step Seq"
        self.closes = 0
        self.touches = []
        self.watches = []
        self.shown = []
        self.custom_gui_fpath = None

    def refresh_custom_gui(self):
        pass

    def get_anton_widgets(self):
        return self.widgets

    def get_anton_pages(self):
        return self.native

    def page_screens(self, page):
        by_symbol = {p.symbol: p for p in self.params}
        return [i for i, (_t, syms) in enumerate(self.screens) if any(by_symbol[x].page_id == page for x in syms)]

    def page_shown(self, page):
        self.shown.append(page)

    def detail_close(self):
        self.closes += 1
        return self.overlay is not None

    def switch_control(self, control, pot, down):
        return True

    def widget_watch(self, control, on=True):
        self.watches.append((control, bool(on)))
        return True

    def widget_frame(self, control):
        return b"", 0

    def widget_touch(self, control, event, x, y, touch_id=0):
        self.touches.append((control, event))

    def widget_pot(self, control, pot, event, delta=0, fine=False, steps=None):
        pass


class Proc:
    type = "MIDI Tool"
    eng_code = "AT"

    def __init__(self, name="mk2", chain=None, pid=1):
        self.engine = StepEngine(name)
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


QtCore = pytest.importorskip("PySide6.QtCore")


@pytest.fixture(scope="module")
def app():
    return QtCore.QCoreApplication.instance() or QtCore.QCoreApplication([])


def screen_of(app, monkeypatch, device):
    from tests.unit import test_anton_widgets as tw
    monkeypatch.setattr(tw, "Proc", Proc)
    cc, chains = tw.screen_for(app, monkeypatch, [device])
    proc = chains[0].procs[0]
    presses = []
    proc.engine.send_controller_press = lambda z, on: presses.append((z.symbol, on))
    proc.engine.send_controller_value = lambda z: None
    for z in proc.controllers_dict.values():
        z.engine = proc.engine
    options = []
    cc.show_modulation = lambda z: options.append(z.symbol)
    return cc, proc, presses, options


@pytest.fixture
def screen(app, monkeypatch):
    cc, proc, presses, options = screen_of(app, monkeypatch, "mk2")
    yield cc, proc, presses, options
    gd.shared_selection.clear_owner(cc)
    cc._timer.stop()
    cc.hide()


@pytest.fixture
def mini(app, monkeypatch):
    cc, proc, presses, options = screen_of(app, monkeypatch, "mini")
    yield cc, proc, presses, options
    gd.shared_selection.clear_owner(cc)
    cc._timer.stop()
    cc.hide()


def proxy(cc, name, detail=False):
    cells = cc.grid_pages.detailCellList if detail else cc.grid_pages.cellList
    return next(p for p in cells if p.cell is not None and p.cell.name == name)


def open_detail(cc, proc):
    proc.engine.overlay = proc.engine.opened
    cc.grid_pages.source_view_changed(proc.engine, "detail")


def close_detail(cc, proc):
    proc.engine.overlay = None
    cc.grid_pages.source_view_changed(proc.engine, "detail")


def encoder_names(cc):
    return [c.zctrl.name if c.zctrl is not None else None for c in cc.controllers]


def test_the_grid_has_no_page_for_the_detail(screen):
    cc, proc, _, _ = screen
    gp = cc.grid_pages
    assert [p["name"] for p in gp.pages] == ["Steps", "Notes", "Velocity", "Chance"]
    assert not gp.detailShown and gp.detail == {}


def test_the_selection_moves_into_the_panel_and_back(screen):
    cc, proc, _, _ = screen
    gp, m = cc.grid_pages, cc.grid_pages.model
    m.row_step(1)                                   # the page's row 0, window 1
    here = (m.row, m.window, m.selected)
    page_names = encoder_names(cc)
    open_detail(cc, proc)
    assert gp.detailShown and gp.detail["name"] == "Step"
    o = proc.engine.opened
    assert (gp.detail["row"], gp.detail["column"], gp.detail["columns"], gp.detail["rows"]) == (
        o["cell"]["row"] - 1, o["cell"]["column"] - 1, o["span"]["columns"], o["span"]["rows"])
    # the row of the panel's control set (two rows a set on the mk2), its first window
    assert m.row in (2 * (o["controlSetId"] - 1), 2 * (o["controlSetId"] - 1) + 1) and m.window == 0
    assert encoder_names(cc) == ["Note", "Velocity", "Gate", "Probability"]
    assert proxy(cc, "Note", detail=True).selected and proxy(cc, "Note", detail=True).current
    # the page under it: dimmed, its cells still drawn (on their own proxies)
    assert not proxy(cc, "1").selected and not any(gp.labelsActive)
    # an encoder turns the detail's controller
    note = proc.controllers_dict[proxy(cc, "Note", detail=True).cell.zctrl.symbol]
    v = note.value
    cc.controllers[0].nudge_fine(3, False)
    assert note.value != v
    # the arrows walk the panel's rows only
    rows = set()
    for _ in range(10):
        m.row_step(1)
        rows.add(m.row)
    assert rows <= set(range(gp.detail["row"], gp.detail["row"] + gp.detail["rows"])) and len(rows) == 2
    assert m.page == 0
    # closed: back to the page's row
    close_detail(cc, proc)
    assert not gp.detailShown and (m.row, m.window, m.selected) == here
    assert encoder_names(cc) == page_names


def test_a_touch_outside_and_back_close_the_detail(screen):
    cc, proc, _, _ = screen
    gp = cc.grid_pages
    assert not cc.back() and proc.engine.closes == 0       # none shows: back as before
    assert not cc.can_back()
    open_detail(cc, proc)
    assert cc.can_back()
    gp.closeDetail()                                         # a touch outside the panel
    assert proc.engine.closes == 1
    assert cc.back() and proc.engine.closes == 2             # BACK (and the daw bar's back)
    close_detail(cc, proc)
    assert not cc.can_back()


def test_a_detail_page_on_a_mini_preset_has_its_own_buttons(mini):
    cc, proc, _, _ = mini
    gp = cc.grid_pages
    assert (gp.columns, gp.rows) == (4, 2) and "Step" not in [p["name"] for p in gp.pages]
    page_buttons = [b["name"] for b in gp.buttons]
    open_detail(cc, proc)
    assert gp.detailShown and (gp.detail["row"], gp.detail["rows"]) == (0, 2)
    assert [b["name"] for b in gp.buttons if b["valid"]] == ["Multi", "Close"]
    assert encoder_names(cc)[0] == "Note"
    close_detail(cc, proc)
    assert [b["name"] for b in gp.buttons] == page_buttons


# Long press (ANTON_TOUCH_LONG)

class Timers:
    """WidgetGestures' schedule: the timers kept, fired by the test"""

    def __init__(self):
        self.timers = []

    class Timer:
        def __init__(self, ms, fn):
            self.ms, self.fn, self.stopped = ms, fn, False

        def stop(self):
            self.stopped = True

    def __call__(self, ms, fn):
        self.timers.append(self.Timer(ms, fn))
        return self.timers[-1]

    def fire(self):
        for t in self.timers:
            if not t.stopped:
                t.stopped = True
                t.fn()


def touches(p, t, timers):
    p.gestures.clock = lambda: t[0]
    p.gestures.schedule = timers
    return lambda event, tid, x, y: p.widgetPoint(event, tid, x, y, x / 2, y / 2, 600.0, 300.0)


def test_a_long_press_on_a_widget_with_a_touch_callback(screen):
    from zynqt.screens.control_grid_pages import LONG_MS
    cc, proc, _, _ = screen
    eng = proc.engine
    p = proxy(cc, "Steps")
    assert p.cell.widget["touch_callback"] and p.widget_long()
    t, timers = [1000.0], Timers()
    send = touches(p, t, timers)
    send(1, 0, 100.0, 100.0)
    assert [x.ms for x in timers.timers] == [LONG_MS] == [500]
    send(2, 0, 103.0, 102.0)                    # under the slop: still a long press to be
    t[0] += 500
    timers.fire()
    send(2, 0, 104.0, 102.0)
    t[0] += 300
    send(3, 0, 104.0, 102.0)
    assert [e for _, e in eng.touches] == [1, 2, 4, 2, 3]   # Down Move Long Move Up, no Click
    # a tap: its timer stopped, a Click
    eng.touches.clear()
    send(1, 0, 100.0, 100.0)
    t[0] += 100
    send(3, 0, 100.0, 100.0)
    timers.fire()
    assert [e for _, e in eng.touches] == [1, 3, 5]
    # a drag: no Long
    eng.touches.clear()
    t[0] += 1000
    send(1, 0, 100.0, 100.0)
    send(2, 0, 100.0, 60.0)
    timers.fire()
    send(3, 0, 100.0, 60.0)
    assert 4 not in [e for _, e in eng.touches]


def test_no_long_press_without_a_touch_callback(screen):
    cc, proc, _, _ = screen
    eng = proc.engine
    p = proxy(cc, "Steps")
    p.cell.widget["touch_callback"] = False
    try:
        t, timers = [1000.0], Timers()
        send = touches(p, t, timers)
        send(1, 0, 100.0, 100.0)
        timers.fire()
        assert timers.timers == [] and p.gestures.long_press(0) is False
        send(3, 0, 100.0, 100.0)
        assert 4 not in [e for _, e in eng.touches]
    finally:
        p.cell.widget["touch_callback"] = True


def test_the_long_press_timer_is_a_qtimer_of_500_ms(screen, app):
    cc, proc, _, _ = screen
    eng = proc.engine
    p = proxy(cc, "Steps")
    p.widgetPoint(1, 0, 10.0, 10.0, 5.0, 5.0, 600.0, 300.0)
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(400, loop.quit)
    loop.exec()
    assert [e for _, e in eng.touches] == [1]
    QtCore.QTimer.singleShot(250, loop.quit)
    loop.exec()
    assert [e for _, e in eng.touches] == [1, 4]
    p.widgetPoint(3, 0, 10.0, 10.0, 5.0, 5.0, 600.0, 300.0)
    assert [e for _, e in eng.touches] == [1, 4, 3]


# Momentary pads: their press and release pass through, no controller options

def test_a_momentary_pad_held_long_gets_no_options(screen):
    cc, proc, presses, options = screen
    p = proxy(cc, "3")
    assert p.momentary
    p.pressAt(True, 0.5)
    assert presses == [(p.cell.zctrl.symbol, True)]
    p.optionsAt(0.5)                            # Qt's long press: no options, still held
    assert options == [] and p.held
    p.pressAt(False, 0.5)
    assert presses == [(p.cell.zctrl.symbol, True), (p.cell.zctrl.symbol, False)]
    p.optionsAt(0.5)                            # (a long press on a pad not held: none either)
    assert options == []
    # other cells keep their options
    length = proxy(cc, "Length")
    length.optionsAt(0.5)
    assert options == [length.cell.zctrl.symbol]


def test_a_pad_held_while_the_detail_opens_is_released_where_it_was_pressed(screen):
    cc, proc, presses, _ = screen
    p = proxy(cc, "3")
    p.pressAt(True, 0.5)
    open_detail(cc, proc)                       # the script opened it after the hold
    assert p.held and presses == [(p.cell.zctrl.symbol, True)]
    p.pressAt(False, 0.5)
    assert presses[-1] == (p.cell.zctrl.symbol, False)
    # the detail's Close pad passes through too
    close = proxy(cc, "Close", detail=True)
    close.pressAt(True, 0.5)
    close.pressAt(False, 0.5)
    assert presses[-2:] == [(close.cell.zctrl.symbol, True), (close.cell.zctrl.symbol, False)]


# Live colours

def test_colours_change_in_place(screen):
    cc, proc, _, _ = screen
    gp = cc.grid_pages
    p = proxy(cc, "4")
    cell = p.cell
    pid = cell.control
    for np in proc.engine.native:
        for c in np["controls"]:
            if c["control"] == pid:
                c["color"] = "03A598"
    seen = []
    p.stateChanged.connect(lambda: seen.append(1))
    gp.source_view_changed(proc.engine, "colors")
    assert p.paletteColor == "03A598" and p.cell is cell and seen
    # the detail's too
    open_detail(cc, proc)
    multi = proxy(cc, "Multi", detail=True)
    for np in proc.engine.detail_native.values():
        for c in np["controls"]:
            if c["control"] == multi.cell.control:
                c["color"] = "F49500"
    gp.source_view_changed(proc.engine, "colors")
    assert multi.paletteColor == "F49500"
    # colours that come with a "detail" event (the opening's) too
    for np in proc.engine.native:
        for c in np["controls"]:
            if c["control"] == pid:
                c["color"] = "262626"
    gp.source_view_changed(proc.engine, "detail")
    assert p.paletteColor == "262626"


def test_the_page_shown_is_read_again(screen):
    cc, proc, _, _ = screen
    gp = cc.grid_pages
    gp.tapPage(1)
    notes = next(n["page_id"] for n in proc.engine.native if n["name"] == "Notes")
    assert proc.engine.shown[-1] == notes

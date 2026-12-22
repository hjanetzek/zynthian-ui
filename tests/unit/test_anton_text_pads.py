"""The Anton engine's value texts and momentary pads (docs/anton-engine.md "Value texts",
"Momentary pads"): the library's formatted text of a value (page views' and value events' "text",
the preset's Lua formatter) shown wherever the zctrl's value label is (zctrl.value_text_fn:
get_value2label, the grid cells, the controller slots, Tk's controller), the raw value without
one, the base's text while modulated; momentary pads held while pressed (zctrl.press: a press and
a release, two anton_set_value calls), let go at a preset change; the Grid cell's touch and the
V5 knob pushes."""

import time

import pytest

from tests.unit.test_anton_engine import add_processor, el, lib, poll, preset, drain_worker  # noqa: F401
from zyngui import zynthian_control_grid_data as gd


def euclidean(lib, tmp_path):
    engine = lib["make"]()
    processor = add_processor(engine)
    assert engine.set_preset(processor, preset(tmp_path, "Euclidean"))
    return engine, processor


# --- value texts --------------------------------------------------------------

def test_the_page_views_text_is_the_value_label(lib, tmp_path):
    engine, processor = euclidean(lib, tmp_path)
    tempo = processor.controllers_dict["e3"]
    assert tempo.value == 120
    assert tempo.get_value2label() == "120.0 BPM"
    assert gd.cell_value_text(tempo) == "120.0 BPM"


def test_value_events_bring_the_text_of_a_new_value(lib, tmp_path):
    engine, processor = euclidean(lib, tmp_path)
    tempo = processor.controllers_dict["e3"]
    tempo.set_value(140)
    # no text known for 140 yet: the previous text stays until the echo brings 140's (no flicker
    # through the raw number)
    assert tempo.get_value2label() == "120.0 BPM" and gd.cell_value_text(tempo) == "120.0 BPM"
    serial = tempo.text_serial
    tempo.is_dirty = False
    lib["ze"].values.append((0, 3, "value", 140.0, 140, 0, "140.0 BPM"))    # its echo, with the text
    poll()
    assert tempo.value == 140 and gd.cell_value_text(tempo) == "140.0 BPM"
    # the layouts hear of it (the value didn't change)
    assert tempo.text_serial == serial + 1 and tempo.is_dirty
    # the same text again: nothing
    lib["ze"].values.append((0, 3, "value", 140.0, 140, 0, "140.0 BPM"))
    poll()
    assert tempo.text_serial == serial + 1


def test_a_sent_values_hold_ends_with_its_echo_or_the_timeout(lib, tmp_path, monkeypatch):
    engine, processor = euclidean(lib, tmp_path)
    tempo = processor.controllers_dict["e3"]
    assert tempo.get_value2label() == "120.0 BPM"
    # no echo at all: the raw value after TEXT_HOLD
    monkeypatch.setattr(el(), "TEXT_HOLD", -1.0)
    tempo.set_value(160)
    assert tempo.get_value2label() == 160
    monkeypatch.undo()
    tempo.set_value(120)
    assert tempo.get_value2label() == "120.0 BPM"
    # an echo without a text ends the hold: the raw value, and the layouts redraw
    tempo.set_value(150)
    assert tempo.get_value2label() == "120.0 BPM"
    serial = tempo.text_serial
    lib["ze"].values.append((0, 3, "value", 150.0, 150, 0, ""))
    poll()
    assert tempo.get_value2label() == 150 and tempo.text_serial == serial + 1
    # after a raw value, nothing older is held: the next unknown value shows raw too
    tempo.set_value(151)
    assert tempo.get_value2label() == 151


def test_without_a_text_the_display_stays(lib, tmp_path):
    engine, processor = euclidean(lib, tmp_path)
    humanize = processor.controllers_dict["e281"]
    humanize.set_value(30)
    lib["ze"].values.append((0, 281, "value", 30.0, 30, 0, ""))
    poll()
    assert humanize.get_value2label() == 30
    # a list keeps its labels, a toggle its off/on
    invert = processor.controllers_dict.get("e271")
    if invert is not None:
        assert invert.get_value2label() in ("off", "on")


def test_a_modulated_value_shows_the_bases_text(lib, tmp_path):
    engine, processor = euclidean(lib, tmp_path)
    tempo = processor.controllers_dict["e3"]
    ze = lib["ze"]
    tempo.set_value(140)
    ze.values.append((0, 3, "value", 140.0, 140, 0, "140.0 BPM"))
    poll()
    tempo.mod_offset = 0.1
    tempo.send_effective()
    effective = ze.set_values[-1][3]
    assert effective != 140
    ze.values.append((0, 3, "value", float(effective), effective, 0, f"{effective}.0 BPM"))
    poll()
    # the base stays what is shown (docs/modulation.md), with its own text
    assert tempo.value == 140 and gd.cell_value_text(tempo) == "140.0 BPM"
    assert tempo.get_value2label(effective) == f"{effective}.0 BPM"


def test_the_controller_slots_and_tk_show_the_text(lib, tmp_path):
    engine, processor = euclidean(lib, tmp_path)
    tempo = processor.controllers_dict["e3"]
    pytest.importorskip("PySide6.QtCore")
    from zynqt.screens.control import ControllerProxy
    p = ControllerProxy(0, None)
    p.set_zctrl(tempo)
    assert p.valueText == "120.0 BPM"
    assert p.tkValueText == "120.0 BPM"         # the tk theme's slots (tk_plot)
    from zyngui.zynthian_gui_controller import zynthian_gui_controller as tkc
    fake = type("C", (), {"hidden": False, "zctrl": tempo, "selector_counter": False,
                          "format_print": "{}"})()
    tkc.calculate_plot_values(fake)
    assert fake.value_print == "120.0 BPM"


def test_a_list_change_reads_the_numbers_texts_again(lib, tmp_path):
    engine, processor = euclidean(lib, tmp_path)
    tempo = processor.controllers_dict["e3"]
    ze = lib["ze"]
    list_param = next(p for p in engine.params if p.kind == "list")
    ze.values.append((0, list_param.cid, list_param.vid, 0.0, 0, 0, "a"))
    poll()
    drain_worker()
    # the formatter changed (a unit): the page views now say so
    for view in ze.sources[0]["views"]:
        for c in view["controls"]:
            if c["id"] == 3:
                c["values"][0]["text"] = "120 bpm"
    serial = tempo.text_serial
    ze.values.append((0, list_param.cid, list_param.vid, 1.0, 1, 0, "b"))
    poll()
    drain_worker()
    assert gd.cell_value_text(tempo) == "120 bpm" and tempo.text_serial > serial


def test_the_text_cache_is_bounded(monkeypatch):
    monkeypatch.setattr(el(), "TEXTS_MAX", 4)
    p = el().AntonParam(1, "value", "number", "e1", "x", 1, "p", {}, None, 0, 100)
    for v in range(10):
        p.set_text(v, f"{v} Hz")
    assert len(p.texts) == 4 and p.text_for(9) == "9 Hz" and p.text_for(0) is None


# --- momentary pads -----------------------------------------------------------

def test_a_pad_is_pressed_and_released_as_two_calls(lib, tmp_path):
    engine, processor = euclidean(lib, tmp_path)
    reset = processor.controllers_dict["e7"]
    assert reset.is_momentary and reset.is_trigger
    ze = lib["ze"]
    n = len(ze.set_values)
    assert reset.press(True) and reset.pressed
    assert ze.set_values[n:] == [(0, 7, "value", 1, 0)]
    reset.press(True)                       # held: once
    assert len(ze.set_values) == n + 1
    time.sleep(0.05)
    reset.press(False)
    assert ze.set_values[n:] == [(0, 7, "value", 1, 0), (0, 7, "value", 0, 0)]
    assert not reset.pressed
    reset.press(False)
    assert len(ze.set_values) == n + 2
    # a toggle pad is no momentary one
    invert = processor.controllers_dict.get("e271")
    if invert is not None:
        assert invert.is_toggle and not invert.is_momentary and not invert.press(True)


def test_a_preset_change_lets_a_held_pad_go(lib, tmp_path):
    engine, processor = euclidean(lib, tmp_path)
    reset = processor.controllers_dict["e7"]
    ze = lib["ze"]
    reset.press(True)
    assert engine.set_preset(processor, preset(tmp_path, "Send LFO"))
    # the release went to the old source before the load
    loads = [i for i, c in enumerate(ze.calls) if c[0] == "source_load"]
    releases = [i for i, c in enumerate(ze.calls) if c[0] == "set_value" and c[2][1] == 7 and c[2][2] == 0]
    assert releases and releases[-1] < loads[-1]
    assert engine.held == set()
    # the finger lifts later: nothing more is sent
    n = len(ze.set_values)
    reset.press(False)
    assert len(ze.set_values) == n


def test_removing_the_processor_lets_a_held_pad_go(lib, tmp_path):
    engine, processor = euclidean(lib, tmp_path)
    reset = processor.controllers_dict["e7"]
    reset.press(True)
    engine.remove_processor(processor)
    assert engine.held == set() and (0, 7, "value", 0, 0) in lib["ze"].set_values


# --- the Grid cell and the V5 knob pushes -------------------------------------

QtCore = pytest.importorskip("PySide6.QtCore")


@pytest.fixture(scope="module")
def app():
    return QtCore.QCoreApplication.instance() or QtCore.QCoreApplication([])


@pytest.fixture
def grid(app, monkeypatch):
    from tests.unit.test_anton_widgets import screen_for
    cc, chains = screen_for(app, monkeypatch, ["euclidean"])
    proc = chains[0].procs[0]
    presses = []
    proc.engine.send_controller_press = lambda z, on: presses.append((z.symbol, on))
    for z in proc.controllers_dict.values():
        z.engine = proc.engine
    yield cc, proc, presses
    gd.shared_selection.clear_owner(cc)
    cc._timer.stop()
    cc.hide()


def cell_proxy(cc, name):
    return next(p for p in cc.grid_pages.cells if p.cell is not None and p.cell.name == name)


def test_a_touch_holds_a_pad_until_it_lifts(grid):
    cc, proc, presses = grid
    p = cell_proxy(cc, "RESET")
    assert p.momentary and not p.held
    p.pressAt(True, 0.5)
    assert presses == [("e7", True)] and p.held
    p.tappedAt(0.5)                          # the tap that follows: no trigger
    assert presses == [("e7", True)]
    p.pressAt(False, 0.5)
    assert presses == [("e7", True), ("e7", False)] and not p.held
    # a cell that isn't momentary: nothing
    tempo = cell_proxy(cc, "TEMPO")
    tempo.pressAt(True, 0.5)
    tempo.pressAt(False, 0.5)
    assert len(presses) == 2


def test_a_held_cell_that_goes_is_let_go(grid):
    cc, proc, presses = grid
    p = cell_proxy(cc, "RESET")
    p.pressAt(True, 0.5)
    p.set_cell(None)
    assert presses == [("e7", True), ("e7", False)]


def test_a_v5_knob_push_holds_the_pad_of_its_slot(grid):
    cc, proc, presses = grid
    cell_proxy(cc, "RESET").tappedAt(0.5)    # its row active: the knobs turn it (a tap presses nothing)
    assert presses == []
    i = next(k for k, c in enumerate(cc.controllers) if c.zctrl is not None and c.zctrl.symbol == "e7")
    assert cc.zynpot_push(i, True)
    assert presses == [("e7", True)]
    assert cc.zynpot_push(i, False)
    assert presses == [("e7", True), ("e7", False)]
    # a knob without a momentary controller: not taken
    cell_proxy(cc, "TEMPO").tappedAt(0.5)
    j = next(k for k, c in enumerate(cc.controllers) if c.zctrl is not None and c.zctrl.symbol == "e3")
    assert not cc.zynpot_push(j, True) and len(presses) == 2


def test_the_ui_skips_the_switch_actions_of_a_push_that_held_a_pad():
    pytest.importorskip("zynqt.ui")
    from tests.unit.test_qt_zynpot import bind, fake_ui
    from zynqt.ui import ZynUI

    class Screen:
        def __init__(self):
            self.calls = []

        def zynpot_push(self, i, on):
            self.calls.append((i, on))
            return True

        def switch(self, i, t):
            self.calls.append(("switch", i, t))
            return True

    screen = Screen()
    ui = fake_ui(screen)
    ui._pushes_taken = {}
    bind(ui, ZynUI, "cuia__zynpot_push", "cuia__zynswitch")
    ui.cuia__zynpot_push([1, 5, 1])
    ui.cuia__zynswitch([5, "L"])             # the long press while held: skipped
    ui.cuia__zynpot_push([1, 5, 0])
    ui.cuia__zynswitch([5, "S"])             # (a long press has no S; a short one's is skipped)
    assert screen.calls == [(1, True), (1, False)]
    # the next push the screen doesn't take: its switch actions as before
    screen.zynpot_push = lambda i, on: False
    ui.cuia__zynpot_push([1, 5, 1])
    ui.cuia__zynswitch([5, "S"])
    assert screen.calls[-1] == ("switch", 5, "S")


def test_the_cuia_thread_reports_v5_knob_pushes_down_and_up():
    pytest.importorskip("zynqt.ui")
    from tests.unit.test_qt_cuia_thread import switch_ui
    from tests.unit.test_qt_zynpot import run_queue
    ui = switch_ui()
    ui._switch_zynpot = lambda i: i - 4 if 4 <= i < 8 else None
    emitted = run_queue(ui, ("ZYNSWITCH", ("5", "P")), ("ZYNSWITCH", ("5", "R")))
    assert emitted == [("_zynpot_push", [1, 5, 1]), ("_zynpot_push", [1, 5, 0]), ("_zynswitch", [5, "S"])]

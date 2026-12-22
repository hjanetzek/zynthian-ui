"""Short and bold pushes for screens that ask for them (upstream 871da31f4, zynthian_gui.
screen_wants_short_bold): a screen lists the CUIAs of push switches in short_bold_cuias (chain
control: its widget's, the Pianoteq widget's arrow_up / arrow_down); the push action and its
auto-repeat are bypassed, the CUIA runs on release with "S", "B" or "L" (upstream 63d76a20a: UP/DOWN
long move across the chain's processors in chain control, before the widget). Other screens keep
the push."""

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtCore")
ui_mod = pytest.importorskip("zynqt.ui")

from tests.unit.test_qt_custom_switch_screen import switch_ui  # noqa: E402
from tests.unit.test_qt_gui_thread import app  # noqa: E402,F401
from zyngui import zynthian_gui_config  # noqa: E402

ZynUI = ui_mod.ZynUI

# CUSTOM_SWITCH_01 / 02 (switches 4, 5): UP / DOWN with a push action (auto-repeat), as the V5's
ARROWS = [{"P": "ARROW_UP", "S": "", "B": ""}, {"P": "ARROW_DOWN", "S": "", "B": ""}]


def arrows_ui(monkeypatch, cuias):
    ui = switch_ui(monkeypatch, "chain_control")
    monkeypatch.setattr(zynthian_gui_config, "custom_switch_ui_actions", ARROWS, raising=False)
    ui._wants_short_bold = ZynUI._wants_short_bold.__get__(ui)
    cc = ui.list_screens["chain_control"]
    cc.switch = lambda i, t: False
    cc.short_bold_cuias = cuias
    ui.params = []
    run = ui._run_cuia

    def record(cuia, params):
        ui.params.append((cuia, list(params)))
        run(cuia, params)
    ui._run_cuia = record
    return ui


def test_the_widget_gets_short_and_bold(app, monkeypatch):
    ui = arrows_ui(monkeypatch, ("arrow_up", "arrow_down"))
    assert ui._wants_short_bold("ARROW_UP") and ui._wants_short_bold("ARROW_DOWN 1")
    ui.cuia__zynswitch([4, "P"])      # the push: nothing now (no auto-repeat)
    assert ui.params == []
    ui.cuia__zynswitch([4, "S"])
    ui.cuia__zynswitch([5, "B"])
    assert ui.params == [("ARROW_UP", ["S"]), ("ARROW_DOWN", ["B"])]


def test_other_screens_keep_the_push_action(app, monkeypatch):
    ui = arrows_ui(monkeypatch, ())
    assert not ui._wants_short_bold("ARROW_UP")
    ui.cuia__zynswitch([4, "P"])
    assert ui.params == [("ARROW_UP", [])]


def test_a_dialog_takes_the_keys(app, monkeypatch):
    ui = arrows_ui(monkeypatch, ("arrow_up",))
    monkeypatch.setattr(ui, "_overlay_shown", lambda: True)
    assert not ui._wants_short_bold("ARROW_UP")


def test_chain_control_asks_its_widget(app):
    from zynqt.screens.control import ChainControl
    cc = SimpleNamespace(_widget_type="tk", tk_view=SimpleNamespace(short_bold_cuias=lambda: ("arrow_up",)))
    assert ChainControl.short_bold_cuias.fget(cc) == ("arrow_up",)
    cc._widget_type = "organelle"
    assert ChainControl.short_bold_cuias.fget(cc) == ()


def test_a_long_push_too(app, monkeypatch):
    """Upstream 63d76a20a: the long push is passed on as "L" (chain control moves across the
    chain's processors with it, before the widget)"""
    ui = arrows_ui(monkeypatch, ("arrow_up", "arrow_down"))
    ui.cuia__zynswitch([5, "L"])
    assert ui.params == [("ARROW_DOWN", ["L"])]


def test_up_down_long_move_across_the_processors_before_the_widget(app, monkeypatch):
    from tests.unit.test_qt_control_grid_selection import UI, Chain
    from zynqt.screens import control
    monkeypatch.setenv(control.LAYOUT_VAR, "v5")
    monkeypatch.setattr(control.widget_shim, "create_view", lambda cc: None)
    chain = Chain()
    cc = control.ChainControl(UI(chain))
    try:
        cc.build()
        helm, reverb = chain.procs
        cc.selectProcessor(0)
        assert cc.ui.current_processor is helm
        assert cc.widget_cuia("arrow_up", ["L"])        # the first one: it stays
        assert cc.ui.current_processor is helm
        assert cc.widget_cuia("arrow_down", ["L"])
        assert cc.ui.current_processor is reverb
        assert cc.widget_cuia("arrow_down", ["L"])      # the last one: it stays
        assert cc.ui.current_processor is reverb
        assert cc.widget_cuia("arrow_up", ["L"])
        assert cc.ui.current_processor is helm
        assert not cc.widget_cuia("arrow_up", ["S"])    # short / bold: the widget's (none here)
    finally:
        cc._timer.stop()

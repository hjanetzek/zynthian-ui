"""The CUIA thread (zynthian_gui.task_cuia_thread) survives an error raised before an event's
parameters are read: its error handler logged `params`, unbound then, and the UnboundLocalError
ended the thread (no more CUIAs: switches, OSC, websocket)."""

from types import SimpleNamespace

from zyngui import zynthian_gui as gui_module
from zyngui.zynthian_gui import zynthian_gui


def test_error_before_the_event_is_read(monkeypatch):
    gui = zynthian_gui.__new__(zynthian_gui)
    gui.exit_flag = False
    gui.zynswitch_autolong_disabled = True
    errors = []
    gui.state_manager = SimpleNamespace(set_busy_error=lambda *args: errors.append(args),
                                        clear_busy=lambda: None)

    def get(block, timeout):
        gui.exit_flag = True
        raise RuntimeError("queue failed")
    gui.cuia_queue = SimpleNamespace(get=get)
    monkeypatch.setattr(gui_module, "sleep", lambda s: None)
    monkeypatch.setattr(gui_module.zynthian_gui_config, "num_zynswitches", 4, raising=False)

    gui.task_cuia_thread()
    assert errors and errors[0][0] == "ERROR CUIA unknown: None"

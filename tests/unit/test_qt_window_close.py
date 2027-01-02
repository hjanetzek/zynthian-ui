"""Closing the Qt UI's window exits as Admin > Exit (WindowCloseFilter: ZynUI.exit(101), so
shutdown saves the last state); QGuiApplication.exit then ends the event loop and leaves the
window as it is (quit() would close it first: hiding it waits for the render thread, with the GIL
held). The last state: shutdown saves it with the exit code as the reason, a start only loads it
(ZynUI._start_task never saves)."""

import os
import subprocess
import sys
import textwrap
from types import SimpleNamespace
from unittest import mock

import pytest

pytest.importorskip("PySide6.QtCore")
ui_mod = pytest.importorskip("zynqt.ui")

ZynUI = ui_mod.ZynUI
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# In a process of its own: a QGuiApplication (offscreen) with a window and the filter
WINDOW_SCRIPT = textwrap.dedent("""
    import tests.bootstrap  # noqa: F401  (first: the fakes of zyncore and the libraries)
    import sys
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QGuiApplication, QWindow
    from zynqt.ui import WindowCloseFilter

    app = QGuiApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)   # as zynthian_qt_main.main

    class FakeUI:
        exit_flag = False
        codes = []

        def exit(self, code, reason=None):
            self.codes.append(code)
            self.exit_flag = True
            QTimer.singleShot(0, lambda: QGuiApplication.exit(0))   # as ZynUI._do_exit after shutdown

    ui = FakeUI()
    win = QWindow()
    win.installEventFilter(WindowCloseFilter(ui, win))
    win.show()
    closed = []
    # The window manager's close (a spontaneous QCloseEvent): refused, zynthian exits
    QTimer.singleShot(0, lambda: closed.append(win.close()))
    QTimer.singleShot(5000, lambda: (print("TIMEOUT"), app.exit(3)))
    code = app.exec()
    print("first close", closed[0], "codes", ui.codes, "exec", code, "visible", win.isVisible())
""")


def test_window_close_exits_101_and_exit_ends_the_loop():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=ROOT)
    out = subprocess.run([sys.executable, "-c", WINDOW_SCRIPT], cwd=ROOT, env=env,
                         capture_output=True, text=True, timeout=60)
    assert "TIMEOUT" not in out.stdout, out.stdout + out.stderr
    # Refused (the window stays), one exit with 101, exec ended with 0 and no window closed
    assert "first close False codes [101] exec 0 visible True" in out.stdout, out.stdout + out.stderr


def _event(kind):
    ev = mock.Mock()
    ev.type.return_value = kind
    return ev


def test_filter_gives_the_reason():
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QWindow
    ui = mock.Mock(exit_flag=False)
    f = ui_mod.WindowCloseFilter(ui)
    assert f.eventFilter(mock.Mock(spec=QWindow), _event(QEvent.Close)) is True
    ui.exit.assert_called_once_with(101, reason="the window was closed")


def test_filter_lets_the_close_through_while_exiting():
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QWindow
    ui = mock.Mock(exit_flag=True)
    f = ui_mod.WindowCloseFilter(ui)
    window = mock.Mock(spec=QWindow)
    ev = _event(QEvent.Close)
    assert f.eventFilter(window, ev) is False
    ev.ignore.assert_not_called()
    ui.exit.assert_not_called()


def test_filter_ignores_other_events():
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QWindow
    ui = mock.Mock(exit_flag=False)
    f = ui_mod.WindowCloseFilter(ui)
    assert f.eventFilter(mock.Mock(spec=QWindow), _event(QEvent.KeyPress)) is False
    ui.exit.assert_not_called()


def test_shutdown_saves_the_last_state_with_the_exit_code(monkeypatch):
    ui = mock.MagicMock(_shut_down=False, exit_code=101, _osc_server=None, _cuia_thread=None)
    action = mock.Mock()
    monkeypatch.setattr(ui_mod.zynthian_admin_settings, "last_state_action", action)
    monkeypatch.setattr(ui_mod.zynsigman, "stop", lambda: None)
    ZynUI.shutdown(ui, save_state=True)
    action.assert_called_once_with(ui.state_manager, "exit code 101")
    ui.state_manager.stop.assert_called_once()


def test_shutdown_after_an_error_keeps_the_last_state(monkeypatch):
    ui = mock.MagicMock(_shut_down=False, exit_code=1, _osc_server=None, _cuia_thread=None)
    action = mock.Mock()
    monkeypatch.setattr(ui_mod.zynthian_admin_settings, "last_state_action", action)
    monkeypatch.setattr(ui_mod.zynsigman, "stop", lambda: None)
    ZynUI.shutdown(ui, save_state=False)
    action.assert_not_called()


@pytest.mark.parametrize("restore, last, default, expect", [
    (True, True, None, "start: loaded the last state"),
    (True, False, True, "start: loaded the default snapshot"),
    (False, None, True, "start: loaded the default snapshot"),
    (True, False, False, "start: no snapshot loaded"),
])
def test_start_loads_never_saves(monkeypatch, caplog, restore, last, default, expect):
    from zyngui import zynthian_gui_config
    monkeypatch.setattr(zynthian_gui_config, "restore_last_state", restore)
    monkeypatch.setattr(ui_mod.zynautoconnect, "request_audio_connect", lambda: None)
    monkeypatch.setattr(ui_mod.zynautoconnect, "request_midi_connect", lambda: None)
    monkeypatch.setattr(ui_mod.zynthian_lv2, "preload_world", lambda busy=None: None)
    sm = mock.Mock(busy=False, last_state_snapshot_fpath="/s/last_state.zss",
                   default_snapshot_fpath="/s/default.zss")
    sm.load_last_state_snapshot.return_value = last
    sm.load_default_snapshot.return_value = default
    ui = SimpleNamespace(state_manager=sm, _startFinished=mock.Mock())
    with caplog.at_level("INFO"):
        ZynUI._start_task(ui)
    assert expect in caplog.text
    sm.save_last_state_snapshot.assert_not_called()
    sm.delete_last_state_snapshot.assert_not_called()
    assert sm.load_last_state_snapshot.called == restore
    ui._startFinished.emit.assert_called_once_with(bool(last or default))


def test_last_state_action_reasons(monkeypatch):
    from zyngui import zynthian_admin_settings, zynthian_gui_config
    sm = mock.Mock()
    monkeypatch.setattr(zynthian_gui_config, "restore_last_state", True)
    zynthian_admin_settings.last_state_action(sm, "exit code 101")
    sm.save_last_state_snapshot.assert_called_once_with("exit code 101")
    monkeypatch.setattr(zynthian_gui_config, "restore_last_state", False)
    zynthian_admin_settings.last_state_action(sm, "exit code 0")
    sm.delete_last_state_snapshot.assert_called_once()
    assert "exit code 0" in sm.delete_last_state_snapshot.call_args[0][0]


def _exiting_ui():
    """A ZynUI stand-in for ZynUI.exit in the GUI thread (no QTimer: _do_exit isn't run)"""
    return SimpleNamespace(exit_flag=False, exit_code=0, _do_exit=lambda: None,
                           _gui=SimpleNamespace(in_gui_thread=lambda: True))


def test_exit_logs_code_and_reason_at_the_default_level(monkeypatch, caplog):
    """The default log level is WARNING: the reason of every exit reaches the journal (2027-01-01
    on the Duet a RESTART_UI left only the launcher's "zynthian exit status: 102")"""
    monkeypatch.setattr(ui_mod.QTimer, "singleShot", mock.Mock())
    ui = _exiting_ui()
    with caplog.at_level("WARNING"):
        ZynUI.exit(ui, 102, reason="CUIA RESTART_UI")
        ZynUI.exit(ui, 101, reason="a second request")   # already exiting: ignored
    assert ui.exit_code == 102 and ui.exit_flag
    msgs = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert msgs == ["STOPPING ZYNTHIAN-UI (Qt), exit code 102: CUIA RESTART_UI"]


def test_exit_without_a_reason_says_so(monkeypatch, caplog):
    monkeypatch.setattr(ui_mod.QTimer, "singleShot", mock.Mock())
    with caplog.at_level("WARNING"):
        ZynUI.exit(_exiting_ui(), 101)
    assert "exit code 101: no reason given" in caplog.text


@pytest.mark.parametrize("cuia, code", [("cuia_restart_ui", 102), ("cuia_exit_ui", 101)])
def test_exit_cuias_name_themselves(cuia, code):
    ui = mock.Mock()
    getattr(ZynUI, cuia)(ui)
    ui.exit.assert_called_once_with(code, reason=f"CUIA {cuia[5:].upper()}")

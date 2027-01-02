"""The Qt UI's exit after the shutdown (ZynUI._do_exit): it must end, also when the render thread
waits for the GIL for a Python slot. QGuiApplication.quit() closed the windows first, and hiding a
QQuickWindow waits for its render thread while the GUI thread holds the GIL (PySide keeps it in
quit()): RESTART_UI hung for good (2027-01-02, fm1player's VM with a norns chain). _do_exit ends
the event loop with exit() instead."""

import os
import subprocess
import sys
import textwrap

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# The real _do_exit on a fake UI, with a window whose render thread (threaded software render loop,
# offscreen) sits in a Python frameSwapped slot without the GIL (sleep) while _do_exit runs: when the
# sleep ends it waits for the GIL. No frontend: the slot stays connected, exit() alone must do.
EXIT_SCRIPT = textwrap.dedent("""
    import tests.bootstrap  # noqa: F401  (first: the fakes of zyncore and the libraries)
    import faulthandler, os, sys, threading, time
    faulthandler.dump_traceback_later(20, exit=True)   # a hang: exit 1 with the stacks
    from PySide6.QtCore import Qt, QTimer, QByteArray
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from zynqt.ui import ZynUI

    app = QGuiApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)   # as zynthian_qt_main.main
    engine = QQmlApplicationEngine()
    engine.loadData(QByteArray(b'''
    import QtQuick
    import QtQuick.Window
    Window { visible: true; width: 200; height: 100
      Rectangle { width: 50; height: 50; color: "red"
        RotationAnimation on rotation { from: 0; to: 360; duration: 1000; loops: Animation.Infinite } } }
    '''))
    win = engine.rootObjects()[0]
    in_slot = threading.Event()
    armed = []
    where = []

    def swapped():
        if armed:
            armed.clear()
            where.append(threading.current_thread() is not threading.main_thread())
            in_slot.set()
            time.sleep(0.5)

    win.frameSwapped.connect(swapped, Qt.DirectConnection)

    class FakeUI:
        exit_code = 102
        frontend = None

        def shutdown(self, save_state=True):
            armed.append(True)
            in_slot.wait(5)

    QTimer.singleShot(500, lambda: ZynUI._do_exit(FakeUI()))
    code = app.exec()
    print("exec", code, "render thread", where, flush=True)
    os._exit(0)
""")


def test_do_exit_ends_while_the_render_thread_waits_for_the_gil():
    pytest.importorskip("PySide6.QtQml")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QSG_RENDER_LOOP="threaded", PYTHONPATH=ROOT)
    out = subprocess.run([sys.executable, "-c", EXIT_SCRIPT], cwd=ROOT, env=env,
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stdout + out.stderr
    # The slot ran in the render thread (else the test proves nothing), exec ended with the code
    assert "exec 102 render thread [True]" in out.stdout, out.stdout + out.stderr

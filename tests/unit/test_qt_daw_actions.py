"""The daw bar's per-screen actions (zynqt/bar_actions.py, docs/qt-daw-actions.md):

- BarActions: the actions of the screen shown, only in the daw layout and not under a sheet or a
  dialog; a tap runs the action's CUIA (as the wiring configuration writes it) or its callable, a
  long press its hold; inactive actions do nothing; MORE's list (the options list) runs the
  actions and the bar's own buttons left out;
- zyn.barPress: the bar's buttons send the keypad keys' CUIAs (long press: BACK B, ALL_NOTES_OFF);
- DawBar.qml offscreen: the actions declared are the buttons shown, at 1280x800 (100 %, 150 %,
  200 %) and 800x480; what doesn't fit goes under MORE with the bar's buttons left out; taps and
  long presses reach the right action.
"""

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtCore")
ui_mod = pytest.importorskip("zynqt.ui")

from tests.unit.test_qt_gui_thread import app  # noqa: E402,F401
from zynqt import bar_actions, layout  # noqa: E402
from zynqt.bar_actions import BarActions  # noqa: E402

ZynUI = ui_mod.ZynUI
REPO = Path(__file__).resolve().parents[2]


# --- BarActions -----------------------------------------------------------------------------------

class Screen:
    def __init__(self, actions):
        self.actions = actions

    def bar_actions(self):
        return self.actions


def bar_ui(screen, mode="daw", sheet=None, overlay=False):
    ui = SimpleNamespace(_layout_mode=mode, current_screen="mixer", cuias=[], options=[], pressed=[])
    ui.sheet_base = lambda: sheet
    ui._overlay_shown = lambda: overlay
    ui._screen_obj = lambda: screen
    ui.run_cuia_text = ui.cuias.append
    ui.show_options = lambda title, options: ui.options.append((title, options))
    ui.barPress = lambda name, held: ui.pressed.append((name, held))
    return ui


def test_actions_are_normalized_and_given_to_qml_without_callables(app):
    calls = []
    screen = Screen([{"id": "a", "label": "A", "tap": "COPY 0", "hold": "COPY 1"},
                     {"id": "b", "glyph": "x", "title": "Bee", "tap": lambda: calls.append("b"), "lit": True},
                     {"id": "c", "label": "C", "tap": "X", "active": False},
                     {"label": "no id", "tap": "X"}, {"id": "d", "label": "no tap"}, "junk"])
    ba = BarActions(bar_ui(screen))
    ba.refresh()
    assert ba.items == [
        {"id": "a", "label": "A", "glyph": "", "title": "A", "lit": False, "toggle": False, "active": True,
         "hold": True},
        {"id": "b", "label": "", "glyph": "x", "title": "Bee", "lit": True, "toggle": True, "active": True,
         "hold": False},
        {"id": "c", "label": "C", "glyph": "", "title": "C", "lit": False, "toggle": False, "active": False,
         "hold": False},
    ]


@pytest.mark.parametrize("kwargs", [{"mode": "keypad"}, {"sheet": "mixer"}, {"overlay": True}])
def test_no_actions_outside_the_daw_layout_or_under_a_sheet_or_dialog(app, kwargs):
    ba = BarActions(bar_ui(Screen([{"id": "a", "label": "A", "tap": "X"}]), **kwargs))
    ba.refresh()
    assert ba.items == []


def test_screens_without_actions_and_failing_ones_give_none(app):
    class Broken:
        def bar_actions(self):
            raise RuntimeError("no")
    for screen in (None, SimpleNamespace(), Broken()):
        ba = BarActions(bar_ui(screen))
        ba.refresh()
        assert ba.items == []


def test_tap_and_hold_run_the_cuia_or_callable(app):
    calls = []
    screen = Screen([{"id": "a", "label": "A", "tap": "V5_ZYNPOT_SWITCH 2,S", "hold": "V5_ZYNPOT_SWITCH 2,B"},
                     {"id": "b", "label": "B", "tap": lambda: calls.append("tap")},
                     {"id": "c", "label": "C", "tap": "BACK B", "active": False}])
    ui = bar_ui(screen)
    ba = BarActions(ui)
    ba.trigger("a", False)
    ba.trigger("a", True)
    ba.trigger("b", False)
    ba.trigger("b", True)            # no hold: the tap's
    ba.trigger("c", False)           # inactive: nothing
    ba.trigger("zz", False)          # unknown: nothing
    assert ui.cuias == ["V5_ZYNPOT_SWITCH 2,S", "V5_ZYNPOT_SWITCH 2,B"]
    assert calls == ["tap", "tap"]


def test_the_change_signal_fires_when_the_actions_change(app):
    screen = Screen([{"id": "a", "label": "A", "tap": "X", "lit": False}])
    ba = BarActions(bar_ui(screen))
    seen = []
    ba.changed.connect(lambda: seen.append(1))
    ba.refresh()
    ba.refresh()
    screen.actions[0]["lit"] = True
    ba.refresh()
    assert len(seen) == 2 and ba.items[0]["lit"] is True


def test_more_lists_the_rest_and_runs_it(app):
    calls = []
    screen = Screen([{"id": "a", "label": "A", "tap": "X"},
                     {"id": "b", "label": "B", "title": "Bee", "tap": lambda: calls.append("b"), "lit": True},
                     {"id": "c", "label": "C", "tap": "Y", "active": False}])
    ui = bar_ui(screen)
    ba = BarActions(ui)
    ba.overflow([{"id": "b", "bar": False}, {"id": "c", "bar": False},
                 {"id": "tempo", "bar": True, "title": "Tempo"}])
    title, options = ui.options[0]
    assert title == "More"
    assert [o[0] for o in options] == ["☒ Bee", "Tempo"]      # the inactive one left out
    for o in options:
        o[1]()
    assert calls == ["b"] and ui.pressed == [("tempo", False)]


# --- zyn.barPress -----------------------------------------------------------------------------------

@pytest.mark.parametrize("name, held, sent", [
    ("back", False, "BACK S"), ("back", True, "BACK B"), ("options", False, "MENU"),
    ("alt", False, "TOGGLE_ALT_MODE"), ("tempo", False, "TEMPO"), ("record", False, "TOGGLE_RECORD"),
    ("stop", False, "STOP"), ("stop", True, "ALL_NOTES_OFF"), ("play", False, "TOGGLE_PLAY"),
    ("play", True, "TOGGLE_PLAY"), ("menu", False, "MAIN_MENU"), ("help", False, "HELP"),
])
def test_the_bar_buttons_send_the_keypad_keys_cuias(name, held, sent):
    ui = SimpleNamespace(sent=[], panels=[])
    ui.run_cuia_text = ui.sent.append
    ui.panelSwitch = ui.panels.append
    ZynUI.barPress(ui, name, held)
    assert ui.sent == [sent] and ui.panels == []


def test_the_panel_buttons_are_panel_switches():
    ui = SimpleNamespace(sent=[], panels=[])
    ui.run_cuia_text = ui.sent.append
    ui.panelSwitch = ui.panels.append
    for name in layout.PANEL_SWITCHES:
        ZynUI.barPress(ui, name, False)
    ZynUI.barPress(ui, "bogus", False)
    assert ui.panels == list(layout.PANEL_SWITCHES) and ui.sent == []


def test_run_cuia_text_parses_the_parameters():
    from zyngine.zynthian_state_manager import zynthian_state_manager
    ui = SimpleNamespace(ran=[], state_manager=SimpleNamespace())
    ui.state_manager.parse_cuia_params = lambda s: zynthian_state_manager.parse_cuia_params(None, s)
    ui._run_cuia = lambda name, params: ui.ran.append((name, params))
    ZynUI.run_cuia_text(ui, "V5_ZYNPOT_SWITCH 2,S")
    ZynUI.run_cuia_text(ui, "MENU")
    assert ui.ran == [("V5_ZYNPOT_SWITCH", [2, "S"]), ("MENU", [])]


# --- DawBar.qml ---------------------------------------------------------------------------------------

DAWBAR = r"""
import sys, time, json
from PySide6.QtCore import (Q_ARG, Q_RETURN_ARG, QCoreApplication, QEvent, QEventLoop, QMetaObject, QObject, Property,
                            QPointF, Qt, QUrl, Signal, Slot)
from PySide6.QtGui import QGuiApplication, QMouseEvent
from PySide6.QtQml import QQmlComponent, QQmlEngine
app = QGuiApplication([])
qml_dir = sys.argv[1]

class Leds(QObject):
    changed = Signal()
    @Property("QVariantList", notify=changed)
    def colors(self): return []
    @Property("QVariantList", notify=changed)
    def lit(self): return []

class Actions(QObject):
    changed = Signal()
    def __init__(self, parent):
        super().__init__(parent)
        self._items = []
        self.log = []
    @Property("QVariantList", notify=changed)
    def items(self): return self._items
    def set(self, n, inactive=()):
        self._items = [{"id": f"a{i}", "label": f"A{i}", "glyph": "", "title": f"A{i}", "lit": i == 0,
                        "toggle": i == 0, "active": i not in inactive, "hold": True} for i in range(n)]
        self.changed.emit()
    @Slot(str, bool)
    def trigger(self, i, held): self.log.append(f"trigger:{i}:{int(held)}")
    @Slot("QVariantList")
    def overflow(self, entries):
        self.log.append("more:" + ",".join(("bar." if e["bar"] else "") + e["id"] for e in entries))

class Zyn(QObject):
    changed = Signal()
    def __init__(self):
        super().__init__()
        self._leds = Leds(self)
        self._actions = Actions(self)
    @Property(QObject, constant=True)
    def keypadLeds(self): return self._leds
    @Property(QObject, constant=True)
    def barActions(self): return self._actions
    @Property(bool, notify=changed)
    def canGoBack(self): return True
    @Property(bool, notify=changed)
    def altMode(self): return False
    @Property(str, notify=changed)
    def baseScreen(self): return "mixer"
    @Property(str, notify=changed)
    def layoutPanel(self): return "mixer"
    @Property("QVariantMap", notify=changed)
    def status(self): return {"tempo": 120.0}
    @Slot(str, bool)
    def barPress(self, name, held): self._actions.log.append(f"press:{name}:{int(held)}")

engine = QQmlEngine()
zyn = Zyn()
engine.rootContext().setContextProperty("zyn", zyn)

def spin(ms):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        app.processEvents(QEventLoop.AllEvents, 5)

keep = []   # components and their windows (else collected)

def make(w, h, scale):
    c = QQmlComponent(engine)
    c.setData((('import QtQuick\nimport "file://' + qml_dir + '"\n'
               'Window { id: win; width: %d; height: 200; visible: true\n'
               '  Component.onCompleted: { Theme.screenWidth = %d; Theme.screenHeight = %d; Theme.uiScale = %f }\n'
               '  property alias bar: bar\n'
               '  DawBar { id: bar; width: parent.width; height: Theme.barHeight }\n'
               '  function shown() { const out = []; for (const b of bar.buttons) {\n'
               '      if (b.spacer || b.prio > bar.maxPrio) continue\n'
               '      if (b.ctx !== undefined) { const it = bar.ctxItem(b.ctx); out.push("[" + (it ? it.id : "") + "]") }\n'
               '      else out.push(b.id) }\n'
               '    return out.join(" ") + " @" + bar.buttonWidth }\n'
               '  function slotX(id) { let x = 0; for (const b of bar.buttons) {\n'
               '      if (b.prio > bar.maxPrio) continue\n'
               '      const w = b.spacer ? bar.spacerWidth : bar.buttonWidth\n'
               '      if (b.id === id) return x + w / 2\n'
               '      x += w }\n'
               '    return -1 } }') % (w, w, h, scale)).encode(), QUrl())
    win = c.create()
    if win is None:
        sys.exit(c.errorString())
    keep.append((c, win))
    spin(100)
    return win

clock = [1000]
def send(win, kind, x, y, buttons, dt):
    clock[0] += dt
    p = QPointF(x, y)
    button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
    ev = QMouseEvent(kind, p, p, win.mapToGlobal(p), button, buttons, Qt.NoModifier)
    ev.setTimestamp(clock[0])
    QCoreApplication.sendEvent(win, ev)
    spin(5)

def call(win, name, *args):
    # a function of the QML window
    return QMetaObject.invokeMethod(win, name, Qt.DirectConnection, Q_RETURN_ARG("QVariant"),
                                    *[Q_ARG("QVariant", x) for x in args])

out = {}
cases = [("1280x800@1", 1280, 800, 1.0), ("1280x800@1.5", 853, 533, 1.5), ("1280x800@2", 640, 400, 2.0),
         ("800x480", 800, 480, 1.0)]
for name, w, h, scale in cases:
    win = make(w, h, scale)
    for n in (0, 2, 4, 6):
        zyn._actions.set(n)
        spin(30)
        out[f"{name}/{n}"] = call(win, "shown")
    win.close()
    spin(30)

# Taps on 1280x800@1 with 6 actions: an action, its long press, MORE, an inactive one, a bar button
win = make(1280, 800, 1.0)
zyn._actions.set(6, inactive=(1,))
spin(30)
def tap_slot(slot, hold=False):
    sx = call(win, "slotX", slot)
    send(win, QEvent.MouseButtonPress, sx, 20, Qt.LeftButton, 400)
    spin(1100 if hold else 30)
    send(win, QEvent.MouseButtonRelease, sx, 20, Qt.NoButton, 1100 if hold else 50)
    spin(50)
tap_slot("ctx0")
tap_slot("ctx0", hold=True)
tap_slot("ctx1")
tap_slot("ctx3")
tap_slot("stop", hold=True)
tap_slot("tempo")
out["log"] = " ".join(zyn._actions.log)
zyn._actions.log.clear()
win.close()
# MORE at 150 %: the actions and the bar's buttons left out
win = make(853, 533, 1.5)
zyn._actions.set(4)
spin(30)
tap_slot("ctx2")
out["log150"] = " ".join(zyn._actions.log)
print("RESULT " + json.dumps(out))
"""


def test_the_bar_shows_the_screens_actions_and_overflows(tmp_path):
    pytest.importorskip("PySide6.QtQuick")
    script = tmp_path / "dawbar.py"
    script.write_text(DAWBAR)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, str(script), str(REPO / "zynqt" / "qml")], capture_output=True,
                         text=True, env=env, timeout=120)
    assert out.returncode == 0, out.stderr[-3000:]
    import json
    line = next(x for x in out.stdout.splitlines() if x.startswith("RESULT "))
    r = json.loads(line[len("RESULT "):])
    left = "back mixer chain step zs3"
    right = "options alt tempo record stop play menu help"
    # 1280x800 at 100 %: every button, four slots for the screen's actions (75 px each)
    assert r["1280x800@1/0"] == f"{left} [] [] [] [] {right} @75"
    assert r["1280x800@1/2"] == f"{left} [a0] [a1] [] [] {right} @75"
    assert r["1280x800@1/4"] == f"{left} [a0] [a1] [a2] [a3] {right} @75"
    assert r["1280x800@1/6"] == f"{left} [a0] [a1] [a2] [more] {right} @75"
    # 150 %: ALT, TEMPO and ⓘ left out: they take the free slots, else go under MORE
    right150 = "options record stop play menu"
    assert r["1280x800@1.5/0"] == f"{left} [alt] [tempo] [help] {right150} @65"
    assert r["1280x800@1.5/2"] == f"{left} [a0] [a1] [more] {right150} @65"
    assert r["1280x800@1.5/6"] == f"{left} [a0] [a1] [more] {right150} @65"
    # 200 % (640x400): one slot, MORE
    assert r["1280x800@2/0"] == "back mixer chain step zs3 [more] options stop play menu @64"
    assert r["1280x800@2/4"] == "back mixer chain step zs3 [more] options stop play menu @64"
    # 800x480: all of them, narrower
    assert r["800x480/4"] == f"{left} [a0] [a1] [a2] [a3] {right} @47"
    # taps: the action, its long press, the inactive one (nothing), MORE (the rest), STOP held, TEMPO
    assert r["log"] == "trigger:a0:0 trigger:a0:1 more:a3,a4,a5 press:stop:1 press:tempo:0"
    assert r["log150"] == "more:a2,a3,bar.alt,bar.tempo,bar.help"

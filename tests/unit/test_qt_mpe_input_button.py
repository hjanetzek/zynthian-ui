"""The top bar's "MPE input here" button (TopBarMpeButton.qml, zyn.mpeInput: zynqt/mpe_input.py;
docs/modulation.md "MPE input here"), QML offscreen in tk and Slate, keypad (800x480) and daw
(1280x800) layouts: hidden without width; shown right of the title, before the status area, within
the bar; "MPE" filled when on, "MPE+" outlined when shared, struck out when off; a tap calls
zyn.mpeInput.tap()."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

QML_SCRIPT = r"""
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QObject, QPointF, Qt, QUrl
from PySide6.QtGui import QGuiApplication, QMouseEvent
from PySide6.QtQml import QQmlComponent, QQmlEngine, QQmlFileSelector
from zynqt.playground import fakes
from zynqt.theme import theme_selectors
app = QGuiApplication([])
repo, theme_name, layout, width, height = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5])
qml_dir = repo + "/zynqt/qml"
fakes.register_qml_types()
engine = QQmlEngine()
selector = QQmlFileSelector(engine)
selector.setExtraSelectors(theme_selectors(theme_name, qml_dir)[1])
zyn = fakes.Zyn(fakes.Launcher())
zyn.screen = "chain_options"
engine.rootContext().setContextProperty("zyn", zyn)
engine.rootContext().setContextProperty("mainMeters", fakes.Meters())
c = QQmlComponent(engine)
c.setData(('import QtQuick\nimport "file://%s"\n' % qml_dir + '''
Window {
    id: win; width: %d; height: %d; visible: true
    QtObject {
        id: mpe; objectName: "mpe"
        property bool shown: false
        property string state: ""
        property string chainTitle: "A"
        property int taps: 0
        function tap() { taps++ }
    }
    Component.onCompleted: zyn.mpeInput = mpe
    TopBar {
        id: bar; objectName: "bar"; width: parent.width; title: "A rather long chain title for the bar"
        height: Theme.elbow ? Theme.topBarHeight + Theme.elbowBar - 4 : Theme.topBarHeight
    }
}''' % (width, height)).encode(), QUrl())
w = c.create()
if w is None:
    sys.exit(c.errorString())

def spin(ms):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        app.processEvents(QEventLoop.AllEvents, 5)

def item(name):
    todo = [w.contentItem()]
    while todo:
        it = todo.pop()
        if it.objectName() == name:
            return it
        todo.extend(it.childItems())
    return None

clock = [1000]
def click_item(it):
    p = it.mapToScene(QPointF(it.width() / 2, it.height() / 2))
    for kind, buttons, dt in ((QEvent.MouseButtonPress, Qt.LeftButton, 500), (QEvent.MouseButtonRelease, Qt.NoButton, 50)):
        clock[0] += dt
        ev = QMouseEvent(kind, p, p, w.mapToGlobal(p), Qt.LeftButton, buttons, Qt.NoModifier)
        ev.setTimestamp(clock[0])
        QCoreApplication.sendEvent(w, ev)
        spin(20)
    spin(80)

probe = QQmlComponent(engine)
probe.setData(('import QtQuick\nimport "file://%s"\nQtObject { property var t: Theme }' % qml_dir).encode(), QUrl())
th = probe.create().property("t")
th.setProperty("screenWidth", width); th.setProperty("screenHeight", height)
th.setProperty("layoutMode", layout)
spin(300)
mpe = w.findChild(QObject, "mpe")
bar, button, title = item("bar"), item("topBarMpeInput"), item("topBarTitle")

def texts(it):
    out, todo = [], [it]
    while todo:
        x = todo.pop()
        if x.property("text") is not None and x.metaObject().className().startswith("QQuickText"):
            out.append({"text": x.property("text"), "strike": x.property("font").strikeOut(),
                        "bold": x.property("font").bold()})
        todo.extend(x.childItems())
    return out

def state():
    plate = button.childItems()[0] if button.childItems() else None
    return {"visible": button.isVisible(), "w": button.width(), "x": button.mapToScene(QPointF(0, 0)).x(),
            "titleRight": title.mapToScene(QPointF(title.width(), 0)).x(),
            "plateH": plate.height() if plate else 0, "plateY": plate.mapToScene(QPointF(0, 0)).y() if plate else 0,
            "fill": plate.property("color").alpha() if plate else 0, "texts": texts(button)}

out = {"barH": bar.height(), "barW": bar.width(), "hidden": state()}
for s in ("on", "shared", "off"):
    mpe.setProperty("shown", True); mpe.setProperty("state", s); spin(100)
    out[s] = state()
click_item(button)
out["taps"] = mpe.property("taps")
print("RESULT " + json.dumps(out), flush=True)
sys.stderr.flush()
os._exit(0)
"""


@pytest.mark.parametrize("theme, layout, width, height", [
    ("tk", "keypad", 800, 480), ("slate", "keypad", 800, 480),
    ("tk", "daw", 1280, 800), ("slate", "daw", 1280, 800)])
def test_the_mpe_input_button_in_the_top_bar(tmp_path, theme, layout, width, height):
    pytest.importorskip("PySide6.QtQuick")
    script = tmp_path / "mpebutton.py"
    script.write_text(QML_SCRIPT)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, str(script), str(REPO), theme, layout, str(width), str(height)],
                         capture_output=True, text=True, env=env, timeout=90)
    assert out.returncode == 0, out.stderr[-3000:]
    r = json.loads(next(x for x in out.stdout.splitlines() if x.startswith("RESULT "))[len("RESULT "):])
    hidden = r["hidden"]
    assert not hidden["visible"] and hidden["w"] == 0, hidden
    for s in ("on", "shared", "off"):
        st = r[s]
        # right of the title (which ends before it), within the bar
        assert st["visible"] and st["w"] > 0 and st["titleRight"] <= st["x"], (s, st)
        assert st["x"] + st["w"] <= r["barW"] and 0 < st["plateH"] <= r["barH"], (s, st)
        assert 0 <= st["plateY"] and st["plateY"] + st["plateH"] <= r["barH"], (s, st)
    assert r["on"]["texts"] == [{"text": "MPE", "strike": False, "bold": True}] and r["on"]["fill"] == 255
    assert r["shared"]["texts"] == [{"text": "MPE+", "strike": False, "bold": False}] and r["shared"]["fill"] == 0
    assert r["off"]["texts"] == [{"text": "MPE", "strike": True, "bold": False}] and r["off"]["fill"] == 0
    assert r["taps"] == 1

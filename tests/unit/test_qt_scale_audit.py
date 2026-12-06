"""The screen scaling audit (zynqt/scale_audit.py, tools/scale_audit.py): a guard against sizes
that don't follow the screen scaling.

- compare() flags the texts whose drawn size grew less than half of the scaling's change (and,
  scaling down, shrank too little), matched by their ancestors and text;
- walk() reads a real scene: a container laid out at the window's size / s and drawn s times
  larger, as Main.qml's ui item. A text in pixels, one from the size before scaling (as
  Theme.refHeight) and one in a scaled grid of fitCount columns follow; one that is a part of its
  parent's size as it is (the mistake) is flagged;
- the real theme: tk's tokens that are parts of the screen (top bar, keypad, grid columns) take
  the screen before scaling, so the scaled UI's top bar and keypad are drawn larger.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))


def entry(key, px):
    return {"key": key, "text": key, "px": px, "height": px}


def test_compare_flags_what_doesnt_grow():
    from zynqt.scale_audit import compare
    a = [entry("A|fixed", 20), entry("B|part", 20), entry("C|dup", 10), entry("C|dup", 10), entry("D|gone", 9)]
    b = [entry("A|fixed", 30), entry("B|part", 20.5), entry("C|dup", 15), entry("C|dup", 11)]
    flagged = compare(a, b, 1.5)
    assert [(x["key"], g) for x, _, g in flagged] == [("B|part", 1.025), ("C|dup", 1.1)]
    # scaling down: what didn't shrink
    assert [x["key"] for x, _, _ in compare(b, a, 1 / 1.5)] == ["B|part", "C|dup"]


SCENE = r"""
import QtQuick
Item {
    id: win
    width: 800; height: 480
    property real s: 1
    Item {
        id: ui
        anchors.centerIn: parent
        width: win.width / win.s; height: win.height / win.s
        scale: win.s
        readonly property real refHeight: height * win.s
        Text { y: 0; text: "pixels"; font.pixelSize: 20 }
        Text { y: 40; text: "part of the parent"; font.pixelSize: Math.round(ui.height * 0.05) }
        Text { y: 80; text: "before scaling"; font.pixelSize: Math.round(ui.refHeight * 0.05) }
        Grid {
            y: 120
            columns: Math.max(1, Math.round(4 / win.s))
            Repeater {
                model: 4
                Item {
                    width: ui.width / parent.columns; height: 40
                    Text { text: "tile " + index; font.pixelSize: Math.round(parent.width * 0.1) }
                }
            }
        }
        Text { y: 300; text: "hidden"; visible: false; font.pixelSize: 10 }
    }
}
"""

WALK = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from zynqt.scale_audit import walk, compare
app = QGuiApplication([])
v = QQuickView()
v.setSource(QUrl.fromLocalFile(sys.argv[2]))
if v.status() != QQuickView.Ready:
    sys.exit(str([e.toString() for e in v.errors()]))
root = v.rootObject()
a = walk(root)
root.setProperty("s", 1.5)
b = walk(root)
print(json.dumps({"texts": [e["text"] for e in a],
                  "flagged": [x["text"] for x, _, _ in compare(a, b, 1.5)],
                  "pixels": [e["px"] for e in b if e["text"] == "pixels"]}))
"""


def run_script(tmp_path, script, *args):
    pytest.importorskip("PySide6.QtQuick")
    path = tmp_path / "script.py"
    path.write_text(script)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, str(path), str(REPO), *args], capture_output=True, text=True,
                         env=env, timeout=60)
    assert out.returncode == 0, out.stderr[-2000:]
    return out.stdout.strip().splitlines()[-1]


def test_walk_finds_the_text_that_is_a_part_of_the_screen_as_it_is(tmp_path):
    import json
    scene = tmp_path / "scene.qml"
    scene.write_text(SCENE)
    res = json.loads(run_script(tmp_path, WALK, str(scene)))
    assert "hidden" not in res["texts"]
    assert {"pixels", "part of the parent", "before scaling", "tile 0", "tile 3"} <= set(res["texts"])
    assert res["flagged"] == ["part of the parent"]
    assert res["pixels"] == [30.0]          # 20 px drawn 1.5 times larger


TOKENS = r"""
import json, sys
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
app = QGuiApplication([])
qml_dir, theme = sys.argv[2], sys.argv[3]
engine = QQmlEngine()
engine.rootContext().setContextProperty("zynConfig", {"fontSize": 16, "uiScale": "", "mainMenuColumns": 0})
c = QQmlComponent(engine)
path = qml_dir + ("/" + theme if theme else "")
c.setData(('import QtQuick\nimport "file://' + qml_dir + '"\n' + open(path + "/Theme.qml").read()
           .replace("pragma Singleton\n", "").replace("import QtQuick\n", "", 1)).encode(), QUrl.fromLocalFile(path + "/ScaleTestTheme.qml"))   # not the qmldir singleton's name
t = c.create()
if t is None:
    sys.exit(c.errorString())
res = {}
for s in (1.0, 1.5):
    t.setProperty("screenWidth", 1280 / s)
    t.setProperty("screenHeight", 800 / s)
    t.setProperty("uiScale", s)
    # drawn size: logical x s
    res[str(s)] = {k: round(t.property(k) * s, 1) for k in ("topBarHeight", "keypadWidth", "keypadKeyHeight", "titleSize")}
    res[str(s)]["columns"] = t.fitCount(t.property("mainMenuColumns") or 4)
print(json.dumps(res))
"""


@pytest.mark.parametrize("theme", ["", "+slate", "+v4"])
def test_screen_parts_of_the_tk_themes_grow_with_the_scaling(tmp_path, theme):
    import json
    res = json.loads(run_script(tmp_path, TOKENS, str(REPO / "zynqt" / "qml"), theme))
    one, big = res["1.0"], res["1.5"]
    for k in ("topBarHeight", "keypadWidth", "keypadKeyHeight", "titleSize"):
        assert big[k] >= 1.4 * one[k], (theme, k, one[k], big[k])
    assert big["columns"] < one["columns"]

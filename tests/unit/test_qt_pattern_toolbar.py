"""The pattern editor's toolbar (PatternTools.qml, shared by every theme; PatternToolbar.qml places
it) and the note edit overlay (PatternNoteEdit.qml), offscreen: which buttons each theme shows in
which layout, the finger size by touch, and the overlay's OK / Cancel / outside taps and slider."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

SCRIPT = r"""
import sys, time, json
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QObject, Property, QPointF, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication, QMouseEvent
from PySide6.QtQml import QQmlComponent, QQmlEngine, QQmlFileSelector
from PySide6.QtQuick import QQuickItem
app = QGuiApplication([])
qml_dir, theme = sys.argv[1], sys.argv[2]

ROWS = [{"key": "velocity", "name": "Velocity", "kind": "num", "text": "mixed 80–100", "mixed": True,
         "value": 80, "lo": 80, "hi": 100, "min": 1, "max": 127, "step": 1, "labels": []},
        {"key": "transpose", "name": "Transpose", "kind": "transpose", "text": "0", "mixed": False,
         "value": 0, "lo": 0, "hi": 0, "min": 0, "max": 1, "step": 1, "labels": []}]

class Pe(QObject):
    changed = Signal()
    def __init__(self):
        super().__init__()
        self.log = []
        self.sel = False
        self.open = False
    def _p(name, value):
        return Property(type(value) if not isinstance(value, list) else "QVariantList",
                        lambda self: value, constant=True)
    playing = _p("playing", False)
    recording = _p("recording", False)
    ccMode = _p("ccMode", False)
    lanesMode = _p("lanesMode", False)
    ccTitle = _p("ccTitle", "CC 1")
    entryText = _p("entryText", "Vel 100  Dur 1")
    selectRemove = _p("selectRemove", False)
    hasCopy = _p("hasCopy", False)
    block = _p("block", [])
    modeTitle = _p("modeTitle", "")
    title = _p("title", "Pattern 1")
    noteEditTitle = _p("noteEditTitle", "2 notes")
    noteEditRows = _p("noteEditRows", ROWS)
    noteEditRow = _p("noteEditRow", 0)
    @Property(bool, notify=changed)
    def selectMode(self): return self.sel
    @Property(int, notify=changed)
    def selectedCount(self): return 2 if self.sel else 0
    @Property(bool, notify=changed)
    def noteEditOpen(self): return self.open
    @Slot(bool)
    def noteEditClose(self, keep): self.log.append(f"close:{int(keep)}")
    @Slot(int)
    def setNoteEditRow(self, r): pass
    @Slot(str, int)
    def noteEditNudge(self, k, d): self.log.append(f"nudge:{k}:{d}")
    @Slot(str, float)
    def noteEditSet(self, k, v): self.log.append(f"set:{k}:{round(v)}")
    @Slot()
    def editSelection(self): self.log.append("edit")

class Zyn(QObject):
    def __init__(self):
        super().__init__()
        self._pe = Pe()
    @Property(QObject, constant=True)
    def patternEditor(self): return self._pe

engine = QQmlEngine()
sys.path.insert(0, sys.argv[3])
from zynqt.theme import theme_selectors
selector = QQmlFileSelector(engine)     # kept (collected, it selects nothing)
selector.setExtraSelectors(theme_selectors(theme, qml_dir)[1])
zyn = Zyn()
pe = zyn._pe
engine.rootContext().setContextProperty("zyn", zyn)

def spin(ms):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        app.processEvents(QEventLoop.AllEvents, 5)

keep = []
def make(layout, w, h, body):
    c = QQmlComponent(engine)
    c.setData(('import QtQuick\nimport "file://' + qml_dir + '"\n'
               'Window { width: %d; height: %d; visible: true\n'
               '  Component.onCompleted: { Theme.screenWidth = %d; Theme.screenHeight = %d; Theme.layoutMode = "%s" }\n'
               '  %s }' % (w, h, w, h, layout, body)).encode(), QUrl())
    win = c.create()
    if win is None:
        sys.exit(c.errorString())
    keep.append((c, win))
    spin(100)
    return win

def buttons(win):
    bar = win.findChild(QQuickItem, "bar")
    def walk(it):
        for ch in it.childItems():
            if ch.property("baseWidth") is not None:
                if ch.property("visible"):
                    x = ch.mapToItem(bar, QPointF(0, 0)).x()
                    yield (x, ch.property("text"), round(ch.property("width")))
            else:
                yield from walk(ch)
    b = sorted(walk(bar))
    right = round(b[-1][0] + b[-1][2]) if b else 0
    # no overlap: each button ends before the next starts
    overlap = any(b[i][0] + b[i][2] > b[i + 1][0] + 0.5 for i in range(len(b) - 1))
    return [(t, w) for _, t, w in b], round(bar.property("height")), \
        win.findChild(QObject, "finger").property("value"), right, overlap

out = {}
for layout in ("keypad", "daw"):
    for sel in (False, True):
        pe.sel = sel
        win = make(layout, 800, 480, 'PatternToolbar { objectName: "bar"; width: 792 }\n'
                                      'QtObject { objectName: "finger"; property int value: Theme.fingerPx }')
        b, h, finger, right, overlap = buttons(win)
        out[f"{layout}/{int(sel)}"] = {"texts": [t for t, _ in b], "minw": min([w for _, w in b] or [0]),
                                       "h": h, "finger": finger, "right": right, "overlap": overlap}
        win.close()
        spin(20)
pe.sel = False

clock = [1000]
def send(win, kind, x, y, buttons, dt=40):
    clock[0] += dt
    p = QPointF(x, y)
    button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
    ev = QMouseEvent(kind, p, p, win.mapToGlobal(p), button, buttons, Qt.NoModifier)
    ev.setTimestamp(clock[0])
    QCoreApplication.sendEvent(win, ev)
    spin(20)
def tap(win, x, y):
    send(win, QEvent.MouseButtonPress, x, y, Qt.LeftButton)
    send(win, QEvent.MouseButtonRelease, x, y, Qt.NoButton)

pe.open = True
pe.changed.emit()
win = make("daw", 800, 400, 'PatternNoteEdit { objectName: "ne"; anchors.fill: parent }')
ne = win.findChild(QObject, "ne")
out["visible"] = ne.property("visible")
# OK / Cancel: the header's buttons at the sheet's top right; outside: the left
rowH = ne.property("rowH")
tap(win, 800 - 4 - 6 - 20, 4 + (rowH + 8) / 2)        # OK
cancel_x = 800 - 4 - 6 - max(2 * ne.property("buttonW"), 70) - 6 - 20
tap(win, cancel_x, 4 + (rowH + 8) / 2)                # Cancel
tap(win, 20, 200)                                     # outside
# the velocity row's slider: press at its right end; its + button
y0 = 4 + rowH + 8 + rowH / 2
tap(win, 800 - 4 - 6 - ne.property("buttonW") - 12, y0)
tap(win, 800 - 4 - 6 - ne.property("buttonW") / 2, y0)
out["log"] = pe.log
print("RESULT " + json.dumps(out))
"""


def run(tmp_path, theme):
    pytest.importorskip("PySide6.QtQuick")
    script = tmp_path / "tools.py"
    script.write_text(SCRIPT)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, str(script), str(REPO / "zynqt" / "qml"), theme, str(REPO)], capture_output=True,
                         text=True, env=env, timeout=120)
    assert out.returncode == 0, out.stderr[-3000:]
    return json.loads(next(x for x in out.stdout.splitlines() if x.startswith("RESULT "))[len("RESULT "):])


@pytest.mark.parametrize("theme", ["", "slate", "classic", "enterprise", "galactica"])
def test_the_toolbar_by_theme_and_layout(tmp_path, theme):
    r = run(tmp_path, theme)
    daw, sel = r["daw/0"], r["daw/1"]
    # the daw layout: every theme, no transport or undo / redo (the bar's), finger-sized; the
    # selection's tools at the left, [new notes] [LANES] [CC] [PATTERN] right-aligned
    assert daw["texts"] == ["Select", "Vel 100  Dur 1", "Lanes", "CC", "Pattern"]
    assert sel["texts"] == ["Select", "+ Add", "Copy", "Cut", "Del", "Edit 2", "Clear", "Vel 100  Dur 1", "CC",
                            "Pattern"]   # (LANES only in the Lanes mode while selecting: the room)
    assert daw["minw"] >= daw["finger"] and daw["h"] >= 40
    assert daw["right"] == sel["right"] == 792 and not daw["overlap"] and not sel["overlap"]
    if theme in ("classic", "enterprise", "galactica"):
        # the keypad layout: classic's toolbar as before (EASE and galactica build on classic)
        assert r["keypad/0"]["texts"] == ["▶ Play", "● Rec", "Undo", "Redo", "CC", "Lanes", "Vel 100  Dur 1",
                                          "Select", "Menu"]
        assert r["keypad/1"]["texts"][-4:] == ["Copy", "Cut", "Del", "Menu"] and r["keypad/0"]["h"] == 48
    else:
        assert r["keypad/0"]["h"] == 0 and r["keypad/0"]["texts"] == []


def test_the_note_edit_overlay_closes_and_sets(tmp_path):
    r = run(tmp_path, "")
    assert r["visible"] is True
    assert r["log"][:3] == ["close:1", "close:0", "close:1"]
    assert r["log"][3].startswith("set:velocity:") and int(r["log"][3].split(":")[2]) > 110
    assert r["log"][4] == "nudge:velocity:1"

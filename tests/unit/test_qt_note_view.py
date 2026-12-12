"""The note view (zynqt/models/note_view.py, docs/qt-note-view.md): the tempo map, the notes of a
sequence in seconds, the key range, the window of notes (moved by rows), the model on the
playground's fake arranger, and NoteViewScreen.qml offscreen (tk, slate)."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6.QtCore")

from PySide6.QtCore import QCoreApplication  # noqa: E402

from zynqt.models import note_view as nvm  # noqa: E402
from zynqt.playground import fakes  # noqa: E402

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


def test_tempo_map():
    m = nvm.TempoMap([{"beat": 0.0, "bpm": 90.0}, {"beat": 24.0, "bpm": 120.0}, {"beat": 36.0, "bpm": 60.0}])
    assert m.seconds(24) == pytest.approx(16.0)          # 24 beats at 90
    assert m.seconds(36) == pytest.approx(22.0)          # + 12 at 120
    assert m.seconds(37) == pytest.approx(23.0)          # + 1 at 60
    for b in (0, 5.5, 24, 30, 40):
        assert m.beat(m.seconds(b)) == pytest.approx(b)
    assert m.bpm_at(30) == 120.0
    assert nvm.TempoMap([]).seconds(2) == pytest.approx(1.0)   # 120 BPM without a map


def test_key_range_whole_octaves_two_at_least():
    assert nvm.key_range([60, 64, 67]) == (48, 72)
    lo, hi = nvm.key_range([60, 64, 67])
    assert lo % 12 == 0 and hi % 12 == 0 and hi - lo + 1 >= nvm.MIN_KEYS and lo <= 60 and hi >= 67
    assert nvm.key_range([36, 96]) == (36, 96)
    assert nvm.key_range([]) == (48, 72)


def test_song_notes_of_the_fake_song():
    b = fakes.FakeArrangerBackend(bars=20)
    notes = nvm.song_notes(b.state(), (1, 0, 0))
    assert notes == sorted(notes)
    assert {n[4] for n in notes} == {0, 1, 2}
    assert notes[0][0] == 0.0
    assert nvm.song_notes(b.state(), (3, 0, 0)) == []


def test_the_window_moves_by_rows(app):
    w = nvm.NoteWindow()
    notes = [(float(i), 0.5, 60 + i % 12, 100, 0) for i in range(100)]
    w.set_notes(notes)
    inserted, removed, resets = [], [], []
    w.rowsInserted.connect(lambda p, a, b: inserted.append(b - a + 1))
    w.rowsRemoved.connect(lambda p, a, b: removed.append(b - a + 1))
    w.modelReset.connect(lambda: resets.append(1))
    w.update(0.0, 4.0)
    assert w.count == 5 and [r[0] for r in w.rows()] == [0, 1, 2, 3, 4]
    w.update(0.5, 4.0)
    assert inserted == [5] and removed == []               # nothing new yet
    w.update(2.0, 4.0)
    assert w.rows()[0][0] == 1.0 and w.rows()[-1][0] == 6.0
    assert inserted == [5, 2] and removed == [1]
    w.update(1.0, 4.0)                                       # back in time: a reset
    assert resets == [1] and w.rows()[0][0] == 0.0
    assert w.sounding(3.2) == {63: 0}


@pytest.fixture
def view(app):
    ar, nv = fakes.note_view(bars=20)
    yield ar, nv
    nv.hide()
    ar.hide()


def test_the_view_shows_the_arrangers_song(view):
    ar, nv = view
    assert nv.hasSong and nv.title == "Two hands"
    assert [t["name"] for t in nv.tracks] == ["Right hand", "Left hand", "Drums"]
    assert nv.lowKey % 12 == 0 and nv.highKey - nv.lowKey + 1 >= nvm.MIN_KEYS
    assert nv.position == 0 and nv.rate == 0 and nv.notes.count > 0


def test_playing_moves_in_seconds_and_lights_the_keys(view):
    ar, nv = view
    ar.backend.speed = 1.0
    ar.togglePlay()
    ar.backend._t0 -= 2.0                    # 2 s later
    nv._poll()
    assert nv.playing and nv.rate == 1.0 and nv.position == pytest.approx(2.0, abs=0.1)
    assert any(nv.sounding)
    ar.stop()
    nv._poll()
    assert not nv.playing and nv.rate == 0.0 and not any(nv.sounding)


def test_look_ahead_is_clamped_and_zooms(view):
    _, nv = view
    nv.zoomBy(1.4)
    assert nv.lookAhead == pytest.approx(4.0 / 1.4)
    nv.setLookAhead(100)
    assert nv.lookAhead == nvm.LOOKAHEAD_MAX
    assert [a["id"] for a in nv.bar_actions()] == ["arranger", "song", "zoom_out", "zoom_in"]


def test_show_sequence_from_a_pad(view):
    ar, nv = view
    nv.show_sequence((0, 0, 2))
    assert ar.ui.log[-1] == "show note_view" and ar.title == "Pad C1: Riff"


SCREEN = r"""
import sys, time, json
sys.path.insert(0, sys.argv[3])
from PySide6.QtCore import QEventLoop, QObject, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine, QQmlFileSelector
from PySide6.QtQuick import QQuickItem
app = QGuiApplication([])
qml_dir, theme = sys.argv[1], sys.argv[2]
from zynqt.playground import fakes
engine = QQmlEngine()
if theme:
    selector = QQmlFileSelector(engine)
    selector.setExtraSelectors([theme])
ar, nv = fakes.note_view(bars=40)
zyn = fakes.Zyn(fakes.Launcher())
zyn.arrangerModel = ar
zyn.noteViewModel = nv
engine.rootContext().setContextProperty("zyn", zyn)
c = QQmlComponent(engine)
c.setData(('import QtQuick\nimport "file://' + qml_dir + '"\n'
           'Window { width: 1280; height: 700; visible: true\n'
           '  NoteViewScreen { objectName: "screen"; anchors.fill: parent } }').encode(), QUrl())
w = c.create()
if w is None:
    sys.exit(c.errorString())

def spin(ms):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        app.processEvents(QEventLoop.AllEvents, 5)

spin(300)
kb = w.findChild(QQuickItem, "noteKeyboard")
sc = w.findChild(QQuickItem, "noteScroller")
lane = w.findChild(QQuickItem, "noteLane")
def note_items():
    return [i for i in sc.childItems() if i.property("pitch") is not None]
out = {"low": kb.property("low"), "high": kb.property("high"),
       "keys": len([i for i in kb.childItems() if i.property("modelData") is not None]),
       "notes": len(note_items()), "model": nv.notes.count, "y0": sc.property("y"), "lane": lane.property("height")}
# a note's place: its bottom on the hit line when it is due
first = min(note_items(), key=lambda i: i.property("start"))
out["firstBottom"] = sc.property("y") + first.property("y") + first.property("height")
ar.togglePlay()
spin(700)
out["y1"] = sc.property("y")
out["lit"] = sum(1 for k in kb.childItems() if (k.property("on") or 0) > 0)
ar.stop()
spin(100)
print("RESULT " + json.dumps(out))
nv.hide(); ar.hide()
"""


@pytest.mark.parametrize("theme", ["", "slate"])
def test_the_screen_offscreen(tmp_path, theme):
    pytest.importorskip("PySide6.QtQuick")
    script = tmp_path / "notes.py"
    script.write_text(SCREEN)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, str(script), str(REPO / "zynqt" / "qml"), theme, str(REPO)],
                         capture_output=True, text=True, env=env, timeout=120)
    assert out.returncode == 0, out.stderr[-3000:]
    r = json.loads(next(x for x in out.stdout.splitlines() if x.startswith("RESULT "))[len("RESULT "):])
    assert r["keys"] == r["high"] - r["low"] + 1
    assert r["notes"] == r["model"] > 0
    assert r["y0"] == pytest.approx(r["lane"])                  # position 0: the container at the hit line
    assert r["firstBottom"] == pytest.approx(r["lane"], abs=1)  # the first note is due now
    assert r["y1"] > r["y0"] + 50                               # falling (0.7 s x pixels per second)
    assert r["lit"] > 0


def test_marks_on_notes(app):
    w = nvm.NoteWindow()
    w.set_notes([(float(i), 0.5, 60, 100, 0) for i in range(10)])
    w.update(0.0, 4.0)
    changed = []
    w.dataChanged.connect(lambda a, b, roles: changed.append(a.row()))
    w.set_mark(2, "hit")
    assert w.data(w.index(2), w.MARK) == "hit" and changed == [2]
    w.set_mark(9, "missed")                  # outside the window: kept, no signal
    assert changed == [2]
    w.clear_marks()
    assert w.data(w.index(2), w.MARK) == ""


def test_the_keyboard_plays_on_the_play_channel_and_tells_listeners(view):
    ar, nv = view
    heard = []
    nv.key_listeners = [lambda n, v: heard.append((n, v))]
    nv.play_channel = 3
    nv.keyPressed(60, 100)
    nv.keyReleased(60)
    assert ar.backend.log[-2:] == ["note 3 60 100", "note 3 60 0"] and heard == [(60, 100), (60, 0)]


def test_the_rate_follows_the_tempo_factor_and_a_hold(view):
    ar, nv = view
    ar.backend.set_tempo_factor(0.5)
    ar.togglePlay()
    ar.backend._t0 -= 1.0
    nv._poll()
    assert nv.rate == 0.5 and nv.position == pytest.approx(0.5, abs=0.05)
    ar.backend.set_hold(None, int(ar.backend._now_clock()))
    ar.backend._t0 -= 1.0
    nv._poll()
    assert nv.rate == 0.0
    ar.stop()

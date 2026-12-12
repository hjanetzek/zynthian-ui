"""The arranger (zynqt/models/arranger.py, docs/qt-arranger.md): the model on the playground's fake
backend (zynqt/playground/fakes.py), the state parsing on a zynseq-like state, and ArrangerScreen.qml
offscreen (tk, slate): tracks and blocks shown, a tap on the ruler locates to that bar, the
playhead follows the position, zoom."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6.QtCore")

from zynqt.models import arranger as ar  # noqa: E402
from zynqt.playground import fakes  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
PPQN = 1920


# --- the bar grid and the state ---------------------------------------------------------------------------

def test_bar_grid_follows_the_time_signatures_and_places_the_tempos():
    timebase = [{"bar": 1, "tick": 0, "type": 2, "value": 3}, {"bar": 1, "tick": 0, "type": 1, "value": 9000},
                {"bar": 3, "tick": 0, "type": 2, "value": 4}, {"bar": 4, "tick": PPQN * 2, "type": 1, "value": 13200}]
    bars, tempos = ar.bar_grid(timebase, 14)
    assert [(b["bar"], b["beat"], b["bpb"]) for b in bars] == [(1, 0, 3), (2, 3, 3), (3, 6, 4), (4, 10, 4)]
    assert tempos == [{"beat": 0.0, "bpm": 90.0}, {"beat": 12.0, "bpm": 132.0}]
    assert ar.bar_at(bars, 11.9)["bar"] == 4 and ar.bar_at(bars, 2.99)["bar"] == 1


def test_bar_grid_without_a_timebase_uses_the_phrases_bpb():
    bars, tempos = ar.bar_grid(None, 8, 4)
    assert [b["beat"] for b in bars] == [0, 4] and tempos == []


def test_songs_first_then_the_launchers_pads_with_notes():
    state = fakes.FakeArrangerBackend().state()
    assert ar.songs_in_state(state) == [("Two hands", (1, 0, 0)), ("Pad C1: Riff", (0, 0, 2)), ("Pad D1", (0, 0, 3))]


def test_a_song_read_from_the_state():
    backend = fakes.FakeArrangerBackend(bars=20, tracks=3)
    song = ar.song_from_state(backend.state(), (1, 0, 0), backend.chain_names(), backend.colours())
    assert song["title"] == "Two hands"
    assert [(t["channel"], t["name"], t["chain"]) for t in song["tracks"]] == [
        (0, "Piano right", ""), (1, "Piano left", ""), (9, "Drums", "")]
    block = song["tracks"][1]["blocks"][0]
    assert block["start"] == 0 and block["length"] == song["lengthBeats"] and block["pattern"] == 101
    # notes in beats: the bass note on beat 0, a chord on beat 1
    assert block["notes"][0] == [0.0, 1.0, 36] and [n[0] for n in block["notes"][1:4]] == [1.0, 1.0, 1.0]
    assert block["low"] == 36 and block["high"] >= 55
    assert song["bars"][8]["bpb"] == 4 and song["bars"][0]["bpb"] == 3
    assert song["tempos"][0] == {"beat": 0.0, "bpm": 90.0}
    assert ar.song_from_state(backend.state(), (0, 5, 0)) is None


# --- the model ----------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def app():
    from PySide6.QtCore import QCoreApplication
    return QCoreApplication.instance() or QCoreApplication([])


@pytest.fixture
def model(app):
    m = fakes.arranger(bars=20)
    yield m
    m.hide()


def test_it_shows_the_first_song(model):
    assert model.hasSong and model.title == "Two hands" and model.songIndex == 0
    assert len(model.tracks) == 3 and model.lengthBeats == 8 * 3 + 4 * 4 + 8 * 3


def test_a_ruler_tap_locates_to_the_start_of_that_bar(model):
    model.locate(25.3)            # bar 9 (4/4 from beat 24) starts at 24
    assert model.backend.log[-1] == f"locate {24 * PPQN}"
    model.locate(-5)
    assert model.backend.log[-1] == "locate 0"


def test_stop_goes_back_to_the_start_and_restores_the_tempo_and_time_signature(model):
    b = model.backend
    b._timebase = (100.0, 4)
    model.locate(30)
    model.togglePlay()
    assert model.playing and b.log[-1] == "play"
    b._timebase = (132.0, 3)      # the song's timebase changed the transport
    model.stop()
    assert b.log[-3:] == ["stop", "locate 0", "timebase 100.0 4"]
    assert not model.playing


def test_the_end_of_the_song_restores_the_timebase_also_when_hidden(model):
    b = model.backend
    model.togglePlay()
    model.hide()
    assert model._timer.isActive()            # still watching the song
    b._playing = False                        # it ended
    model._poll()
    assert b.log[-1] == "timebase 120.0 4" and not model._timer.isActive()


def test_track_names_from_the_song_info_and_the_chains(model):
    assert [(t["name"], t["chain"]) for t in model.tracks] == [("Right hand", "Piano right"),
                                                               ("Left hand", "Piano left"), ("Drums", "")]   # the chain's name only when it differs


def test_the_tracks_chains_mute_solo_and_record(model):
    chains = model.trackChains
    assert [(c["chainId"], c["record"]) for c in chains] == [(1, None), (2, None), (-1, None)]
    model.toggleTrack(0, "mute")
    model.toggleTrack(1, "solo")
    assert model.backend.log[-2:] == ["toggle 1 mute", "toggle 2 solo"]
    assert model.trackChains[0]["mute"] is True and model.trackChains[1]["solo"] is True
    model.toggleTrack(2, "mute")              # no chain on channel 10: nothing
    assert model.backend.log[-1] == "toggle 2 solo"


def test_transport_cuias_are_the_arrangers(model):
    assert model.cuia_toggle_play() is True and model.playing
    assert model.cuia_stop() is True and not model.playing


def test_arrows_step_by_bars(model):
    model.locate(24)
    model.navigate("right")
    assert model.backend.log[-1] == f"locate {28 * PPQN}"


def test_zoom_is_clamped(model):
    model.setZoom(100)
    assert model.zoom == ar.ZOOM_MAX
    model.zoomBy(0.0001)
    assert model.zoom == ar.ZOOM_MIN


def test_bar_actions_and_the_song_list(model):
    actions = {a["id"]: a for a in model.bar_actions()}
    assert list(actions) == ["import", "song", "notes", "zoom_out", "zoom_in"]
    actions["zoom_in"]["tap"]()
    assert model.zoom == pytest.approx(1.5)
    actions["song"]["tap"]()
    assert model.ui.log[-1] == "options Arranger: show: Two hands, Pad C1: Riff, Pad D1"
    model.selectSong(1)
    assert model.title == "Pad C1: Riff" and len(model.tracks) == 1 and model.lengthBeats == 4


def test_show_sequence_from_the_launcher(model):
    model.show_sequence((0, 0, 3))
    assert model.ui.log[-1] == "show arranger" and model.title == "Pad D1"


def test_zynseqs_state_signal_redraws_only_a_change(model):
    from PySide6.QtCore import QObject, Signal

    class Bridge(QObject):
        seqStateChanged = Signal()
    bridge = Bridge()
    model.ui.bridge = bridge
    m = ar.Arranger(model.ui, model.backend)
    m.build()
    changed, switched = [], []
    m.songChanged.connect(lambda: changed.append(1))
    m.songSwitched.connect(lambda: switched.append(1))
    bridge.seqStateChanged.emit()
    assert changed == [] and switched == []
    model.backend._state["patns"]["101"]["events"].pop()
    bridge.seqStateChanged.emit()
    assert changed == [1] and switched == []
    m.selectSong(1)
    assert switched == [1]
    m.hide()


def test_the_keypad_leds_show_the_play_state(model):
    lit = {}

    class Leds:
        wscolor_active2, wscolor_green, wscolor_yellow, wscolor_red = "a2", "green", "yellow", "red"

        def set_led(self, i, c):
            lit[i] = c
    model.ui.keypad_leds = Leds()
    model.update_wsleds(list(range(20)))
    assert lit == {2: "a2", 3: "a2"}
    model.togglePlay()
    model.update_wsleds(list(range(20)))
    assert lit[3] == "green"


def test_a_song_plays_once_through_the_real_backend():
    """ZynseqBackend.play: repeat 1 for songs (enableChannel may have set loop), not for pads"""
    calls = []

    class Lib:
        def __getattr__(self, name):
            return lambda *a: calls.append((name,) + a)
    class Backend(ar.ZynseqBackend):
        libseq = Lib()
    backend = Backend(None)
    backend.play((1, 0, 0))
    backend.play((0, 2, 3))
    assert calls == [("setSequenceRepeat", 1, 0, 0, 1), ("setPlayState", 1, 0, 0, 2), ("setPlayState", 0, 2, 3, 2)]


# --- ArrangerScreen.qml offscreen ---------------------------------------------------------------------------

SCREEN = r"""
import sys, time, json
sys.path.insert(0, sys.argv[3])
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QObject, QPointF, Qt, QUrl
from PySide6.QtGui import QGuiApplication, QMouseEvent
from PySide6.QtQml import QQmlComponent, QQmlEngine, QQmlFileSelector
from PySide6.QtQuick import QQuickItem
app = QGuiApplication([])
qml_dir, theme = sys.argv[1], sys.argv[2]
from zynqt.playground import fakes
engine = QQmlEngine()
if theme:
    selector = QQmlFileSelector(engine)
    selector.setExtraSelectors([theme])
model = fakes.arranger(bars=40)
zyn = fakes.Zyn(fakes.Launcher())
zyn.arrangerModel = model
engine.rootContext().setContextProperty("zyn", zyn)
c = QQmlComponent(engine)
c.setData(('import QtQuick\nimport "file://' + qml_dir + '"\n'
           'Window { width: 1280; height: 700; visible: true\n'
           '  ArrangerScreen { id: s; objectName: "screen"; anchors.fill: parent } }').encode(), QUrl())
w = c.create()
if w is None:
    sys.exit(c.errorString())

def spin(ms):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        app.processEvents(QEventLoop.AllEvents, 5)

clock = [1000]
def tap(x, y):
    for kind, buttons in ((QEvent.MouseButtonPress, Qt.LeftButton), (QEvent.MouseButtonRelease, Qt.NoButton)):
        clock[0] += 60
        p = QPointF(x, y)
        ev = QMouseEvent(kind, p, p, w.mapToGlobal(p), Qt.LeftButton, buttons, Qt.NoModifier)
        ev.setTimestamp(clock[0])
        QCoreApplication.sendEvent(w, ev)
    spin(80)

spin(300)
screen = w.findChild(QQuickItem, "screen")
body = w.findChild(QQuickItem, "arrangerBody")
ruler = w.findChild(QQuickItem, "arrangerRuler")
head = w.findChild(QQuickItem, "arrangerPlayhead")
out = {"fp": screen.property("fp"), "rowHeight": screen.property("rowHeight"),
       "headerWidth": screen.property("headerWidth"), "beatWidth": screen.property("beatWidth"),
       "contentWidth": body.property("contentWidth"), "rulerX": ruler.property("x")}
# a tap on the ruler over bar 3 (3/4: beats 6..9): locates to beat 6
bw = screen.property("beatWidth")
tap(ruler.property("x") + bw * 7.5, 10)
out["locate"] = model.backend.log[-1]
spin(200)
out["playheadX"] = head.property("x")
model.togglePlay()
spin(600)
out["playheadMoved"] = head.property("x") > out["playheadX"]
model.stop()
model.setZoom(2.0)
spin(100)
out["beatWidth2"] = screen.property("beatWidth")
model.selectSong(2)
spin(200)
out["rows"] = len(model.tracks)
print("RESULT " + json.dumps(out))
model.hide()
"""


@pytest.mark.parametrize("theme", ["", "slate"])
def test_the_screen_offscreen(tmp_path, theme):
    pytest.importorskip("PySide6.QtQuick")
    script = tmp_path / "arranger.py"
    script.write_text(SCREEN)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, str(script), str(REPO / "zynqt" / "qml"), theme, str(REPO)],
                         capture_output=True, text=True, env=env, timeout=120)
    assert out.returncode == 0, out.stderr[-3000:]
    r = json.loads(next(x for x in out.stdout.splitlines() if x.startswith("RESULT "))[len("RESULT "):])
    assert r["rowHeight"] >= r["fp"] * 1.1                          # rows at least a finger high
    assert r["rulerX"] == r["headerWidth"]
    assert r["contentWidth"] >= r["beatWidth"] * (8 * 3 + 24 * 4 + 8 * 3)
    assert r["locate"] == f"locate {6 * PPQN}"
    assert r["playheadX"] == pytest.approx(r["headerWidth"] * 0 + 6 * r["beatWidth"], abs=3)
    assert r["playheadMoved"] is True
    assert r["beatWidth2"] == pytest.approx(2 * r["beatWidth"])
    assert r["rows"] == 1

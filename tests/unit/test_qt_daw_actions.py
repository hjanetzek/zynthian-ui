"""The daw bar's per-screen actions (zynqt/bar_actions.py, docs/qt-daw-actions.md):

- BarActions: the actions of the screen shown, only in the daw layout and not under a sheet or a
  dialog; a tap runs the action's CUIA (as the wiring configuration writes it) or its callable, a
  long press its hold; inactive actions do nothing; MORE's list (the options list) runs the
  actions and the bar's own buttons left out;
- zyn.barPress: the bar's buttons send the keypad keys' CUIAs (long press: BACK B, ALL_NOTES_OFF);
- the screens' lists: mixer, launcher (with the clipboard, shared with the pattern editor) and the
  pattern editor by edit mode, each sending what the kit's key or knob push sends;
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


# --- the screens' actions ---------------------------------------------------------------------------

def ids(actions):
    return [a["id"] for a in actions]


def by_id(actions):
    return {a["id"]: a for a in actions}


def test_mixer_actions():
    from zynqt.screens.mixer_nav import MixerNav
    chain = SimpleNamespace(chain_id=1)
    ui = SimpleNamespace(chain_manager=SimpleNamespace(get_active_chain=lambda: chain))
    a = MixerNav(ui).bar_actions()
    assert ids(a) == ["add", "move", "chains", "alsa"]
    taps = {k: v["tap"] for k, v in by_id(a).items()}
    # what the kit sends: knob 3 push / bold, BACK bold, the MIX key's bold press
    assert taps == {"add": "V5_ZYNPOT_SWITCH 2,S", "move": "V5_ZYNPOT_SWITCH 2,B", "chains": "BACK B",
                    "alsa": "SCREEN_ALSA_MIXER"}
    assert all(bar_actions.normalize(x) for x in a)


class Libseq:
    def __init__(self, patterns, empty=()):
        self.patterns = patterns         # (phrase, chan) -> pattern
        self.empty = set(empty)
        self.copied = []

    def getPattern(self, scene, phrase, chan, track, pos):
        return self.patterns.get((phrase, chan), 0xFFFFFFFF)

    def isPatternEmpty(self, pattern):
        return pattern in self.empty

    def copyPattern(self, src, dst):
        self.copied.append((src, dst))


def launcher_ui(chains, active, patterns, empty=(), alt=False):
    """The launcher and the pattern editor (its clipboard) on stand-ins"""
    from zynqt.models.launcher import Launcher
    from zynqt.screens.pattern_editor import PatternEditor
    libseq = Libseq(patterns, empty)
    names = {}
    zs = SimpleNamespace(scene=0, phrase=0, phrases=4, libseq=libseq,
                         get_sequence_name=lambda scene, phrase, seq: f"seq{phrase}.{seq}",
                         set_sequence_param=lambda scene, phrase, seq, key, value: names.update({(phrase, seq): value}))
    cm = SimpleNamespace(chains=chains, active_chain=chains[active])
    cm.get_active_chain = lambda: cm.active_chain
    infos, confirms, emitted = [], [], []
    bridge = SimpleNamespace(**{n: SimpleNamespace(connect=lambda f: None) for n in (
        "seqPlayStateChanged", "seqStateChanged", "snapshotLoaded", "chainsChanged", "seqPhraseSelected")})
    ui = SimpleNamespace(chain_manager=cm, state_manager=SimpleNamespace(zynseq=zs), bridge=bridge, alt_mode=alt,
                         infos=infos, confirms=confirms)
    ui.show_info = infos.append
    ui.confirm = lambda text, action: confirms.append((text, action))
    ui.launcher = Launcher(ui)
    ui.launcher.padsChanged.connect(lambda: emitted.append("pads"))
    pe = PatternEditor.__new__(PatternEditor)
    pe.clipboard = 4 * [None]
    pe.ui, pe.zynseq, pe.libseq, pe._shown, pe.pattern = ui, zs, libseq, False, None
    ui.pattern_editor = pe
    ui.names, ui.emitted = names, emitted
    return ui


def chain(chain_id, chan):
    return SimpleNamespace(chain_id=chain_id, midi_chan=chan, get_processors=lambda: [f"proc{chain_id}"])


def test_launcher_actions_and_the_kits_cuias(app):
    chains = {0: chain(0, 256), 1: chain(1, 0), 2: chain(2, 1)}
    ui = launcher_ui(chains, 1, {(0, 0): 10, (0, 1): 11})
    a = ui.launcher.bar_actions()
    assert ids(a) == ["copy", "paste", "add", "move", "chains"]
    d = by_id(a)
    assert (d["copy"]["tap"], d["copy"]["hold"], d["paste"]["tap"], d["paste"]["hold"]) == \
        ("COPY 0", "COPY 1", "PASTE 0", "PASTE 1")
    assert (d["add"]["tap"], d["move"]["tap"], d["chains"]["tap"]) == \
        ("V5_ZYNPOT_SWITCH 2,S", "V5_ZYNPOT_SWITCH 2,B", "BACK B")
    assert d["copy"]["active"] is True and d["paste"]["active"] is False    # nothing copied yet


def test_launcher_copy_and_paste_patterns_shared_with_the_pattern_editor(app):
    chains = {0: chain(0, 256), 1: chain(1, 0), 2: chain(2, 1)}
    ui = launcher_ui(chains, 1, {(0, 0): 10, (0, 1): 11}, empty={11})
    lc = ui.launcher
    lc.cuia_copy([0])
    assert ui.pattern_editor.clipboard[0] == ("PAT", 0, 0, 10)
    assert lc.can_paste(0) is False                    # its own pad
    ui.chain_manager.active_chain = chains[2]
    assert lc.can_paste(0) is True and by_id(lc.bar_actions())["paste"]["active"]
    lc.cuia_paste([0])                                 # empty: at once
    assert ui.state_manager.zynseq.libseq.copied == [(10, 11)]
    assert ui.names[(0, 1)] == "seq0.0" and "pads" in ui.emitted
    ui.state_manager.zynseq.libseq.empty.clear()
    lc.cuia_paste([0])                                 # not empty: asks first
    assert len(ui.confirms) == 1 and "seq0.0" in ui.confirms[0][0]
    ui.confirms[0][1]()
    assert ui.state_manager.zynseq.libseq.copied == [(10, 11), (10, 11)]
    ui.chain_manager.active_chain = chains[0]          # the phrase launchers: nothing to copy or paste
    assert by_id(lc.bar_actions())["copy"]["active"] is False and lc.can_paste(0) is None
    lc.cuia_copy([1])
    assert ui.pattern_editor.clipboard[1] is None and ui.infos[-1] == "This pad can't be copied"


def test_launcher_alt_f_keys_as_tk(app, monkeypatch):
    chains = {0: chain(0, 256), 1: chain(1, 0)}
    ui = launcher_ui(chains, 1, {(0, 0): 10}, alt=True)
    lc = ui.launcher
    sent = []
    mixer = SimpleNamespace(switch=lambda i, t: False, cuia_v5_zynpot_switch=lambda p: sent.append(p) or True)
    ui.qml_screen_objects = {"mixer": mixer}
    assert lc.fkey_labels() == {11: "CLIP 1", 15: "CLIP 2", 19: "ADD"}
    assert lc.switch(15, "B") is True and ui.pattern_editor.clipboard[1] == ("PAT", 0, 0, 10)
    assert lc.switch(19, "S") is True and sent == [[2, "S"]]
    ui.alt_mode = False
    assert lc.switch(15, "B") is False and lc.fkey_labels() == {}


def test_launcher_clipboard_leds_as_tk(app):
    """ALT on the launcher: F1 / F2 orange while empty, else blinking green (can paste), orange (its
    own pad), red (the pad doesn't take it); F3 orange"""
    from zynqt.screens.mixer_nav import MixerNav
    chains = {0: chain(0, 256), 1: chain(1, 0), 2: chain(2, 1)}
    ui = launcher_ui(chains, 1, {(0, 0): 10, (0, 1): 11}, alt=True)
    ui.current_screen = "launcher"
    set_leds = {}
    ui.keypad_leds = SimpleNamespace(wscolor_active="G", wscolor_active2="O", wscolor_red="R",
                                     set_led=lambda i, c: set_leds.update({i: c}),
                                     blink=lambda i, c: set_leds.update({i: "*" + c}))
    leds = list(range(16))
    MixerNav(ui).update_wsleds(leds)
    assert (set_leds[10], set_leds[11], set_leds[12]) == ("O", "O", "O")
    ui.launcher.cuia_copy([0])
    MixerNav(ui).update_wsleds(leds)
    assert set_leds[10] == "*O"                         # its own pad
    ui.chain_manager.active_chain = chains[2]
    MixerNav(ui).update_wsleds(leds)
    assert set_leds[10] == "*G"
    ui.chain_manager.active_chain = chains[0]
    MixerNav(ui).update_wsleds(leds)
    assert set_leds[10] == "*R"


def pattern_editor(mode, cc=False, copied=None, block=None):
    from zynqt.screens import pattern_editor as pem
    pe = pem.PatternEditor.__new__(pem.PatternEditor)
    pe.edit_mode, pe.cc_mode, pe.copied, pe._block, pe.cc_num = mode, cc, copied, block, 7
    pe.ui = SimpleNamespace()
    pe.knobs = []
    pe.zynpot = lambda i, d: pe.knobs.append((i, d))
    pe._ctrl = lambda n: n
    return pe, pem


def test_pattern_editor_actions_by_mode():
    pe, pem = pattern_editor(0)
    assert ids(pe.bar_actions()) == ["undo", "redo", "cc", "select"]
    d = by_id(pe.bar_actions())
    assert d["cc"]["tap"] == "V5_ZYNPOT_SWITCH 0,S" and d["cc"]["label"] == "CC"      # knob 0 push
    assert d["select"]["hold"] == "V5_ZYNPOT_SWITCH 2,B" and d["select"]["lit"] is False   # knob 2 bold
    assert d["undo"]["hold"] is not None and d["redo"]["hold"] is not None
    pe, _ = pattern_editor(0, cc=True)
    assert ids(pe.bar_actions()) == ["undo", "redo", "cc", "cc_num"]
    assert by_id(pe.bar_actions())["cc"]["label"] == "NOTES" and by_id(pe.bar_actions())["cc_num"]["label"] == "CC7"
    pe, _ = pattern_editor(pem.EDIT_MODE_BLOCK, block=[0, 0, 3, 2])
    a = by_id(pe.bar_actions())
    assert ids(pe.bar_actions()) == ["select", "copy", "cut", "delete", "edit"]
    assert a["select"]["lit"] is True and a["cut"]["tap"] == "V5_ZYNPOT_SWITCH 2,S"      # knob 2 push: cut
    assert all(a[k]["active"] for k in ("copy", "cut", "delete", "edit"))
    pe, _ = pattern_editor(pem.EDIT_MODE_BLOCK)
    assert not any(by_id(pe.bar_actions())[k]["active"] for k in ("copy", "cut", "delete", "edit"))
    pe, _ = pattern_editor(pem.EDIT_MODE_BLOCK, copied=[0, 0, 1, 1])
    assert ids(pe.bar_actions()) == ["select"]                          # taps paste
    for mode in (pem.EDIT_MODE_SINGLE, pem.EDIT_MODE_MULTI):
        pe, _ = pattern_editor(mode)
        a = pe.bar_actions()
        assert ids(a) == ["param_prev", "param_next", "dec", "inc"]
        for x in a:
            x["tap"]()
        # the parameter editor's knobs: 3 the parameter, 2 its value
        assert pe.knobs == [(3, -1), (3, 1), (2, -1), (2, 1)]


def test_pattern_editor_paste_keeps_tks_clipboard_format(app):
    chains = {1: chain(1, 0)}
    ui = launcher_ui(chains, 1, {(0, 0): 10, (1, 0): 12}, empty={12})
    pe = ui.pattern_editor
    pe.phrase, pe.sequence, pe.pattern = 1, 0, 12
    ui.launcher.cuia_copy([0])                        # from the launcher (phrase 0)
    pe.cuia_paste([0])
    assert ui.state_manager.zynseq.libseq.copied == [(10, 12)] and ui.names[(1, 0)] == "seq0.0"
    pe.clipboard[1] = ("CLP", 0, 16, "proc")          # an audio clip: not for a pattern
    pe.cuia_paste([1])
    assert ui.infos[-1] == "Nothing to paste"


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

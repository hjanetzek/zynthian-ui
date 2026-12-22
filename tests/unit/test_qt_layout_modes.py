"""The Qt UI's layout modes (zynqt/layout.py, docs/qt-layout-modes.md):

- the mode: ZYNTHIAN_QT_LAYOUT (the environment, Admin's saved choice), else keypad; planned and
  unknown modes fall back to keypad; Admin > Layout applies and saves it;
- the daw layout shows the generic options list as a side sheet over the screen that opened it:
  only the presentation changes. The current screen, the history, the screen announced to the
  drivers and the websocket's screen_state stay as in the keypad layout, and each way to close the
  sheet by touch (scrim, close button, swipe: zyn.dismissSheet) is BACK, as the keypad's BACK key,
  the keyboard's Escape (ZYNSWITCH 1) and the BACK CUIA;
- the daw bar's panel buttons apply Tk's custom switch rule as the keypad's keys do;
- Sheet.qml: a tap on the scrim, the close button and a sideways swipe each close it (once); a tap
  on the content, a vertical drag and a short slow sideways drag don't.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtCore")
ui_mod = pytest.importorskip("zynqt.ui")

from tests.unit.test_qt_gui_thread import app  # noqa: E402,F401
from tests.unit.test_qt_screen_signals import screen_ui  # noqa: E402
from zyngine.zynthian_signal_manager import zynsigman  # noqa: E402
from zyngui import zynthian_gui_config  # noqa: E402
from zynqt import layout  # noqa: E402

ZynUI = ui_mod.ZynUI
REPO = Path(__file__).resolve().parents[2]

# The V5 wiring profile's custom switches (CUSTOM_SWITCH_01..13; the BACK key is 13: switch 16)
V5 = [{"S": "MENU", "B": "SCREEN_ADMIN"}, {"S": "SCREEN_AUDIO_MIXER", "B": "SCREEN_ALSA_MIXER"},
      {"S": "CHAIN_CONTROL", "B": "BANK_PRESET"}, {"S": "SCREEN_ZS3", "B": "SCREEN_SNAPSHOT"},
      {"P": "TOGGLE_ALT_MODE", "S": "TOGGLE_ALT_MODE", "B": "HELP"}, {"P": "TEMPO"},
      {"S": "SCREEN_LAUNCHER", "B": "SCREEN_PATTERN_EDITOR"}, {}, {}, {}, {}, {},
      {"P": "BACK S", "S": "BACK S", "B": "BACK B", "L": "POWER"}]
BACK_KEY = 16


# --- the mode ------------------------------------------------------------------------------------

@pytest.mark.parametrize("value, mode", [
    (None, "keypad"), ("", "keypad"), ("keypad", "keypad"), ("daw", "daw"), (" DAW\n", "daw"),
    ("phone", "keypad"), ("daw-split", "keypad"), ("auto", "keypad"),   # planned: not built yet
    ("bogus", "keypad"),
])
def test_the_mode_from_the_environment(value, mode):
    env = {} if value is None else {"ZYNTHIAN_QT_LAYOUT": value}
    assert layout.configured(env) == mode


def test_planned_and_unknown_modes_are_logged(caplog):
    layout.normalize("phone")
    layout.normalize("bogus")
    assert "not built yet" in caplog.text and "unknown layout" in caplog.text


def mode_ui(mode="keypad"):
    ui = SimpleNamespace(_layout_mode=mode, changes=[])
    ui.layoutModeChanged = SimpleNamespace(emit=lambda: ui.changes.append(ui._layout_mode))
    return ui


def test_admin_applies_and_saves_the_mode(monkeypatch):
    saved = []
    monkeypatch.setattr(ui_mod.zynconf, "save_config", saved.append)
    ui = mode_ui()
    ZynUI.setLayoutMode(ui, "daw")
    assert ui._layout_mode == "daw" and ui.changes == ["daw"]
    assert saved == [{"ZYNTHIAN_QT_LAYOUT": "daw"}]
    assert ZynUI.layoutMode.fget(ui) == "daw" and ZynUI.layoutSheets.fget(ui) is True
    ZynUI.setLayoutMode(ui, "daw")                 # the same: saved, nothing to change
    assert ui.changes == ["daw"]
    ZynUI.setLayoutMode(ui, "phone")               # not built: keypad
    assert ui._layout_mode == "keypad" and ZynUI.layoutSheets.fget(ui) is False


def test_admin_offers_the_modes(monkeypatch):
    from zynqt.screens.admin import Admin
    picked = []
    a = SimpleNamespace(ui=SimpleNamespace(layoutMode="daw", setLayoutMode=lambda m: None),
                        pick=lambda title, choices, current, action: picked.append((title, choices, current)))
    Admin.layout_menu(a)
    title, choices, current = picked[0]
    assert title == "Layout" and current == "daw"
    assert [v for _, v in choices] == ["keypad", "daw"]
    assert choices[1][0].startswith("☒") and choices[0][0].startswith("☐")


def test_the_zynui_starts_in_the_configured_mode():
    """ZynUI.__init__ reads it with zynqt.layout.configured (as the source says)"""
    import inspect
    assert "self._layout_mode = zynlayout.configured()" in inspect.getsource(ZynUI.__init__)


# --- the sheet: only the presentation ---------------------------------------------------------------

def test_sheet_base_is_the_options_opener():
    assert layout.sheet_base("option", ["mixer", "admin"]) == "admin"
    assert layout.sheet_base("option", []) is None              # nothing under it: full size
    assert layout.sheet_base("admin", ["mixer"]) is None        # not a sheet screen
    assert layout.sheet_base("bank", ["mixer", "chain_control"]) is None


def nav_ui(mode, monkeypatch):
    """ZynUI's navigation (show_screen, back, BACK CUIA, the switches) on a stand-in"""
    monkeypatch.setattr(zynthian_gui_config, "custom_switch_ui_actions", V5, raising=False)
    ui = screen_ui()
    ui._layout_mode = mode
    ui.alt_mode = False
    ui.chain_manager = None
    ui._help_html = ui._value_editor = ui._keyboard_action = ui._confirm_action = None
    ui._moving_chain, ui._moving_processor = False, None
    ui.state_manager.parse_cuia_params = lambda s: s.split(",")
    for name in ("option", "main_menu", "chain_control", "snapshot"):
        ui.list_screens[name] = SimpleNamespace(build=lambda: None, hide=lambda: None)
    for s in ui.list_screens.values():
        s.back = lambda: False
    for name in ("back", "close_screen", "zynswitch", "_screen_obj", "_overlay_shown", "_close_overlays",
                 "_run_cuia", "cuia_back", "cuia__zynswitch", "_push_action", "_wants_short_bold", "_is_current_screen_switch",
                 "dismissSheet", "panelSwitch", "run_cuia_text", "barPress", "sheet_base", "presented"):
        setattr(ui, name, getattr(ZynUI, name).__get__(ui))
    for name in ("valueEditorCancel", "keyboardCancel", "confirmNo"):
        setattr(ui, name, lambda: None)
    ui.cuia_screen_zs3 = lambda params=None: ui.show_screen("zs3")
    ui.cuia_screen_snapshot = lambda params=None: ui.show_screen("snapshot")
    ui.cuia_screen_audio_mixer = lambda params=None: ui.show_screen_reset("mixer")
    ui.cuia_screen_launcher = lambda params=None: ui.show_screen_reset("launcher")
    ui.cuia_chain_control = lambda params=None: ui.show_screen("chain_control")
    ui.cuia_bank_preset = lambda params=None: ui.show_screen("bank")
    ui.cuia_screen_pattern_editor = lambda params=None: ui.show_screen("pattern_editor")
    ui.cuia_screen_arranger = lambda params=None: ui.show_screen("arranger")
    return ui


def state(ui):
    return (ui.current_screen, tuple(ui.screen_history), ui.get_current_screen())


def open_options(ui, opener=("admin",)):
    for name in opener:
        ui.show_screen(name)
    ui.show_screen("option")


@pytest.mark.parametrize("opener", [("admin",), ("chain_control", "bank"), ("pattern_editor",), ("zs3",)])
def test_the_history_is_the_same_in_both_layouts(monkeypatch, opener):
    seen = {}
    for mode in ("keypad", "daw"):
        ui = nav_ui(mode, monkeypatch)
        open_options(ui, opener)
        seen[mode] = state(ui)
        # only the presentation differs: the daw layout draws the opener under the sheet
        assert ZynUI.baseScreen.fget(ui) == (opener[-1] if mode == "daw" else "option")
        assert ZynUI.sheetShown.fget(ui) is (mode == "daw")
        assert ZynUI.baseList.fget(ui) is ui.list_screens.get(opener[-1] if mode == "daw" else "option")
        ui.back()
        seen[mode] += state(ui)
    assert seen["keypad"] == seen["daw"]
    assert seen["daw"][0] == "option" and seen["daw"][3] == opener[-1]


# The ways to close the options list: touch on the sheet (all three call zyn.dismissSheet) and
# what the keypad layout and the kits have
CLOSERS = {
    "sheet (scrim, close button, swipe)": lambda ui: ui.dismissSheet(),
    "BACK CUIA": lambda ui: ui._run_cuia("BACK", []),
    "keypad BACK key (V5 switch 16)": lambda ui: ui.cuia__zynswitch([BACK_KEY, "P"]),
    "Escape (ZYNSWITCH 1 S)": lambda ui: ui.cuia__zynswitch([1, "S"]),
}


@pytest.mark.parametrize("opener", [("admin",), ("chain_control", "bank"), ("main_menu", "admin")])
def test_every_dismissal_is_back(monkeypatch, opener):
    results = {}
    for mode in ("keypad", "daw"):
        for what, close in CLOSERS.items():
            ui = nav_ui(mode, monkeypatch)
            open_options(ui, opener)
            close(ui)
            results[(mode, what)] = state(ui)
    assert len(set(results.values())) == 1, results
    assert next(iter(results.values()))[0] == opener[-1]


def test_dismissing_runs_the_screens_back_first(monkeypatch):
    """BACK goes to the current screen's own cuia_back first (Tk's rules), the sheet's too"""
    ui = nav_ui("daw", monkeypatch)
    open_options(ui)
    taken = []
    ui.list_screens["option"].cuia_back = lambda params: taken.append(params) or True
    ui.dismissSheet()
    assert taken == [["S"]] and ui.current_screen == "option"


def test_the_drivers_hear_the_same_screens(monkeypatch):
    for mode in ("keypad", "daw"):
        ui = nav_ui(mode, monkeypatch)
        sent = []

        def on_screen(screen, **kwargs):
            sent.append(screen)
        zynsigman.register(zynsigman.S_GUI, zynsigman.SS_GUI_SHOW_SCREEN, on_screen)
        try:
            open_options(ui)
            ui.dismissSheet()
        finally:
            zynsigman.unregister(zynsigman.S_GUI, zynsigman.SS_GUI_SHOW_SCREEN, on_screen)
        assert sent == ["admin", "option", "admin"], mode


# --- the daw bar's panel buttons -------------------------------------------------------------------------

@pytest.mark.parametrize("panel, taps, screens", [
    ("mixer", 2, ["mixer", "mixer"]),                         # MIX, PADS, CHAIN: exclusive, the lit one does nothing
    ("pads", 2, ["launcher", "launcher"]),
    ("chain", 2, ["chain_control", "chain_control"]),
    ("zs3", 2, ["zs3", "snapshot"]),                          # the V5's ZS3 key
    ("step", 3, ["pattern_editor", "arranger", "pattern_editor"]),   # the sequencer's two views in turn
])
def test_panel_switches(monkeypatch, panel, taps, screens):
    ui = nav_ui("daw", monkeypatch)
    ui.show_screen("admin")
    seen = []
    for _ in range(taps):
        ui.panelSwitch(panel)
        seen.append(ui.current_screen)
    assert seen == screens


def test_step_from_elsewhere_goes_to_the_sequencer_view_shown_last(monkeypatch):
    ui = nav_ui("daw", monkeypatch)
    ui.panelSwitch("step")
    ui.panelSwitch("step")
    assert ui.current_screen == "arranger"
    ui.show_screen("admin")
    ui.panelSwitch("step")
    assert ui.current_screen == "arranger"
    assert layout.step_cuia("mixer") == "SCREEN_PATTERN_EDITOR"


def test_a_panel_switch_over_a_sheet(monkeypatch):
    ui = nav_ui("daw", monkeypatch)
    open_options(ui, ("chain_control",))
    ui.panelSwitch("chain")      # CHAIN is lit (the options over chain control): nothing
    assert ui.current_screen == "option"
    ui.panelSwitch("mixer")      # another panel: its screen
    assert ui.current_screen == "mixer"


def test_mix_pads_chain_are_exclusive(monkeypatch):
    ui = nav_ui("daw", monkeypatch)
    ui.show_screen("admin")
    for panel, screen in (("pads", "launcher"), ("mixer", "mixer"), ("chain", "chain_control"),
                          ("pads", "launcher")):
        ui.panelSwitch(panel)
        assert ui.current_screen == screen, panel


@pytest.mark.parametrize("history, current, panel", [
    ([], "mixer", "mixer"), (["mixer"], "launcher", "pads"),
    (["mixer"], "chain_control", "chain"), (["mixer", "chain_control"], "preset", "chain"),
    (["mixer"], "pattern_editor", "step"), (["mixer"], "arranger", "step"),
    (["mixer"], "zs3", "zs3"), (["mixer"], "snapshot", "zs3"),
    (["mixer"], "admin", ""), (["mixer", "chain_control"], "option", "chain"),
])
def test_the_lit_panel(history, current, panel):
    ui = SimpleNamespace(_layout_mode="daw", screen_history=history, current_screen=current)
    ui.sheet_base = ZynUI.sheet_base.__get__(ui)
    ui.presented = ZynUI.presented.__get__(ui)
    assert ZynUI.layoutPanel.fget(ui) == panel
    assert ZynUI.canGoBack.fget(ui) is bool(history)


# --- the websocket's screen state -------------------------------------------------------------------------

def test_the_websocket_screen_state_is_the_layouts_too(app):
    """screen_state comes from the current screen, whatever draws it: the options list over admin
    reports the options list in both layouts"""
    from tests.unit.test_qt_websocket import FakeUI, list_screen
    from zynqt.screens.base import entry
    states = {}
    for mode in ("keypad", "daw"):
        u = FakeUI()
        u._layout_mode = mode
        u.screen_history = ["mixer"]
        u.list_screens["admin"] = list_screen(u, "admin", [entry("Visible Chains")], title="Admin")
        u.list_screens["option"] = list_screen(u, "option", [entry("Auto"), entry("4")], title="Visible chains")
        u.screen_history.append("admin")
        u.show("option")
        name, view = u.screen_state_current()
        states[mode] = json.dumps({"screen": name, "title": view.title(), view.state_key: view.get_state()},
                                  sort_keys=True)
        u.screen_state_sync()
        u.chain_state_sync()
    assert states["keypad"] == states["daw"]
    assert json.loads(states["daw"]) == {"screen": "option", "title": "Visible chains",
                                         "zyngui_selector": {"items": ["Auto", "4"], "selected": 0}}


# --- Sheet.qml ------------------------------------------------------------------------------------------

SHEET = r"""
import sys, time
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QObject, Property, QPointF, Qt, QUrl, Signal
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

class Zyn(QObject):
    def __init__(self):
        super().__init__()
        self._leds = Leds(self)
    @Property(QObject, constant=True)
    def keypadLeds(self): return self._leds

engine = QQmlEngine()
zyn = Zyn()
engine.rootContext().setContextProperty("zyn", zyn)
c = QQmlComponent(engine)
c.setData(b'import QtQuick\nimport "file://' + qml_dir.encode() + b'"\n'
          b'Window { id: win; width: 800; height: 500; visible: true\n'
          b'  property int dismissals: 0; property int below: 0; property int content: 0\n'
          b'  Rectangle { anchors.fill: parent; enabled: !s.open; TapHandler { onTapped: win.below++ } }\n'
          b'  Sheet { id: s; anchors.fill: parent; open: true; title: "Options"; onDismissed: win.dismissals++\n'
          b'    Rectangle { parent: s.body; anchors.fill: parent; TapHandler { onTapped: win.content++ } } } }', QUrl())
w = c.create()
if w is None:
    sys.exit(c.errorString())

def spin(ms):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        app.processEvents(QEventLoop.AllEvents, 5)

spin(300)
clock = [1000]   # event timestamps (ms): the swipe's velocity comes from them

def send(kind, x, y, buttons, dt):
    clock[0] += dt
    p = QPointF(x, y)
    button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
    ev = QMouseEvent(kind, p, p, w.mapToGlobal(p), button, buttons, Qt.NoModifier)
    ev.setTimestamp(clock[0])
    QCoreApplication.sendEvent(w, ev)
    spin(5)

def click(x, y):
    send(QEvent.MouseButtonPress, x, y, Qt.LeftButton, 400)
    send(QEvent.MouseButtonRelease, x, y, Qt.NoButton, 50)
    spin(50)

def drag(x0, y0, dx, dy, steps=12, ms=16):
    send(QEvent.MouseButtonPress, x0, y0, Qt.LeftButton, 400)
    for i in range(1, steps + 1):
        send(QEvent.MouseMove, x0 + dx * i / steps, y0 + dy * i / steps, Qt.LeftButton, ms)
    send(QEvent.MouseButtonRelease, x0 + dx, y0 + dy, Qt.NoButton, ms)
    spin(50)

def n():
    return f"{w.property('dismissals')}/{w.property('content')}/{w.property('below')}"

out = []
click(100, 250); out.append(n())                   # the scrim
click(600, 300); out.append(n())                   # the content
click(780, 20); out.append(n())                    # the close button
drag(500, 300, 0, 150); out.append(n())            # vertical
drag(500, 300, 40, 0, steps=8, ms=60); out.append(n())   # short, slow
drag(480, 300, 200, 0); out.append(n())            # a swipe
print(" ".join(out))
"""


def test_the_sheet_closes_by_scrim_close_button_and_swipe(tmp_path):
    pytest.importorskip("PySide6.QtQuick")
    script = tmp_path / "sheet.py"
    script.write_text(SHEET)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, str(script), str(REPO / "zynqt" / "qml")], capture_output=True,
                         text=True, env=env, timeout=60)
    assert out.returncode == 0, out.stderr[-2000:]
    # dismissals / taps on the content / taps that reached the screen below
    assert out.stdout.split()[-6:] == ["1/0/0", "1/1/0", "2/1/0", "2/1/0", "2/1/0", "3/1/0"]


# --- the bar's background --------------------------------------------------------------------------------

BAR_BG = r"""
import sys
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
app = QGuiApplication([])
qml_dir = sys.argv[1]
engine = QQmlEngine()
out = []
for body in (b'', b'keyBackground: "#204060"; background: "#000000"',
             b'keyBackground: "#204060"; background: "#000000"; barDim: 0.5',
             b'barBackground: "#123456"'):
    c = QQmlComponent(engine)
    c.setData(b'import QtQuick\nimport "file://' + qml_dir.encode() + b'"\nThemeBase { ' + body + b' }', QUrl())
    t = c.create()
    if t is None:
        sys.exit(c.errorString())
    out.append(t.property("barBackground").name())
print(" ".join(out))
"""


def test_the_bar_background_is_the_button_colour_dimmed(tmp_path):
    """barBackground: the buttons' plate colour (keyBackground) at barDim over the background;
    a theme's own value wins"""
    pytest.importorskip("PySide6.QtQml")
    script = tmp_path / "barbg.py"
    script.write_text(BAR_BG)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, str(script), str(REPO / "zynqt" / "qml")], capture_output=True,
                         text=True, env=env, timeout=60)
    assert out.returncode == 0, out.stderr[-2000:]
    default, dimmed, half, own = out.stdout.split()[-4:]
    assert default != "#000000"                   # not the black background any more
    assert dimmed == "#13263a"                    # 0.6 x #204060
    assert half == "#102030"
    assert own == "#123456"


# --- the top bar's title tap --------------------------------------------------------------------------------

TITLE_TAP = r"""
import sys, time
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QObject, Property, QPointF, Qt, QUrl, Slot
from PySide6.QtGui import QGuiApplication, QMouseEvent
from PySide6.QtQml import QQmlComponent, QQmlEngine
app = QGuiApplication([])
qml_dir, mode, screen = sys.argv[1:4]

class Zyn(QObject):
    sent = []
    @Property(str, constant=True)
    def currentScreen(self): return screen
    @Slot(str, "QVariantList")
    def cuia(self, name, params): Zyn.sent.append(name)

engine = QQmlEngine()
zyn = Zyn()
engine.rootContext().setContextProperty("zyn", zyn)
c = QQmlComponent(engine)
c.setData(b'import QtQuick\nimport "file://' + qml_dir.encode() + b'"\n'
          b'Window { width: 400; height: 100; visible: true\n'
          b'  Component.onCompleted: Theme.layoutMode = "' + mode.encode() + b'"\n'
          b'  TopBarTitleTouch { anchors.fill: parent } }', QUrl())
w = c.create()
if w is None:
    sys.exit(c.errorString())

def spin(ms):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        app.processEvents(QEventLoop.AllEvents, 5)

def send(kind, buttons):
    p = QPointF(200, 50)
    button = Qt.LeftButton
    QCoreApplication.sendEvent(w, QMouseEvent(kind, p, p, w.mapToGlobal(p), button, buttons, Qt.NoModifier))

spin(200)
send(QEvent.MouseButtonPress, Qt.LeftButton); spin(50)
send(QEvent.MouseButtonRelease, Qt.NoButton); spin(100)
print("sent=" + ",".join(Zyn.sent))
"""


@pytest.mark.parametrize("mode, screen, sent", [
    ("keypad", "mixer", "back"), ("keypad", "launcher", "back"),
    ("daw", "mixer", ""), ("daw", "launcher", ""),
    ("daw", "admin", ""), ("keypad", "admin", "show_screen")])
def test_the_title_tap_does_nothing_in_the_daw_layout(tmp_path, mode, screen, sent):
    pytest.importorskip("PySide6.QtQuick")
    script = tmp_path / "title.py"
    script.write_text(TITLE_TAP)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, str(script), str(REPO / "zynqt" / "qml"), mode, screen],
                         capture_output=True, text=True, env=env, timeout=60)
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.split()[-1] == "sent=" + sent

"""Chain control's chain pane and control pane in the daw layout (docs/qt-layout-modes.md "The chain
pane"), and the finger size (docs/qt-theming.md "Finger size"):

- zynqt.layout.pane_host / ZynUI.presented: Chain Options, MIDI input and audio output opened from
  chain control are drawn in its control pane in the daw layout (only the presentation: the
  history, BACK and the current screen are the keypad layout's); a sheet over them keeps the pane;
  the side pane replaces the screen in the pane (the same one again closes it);
  close_control_pane goes back to chain control;
- ChainControl.chains / chainStep / selectChain switch the chain (the Grid layout follows) and close
  a menu in the control pane first; a processor tap closes it too;
- the finger size: zynqt.touch_size (ZYNTHIAN_UI_TOUCH_SIZE), ZynUI.setTouchSize, Admin;
- QML offscreen: ThemeBase.fingerPx from the pixels per mm, the user's factor and the screen
  scaling; ChainControlScreen in the daw layout (the pane's buttons, the chains list, a menu in the
  control pane and its close button) and in the keypad layout (Tk's side chain, no control pane).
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
from tests.unit.test_qt_layout_modes import nav_ui  # noqa: E402
from zynqt import layout, touch_size  # noqa: E402

ZynUI = ui_mod.ZynUI
REPO = Path(__file__).resolve().parents[2]


# --- the rule -------------------------------------------------------------------------------------------

def test_pane_host():
    assert layout.pane_host("chain_options", ["mixer", "chain_control"]) == "chain_control"
    assert layout.pane_host("audio_out", ["mixer", "chain_control", "chain_options"]) == "chain_control"
    assert layout.pane_host("chain_options", ["mixer"]) is None              # from the mixer: full size
    assert layout.pane_host("midi_in", ["chain_control", "chain_manager"]) is None
    assert layout.pane_host("bank", ["mixer", "chain_control"]) is None      # not a pane screen
    assert layout.pane_host("chain_options", []) is None


# --- the presentation -----------------------------------------------------------------------------------

def pane_ui(mode, monkeypatch):
    ui = nav_ui(mode, monkeypatch)
    for name in ("chain_options", "audio_out", "midi_in", "engine"):
        ui.list_screens[name] = SimpleNamespace(build=lambda: None, hide=lambda: None, back=lambda: False)
    for name in ("presented", "close_control_pane", "openChainScreen"):
        setattr(ui, name, getattr(ZynUI, name).__get__(ui))
    ui.list_screens.pop("chain_control")       # (a QML screen: no selector view)
    return ui


def shown(ui):
    return (ZynUI.baseScreen.fget(ui), ZynUI.paneScreen.fget(ui), ZynUI.sheetShown.fget(ui))


@pytest.mark.parametrize("menu", ["chain_options", "midi_in", "audio_out"])
def test_the_menus_show_in_the_control_pane_and_back_returns(monkeypatch, menu):
    seen = {}
    for mode in ("keypad", "daw"):
        ui = pane_ui(mode, monkeypatch)
        ui.show_screen("chain_control")
        ui.openChainScreen(menu)
        seen[mode] = (ui.current_screen, tuple(ui.screen_history))
        if mode == "daw":
            assert shown(ui) == ("chain_control", menu, False)
            assert ZynUI.paneShown.fget(ui) and ZynUI.paneList.fget(ui) is ui.list_screens[menu]
            assert ZynUI.baseList.fget(ui) is None and ZynUI.layoutPanel.fget(ui) == "chain"
        else:
            assert shown(ui) == (menu, "", False) and not ZynUI.paneShown.fget(ui)
        ui.dismissSheet()                       # the control pane's close button: BACK
        seen[mode] += (ui.current_screen, tuple(ui.screen_history))
    assert seen["keypad"] == seen["daw"]
    assert seen["daw"][0] == menu and seen["daw"][2] == "chain_control"


def test_a_sheet_over_the_pane_keeps_it(monkeypatch):
    ui = pane_ui("daw", monkeypatch)
    ui.show_screen("chain_control")
    ui.openChainScreen("chain_options")
    ui.show_screen("option")                    # e.g. Export chain: the folder list
    assert shown(ui) == ("chain_control", "chain_options", True)
    assert ui.close_control_pane() is False     # under a sheet: the sheet first
    ui.dismissSheet()
    assert shown(ui) == ("chain_control", "chain_options", False)


def test_a_screen_from_a_menu_that_is_no_pane_screen_is_full_size(monkeypatch):
    ui = pane_ui("daw", monkeypatch)
    ui.show_screen("chain_control")
    ui.openChainScreen("chain_options")
    ui.show_screen("engine")                    # Add Audio-FX
    assert shown(ui) == ("engine", "", False)
    ui.back()
    assert shown(ui) == ("chain_control", "chain_options", False)


def test_the_side_pane_replaces_and_closes_the_menu(monkeypatch):
    ui = pane_ui("daw", monkeypatch)
    ui.show_screen("mixer")
    ui.show_screen("chain_control")
    ui.openChainScreen("chain_options")
    ui.openChainScreen("audio_out")             # instead of it: BACK goes to chain control
    assert ui.current_screen == "audio_out" and ui.screen_history == ["mixer", "chain_control"]
    ui.openChainScreen("audio_out")             # the same again: closed
    assert ui.current_screen == "chain_control" and ui.screen_history == ["mixer"]
    ui.openChainScreen("midi_in")
    assert ui.close_control_pane() is True
    assert ui.current_screen == "chain_control" and ui.screen_history == ["mixer"]
    assert ui.close_control_pane() is False


def test_from_elsewhere_the_menus_are_full_size(monkeypatch):
    ui = pane_ui("daw", monkeypatch)
    ui.show_screen("mixer")
    ui.show_screen("chain_options")             # the mixer's chain options
    assert shown(ui) == ("chain_options", "", False)


def test_keypad_side_pane_opens_full_screen_as_before(monkeypatch):
    ui = pane_ui("keypad", monkeypatch)
    ui.show_screen("chain_control")
    ui.openChainScreen("chain_options")
    ui.openChainScreen("audio_out")             # (Tk: from the menu's screen it stacks)
    assert ui.screen_history[-2:] == ["chain_control", "chain_options"] and ui.current_screen == "audio_out"
    assert ui.close_control_pane() is False


# --- the chain switching (control.py) -------------------------------------------------------------------

@pytest.fixture
def grid(app, monkeypatch):
    """test_qt_grid_layout's chain control (Grid layout, two chains) with the chain manager's steps"""
    from tests.unit import test_qt_grid_layout as g
    from zyngui import zynthian_control_grid_data as gd, zynthian_gui_config
    from zynqt.screens import control
    monkeypatch.setenv(control.LAYOUT_VAR, "grid")
    monkeypatch.setattr(zynthian_gui_config, "kit_version", "V5")
    a, b = g.Chain(1, "Lead", 5), g.Chain(2, "Pad", 1)
    for c in (a, b):        # the side chain's view of them: a synth and the mixer
        c.midi_slots, c.synth_slots, c.audio_slots = [], [[c.procs[0]]], [[c.procs[1]]]
        c.is_audio = lambda: True
    cm = g.ChainManager([a, b])
    ui = g.UI(cm)
    cc = control.ChainControl(ui)
    cc.build()
    ids = list(cm.chains)
    select = cm.set_active_chain_by_id

    def set_active(cid):
        select(cid)
        cc._active_chain_changed()              # (the bridge's signal in the UI)

    def step(n=1):
        i = max(0, min(len(ids) - 1, ids.index(cm.active.chain_id) + n))
        set_active(ids[i])
    cm.set_active_chain_by_id = set_active
    cm.next_chain = step
    cm.previous_chain = lambda n=1: step(-n)
    closed = []
    ui.close_control_pane = lambda: closed.append(1) or False
    ui.movingProcessor = False
    yield cc, a, b, cm, closed
    gd.shared_selection.clear_owner(cc)
    cc._timer.stop()


def test_chains_and_switching_the_grid_follows(grid):
    cc, a, b, cm, closed = grid
    assert [(c["name"], c["chan"], c["current"]) for c in cc.chains] == [("Lead", 2, True), ("Pad", 3, False)]
    cc.chainStep(1)
    assert cm.active is b and closed == [1]
    em = cc.grid_pages
    assert em.groups[1]["current"] and em.slots[0]["name"] == "Pad" and cc.chains[1]["current"]
    cc.chainStep(1)                             # at the end: stays
    assert cm.active is b
    cc.chainStep(-1)
    assert cm.active is a
    cc.selectChain(1)
    assert cm.active is b and em.groups[1]["current"] and len(closed) == 4
    cc.selectChain(7)                           # no such chain
    assert cm.active is b and len(closed) == 4


def test_a_processor_tap_closes_the_menu_first(grid):
    cc, a, b, cm, closed = grid
    nodes = cc.chainNodes
    assert nodes[0]["screen"] == "chain_options" and nodes[1]["screen"] == "midi_in"
    opened = []
    cc.ui.openChainScreen = opened.append
    cc.nodeTapped(0)                            # Chain Options: opens (the UI decides where)
    assert opened == ["chain_options"] and closed == []
    shown_screens = []
    cc.ui.show_screen = shown_screens.append
    cc.ui.close_control_pane = lambda: closed.append(1) or True    # a menu was open
    current = cc.chainNode
    cc.nodeTapped(current)                      # the selected processor: only closed
    assert closed == [1] and shown_screens == []
    cc.ui.close_control_pane = lambda: False
    cc.nodeTapped(current)                      # no menu open: its options, as before
    assert shown_screens == ["processor_options"]


# --- the finger size's factor ---------------------------------------------------------------------------

@pytest.mark.parametrize("value, percent", [(None, 100), ("", 100), ("125", 125), ("150%", 150), ("1.5", 150),
                                            ("bogus", 100), ("20", 70), ("500", 200), ("0", 100)])
def test_touch_size_setting(value, percent):
    env = {} if value is None else {"ZYNTHIAN_UI_TOUCH_SIZE": value}
    assert touch_size.configured(env) == percent
    assert touch_size.setting_value(percent) == ("" if percent == 100 else str(percent))


def test_set_touch_size_applies_and_saves(monkeypatch):
    saved, emitted = [], []
    monkeypatch.setattr(ui_mod.zynconf, "save_config", saved.append)
    ui = SimpleNamespace(_touch_size=100, touchSizeChanged=SimpleNamespace(emit=lambda: emitted.append(1)))
    ZynUI.setTouchSize(ui, 125)
    assert ui._touch_size == 125 and emitted == [1] and saved == [{"ZYNTHIAN_UI_TOUCH_SIZE": "125"}]
    assert ZynUI.touchSize.fget(ui) == 1.25
    ZynUI.setTouchSize(ui, 100)
    assert saved[-1] == {"ZYNTHIAN_UI_TOUCH_SIZE": ""} and ZynUI.touchSize.fget(ui) == 1.0


def test_admin_offers_the_touch_size(monkeypatch):
    from zynqt.screens import admin
    picked = []
    a = SimpleNamespace(ui=SimpleNamespace(touchSizePercent=110, setTouchSize=lambda p: None),
                        pick=lambda *args: picked.append(args))
    admin.Admin.touch_size_menu(a)
    title, choices, current, action = picked[0]
    assert title == "Touch Size" and current == 110 and [v for _, v in choices] == list(touch_size.STEPS)
    assert choices[touch_size.STEPS.index(110)][0].startswith("☑") or "110" in choices[4][0]


# --- QML offscreen --------------------------------------------------------------------------------------

QML_SCRIPT = r"""
import json, sys, time
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QObject, QPointF, Qt, QUrl
from PySide6.QtGui import QGuiApplication, QMouseEvent
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem
from zynqt.playground import fakes
app = QGuiApplication([])
repo = sys.argv[1]
fakes.register_qml_types()
engine = QQmlEngine()
zyn = fakes.Zyn(fakes.Launcher())
engine.rootContext().setContextProperty("zyn", zyn)
c = QQmlComponent(engine)
c.setData(('import QtQuick\nimport "file://%s/zynqt/qml"\nimport "file://%s/zynqt/playground"\n' % (repo, repo)
           + '''
Window {
    id: win; width: 1280; height: 760; visible: true
    property alias fake: fake
    FakeChainControl {
        id: fake; objectName: "fake"; chainCount: 4; midiOnly: 0; items: 3; controlLayout: "grid"
        onChainSelected: (i) => activeChain = i
    }
    ChainControlScreen {
        id: screen; objectName: "screen"; anchors.fill: parent; cc: fake
        controlPaneShown: touchPane && fake.paneOpen
        controlPaneTitle: fake.openedScreen
        controlPaneScreen: fake.paneOpen ? fake.openedScreen : ""
        closeControlPane: function () { fake.closePane() }
    }
}''').encode(), QUrl())
w = c.create()
if w is None:
    sys.exit(c.errorString())

def spin(ms):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        app.processEvents(QEventLoop.AllEvents, 5)

def item(name):
    return w.findChild(QQuickItem, name)

def obj(name):
    return w.findChild(QObject, name)

clock = [1000]

def click_item(it, fx=0.5, fy=0.5):
    p = it.mapToScene(QPointF(it.width() * fx, it.height() * fy))
    for kind, buttons, dt in ((QEvent.MouseButtonPress, Qt.LeftButton, 500), (QEvent.MouseButtonRelease, Qt.NoButton, 50)):
        clock[0] += dt
        ev = QMouseEvent(kind, p, p, w.mapToGlobal(p), Qt.LeftButton, buttons, Qt.NoModifier)
        ev.setTimestamp(clock[0])
        QCoreApplication.sendEvent(w, ev)
        spin(20)
    spin(80)

out = {}
# the theme: the screen's size, daw, the Duet's pixels per mm
probe = QQmlComponent(engine)
probe.setData(('import QtQuick\nimport "file://%s/zynqt/qml"\nQtObject { property var t: Theme }' % repo).encode(), QUrl())
th = probe.create().property("t")
th.setProperty("screenWidth", 1280); th.setProperty("screenHeight", 760)
th.setProperty("layoutMode", "daw")
fingers = []
for ppmm, scale, ui in ((5.93, 1.0, 1.0), (5.93, 1.5, 1.0), (5.93, 1.0, 2.0), (16.4 / 2.75, 1.0, 1.0), (0.0, 1.0, 1.0),
                        (40.0, 1.0, 1.0)):
    th.setProperty("pixelsPerMm", ppmm); th.setProperty("touchScale", scale); th.setProperty("uiScale", ui)
    fingers.append([th.property("fingerPx"), th.property("fingerMinPx")])
th.setProperty("pixelsPerMm", 5.93); th.setProperty("touchScale", 1.0); th.setProperty("uiScale", 1.0)
out["fingers"] = fingers
spin(300)
fake = obj("fake")
pane = item("chainPane")
out["daw"] = [pane.isVisible(), item("chainPaneButtons").height()]
click_item(item("chainPaneNext"));  out["next"] = fake.property("activeChain")
click_item(item("chainPaneNext"));  out["next2"] = fake.property("activeChain")
click_item(item("chainPanePrevious"));  out["prev"] = fake.property("activeChain")
click_item(item("chainPaneSwap"))
chains = item("chainPaneChains")
out["swapped"] = [chains.isVisible(), item("chainPaneNodes").isVisible()]
click_item(chains, 0.5, 0.02 + 3 * 0.0)   # the first chain
spin(100)
out["picked"] = [fake.property("activeChain"), chains.isVisible()]
nodes = item("chainPaneNodes")
click_item(nodes, 0.5, 0.03)              # Chain Options (the first item)
cp = item("controlPane")
out["menu"] = [fake.property("openedScreen"), cp.isVisible()]
click_item(item("controlPaneClose"))
out["closed"] = [fake.property("openedScreen"), cp.isVisible()]
click_item(nodes, 0.5, 0.03)
click_item(item("chainPaneNext"))         # a chain switch closes the menu
out["switchCloses"] = [fake.property("openedScreen"), fake.property("activeChain")]
# the keypad layout: Tk's side chain, no chain pane, no control pane
th.setProperty("layoutMode", "keypad")
fake.setProperty("openedScreen", "chain_options")
spin(100)
out["keypad"] = [pane.isVisible(), cp.isVisible()]
print(json.dumps(out))
"""


def test_chain_pane_qml(tmp_path):
    pytest.importorskip("PySide6.QtQuick")
    script = tmp_path / "pane.py"
    script.write_text(QML_SCRIPT)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, str(script), str(REPO)], capture_output=True, text=True, env=env, timeout=90)
    assert out.returncode == 0, out.stderr[-3000:]
    r = json.loads(out.stdout.strip().splitlines()[-1])
    # 9 / 7 mm at 5.93 px/mm; x1.5; at UI scale 2 half as many item pixels; a phone; no density
    # (a 20th of the height); a wrong one (a quarter)
    assert r["fingers"] == [[53, 42], [80, 62], [38, 38], [54, 42], [38, 38], [190, 190]], r["fingers"]
    assert r["daw"] == [True, 53]
    assert (r["next"], r["next2"], r["prev"]) == (1, 2, 1)
    assert r["swapped"] == [True, False]
    assert r["picked"] == [0, False]
    assert r["menu"] == ["chain_options", True]
    assert r["closed"] == ["", False]
    assert r["switchCloses"] == ["", 1]
    assert r["keypad"] == [False, False]
    assert "TypeError" not in out.stderr and "ReferenceError" not in out.stderr, out.stderr[-3000:]

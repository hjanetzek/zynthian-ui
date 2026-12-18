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
    for name in ("chain_options", "processor_options", "audio_out", "midi_in", "engine", "bank", "preset"):
        ui.list_screens[name] = SimpleNamespace(build=lambda: None, hide=lambda: None, back=lambda: False)
    for name in ("presented", "close_control_pane", "openChainScreen", "control_pane_root"):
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


def test_an_options_list_from_a_pane_screen_stays_in_the_pane(monkeypatch):
    ui = pane_ui("daw", monkeypatch)
    ui.show_screen("chain_control")
    ui.openChainScreen("chain_options")
    ui.show_screen("option")                    # e.g. Export chain: the folder list
    assert shown(ui) == ("chain_control", "option", False) and ui.sheet_base() is None
    assert ZynUI.paneRoot.fget(ui) == "chain_options"
    ui.dismissSheet()                           # its X: BACK, to the menu
    assert shown(ui) == ("chain_control", "chain_options", False)


def pane_state(ui):
    return (ui.current_screen, tuple(ui.screen_history), ZynUI.baseScreen.fget(ui), ZynUI.paneScreen.fget(ui),
            ZynUI.paneRoot.fget(ui), ZynUI.sheetShown.fget(ui))


def test_processor_options_and_their_submenus_in_the_pane_history_as_keypad(monkeypatch):
    """Processor options -> Presets (banks, presets) -> the preset's options list: in the control
    pane in the daw layout, the current screen and the history as in the keypad layout; BACK goes
    back through them to chain control"""
    seen = {}
    for mode in ("keypad", "daw"):
        ui = pane_ui(mode, monkeypatch)
        ui.show_screen("mixer")
        ui.show_screen("chain_control")
        steps = []
        for name in ("processor_options", "bank", "preset", "option"):
            ui.show_screen(name)
            steps.append(pane_state(ui))
        for _ in range(4):
            ui.dismissSheet()
            steps.append(pane_state(ui))
        seen[mode] = steps
    for k, d in zip(seen["keypad"], seen["daw"]):
        assert k[:2] == d[:2], (k, d)             # current screen and history
    daw = seen["daw"]
    assert [s[3] for s in daw[:4]] == ["processor_options", "bank", "preset", "option"]
    assert all(s[2] == "chain_control" and s[4] == "processor_options" and not s[5] for s in daw[:4])
    assert [s[0] for s in daw[4:]] == ["preset", "bank", "processor_options", "chain_control"]
    assert daw[-1][3] == "" and seen["keypad"][3][5] is False    # (keypad: option full size)


def test_presets_from_chain_control_itself_stay_full_size(monkeypatch):
    ui = pane_ui("daw", monkeypatch)
    ui.show_screen("chain_control")
    ui.show_screen("preset")                    # the CHAIN button's presets
    assert shown(ui) == ("preset", "", False)
    ui.show_screen("option")                    # its options: a sheet, as before
    assert shown(ui) == ("preset", "", True)


def test_a_sheet_over_a_full_size_screen_from_the_pane(monkeypatch):
    ui = pane_ui("daw", monkeypatch)
    ui.show_screen("chain_control")
    ui.openChainScreen("chain_options")
    ui.show_screen("engine")                    # Add Audio-FX (full size)
    ui.show_screen("option")                    # an options list over it: a sheet
    assert shown(ui) == ("engine", "", True)


def test_the_side_pane_closes_the_whole_stack(monkeypatch):
    ui = pane_ui("daw", monkeypatch)
    ui.show_screen("mixer")
    ui.show_screen("chain_control")
    for name in ("processor_options", "bank", "preset"):
        ui.show_screen(name)
    ui.openChainScreen("chain_options")         # another node: the stack closed, then its menu
    assert ui.current_screen == "chain_options" and ui.screen_history == ["mixer", "chain_control"]
    for name in ("processor_options", "bank"):
        ui.show_screen(name) if name != "processor_options" else ui.openChainScreen(name)
    ui.openChainScreen("processor_options")     # the same root again: closed
    assert ui.current_screen == "chain_control" and ui.screen_history == ["mixer"]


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


def test_a_processor_node_gets_its_engines_subtitle(grid):
    # zynthian_engine.get_subtitle: Anton's preset under "Anton" (the title's second line, as the
    # MIDI input's channel); engines without one (or failing) keep the name alone
    cc, a, b, cm, closed = grid
    synth = a.procs[0]
    titles = [n["title"] for n in cc.chainNodes if n["isProcessor"]]
    assert "\n" not in titles[0]
    synth.engine.get_subtitle = lambda proc: "Basic LFO" if proc is synth else ""
    titles = [n["title"] for n in cc.chainNodes if n["isProcessor"]]
    assert titles[0] == f"{synth.get_name()}\nBasic LFO" and "\n" not in titles[1]
    synth.engine.get_subtitle = lambda proc: 1 / 0
    assert "\n" not in [n["title"] for n in cc.chainNodes if n["isProcessor"]][0]


def test_long_press_daw_opens_the_processors_presets_keypad_moves(grid):
    cc, a, b, cm, closed = grid
    nodes = cc.chainNodes
    synth, mixer = (i for i, n in enumerate(nodes) if n["isProcessor"])
    opened, moved, presets = [], [], []
    cc.ui.openChainScreen = opened.append
    cc.ui.cuia_bank_preset = lambda: presets.append(cc.ui.current_processor)
    cc.ui.start_move_processor = lambda proc, stay=False: moved.append(proc)
    cm.can_move_processor = lambda proc: True
    cc.ui._layout_mode = "daw"
    cc.ui.control_pane_root = lambda: ""
    cc.nodeLongPressed(mixer)                   # another processor: selected, its options, then its presets
    assert cc.ui.current_processor is a.procs[1] and opened == ["processor_options"] and moved == []
    assert presets == [a.procs[1]]
    assert closed == [1]                        # (a menu of the other one closed first)
    cc.ui.control_pane_root = lambda: "processor_options"
    cc.ui.current_screen = "processor_options"
    cc.nodeLongPressed(cc.chainNode)            # its options shown: its presets from there
    assert opened == ["processor_options"] and presets == [a.procs[1]] * 2
    cc.ui.current_screen = "preset"
    cc.nodeLongPressed(cc.chainNode)            # its presets shown already: nothing
    assert presets == [a.procs[1]] * 2
    cc.nodeLongPressed(0)                       # Chain Options: no long press
    assert opened == ["processor_options"] and presets == [a.procs[1]] * 2
    cc.ui._layout_mode = "keypad"               # Tk's: move it
    cc.nodeLongPressed(synth)
    assert moved == [a.procs[0]] and opened == ["processor_options"]


# --- the chain pane's toggle (daw: non-modal, independent of select mode) -------------------------------

def test_the_pane_toggle_is_the_first_view_button_and_is_saved(grid, monkeypatch):
    import zynconf
    from zynqt.screens.control import ChainControl
    saved = []
    monkeypatch.setattr(zynconf, "save_config", saved.append)
    cc = grid[0]
    assert cc.chainPaneShown is True                              # (default on)
    buttons = cc.view_button()
    assert [b["id"] for b in buttons] == ["pane"]                 # no shim widget: only the toggle
    assert buttons[0]["lit"] is True and buttons[0]["glyph"] == ChainControl.GLYPH_PANE
    seen = []
    cc.chainPaneChanged.connect(lambda: seen.append(cc.chainPaneShown))
    buttons[0]["tap"]()
    assert cc.chainPaneShown is False and seen == [False] and saved == [{"ZYNTHIAN_QT_CHAIN_PANE": "off"}]
    assert cc.view_button()[0]["lit"] is False and cc.view_button()[0]["title"] == "Show the chain pane"
    cc.set_mode("select")                                          # select mode doesn't change it
    assert cc.chainPaneShown is False
    cc.toggleChainPane()
    assert cc.chainPaneShown is True and saved[-1] == {"ZYNTHIAN_QT_CHAIN_PANE": "on"}


def test_the_pane_setting_from_the_environment(app, monkeypatch):
    from tests.unit import test_qt_grid_layout as g
    from zynqt.screens import control
    monkeypatch.setenv(control.CHAIN_PANE_VAR, "off")
    cc = control.ChainControl(g.UI(g.ChainManager([g.Chain(1, "Lead", 1)])))
    assert cc.chainPaneShown is False


def test_bar_actions_give_both_view_buttons_and_trigger_by_id(app):
    from zynqt.bar_actions import BarActions
    from tests.unit.test_qt_daw_actions import bar_ui
    taps = []

    class Screen:
        def view_button(self):
            return [{"id": "pane", "glyph": "p", "lit": True, "tap": lambda: taps.append("pane")},
                    {"id": "view", "glyph": "v", "tap": lambda: taps.append("view")}]
    ba = BarActions(bar_ui(Screen()))
    ba.refresh()
    assert [b["id"] for b in ba.viewButtons] == ["pane", "view"] and ba.viewButton["id"] == "pane"
    assert ba.viewButtons[0]["lit"] is True
    ba.triggerView("view")
    ba.triggerView("pane")
    ba.triggerView()                                                # (no id: the first)
    assert taps == ["view", "pane", "pane"]


def test_a_menu_in_the_control_pane_keeps_chain_controls_view_buttons(app):
    from zynqt.bar_actions import BarActions
    from tests.unit.test_qt_daw_actions import bar_ui

    class Host:
        def view_button(self):
            return {"id": "pane", "glyph": "p", "tap": lambda: None}
    ui = bar_ui(SimpleNamespace())                                  # the current screen: the menu
    ui.qml_screen_objects = {"chain_control": Host()}
    ui.presented = lambda: ("chain_control", "chain_options", None)
    ba = BarActions(ui)
    ba.refresh()
    assert [b["id"] for b in ba.viewButtons] == ["pane"]


@pytest.mark.parametrize("mode, shown, select", [("daw", ["processor_options"], False), ("keypad", [], True)])
def test_menu_on_chain_control_daw_opens_the_options_keypad_select_mode(grid, mode, shown, select):
    cc = grid[0]
    screens = []
    cc.ui._layout_mode = mode
    cc.ui.show_screen = screens.append
    cc.show_menu()
    assert screens == shown and cc.selectMode is select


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
import json, os, sys, time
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
        property int backs: 0
        onChainSelected: (i) => activeChain = i
    }
    ChainControlScreen {
        id: screen; objectName: "screen"; anchors.fill: parent; cc: fake
        controlPaneShown: touchPane && fake.paneOpen
        controlPaneTitle: fake.openedScreen
        controlPaneScreen: fake.paneOpen ? fake.openedScreen : ""
        closeControlPane: function () { fake.closePane() }
        backControlPane: function () { fake.backs += 1 }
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
screen_item = item("screen")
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
click_item(item("controlPaneBack"))       # one level back (the presets: the banks)
out["back"] = [fake.property("backs"), cp.isVisible()]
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
# back in daw: the toggle (not select mode) shows / hides the pane; the subscreen keeps its input
th.setProperty("layoutMode", "daw")
fake.setProperty("openedScreen", "")
fake.setProperty("selectMode", False); spin(100)
out["dawNoSelect"] = pane.isVisible()
fake.setProperty("chainPaneShown", False); spin(100)
out["hidden"] = [pane.isVisible(), screen_item.property("sideWidth")]
fake.setProperty("selectMode", True); spin(100)
out["hiddenSelect"] = pane.isVisible()
fake.setProperty("chainPaneShown", True); spin(100)
out["shownAgain"] = [pane.isVisible(), screen_item.property("sideWidth") > 0]
# the page's Qt widget: in the pane's lower half (Grid layout, pane shown); no row overlay on a poke
fake.setProperty("selectMode", False)
fake.setProperty("qtWidget", True); spin(150)
wa, nodes_ = item("chainPaneWidget"), item("chainPaneNodes")
out["widget"] = [wa.isVisible(), wa.y() >= nodes_.y() + nodes_.height(), wa.height() > 50,
                 nodes_.height() < pane.height() / 2]
fake.gridWidgetPoke.emit("Cutoff", "64"); spin(100)
ov = item("gridPagesWidgetOverlay")
out["overlay"] = [ov.property("opacity"), ov.isVisible()]
fake.setProperty("controlLayout", "v5"); spin(150)
out["widgetV5"] = wa.isVisible()                      # (the v5 layout shows it below the page list)
fake.setProperty("controlLayout", "grid"); spin(150)
fake.setProperty("chainPaneShown", False); spin(100)
out["widgetHidden"] = [pane.isVisible(), wa.isVisible() and pane.isVisible()]
fake.setProperty("chainPaneShown", True)
th.setProperty("layoutMode", "keypad"); spin(150)
out["widgetKeypad"] = pane.isVisible()
th.setProperty("layoutMode", "daw")
fake.setProperty("qtWidget", False); spin(100)
out["noWidget"] = [wa.isVisible(), nodes_.height() > pane.height() / 2]
# a processor's long press: the hold ring fills up, then its options in the control pane, its
# node marked
fake.setProperty("openedScreen", ""); fake.setProperty("processor", 1); spin(150)
def visual(name):
    # (the visual tree: a ListView's delegates aren't QObject children)
    found, todo = [], [w.contentItem()]
    while todo:
        it = todo.pop()
        if it.objectName() == name and it.parentItem() is not None and it.parentItem().isVisible():
            found.append(it)
        todo.extend(it.childItems())
    return found
rings = sorted(visual("chainPaneHoldRing"), key=lambda r: r.mapToScene(QPointF(0, 0)).y())
node2 = rings[2].parentItem()              # Chain Options, MIDI Input, the synth
p = node2.mapToScene(QPointF(node2.width() / 2, node2.height() / 2))
clock[0] += 500
ev = QMouseEvent(QEvent.MouseButtonPress, p, p, w.mapToGlobal(p), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
ev.setTimestamp(clock[0]); QCoreApplication.sendEvent(w, ev)
spin(300)
out["ringMid"] = rings[2].isVisible()
spin(400)
ev = QMouseEvent(QEvent.MouseButtonRelease, p, p, w.mapToGlobal(p), Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
clock[0] += 700; ev.setTimestamp(clock[0]); QCoreApplication.sendEvent(w, ev)
spin(150)
out["longPress"] = [fake.property("openedScreen"), fake.property("processor"), item("controlPane").isVisible(),
                    node2.property("selected"), rings[2].isVisible()]
print(json.dumps(out), flush=True)
sys.stderr.flush()
os._exit(0)   # (no teardown: the context's objects go before the bindings that read them)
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
    assert r["back"] == [1, True]           # the back button: one BACK, the pane stays
    assert r["closed"] == ["", False]
    assert r["switchCloses"] == ["", 1]
    assert r["keypad"] == [False, False]
    # daw: the pane by its toggle, whatever select mode
    assert r["dawNoSelect"] is True and r["hidden"] == [False, 0] and r["hiddenSelect"] is False
    assert r["shownAgain"] == [True, True]
    # the page's Qt widget in the pane's lower half (Grid), no overlay over the row; not in v5,
    # not with the pane hidden or in the keypad layout; without a widget the items take it all
    assert r["widget"] == [True, True, True, True], r["widget"]
    assert r["overlay"] == [0, False], r["overlay"]
    assert r["widgetV5"] is False and r["widgetHidden"] == [False, False] and r["widgetKeypad"] is False
    assert r["noWidget"] == [False, True]
    # a processor's long press: the ring while held, then its options in the control pane, marked
    assert r["ringMid"] is True
    assert r["longPress"] == ["processor_options", 0, True, True, False], r["longPress"]
    assert "TypeError" not in out.stderr and "ReferenceError" not in out.stderr, out.stderr[-3000:]

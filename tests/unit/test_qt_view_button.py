"""The top bar's view button (zynqt/bar_actions.py view_button, TopBarViewButton.qml; docs/qt-layout-modes.md
"The view button"):

- BarActions: the shown screen's view_button(), normalized, given to QML without the callable; only in
  the daw layout, not under a sheet or a dialog; none for screens without one or failing ones; a tap
  (triggerView) runs its callable or CUIA;
- ChainControl.view_button: only for a page whose processor has a third-party widget on the widget
  shim (widgetType "tk", active), not while select mode hides it; the glyph shows what a tap switches
  to; the tap is the shim's toggleCollapsed (what its bars call);
- QML offscreen, tk / slate / enterprise: the chain pane toggle first (lit, hides / shows the pane, the
  widget and its switch stay); the widget switch, at the
  left of the top bar in front of the title, the finger size within the bar; a tap toggles widget and
  controllers; in the daw layout the widget shim's area leaves out its bars (hostViewSwitch: the widget
  gets their height), the keypad layout keeps them and shows no button.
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

from tests.unit.test_qt_daw_actions import bar_ui  # noqa: E402
from tests.unit.test_qt_gui_thread import app  # noqa: E402,F401
from zynqt.bar_actions import BarActions  # noqa: E402
from zynqt.screens.control import ChainControl  # noqa: E402

REPO = Path(__file__).resolve().parents[2]


# --- BarActions -----------------------------------------------------------------------------------

class Screen:
    def __init__(self, button):
        self.button = button

    def view_button(self):
        return self.button


def test_the_view_button_is_normalized_and_given_to_qml_without_the_callable(app):
    calls = []
    ba = BarActions(bar_ui(Screen({"id": "view", "glyph": "g", "title": "Show", "tap": lambda: calls.append(1)})))
    ba.refresh()
    assert ba.viewButton == {"id": "view", "label": "", "glyph": "g", "title": "Show", "lit": False,
                             "toggle": False, "active": True, "hold": False, "press": False}
    ba.triggerView()
    assert calls == [1]


@pytest.mark.parametrize("kwargs", [{"mode": "keypad"}, {"sheet": "mixer"}, {"overlay": True}])
def test_no_view_button_outside_the_daw_layout_or_under_a_sheet_or_dialog(app, kwargs):
    calls = []
    ba = BarActions(bar_ui(Screen({"id": "view", "glyph": "g", "tap": lambda: calls.append(1)}), **kwargs))
    ba.refresh()
    assert ba.viewButton == {}
    ba.triggerView()
    assert calls == []


def test_screens_without_a_view_button_and_failing_ones_give_none(app):
    class Broken:
        def view_button(self):
            raise RuntimeError("no")
    for screen in (None, SimpleNamespace(), Broken(), Screen(None), Screen({"id": "view"}), Screen("junk")):
        ba = BarActions(bar_ui(screen))
        ba.refresh()
        assert ba.viewButton == {}


def test_a_view_button_cuia_and_the_change_signal(app):
    screen = Screen({"id": "view", "glyph": "a", "tap": "SCREEN_ALSA_MIXER"})
    ui = bar_ui(screen)
    ba = BarActions(ui)
    seen = []
    ba.changed.connect(lambda: seen.append(1))
    ba.refresh()
    ba.refresh()
    screen.button = dict(screen.button, glyph="b")
    ba.refresh()
    assert len(seen) == 2 and ba.viewButton["glyph"] == "b"
    ba.triggerView()
    assert ui.cuias == ["SCREEN_ALSA_MIXER"]
    screen.button = None
    ba.refresh()
    assert len(seen) == 3 and ba.viewButton == {}


# --- ChainControl.view_button -----------------------------------------------------------------------

class TkView:
    """The widget shim's TkWidgetView (uniwidgets/shim/qt/view.py): what view_button reads"""
    def __init__(self, active=True, hide_on_select=False):
        self.active = active
        self.hideOnSelect = hide_on_select
        self.collapsed = False
        self.toggles = 0

    def toggleCollapsed(self):
        self.collapsed = not self.collapsed
        self.toggles += 1


def cc(view, wtype="tk", select=False):
    # (not a chain: no chain pane toggle in front, test_qt_chain_pane.py has that)
    return SimpleNamespace(tk_view=view, _widget_type=wtype, selectMode=select, isChain=False,
                           GLYPH_WIDGET=ChainControl.GLYPH_WIDGET, GLYPH_CONTROLLERS=ChainControl.GLYPH_CONTROLLERS)


def view_button(c):
    """The widget switch among chain control's view buttons, None for none"""
    return next((b for b in ChainControl.view_button(c) if b["id"] == "view"), None)


def test_chain_control_has_the_button_only_for_a_shim_widget():
    assert view_button(cc(None)) is None                          # no shim
    for wtype in ("", "envelope", "plugin", "unsupported"):
        assert view_button(cc(TkView(), wtype)) is None          # the Qt views: no switch
    assert view_button(cc(TkView(active=False))) is None          # the shim couldn't show it
    assert view_button(cc(TkView(hide_on_select=True), select=True)) is None   # select mode hides it
    assert view_button(cc(TkView(), select=True)) is not None     # a widget select mode keeps
    assert view_button(cc(TkView())) is not None


def test_chain_control_button_shows_what_a_tap_switches_to_and_toggles_the_shim():
    v = TkView()
    c = cc(v)
    b = view_button(c)
    assert b["id"] == "view" and b["glyph"] == ChainControl.GLYPH_CONTROLLERS and b["title"] == "Show controllers"
    b["tap"]()
    assert v.collapsed and v.toggles == 1
    b = view_button(c)
    assert b["glyph"] == ChainControl.GLYPH_WIDGET and b["title"] == "Show widget"
    b["tap"]()
    assert not v.collapsed and v.toggles == 2


def test_chain_control_button_through_bar_actions(app):
    v = TkView()
    ba = BarActions(bar_ui(cc(v)))
    # (bar_ui's screen is a namespace: give it the method)
    screen = ba.ui._screen_obj()
    screen.view_button = lambda: ChainControl.view_button(screen)
    ba.refresh()
    assert ba.viewButton["glyph"] == ChainControl.GLYPH_CONTROLLERS
    ba.triggerView()
    assert v.collapsed and ba.viewButton["glyph"] == ChainControl.GLYPH_WIDGET


# --- QML offscreen ------------------------------------------------------------------------------------

QML_SCRIPT = r"""
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QObject, QPointF, Qt, QUrl
from PySide6.QtGui import QGuiApplication, QMouseEvent
from PySide6.QtQml import QQmlComponent, QQmlEngine, QQmlFileSelector
from PySide6.QtQuick import QQuickItem
from zynqt.playground import fakes
from zynqt.theme import theme_selectors
app = QGuiApplication([])
repo, theme_name = sys.argv[1], sys.argv[2]
qml_dir = repo + "/zynqt/qml"
fakes.register_qml_types()
engine = QQmlEngine()
selector = QQmlFileSelector(engine)
selector.setExtraSelectors(theme_selectors(theme_name, qml_dir)[1])
zyn = fakes.Zyn(fakes.Launcher())
zyn.screen = "chain_control"
meters = fakes.Meters()
engine.rootContext().setContextProperty("zyn", zyn)
engine.rootContext().setContextProperty("mainMeters", meters)
c = QQmlComponent(engine)
c.setData(('import QtQuick\nimport "file://%s"\nimport "file://%s/zynqt/playground"\n' % (qml_dir, repo)
           + '''
Window {
    id: win; width: 1280; height: 800; visible: true
    FakeChainControl {
        id: fake; objectName: "fake"; chainCount: 4; midiOnly: 0; items: 3; controlLayout: "grid"
        selectMode: false; widget: true
        onChainPaneToggled: (shown) => chainPaneShown = shown
    }
    // BarActions: the view button only in the daw layout
    QtObject {
        id: actions
        readonly property var items: []
        readonly property string hint: ""
        readonly property var viewButtons: Theme.layoutMode === "daw" ? fake.viewButtons : []
        readonly property var viewButton: viewButtons.length ? viewButtons[0] : ({})
        function triggerView(id) { fake.triggerViewId(id || "pane") }
    }
    Component.onCompleted: { zyn.chainControl = fake; zyn.barActions = actions }
    TopBar {
        id: bar; objectName: "bar"; width: parent.width; title: "x"
        height: Theme.elbow ? Theme.topBarHeight + Theme.elbowBar - 4 : Theme.topBarHeight
    }
    ChainControlScreen {
        id: screen; objectName: "screen"; anchors.top: bar.bottom; anchors.bottom: parent.bottom
        width: parent.width; cc: fake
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
    # the visual tree (findChild also finds items a Loader made and dropped, and misses the ones
    # it made from a URL)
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
th.setProperty("screenWidth", 1280); th.setProperty("screenHeight", 800)
th.setProperty("pixelsPerMm", 5.93)
th.setProperty("layoutMode", "daw")
spin(300)
fake = w.findChild(QObject, "fake")
vb, title = item("topBarViewButton"), item("topBarTitle")
# (the buttons are a Repeater's: made again when the list changes)
def plate():
    return item("topBarViewPlate")

def state():
    bar = item("fakeWidgetBar"); restore = item("fakeWidgetRestoreBar"); content = item("fakeWidgetContent")
    frame = item("fakeWidgetFrame")
    return {"shown": vb.isVisible(), "w": vb.width(), "plateH": plate().height() if plate() else 0, "vbRight": vb.x() + vb.width(),
            "titleX": title.x(), "back": bool(item("topBarBack") and item("topBarBack").isVisible()
                                               and item("topBarBack").x() <= 0), "glyph": plate().property("glyph") if plate() else "", "collapsed": fake.property("widgetCollapsed"),
            "frame": frame is not None and frame.isVisible(), "bar": bar is not None and bar.isVisible(),
            "restore": restore is not None and restore.isVisible(),
            "contentY": content.y() if content is not None else None, "contentH": content.height() if content is not None else None,
            "frameH": frame.height() if frame is not None else None}

out = {"finger": [th.property("fingerPx"), th.property("fingerMinPx")], "barH": item("bar").height(),
       "elbowBar": th.property("elbowBar") if th.property("elbow") else 0}
fake.setProperty("widget", False); spin(100)
out["none"] = state()
fake.setProperty("widget", True); spin(100)
out["daw"] = state()
click_item(plate()); spin(100)
out["dawTapped"] = state()
click_item(plate()); spin(100)
out["dawTapped2"] = state()
# the chain pane's toggle in front of the widget switch: hides / shows the pane, the widget and
# its switch stay
pt = item("topBarViewPlate_pane")
pane = item("chainPane")
out["pane"] = {"toggle": pt is not None and pt.isVisible(), "lit": pt.property("lit") if pt else None,
               "order": pt.x() < plate().x() if pt else None, "pane": pane.isVisible()}
click_item(pt); spin(100)
out["paneHidden"] = dict(state(), pane=pane.isVisible(), lit=item("topBarViewPlate_pane").property("lit"))
click_item(item("topBarViewPlate_pane")); spin(100)
out["paneShown"] = dict(state(), pane=pane.isVisible())
th.setProperty("layoutMode", "keypad"); spin(100)
out["keypad"] = state()
fake.setProperty("widgetCollapsed", True); spin(100)
out["keypadCollapsed"] = state()
print("RESULT " + json.dumps(out), flush=True)
sys.stderr.flush()
os._exit(0)   # (no teardown: the context's objects go before the bindings that read them)
"""


@pytest.mark.parametrize("theme", ["tk", "slate", "enterprise"])
def test_top_bar_view_button_and_the_shims_bars_qml(tmp_path, theme):
    pytest.importorskip("PySide6.QtQuick")
    script = tmp_path / "viewbutton.py"
    script.write_text(QML_SCRIPT)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, str(script), str(REPO), theme], capture_output=True, text=True,
                         env=env, timeout=90)
    assert out.returncode == 0, out.stderr[-3000:]
    r = json.loads(next(x for x in out.stdout.splitlines() if x.startswith("RESULT "))[len("RESULT "):])
    finger, finger_min = r["finger"]
    title_area = r["barH"] - r["elbowBar"]
    # no widget: only the chain pane toggle, the title after it
    none = r["none"]
    # (a chain: the chain pane's toggle is there; without the widget only it; the daw layout's back
    # button first)
    assert none["shown"] and 2 * finger_min <= none["w"] <= 2 * finger + r["barH"] * 0.2, none
    assert none["titleX"] >= none["vbRight"] and none["back"], none
    # the daw layout with the widget shown: the button, the finger size within the bar, the title after it
    d = r["daw"]
    # three: back, the pane toggle and the switch
    assert d["shown"] and 3 * finger_min <= d["w"] <= 3 * finger + r["barH"] * 0.3, d
    assert d["plateH"] <= min(finger, title_area), (d, title_area)
    assert d["titleX"] >= d["vbRight"], d
    assert d["glyph"] == "" and not d["collapsed"], d          # tap: the controllers
    # the shim's bars left out: the widget from the top of its area, its whole height
    assert d["frame"] and not d["bar"] and d["contentY"] == 0 and d["contentH"] == d["frameH"], d
    # a tap: the controllers (no bar at the bottom to bring the widget back), the glyph the widget's
    t = r["dawTapped"]
    assert t["collapsed"] and t["glyph"] == "" and not t["frame"] and not t["restore"], t
    t2 = r["dawTapped2"]
    assert not t2["collapsed"] and t2["frame"] and t2["glyph"] == "", t2
    # the chain pane's toggle: first, lit while shown; a tap hides the pane, the widget and its switch stay
    p = r["pane"]
    assert p == {"toggle": True, "lit": True, "order": True, "pane": True}, p
    ph = r["paneHidden"]
    assert not ph["pane"] and not ph["lit"] and ph["frame"] and ph["shown"] and not ph["collapsed"], ph
    assert r["paneShown"]["pane"] and r["paneShown"]["frame"], r["paneShown"]
    # the keypad layout: no button, the shim's bars (above the widget; collapsed, at the bottom)
    k = r["keypad"]
    assert not k["shown"] and k["w"] == 0 and k["bar"] and k["contentY"] > 0 and not k["back"], k
    kc = r["keypadCollapsed"]
    assert not kc["shown"] and kc["restore"] and not kc["frame"], kc
    assert "TypeError" not in out.stderr and "ReferenceError" not in out.stderr, out.stderr[-3000:]

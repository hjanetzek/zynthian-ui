"""Multitouch (docs/qt-touch.md): the setting (zynqt.multitouch, ZYNTHIAN_UI_MULTITOUCH auto / on /
off), its detection (the kernel's /proc/bus/input/devices, Qt's input devices), ZynUI's state and
Admin > Multitouch, the widget shim's host info, QML's Theme.multitouch, and the single-touch ways
(only without multitouch): fine widget knobs by a resting press (Grid layout), the pattern
editor's zoom buttons; the launcher's COPY / PASTE work with one finger.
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
from zynqt import multitouch, widget_shim  # noqa: E402

ZynUI = ui_mod.ZynUI
REPO = Path(__file__).resolve().parents[2]

# /proc/bus/input/devices of a Lenovo Duet (64-bit): its multitouch screen, the stylus of the
# same digitizer, a keyboard and keyd's virtual pointer (absolute X / Y, mouse buttons)
DUET = """I: Bus=0006 Vendor=0000 Product=0000 Version=0001
N: Name="cros_ec_buttons"
H: Handlers=kbd event1
B: PROP=0
B: EV=100023
B: KEY=1c000000000000 0
B: SW=1

I: Bus=0018 Vendor=27c6 Product=0e31 Version=0100
N: Name="hid-over-i2c 27C6:0E31"
H: Handlers=event3
B: PROP=2
B: EV=b
B: KEY=400 0 0 0 0 0
B: ABS=673800001000003

I: Bus=0018 Vendor=27c6 Product=0e31 Version=0100
N: Name="hid-over-i2c 27C6:0E31 Stylus"
H: Handlers=event4
B: PROP=2
B: EV=1b
B: KEY=1c03 0 0 0 0 0
B: ABS=1000d000003
B: MSC=11

I: Bus=0003 Vendor=0fac Product=1ade Version=0000
N: Name="keyd virtual pointer"
H: Handlers=event10
B: PROP=0
B: EV=f
B: KEY=ff0000 0 0 0 0
B: REL=147
B: ABS=3
"""

# A resistive screen (ads7846: ABS X / Y / pressure, BTN_TOUCH, no INPUT_PROP_DIRECT), a
# touchpad (INPUT_PROP_POINTER, MT slots, BTN_TOOL_FINGER), QEMU's virtio tablet (BTN_TOUCH and
# mouse buttons: an absolute mouse) and USB tablet
SINGLE = """I: Bus=001c Vendor=0000 Product=1ea6 Version=0000
N: Name="ADS7846 Touchscreen"
B: PROP=0
B: EV=b
B: KEY=400 0 0 0 0 0
B: ABS=1000003

I: Bus=0018 Vendor=06cb Product=cd8b Version=0100
N: Name="SYNA3602:00 06CB:CD8B Touchpad"
B: PROP=5
B: EV=1b
B: KEY=e520 10000 0 0 0 0
B: ABS=2e0800000000003

N: Name="QEMU Virtio Tablet"
B: PROP=0
B: EV=f
B: KEY=30400 1f0000 0 0 0 0
B: REL=100
B: ABS=3

I: Bus=0003 Vendor=0627 Product=0001 Version=0001
N: Name="QEMU QEMU USB Tablet"
B: PROP=0
B: EV=1f
B: KEY=70000 0 0 0 0
B: REL=1940
B: ABS=3
"""

# A 32-bit kernel prints longs of 32 bits: the MT axes in the second word
DUET_32 = """N: Name="touch"
B: PROP=2
B: KEY=400 0 0 0 0 0 0 0 0 0 0
B: ABS=6738000 1000003
"""


# --- the setting ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("value, mode", [(None, "auto"), ("", "auto"), ("auto", "auto"), ("junk", "auto"),
                                         ("on", "on"), ("ON", "on"), ("1", "on"), ("yes", "on"),
                                         ("off", "off"), (" Off ", "off"), ("0", "off"), ("false", "off")])
def test_setting(value, mode):
    env = {} if value is None else {"ZYNTHIAN_UI_MULTITOUCH": value}
    assert multitouch.configured(env) == mode
    assert multitouch.setting_value(mode) == ("" if mode == "auto" else mode)


def test_resolve():
    assert multitouch.resolve("auto", True) is True and multitouch.resolve("auto", False) is False
    assert multitouch.resolve("on", False) is True and multitouch.resolve("off", True) is False


# --- detection ------------------------------------------------------------------------------------------

def test_the_kernels_touchscreens():
    assert multitouch.kernel_touchscreens(DUET, 64) == [("hid-over-i2c 27C6:0E31", True)]
    assert multitouch.kernel_touchscreens(SINGLE, 64) == [("ADS7846 Touchscreen", False)]
    assert multitouch.kernel_touchscreens(DUET_32, 32) == [("touch", True)]
    assert multitouch.kernel_touchscreens("", 64) == []


def test_unreadable_proc_is_none(monkeypatch):
    monkeypatch.setattr(multitouch, "PROC_DEVICES", "/nonexistent/devices")
    assert multitouch.kernel_touchscreens() is None


class FakeDevice:
    def __init__(self, name, kind, points):
        self._name, self._kind, self._points = name, kind, points

    def name(self):
        return self._name

    def type(self):
        return self._kind

    def maximumPoints(self):
        return self._points


def test_qts_touchscreens():
    from PySide6.QtGui import QInputDevice
    T = QInputDevice.DeviceType
    devices = [FakeDevice("mouse", T.Mouse, 1), FakeDevice("screen", T.TouchScreen, 10),
               FakeDevice("pad", T.TouchPad, 5), FakeDevice("resistive", T.TouchScreen, 1)]
    assert multitouch.qt_touchscreens(devices) == [("screen", 10), ("resistive", 1)]


def test_detect():
    # the kernel's word counts when it lists a touchscreen (Qt under Wayland says 10 points)
    assert multitouch.detect([("ADS7846", False)], [("some touchscreen", 10)])[0] is False
    on, why = multitouch.detect([("ADS7846", False), ("goodix", True)], [])
    assert on is True and "goodix" in why
    # none in the kernel (a nested or remote session): Qt's
    assert multitouch.detect([], [("screen", 10)], "xcb") == (True, "Qt (xcb): touchscreen screen (10 points)")
    assert multitouch.detect([], [("screen", 1)])[0] is False
    # a mouse
    assert multitouch.detect([], [], "wayland") == (False, "no touchscreen (kernel) (wayland)")


# --- ZynUI and Admin --------------------------------------------------------------------------------------

def fake_ui(mode, detected):
    ui = SimpleNamespace(_multitouch_mode=mode, _multitouch_detected=None, _multitouch_why="", emitted=[])
    ui.multitouchChanged = SimpleNamespace(emit=lambda: ui.emitted.append(1))

    def detect():
        ui._multitouch_detected, ui._multitouch_why = detected, "fake"
        return detected
    ui.detect_multitouch = detect
    ui._apply_multitouch = lambda: ZynUI._apply_multitouch(ui)
    return ui


def test_auto_detects_on_and_off_dont(monkeypatch):
    infos = []
    monkeypatch.setattr(widget_shim, "set_host_info", lambda **kw: infos.append(kw))
    ui = fake_ui("auto", False)
    ZynUI._apply_multitouch(ui)
    assert ui._multitouch_detected is False and multitouch.current() is False and infos[-1] == {"multitouch": False}
    assert ZynUI.multitouch.fget(ui) is False
    ui = fake_ui("on", False)
    ZynUI._apply_multitouch(ui)
    assert ui._multitouch_detected is None and multitouch.current() is True and infos[-1] == {"multitouch": True}


def test_set_multitouch_mode_applies_and_saves(monkeypatch):
    saved = []
    monkeypatch.setattr(ui_mod.zynconf, "save_config", saved.append)
    monkeypatch.setattr(widget_shim, "set_host_info", lambda **kw: None)
    ui = fake_ui("auto", True)
    ZynUI._apply_multitouch(ui)
    assert multitouch.current() is True
    ZynUI.setMultitouchMode(ui, "off")
    assert saved == [{"ZYNTHIAN_UI_MULTITOUCH": "off"}] and multitouch.current() is False and ui.emitted == [1]
    assert ZynUI.multitouchMode.fget(ui) == "off"
    ZynUI.setMultitouchMode(ui, "auto")             # detected again: on
    assert saved[-1] == {"ZYNTHIAN_UI_MULTITOUCH": ""} and multitouch.current() is True and ui.emitted == [1, 1]
    ZynUI.setMultitouchMode(ui, "on")               # the same state, another mode: still told
    assert saved[-1] == {"ZYNTHIAN_UI_MULTITOUCH": "on"} and ui.emitted == [1, 1, 1]


def test_admin_offers_multitouch():
    from zynqt.screens import admin
    picked = []
    ui = SimpleNamespace(multitouchMode="auto", multitouch=False, setMultitouchMode=lambda m: None,
                         detect_multitouch=lambda: False, multitouch_detected=(False, "no touchscreen"))
    a = SimpleNamespace(ui=ui, pick=lambda *args: picked.append(args))
    assert admin.Admin.multitouch_label(a) == "Auto: off"
    admin.Admin.multitouch_menu(a)
    title, choices, current, action = picked[0]
    assert title == "Multitouch" and current == "auto" and [v for _, v in choices] == ["auto", "on", "off"]
    assert "no touchscreen" in choices[0][0] and choices[0][0].startswith("☒")
    ui.multitouchMode = "on"
    assert admin.Admin.multitouch_label(a) == "On"


def test_admin_lists_the_entry():
    src = (REPO / "zynqt" / "screens" / "admin.py").read_text()
    assert 'f"Multitouch ({self.multitouch_label()})"' in src


# --- the widget shim's host info ------------------------------------------------------------------------

def test_host_info_reaches_the_hook(monkeypatch):
    got = []
    monkeypatch.setattr(widget_shim, "_host_info", {})
    monkeypatch.setattr(widget_shim, "_hook", SimpleNamespace(set_host_info=got.append))
    widget_shim.set_host_info(multitouch=False)
    assert got == [{"multitouch": False}] and widget_shim.host_info() == {"multitouch": False}
    monkeypatch.setattr(widget_shim, "_hook", SimpleNamespace())     # a hook without it: kept only
    widget_shim.set_host_info(multitouch=True)
    assert got == [{"multitouch": False}] and widget_shim.host_info() == {"multitouch": True}


# --- single-touch ways ----------------------------------------------------------------------------------

class FakeProxy:
    """What WidgetGestures calls on GridPagesCellProxy"""

    def __init__(self):
        self.turns, self.touches = [], []

    def place_at(self, x, y):
        return 0

    def widgetTouched(self, event, lx, ly, tid):
        self.touches.append(event)

    def knob_down(self, pos):
        return "pot"

    def knob_turn(self, pos, pot, steps, fine):
        self.turns.append(fine)

    def knob_up(self, pot):
        pass


def drag(rest_ms, multi):
    """A press resting rest_ms, then dragged 40 px up: the turns' fine flags"""
    from zynqt.screens.control_grid_pages import WidgetGestures
    multitouch.set_current(multi)
    t = [0.0]
    p = FakeProxy()
    g = WidgetGestures(p, clock=lambda: t[0])
    g.point(1, 0, 100.0, 200.0, 0, 0, 600.0, 500.0)
    t[0] += rest_ms
    for y in (190.0, 180.0, 170.0, 160.0):
        g.point(2, 0, 100.0, y, 0, 0, 600.0, 500.0)
        t[0] += 20
    g.point(3, 0, 100.0, 160.0, 0, 0, 600.0, 500.0)
    return p.turns


def test_a_resting_press_turns_fine_only_without_multitouch():
    from zynqt.screens.control_grid_pages import FINE_HOLD_MS
    assert drag(FINE_HOLD_MS, False) and all(drag(FINE_HOLD_MS, False))
    assert not any(drag(FINE_HOLD_MS - 100, False))      # a quick drag: coarse
    assert drag(FINE_HOLD_MS, True) and not any(drag(FINE_HOLD_MS, True))     # multitouch: unchanged


def pattern_editor():
    from zynqt.screens import pattern_editor as pem
    pe = pem.PatternEditor.__new__(pem.PatternEditor)
    pe.edit_mode, pe.cc_mode, pe.copied, pe._block, pe.cc_num = 0, False, None, None, 7
    pe.ui = SimpleNamespace()
    pe._ctrl = lambda n: n
    pe.zoom, pe._zoom_limits, pe._grid_height, pe._shown = 0, (-20, 40), 320, False
    pe.zoomChanged = SimpleNamespace(emit=lambda: None)
    return pe


def test_pattern_editor_zoom_buttons_only_without_multitouch():
    pe = pattern_editor()
    assert [a["id"] for a in pe.bar_actions()] == ["undo", "redo", "cc", "select"]
    multitouch.set_current(False)
    a = {x["id"]: x for x in pe.bar_actions()}
    assert list(a) == ["undo", "redo", "cc", "select", "zoom_out", "zoom_in"]
    a["zoom_in"]["tap"]()                       # rows of 20 px (320 / 16): 25
    assert pe.zoom == 5
    a["zoom_out"]["tap"]()
    assert pe.zoom == 0
    for _ in range(20):
        a["zoom_in"]["tap"]()
    assert pe.zoom == 40                        # the grid's limit


def test_launcher_copy_and_paste_need_one_finger(app, monkeypatch):
    """Single touch: COPY / PASTE pressed and released, then a pad tapped (no pad while held)"""
    from tests.unit.test_qt_daw_actions import armed_ui
    multitouch.set_current(False)
    ui, lc, toggled = armed_ui(monkeypatch)
    lc.bar_press("copy", True)
    lc.bar_press("copy", False)
    assert lc.pad_mode == "copy"
    lc.tapPad(1, 0)
    assert ui.pattern_editor.clipboard[0] == ("PAT", 0, 0, 10) and toggled == [] and lc.pad_mode == ""
    lc.bar_press("paste", True)
    lc.bar_press("paste", False)
    lc.tapPad(2, 0)
    lc.tapPad(3, 0)
    assert lc.pad_mode == "paste" and toggled == []
    lc.bar_press("paste", True)                 # tapped again: off
    lc.bar_press("paste", False)
    assert lc.pad_mode == ""
    # a long press: clipboard 2, armed
    lc.bar_press("copy", True)
    lc.bar_hold("copy")
    lc.bar_press("copy", False)
    assert lc.pad_mode == "copy" and lc.pad_slot == 1


# --- QML ------------------------------------------------------------------------------------------------

QML_SCRIPT = r"""
import json, os, sys
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QObject, Property, Signal, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
app = QGuiApplication([])
repo = sys.argv[1]

class Zyn(QObject):
    changed = Signal()
    def __init__(self):
        super().__init__()
        self._on = True
    @Property(bool, notify=changed)
    def multitouch(self):
        return self._on

zyn = Zyn()
engine = QQmlEngine()
engine.rootContext().setContextProperty("zyn", zyn)
binding = [l.strip() for l in open(os.path.join(repo, "zynqt/qml/Main.qml")) if '"multitouch"' in l][0]
c = QQmlComponent(engine)
c.setData(('import QtQuick\nimport "file://%s/zynqt/qml"\nItem {\n property bool seen: Theme.multitouch\n %s\n}\n'
           % (repo, binding)).encode(), QUrl())
w = c.create()
if w is None:
    sys.exit(c.errorString())
out = [w.property("seen")]
zyn._on = False
zyn.changed.emit()
out.append(w.property("seen"))
print(json.dumps(out), flush=True)
os._exit(0)
"""


def test_qml_sees_it(tmp_path):
    pytest.importorskip("PySide6.QtQuick")
    script = tmp_path / "mt.py"
    script.write_text(QML_SCRIPT)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, str(script), str(REPO)], capture_output=True, text=True, env=env, timeout=90)
    assert out.returncode == 0, out.stderr[-3000:]
    assert json.loads(out.stdout.strip().splitlines()[-1]) == [True, False]

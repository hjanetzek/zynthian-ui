"""Screen scaling in the Qt UI (docs/qt-theming.md "Screen scaling"; the arithmetic:
test_ui_scale.py):

- UI_SCALE_UP / DOWN change the scale shown, not the setting (until UI_SCALE_RESET or a restart),
  the Admin choice saves it; each change says "Scale ..." and notifies QML;
- Ctrl +/=/-/0 (any layout, the keypad too) give the CUIAs, unless the user bound that key;
- the theme tokens: everything is in logical pixels of the scaled window, and Tk's "auto" font
  size goes by the height before scaling (it would cancel the scaling otherwise).
"""

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]


# The Qt UI

def qt_ui(setting=100, shown=None):
    ui_mod = pytest.importorskip("zynqt.ui")
    ZynUI = ui_mod.ZynUI
    ui = SimpleNamespace(_ui_scale_setting=setting, _ui_scale=shown if shown is not None else setting,
                         infos=[], changes=[], saved=[])
    ui.uiScaleChanged = SimpleNamespace(emit=lambda: ui.changes.append(ui._ui_scale))
    ui.show_info = lambda text, ms=2500: ui.infos.append(text)
    ui.device_pixel_ratio = lambda: 1.5
    for name in ("set_ui_scale", "ui_scale_text", "cuia_ui_scale_up", "cuia_ui_scale_down", "cuia_ui_scale_reset"):
        setattr(ui, name, getattr(ZynUI, name).__get__(ui))
    return ui, ui_mod


def test_cuias_change_the_scale_shown_not_the_setting(monkeypatch):
    ui, ui_mod = qt_ui()
    monkeypatch.setattr(ui_mod.zynthian_admin_settings, "set_screen_scale",
                        lambda p: pytest.fail("a key changed the saved setting"))
    ui.cuia_ui_scale_up()
    ui.cuia_ui_scale_up()
    assert (ui._ui_scale, ui._ui_scale_setting) == (125, 100)
    assert ui.changes == [110, 125]
    assert ui.infos[-1].startswith("Scale 125% × screen 1.5 = 1.88")
    assert "UI_SCALE_RESET: 100%" in ui.infos[-1]
    ui.cuia_ui_scale_down()
    ui.cuia_ui_scale_down()
    ui.cuia_ui_scale_down()
    assert ui._ui_scale == 90
    ui.cuia_ui_scale_reset()
    assert ui._ui_scale == 100
    assert ui.infos[-1] == "Scale 100% × screen 1.5 = 1.50"     # back at the setting: no hint


def test_no_change_at_the_end_but_still_the_message():
    ui, _ = qt_ui(setting=200)
    ui.cuia_ui_scale_up()
    assert ui._ui_scale == 200 and ui.changes == [] and len(ui.infos) == 1


def test_reset_goes_to_the_configured_value():
    ui, _ = qt_ui(setting=150, shown=67)
    ui.cuia_ui_scale_reset()
    assert ui._ui_scale == 150 and ui.changes == [150]


def test_the_admin_choice_is_saved_and_shown(monkeypatch):
    ui, ui_mod = qt_ui(setting=100, shown=125)
    saved = []
    monkeypatch.setattr(ui_mod.zynthian_admin_settings, "set_screen_scale", saved.append)
    ui.set_ui_scale(75, save=True)
    assert saved == [75]
    assert (ui._ui_scale, ui._ui_scale_setting) == (75, 75)
    assert ui.changes == [75]
    assert "RESET" not in ui.infos[-1]


def test_zynui_reads_the_setting_and_exposes_the_factor():
    ui_mod = pytest.importorskip("zynqt.ui")
    assert {"uiScale", "uiScalePercent", "uiScaleSetting"} <= set(dir(ui_mod.ZynUI))
    ui = SimpleNamespace(_ui_scale=150)
    assert ui_mod.ZynUI.uiScale.fget(ui) == 1.5


def test_admin_entry_label():
    pytest.importorskip("zynqt.ui")
    from zynqt.screens.admin import Admin
    a = SimpleNamespace(ui=SimpleNamespace(uiScaleSetting=100, uiScalePercent=100))
    label = Admin.screen_scale_label.__get__(a)
    assert label() == "100%"
    a.ui.uiScalePercent = 133
    assert label() == "100%, now 133%"


# Keys

def test_scale_keys():
    QtCore = pytest.importorskip("PySide6.QtCore")
    keyboard = pytest.importorskip("zynqt.keyboard")
    Qt = QtCore.Qt
    ctrl, shift, alt, keypad = Qt.ControlModifier, Qt.ShiftModifier, Qt.AltModifier, Qt.KeypadModifier
    assert keyboard.scale_key_action(Qt.Key_Plus, ctrl | shift) == "UI_SCALE_UP"     # US "+": Shift+=
    assert keyboard.scale_key_action(Qt.Key_Plus, ctrl) == "UI_SCALE_UP"             # German "+" key
    assert keyboard.scale_key_action(Qt.Key_Plus, ctrl | keypad) == "UI_SCALE_UP"
    assert keyboard.scale_key_action(Qt.Key_Equal, ctrl) == "UI_SCALE_UP"
    assert keyboard.scale_key_action(Qt.Key_Minus, ctrl | keypad) == "UI_SCALE_DOWN"
    assert keyboard.scale_key_action(Qt.Key_0, ctrl) == "UI_SCALE_RESET"
    assert keyboard.scale_key_action(Qt.Key_0, Qt.NoModifier) is None
    assert keyboard.scale_key_action(Qt.Key_Minus, ctrl | alt) is None
    assert keyboard.scale_key_action(Qt.Key_A, ctrl) is None


KEYS = r"""
import sys
from queue import Queue
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent, QWindow
app = QGuiApplication([])
from zyngui import zynthian_gui_keybinding as kb
from zynqt.keyboard import KeyBindingFilter
kb.set_html_map(dict(kb.default_map, **{"ctrl+Digit0": "SCREEN_ADMIN"}))
ui = SimpleNamespace(keyboardShown=False, cuia_queue=Queue())
f = KeyBindingFilter(ui)
w = QWindow()
def press(key, mods, code, native_mods):
    ev = QKeyEvent(QEvent.KeyPress, key, mods, code, 0, native_mods, "")
    handled = f.eventFilter(w, ev)
    f.eventFilter(w, QKeyEvent(QEvent.KeyRelease, key, mods, code, 0, native_mods, ""))
    return handled
press(Qt.Key_Plus, Qt.ControlModifier | Qt.ShiftModifier, 21, 5)     # Ctrl+Shift+= (US "+")
press(Qt.Key_Equal, Qt.ControlModifier, 21, 4)
press(Qt.Key_Minus, Qt.ControlModifier | Qt.KeypadModifier, 82, 4)   # keypad minus
press(Qt.Key_0, Qt.ControlModifier, 19, 4)                           # bound by the user
press(Qt.Key_Minus, Qt.ControlModifier, 0, 0)                        # no native code (other platforms)
out = []
while not ui.cuia_queue.empty():
    out.append(ui.cuia_queue.get_nowait())
print("|".join(out))
"""


def test_keys_give_the_cuias_unless_bound(tmp_path):
    pytest.importorskip("PySide6.QtGui")
    pytest.importorskip("zynqt.keyboard")
    script = tmp_path / "keys.py"
    script.write_text(KEYS)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, str(script), str(REPO)], capture_output=True, text=True, env=env,
                         timeout=60)
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip().splitlines()[-1] == "UI_SCALE_UP|UI_SCALE_UP|UI_SCALE_DOWN|SCREEN_ADMIN|UI_SCALE_DOWN"


# Theme tokens

TOKENS = r"""
import sys
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
app = QGuiApplication([])
qml_dir, ui_scale = sys.argv[1], sys.argv[2]
engine = QQmlEngine()
engine.rootContext().setContextProperty("zynConfig", {"fontSize": 16, "uiScale": ui_scale, "mainMenuColumns": 0})
c = QQmlComponent(engine)
c.setData(b'import QtQuick\nimport "file://' + qml_dir.encode() + b'"\nThemeBase {}', QUrl())
t = c.create()
if t is None:
    sys.exit(c.errorString())
res = []
for height, scale in ((800, 1.0), (800 / 1.5, 1.5), (800 / 0.75, 0.75)):
    t.setProperty("screenHeight", height)
    t.setProperty("uiScale", scale)
    res.append(str(t.property("tkFontSize")))
print(" ".join(res))
"""


@pytest.mark.parametrize("ui_scale, sizes", [
    ("auto", "21 21 21"),   # auto: by the height before scaling (800 / 600 x 16 at every scale)
    ("", "16 16 16"),       # a fixed font size stays as it is, in logical pixels: drawn larger
    ("1.5", "24 24 24"),
])
def test_tk_font_size_in_logical_pixels(tmp_path, ui_scale, sizes):
    pytest.importorskip("PySide6.QtQml")
    script = tmp_path / "tokens.py"
    script.write_text(TOKENS)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, str(script), str(REPO / "zynqt" / "qml"), ui_scale],
                         capture_output=True, text=True, env=env, timeout=60)
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip().splitlines()[-1] == sizes

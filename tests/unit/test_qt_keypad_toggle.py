"""The docked touch keypad's two toggles (zynqt/ui.py):

- the status area's quick toggle (toggleKeypadDocked, a tap on the top bar) shows / hides it for this
  session only: it never saves ZYNTHIAN_QT_KEYPAD (taps there, also injected ones in tests, used to
  leave the keypad docked after the next restart);
- Admin's "Docked Touch Keypad" (toggle_keypad_docked_saved) toggles and saves it.
"""

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtCore")
ui_mod = pytest.importorskip("zynqt.ui")


def fake_ui(docked):
    emitted = []
    ui = SimpleNamespace(_keypad_docked=docked, keypadDockedChanged=SimpleNamespace(emit=lambda: emitted.append(1)))
    ui.toggleKeypadDocked = lambda: ui_mod.ZynUI.toggleKeypadDocked(ui)
    return ui, emitted


@pytest.fixture
def saved(monkeypatch):
    calls = []
    monkeypatch.setattr(ui_mod.zynconf, "save_config", lambda config, *a, **k: calls.append(dict(config)))
    return calls


def test_status_tap_toggles_without_saving(saved):
    ui, emitted = fake_ui(False)
    ui_mod.ZynUI.toggleKeypadDocked(ui)
    assert ui._keypad_docked is True and emitted == [1]
    ui_mod.ZynUI.toggleKeypadDocked(ui)
    assert ui._keypad_docked is False and len(emitted) == 2
    assert saved == []


def test_admin_entry_toggles_and_saves(saved):
    ui, emitted = fake_ui(False)
    ui_mod.ZynUI.toggle_keypad_docked_saved(ui)
    assert ui._keypad_docked is True and emitted == [1]
    assert saved == [{"ZYNTHIAN_QT_KEYPAD": "docked"}]
    ui_mod.ZynUI.toggle_keypad_docked_saved(ui)
    assert saved[-1] == {"ZYNTHIAN_QT_KEYPAD": "off"}

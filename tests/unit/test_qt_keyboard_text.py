"""KEYBOARD_TEXT in the Qt UI (upstream's cuia_keyboard_text, 45b69a3e6): types into the shown on-screen
keyboard, with enter the text is accepted; without a keyboard it does nothing."""

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtCore")
ui_mod = pytest.importorskip("zynqt.ui")


def fake_ui(action):
    ui = SimpleNamespace(_keyboard_action=action, _keyboard_text="old", changed=0,
                         _gui=SimpleNamespace(in_gui_thread=lambda: True))
    ui.keyboardChanged = SimpleNamespace(emit=lambda: setattr(ui, "changed", ui.changed + 1))
    ui.keyboardAccept = lambda text: ui_mod.ZynUI.keyboardAccept(ui, text)
    ui.keyboardCancel = lambda: ui_mod.ZynUI.keyboardCancel(ui)
    return ui


def test_text_replaces_the_shown_text():
    accepted = []
    ui = fake_ui(accepted.append)
    ui_mod.ZynUI.cuia_keyboard_text(ui, ["New name"])
    assert ui._keyboard_text == "New name" and ui.changed == 1 and accepted == []
    assert ui._keyboard_action is not None


@pytest.mark.parametrize("enter", ["1", "true", "yes", 1])
def test_enter_accepts_the_text(enter):
    accepted = []
    ui = fake_ui(accepted.append)
    ui_mod.ZynUI.cuia_keyboard_text(ui, [" Saved ", enter])
    assert accepted == ["Saved"] and ui._keyboard_action is None


def test_without_a_keyboard_nothing_happens():
    ui = fake_ui(None)
    ui_mod.ZynUI.cuia_keyboard_text(ui, ["x", "1"])
    ui_mod.ZynUI.cuia_keyboard_text(fake_ui(lambda t: None), [])
    assert ui._keyboard_text == "old" and ui.changed == 0

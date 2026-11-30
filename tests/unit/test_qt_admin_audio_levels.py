"""The Qt admin menu offers Audio Levels only when no switch shows them (SCREEN_ALSA_MIXER on a
custom switch, any press type), as zynthian_gui_admin since upstream 1132870f (#1838)."""

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtCore")
pytest.importorskip("zynqt.ui")

from zyngui import zynthian_gui_config  # noqa: E402
from zynqt.screens.admin import Admin  # noqa: E402


def admin():
    shown = []
    a = SimpleNamespace(ui=SimpleNamespace(cuia_screen_alsa_mixer=lambda: shown.append("alsa_mixer")))
    a.audio_levels_entry = Admin.audio_levels_entry.__get__(a)
    return a, shown


def test_without_a_switch(monkeypatch):
    monkeypatch.setattr(zynthian_gui_config, "custom_switch_ui_actions", [])
    a, shown = admin()
    e = a.audio_levels_entry()
    assert e["title"] == "Audio Levels"
    e["action"](e)
    assert shown == ["alsa_mixer"]


def test_with_a_switch(monkeypatch):
    monkeypatch.setattr(zynthian_gui_config, "custom_switch_ui_actions", [None, {"S": "", "B": "SCREEN_ALSA_MIXER"}])
    a, _ = admin()
    assert a.audio_levels_entry() is None

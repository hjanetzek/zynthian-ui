"""EDIT_PAD in the Qt UI (upstream's cuia_edit_pad, efbd05caa): the launcher's edit_pad(), from any screen."""

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtCore")
ui_mod = pytest.importorskip("zynqt.ui")


def test_edit_pad_edits_the_selected_pad():
    edited = []
    ui = SimpleNamespace(current_screen="mixer", launcher=SimpleNamespace(edit_pad=lambda: edited.append(1)))
    ui_mod.ZynUI.cuia_edit_pad(ui)
    assert edited == [1]

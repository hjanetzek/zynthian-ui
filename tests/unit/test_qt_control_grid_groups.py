"""The grid's page groups (zynqt.screens.control_grid.page_groups): a processor's voices by the
pages' titles, for themes colouring them apart (Theme.controlGridGroupColors, enterprise)."""

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtCore")
control_grid = pytest.importorskip("zynqt.screens.control_grid")


def pages(*specs):
    return [SimpleNamespace(title=t, section_index=s, color_index=c) for t, s, c in specs]


def test_group_key():
    key = control_grid._group_key
    assert key("Bass Drum Osc") == "BASS"
    assert key("Tom 2 Mix") == "TOM 2"
    assert key("Osc 1 Wave") == "OSC 1"
    assert key("level") == "LEVEL"
    assert key("") == ""


def test_voices_grouped_other_sections_not():
    p = pages(("MIDI Controllers", 0, 0), ("Bass Drum Mix 1", 0, 0), ("Bass Drum Osc", 0, 0),
              ("Tom 1 Mix", 0, 0), ("Tom 1 Osc", 0, 0), ("Tom 2 Mix", 0, 0),
              ("level", 1, 1), ("toggles", 1, 1), ("signal", 1, 1))
    assert control_grid.page_groups(p) == [0, 1, 1, 2, 2, 3, 0, 0, 0]


def test_chain_controllers_and_flat_sections_stay_group_0():
    p = pages(("Chain", 0, -1), ("Chain 2", 0, -1), ("Cutoff", 1, 0), ("Env", 1, 0), ("Lfo", 1, 0))
    assert control_grid.page_groups(p) == [0, 0, 0, 0, 0]
    assert control_grid.page_groups([]) == []

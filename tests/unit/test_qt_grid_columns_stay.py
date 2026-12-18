"""A grid screen's own columns (gridColumns, the theme starts from them) stay what the screen says
when the theme reports what it shows (setGridLayout): they were overwritten, so after a theme
switch (the QML loaded again) the theme read the reduced count back and reduced it again (screen
scaling: 4 -> 3 columns in every theme until a restart). Up / down still move by the columns shown"""

import pytest

pytest.importorskip("PySide6.QtCore")
pytest.importorskip("zynqt.ui")

from tests.unit.test_qt_gui_thread import app  # noqa: E402,F401
from tests.unit.test_qt_screen_signals import screen_ui  # noqa: E402
from zynqt.screens.base import SelectorScreen, entry  # noqa: E402


class Grid(SelectorScreen):
    name = "test_grid"
    kind = "grid"
    columns = 4


def test_the_screens_columns_stay_and_navigation_uses_the_shown_ones(app):
    ui = screen_ui()
    ui.chain_manager = None
    g = Grid(ui)
    g.fill = lambda: None
    g.set_entries([entry(f"E{i}") for i in range(16)], 0)
    g.setGridLayout(3, g.grid_placeholders)      # a theme shows 3 (scaled up)
    assert g.gridColumns == 4 and g.columns == 4  # the next theme starts from 4 again
    assert g.grid_columns == 3
    g.navigate("down")                           # down: by the columns shown
    assert g.index == 3
    g.setGridLayout(4, g.grid_placeholders)       # another theme: 4
    assert g.gridColumns == 4 and g.grid_columns == 4

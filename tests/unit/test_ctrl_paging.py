"""Controller paging (zyngui/zynthian_ctrl_paging.py): a control surface that pages 8 controllers
(two screens of 4, as the DrivenByMoss Maschine drivers: dbm_zynthian/device.py) and what the
screens highlight:

- the size: the admin option (ZYNTHIAN_UI_CTRL_PAGE_SIZE, saved), a driver's announcement wins;
- the window: the screens of the current one, aligned on multiples of size / 4;
- a widget's touch moves the window (show_zctrl);
- Tk's page list marks the window's rows; Qt's ChainControl gives windowRows; both give the plugin widgets ctrl_page_window / ctrl_page_show (uniwidgets
  API 0.10).
"""

from types import SimpleNamespace

import pytest

from zyngui import zynthian_ctrl_paging as cp
from zyngui import zynthian_gui_config

pytestmark = pytest.mark.unit


class Proc:
    def __init__(self, n_screens=5, current=0):
        self.screens = {f"S{i}": [SimpleNamespace(symbol=f"s{i}{j}") for j in range(4)] for i in range(n_screens)}
        self.current = current

    def get_ctrl_screens(self):
        return self.screens

    def get_current_screen_index(self):
        return self.current

    def set_current_screen_index(self, i):
        self.current = i

    def z(self, i, j):
        return list(self.screens.values())[i][j]


@pytest.fixture
def size(monkeypatch):
    """Set the admin option's size; no announcements left over"""
    monkeypatch.setattr(cp, "_announced", {})

    def set_size(n):
        monkeypatch.setattr(zynthian_gui_config, "ctrl_page_size", n, raising=False)
    set_size(4)
    return set_size


def test_size_from_the_option(size):
    assert cp.page_size() == 4
    size(8)
    assert cp.page_size() == 8
    size(6)                             # not a size: 4
    assert cp.page_size() == 4
    size("junk")
    assert cp.page_size() == 4


def test_a_driver_announcement_wins(size):
    gen = cp.generation()
    cp.announce("jam", 8)
    assert cp.page_size() == 8 and cp.generation() > gen
    cp.announce("jam", 8)               # the same again: no change
    gen = cp.generation()
    cp.announce("jam", 8)
    assert cp.generation() == gen
    cp.withdraw("jam")
    assert cp.page_size() == 4 and cp.generation() > gen
    cp.withdraw("jam")                  # twice: nothing


@pytest.mark.parametrize("index, count, size, window", [
    (0, 5, 4, [0]), (3, 5, 4, [3]),
    (0, 5, 8, [0, 1]), (1, 5, 8, [0, 1]), (2, 5, 8, [2, 3]), (3, 5, 8, [2, 3]),
    (4, 5, 8, [4]),                     # the last one alone
    (5, 5, 8, []), (-1, 5, 8, []), (None, 5, 8, []), (0, 0, 8, []),
])
def test_window_screens(index, count, size, window):
    assert cp.window_screens(index, count, size) == window


def test_processor_window_and_zctrls(size):
    size(8)
    p = Proc(5, current=3)
    assert cp.processor_window(p) == [2, 3]
    assert [z.symbol for z in cp.window_zctrls(p)] == [f"s{i}{j}" for i in (2, 3) for j in range(4)]
    s, zs = cp.window(p)
    assert s == 8 and len(zs) == 8
    assert cp.window(None) == (8, [])


def test_show_zctrl_moves_the_window_only_when_outside(size):
    p = Proc(5, current=0)
    assert not cp.show_zctrl(p, p.z(3, 1))          # paging 4: nothing
    size(8)
    assert not cp.show_zctrl(p, p.z(1, 2))          # in the window 0-1
    assert p.current == 0
    assert cp.show_zctrl(p, p.z(3, 1))              # screen 3: window 2-3
    assert p.current == 3 and cp.processor_window(p) == [2, 3]
    assert not cp.show_zctrl(p, SimpleNamespace())  # not the processor's


def test_admin_saves_the_option(size, tmp_path, monkeypatch):
    admin_settings = pytest.importorskip("zyngui.zynthian_admin_settings")
    from zynconf import zynthian_config
    path = tmp_path / "zynthian_envars.sh"
    path.write_text('#!/bin/bash\nexport ZYNTHIAN_UI_COLOR_BG="#000000"\n')
    monkeypatch.setattr(zynthian_config, "config_dir", str(tmp_path))
    monkeypatch.setattr(zynthian_config, "config_fpath", str(path))
    monkeypatch.setenv("ZYNTHIAN_UI_CTRL_PAGE_SIZE", "4")
    gen = cp.generation()
    assert admin_settings.set_ctrl_page_size(8) == 8
    assert 'export ZYNTHIAN_UI_CTRL_PAGE_SIZE="8"' in path.read_text().splitlines()
    assert zynthian_gui_config.ctrl_page_size == 8 and cp.page_size() == 8 and cp.generation() > gen
    assert admin_settings.set_ctrl_page_size(4) == 4
    assert 'export ZYNTHIAN_UI_CTRL_PAGE_SIZE="4"' in path.read_text().splitlines()
    assert [v for _, v in admin_settings.CTRL_PAGING_OPTIONS] == [4, 8]


# Tk: the page list marks the window's rows (bare instance, a recording listbox)

class Listbox:
    def __init__(self):
        self.bg = {}

    def itemconfig(self, i, opts):
        self.bg[i] = opts["bg"]


def tk_screen(proc):
    from zyngui.zynthian_gui_control import zynthian_gui_control
    screen = zynthian_gui_control.__new__(zynthian_gui_control)
    screen.zyngui = SimpleNamespace(get_current_processor=lambda: proc)
    screen.listbox = Listbox()
    screen.lb_bg = "#3a424d"
    screen._ctrl_window_key = None
    other = Proc(2)
    screen.list_data = ([(None, None, "> CHAIN", None), ("CHAIN_0", -1, "Chain", proc, 0, [])]
                        + [(None, None, "> Synth", proc)]
                        + [(f"g{j}", 3, f"S{j}", proc, j) for j in range(len(proc.screens))]
                        + [(None, None, "> Other", other), ("g", 9, "O0", other, 0)])
    return screen


def test_tk_page_list_marks_the_window(size):
    from zyngui.zynthian_gui_control import ctrl_window_color
    p = Proc(5, current=0)
    screen = tk_screen(p)
    screen.mark_ctrl_window()
    assert set(screen.listbox.bg.values()) == {"#3a424d"}       # paging 4: no marks
    size(8)
    screen.mark_ctrl_window()
    marked = sorted(i for i, bg in screen.listbox.bg.items() if bg == ctrl_window_color())
    assert marked == [3, 4]                     # S0, S1 (not the chain page, not the other processor)
    assert 0 not in screen.listbox.bg and 2 not in screen.listbox.bg      # separators untouched
    p.current = 3                               # the surface paged
    screen.mark_ctrl_window()
    assert sorted(i for i, bg in screen.listbox.bg.items() if bg == ctrl_window_color()) == [5, 6]
    s, zs = screen.ctrl_page_window(None)
    assert s == 8 and zs == cp.window_zctrls(p)
    assert screen.ctrl_page_show(p, p.z(0, 0)) and p.current == 0
    assert not screen.ctrl_page_show(None, p.z(0, 0))


def test_window_color_is_between_selection_and_background(monkeypatch):
    from zyngui.zynthian_gui_control import ctrl_window_color
    monkeypatch.setattr(zynthian_gui_config, "color_ctrl_bg_on", "#ff0000")
    monkeypatch.setattr(zynthian_gui_config, "color_panel_bg", "#000000")
    assert ctrl_window_color() == "#550000"


# Qt: ChainControl's windowRows (the fixture of the shared selection's tests)

@pytest.fixture
def qt_screen(size, monkeypatch):
    QtCore = pytest.importorskip("PySide6.QtCore")
    pytest.importorskip("zynqt.ui")
    from tests.unit import test_qt_control_grid_selection as sel
    from zyngui import zynthian_control_grid_data as gd
    from zynqt.screens import control
    QtCore.QCoreApplication.instance() or QtCore.QCoreApplication([])
    monkeypatch.setenv(control.LAYOUT_VAR, "v5")
    chain = sel.Chain()
    cc = control.ChainControl(sel.UI(chain))
    yield cc, chain
    gd.shared_selection.clear_owner(cc)
    cc._timer.stop()


def test_qt_window_rows(size, qt_screen):
    cc, chain = qt_screen
    helm = chain.procs[0]
    cc.build()
    cc.setPage(cc._page_rows[1])                # Helm's first screen (S0)
    cc._update_ctrl_window()
    assert cc.windowRows == []
    size(8)
    cc._update_ctrl_window()
    rows = cc.windowRows
    assert [cc.pages.entries[r]["data"][2] for r in rows] == [0, 1]
    assert all(cc.pages.entries[r]["data"][1] is helm for r in rows)
    assert [cc.pages.entries[r]["title"] for r in rows] == ["S0", "S1"]
    helm.set_current_screen_index(5)            # the surface paged: S4, S5
    cc._update_ctrl_window()
    assert [cc.pages.entries[r]["data"][2] for r in cc.windowRows] == [4, 5]
    s, zs = cc.ctrl_page_window(None)
    assert s == 8 and [z.symbol for z in zs] == [f"s{i}{j}" for i in (4, 5) for j in range(4)]
    assert cc.ctrl_page_show(helm, helm.screens["S9"][0]) and helm.get_current_screen_index() == 9


@pytest.mark.parametrize("params, result", [
    (None, (1, None)), (["next"], (1, None)), (["prev"], (-1, None)), (["+2"], (2, None)),
    (["-1"], (-1, None)), (["3"], (0, 3)), (["junk"], (0, None)), ([2], (0, 2)),
])
def test_cuia_params(params, result):
    assert cp.cuia_params(params) == result


def test_move_window_pages_like_page_buttons(size):
    p = Proc(5, current=1)
    assert cp.move_window(p, 1) and p.current == 2          # paging 4: a screen
    size(8)
    assert cp.move_window(p, 1) and p.current == 4          # window 1 -> 2 (screen 4, the last)
    assert not cp.move_window(p, 1) and p.current == 4      # clamped
    assert cp.move_window(p, -1) and p.current == 2
    assert cp.move_window(p, index=0) and p.current == 0
    assert not cp.move_window(p, -1)
    assert not cp.move_window(Proc(0), 1)


def test_tk_cuia_ctrl_page(size):
    from zyngui.zynthian_gui import zynthian_gui
    size(8)
    p = Proc(5, current=0)
    gui = zynthian_gui.__new__(zynthian_gui)
    gui.chain_manager = SimpleNamespace(active_chain=SimpleNamespace(current_processor=p))
    gui.cuia_ctrl_page(["next"])
    assert p.current == 2
    gui.cuia_ctrl_page(["0"])
    assert p.current == 0

"""Chain control's Grid layout (zynqt.screens.control_grid_pages, docs/qt-grid-layout.md): the
Electra-like pages follow chain control's page, the four controller slots (encoders, MIDI learn,
options) hold the active row's window, arrows walk the rows, touch selects rows, ZYNPOT 4/5 turn
the row's last columns; the other layouts are unchanged."""

from types import SimpleNamespace

import pytest

QtCore = pytest.importorskip("PySide6.QtCore")
pytest.importorskip("zynqt.ui")

from zyngine.zynthian_controller import zynthian_controller as Controller  # noqa: E402
from zyngui import zynthian_control_grid_data as gd  # noqa: E402
from zynqt.gui_thread import GuiCaller  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtCore.QCoreApplication.instance() or QtCore.QCoreApplication([])


def ctrl(symbol, **o):
    c = Controller(None, symbol, o or {"value_min": 0, "value_max": 127, "value": 64})
    c.is_dirty = False
    return c


class Proc:
    type = "MIDI Synth"
    id = 1

    def __init__(self, name, screens, chain, eng_code="XX"):
        self.engine = SimpleNamespace(name=name, custom_gui_fpath=None, refresh_custom_gui=lambda: None)
        self.eng_code = eng_code
        self.screens = dict(screens)
        self.screen = 0
        self.chain = chain
        self.controllers_dict = {z.symbol: z for zs in self.screens.values() for z in zs}
        for z in self.controllers_dict.values():
            z.processor = self

    def get_ctrl_screens(self):
        return self.screens

    def get_ctrl_screen(self, title):
        return self.screens[title]

    def get_current_screen_index(self):
        return self.screen

    def set_current_screen_index(self, i):
        self.screen = i

    def get_name(self):
        return self.engine.name


class Chain:
    title = ""
    audio_thru = False
    zynmixer_proc = None
    zctrl_pages = None

    def __init__(self, chain_id, name, n_screens):
        self.chain_id = chain_id
        self.name = name
        self.midi_chan = chain_id
        # screens of 4 named "Osc 1".."Osc n": one section, filling rows of 6
        self.procs = [Proc(name, [(f"Osc {i}", [ctrl(f"c{chain_id}_{i}_{j}") for j in range(4)])
                                  for i in range(n_screens)], self),
                      Proc("Mixer", [("level", [ctrl(f"m{chain_id}_gain"), ctrl(f"m{chain_id}_level")])], self, "MI")]
        self.procs[1].id = 2
        self.current_processor = self.procs[0]

    def get_processors(self):
        return self.procs

    def set_current_processor(self, p):
        self.current_processor = p

    def get_title(self):
        return self.name

    def get_name(self):
        return self.name

    def is_midi(self):
        return True

    def is_audio(self):
        return False


class Bridge(QtCore.QObject):
    processorControllersChanged = QtCore.Signal()
    chainsChanged = QtCore.Signal()
    activeChainChanged = QtCore.Signal()
    midiCc = QtCore.Signal(int, int, int, int)
    midiNoteOn = QtCore.Signal(int, int, int, int)


class ChainManager:
    def __init__(self, chains):
        self.chains = {c.chain_id: c for c in chains}
        self.active = chains[0]

    def get_active_chain(self):
        return self.active

    def set_active_chain_by_id(self, chain_id):
        self.active = self.chains[chain_id]


class UI(QtCore.QObject):
    def __init__(self, cm):
        super().__init__()
        self._gui = GuiCaller(self)
        self.bridge = Bridge(self)
        self.chain_manager = cm
        self.current_processor = None
        self.state_manager = SimpleNamespace(get_midi_learn_zctrl=lambda: None)
        self.zynpots = 0
        self.bank_preset = 0

    def set_current_processor(self, p):
        self.current_processor = p
        if p is not None:
            p.chain.set_current_processor(p)

    def setup_zynpots(self, screen=None):
        self.zynpots += 1

    def zynpot_push_rotate(self, i):
        return False

    def cuia_bank_preset(self):
        self.bank_preset += 1


@pytest.fixture
def screen(app, monkeypatch):
    from zynqt.screens import control
    monkeypatch.setenv(control.LAYOUT_VAR, "grid")
    from zyngui import zynthian_gui_config
    monkeypatch.setattr(zynthian_gui_config, "kit_version", "V5")   # a V5 kit: windows of 4 columns
    a, b = Chain(1, "Lead", 5), Chain(2, "Pad", 1)
    cm = ChainManager([a, b])
    ui = UI(cm)
    cc = control.ChainControl(ui)
    cc.build()
    yield cc, a, b, cm
    gd.shared_selection.clear_owner(cc)
    cc._timer.stop()


def syms(cc):
    return [c.zctrl.symbol if c.zctrl else None for c in cc.controllers]


def test_layout_and_header(screen):
    cc, a, b, cm = screen
    assert cc.controlLayout == "grid" and cc.gridPagesLayout and cc.gridShown
    em = cc.grid_pages
    assert [g["name"] for g in em.groups] == ["Lead", "Pad"] and em.groups[0]["current"]
    assert [(s["name"], s["kind"]) for s in em.slots] == [("Lead", "proc"), ("Mixer", "mixer")]
    # zynthian's screens a row each, 4 a page: 5 screens on pages of 4 and 1 rows
    assert em.columns == 4 and em.rows == 4 and em.pageRows == 4
    assert len(em.pages) == 2
    # the four controllers: the active row's first window
    assert syms(cc) == ["c1_0_0", "c1_0_1", "c1_0_2", "c1_0_3"]


def test_encoders_turn_the_row(screen):
    cc, a, b, cm = screen
    z = a.procs[0].screens["Osc 0"][2]
    v = z.value
    cc.zynpot(2, 3)
    assert z.value > v and cc.grid_pages.model.selected == 2
    # (a row of 4: ZYNPOT 4 and 5 have no column; nothing else turns)
    others = [(x, x.value) for zs in a.procs[0].screens.values() for x in zs if x is not z]
    cc.zynpot(5, 1)
    assert all(x.value == v0 for x, v0 in others)


def test_arrows_walk_rows_pages_and_slots(screen):
    cc, a, b, cm = screen
    cc.navigate("down")                     # row 1: Osc 1 (a row of 4: one window)
    m = cc.grid_pages.model
    assert (m.page, m.row, m.window) == (0, 1, 0)
    assert syms(cc) == [f"c1_1_{j}" for j in range(4)]
    # chain control's page follows: the row's screen
    assert cc.pages.entries[cc.page]["title"] == "Osc 1"
    cc.navigate("down")
    cc.navigate("down")
    assert (m.page, m.row) == (0, 3) and cc.pages.entries[cc.page]["title"] == "Osc 3"
    cc.navigate("down")                     # Osc 4: the next 4 x 4 page
    assert (m.page, m.row) == (1, 0) and syms(cc) == [f"c1_4_{j}" for j in range(4)]
    cc.navigate("down")
    assert m.slot == 1 and syms(cc) == ["m1_gain", "m1_level", None, None]
    assert cc.ui.current_processor is a.procs[1]
    cc.navigate("up")
    assert (m.slot, m.page, m.row) == (0, 1, 0)


def test_page_list_moves_the_model(screen):
    cc, a, b, cm = screen
    m = cc.grid_pages.model
    rows = [r for r, e in enumerate(cc.pages.entries) if not e["separator"]]
    cc.setPage(rows[3])                     # Osc 3: row 3 of page 0
    assert (m.page, m.row, m.window) == (0, 3, 0) and syms(cc)[0] == "c1_3_0"
    cc.setPage(rows[4])                     # Osc 4: row 0 of page 1
    assert (m.page, m.row) == (1, 0) and syms(cc)[0] == "c1_4_0"


def test_touch_selects_the_row_and_presses(screen):
    cc, a, b, cm = screen
    proxies = cc.grid_pages.cells
    m = cc.grid_pages.model
    proxies[3 * 4 + 1].tappedAt(0.0)        # row 3, column 1
    assert m.row == 3 and syms(cc)[1] == "c1_3_1"
    assert proxies[3 * 4 + 1].current and proxies[3 * 4 + 1].selected
    z = proxies[0].zctrl
    v = z.value
    proxies[0].nudgeAt(2, 0.0)              # a drag on another row: the active row stays
    assert z.value > v and m.row == 3


def test_group_and_slot_taps(screen):
    cc, a, b, cm = screen
    em = cc.grid_pages
    em.tapSlot(1)
    assert em.model.slot == 1 and cc.ui.current_processor is a.procs[1]
    em.tapGroup(1)
    assert cm.active is b
    cc._active_chain_changed()              # (the bridge's signal in the UI)
    assert em.groups[1]["current"] and em.slots[0]["name"] == "Pad"


def test_poll_by_value(screen):
    cc, a, b, cm = screen
    em = cc.grid_pages
    em.poll()
    z = a.procs[0].screens["Osc 0"][0]
    seen = []
    proxy = em.cells[0]
    proxy.cellChanged.connect(lambda: seen.append(1))
    z.set_value(10)
    z.is_dirty = False                      # the controller slot consumed it
    em.poll()
    assert seen


def test_switch_layouts_back(screen):
    cc, a, b, cm = screen
    cc.navigate("down")
    cc.navigate("down")
    cc.set_layout_setting("v5")
    assert cc.controlLayout == "v5" and not cc.gridPagesLayout and not cc.gridShown
    # the four controllers are the page's again
    assert syms(cc) == [z.symbol for z in a.procs[0].screens["Osc 2"]]
    cc.set_layout_setting("grid4x2")            # gone: the default (the theme's v5)
    assert cc.layout_setting == "" and cc.controlLayout == "v5"
    cc.set_layout_setting("grid")
    assert cc.gridPagesLayout and cc.grid_pages.columns == 4 and cc.grid_pages.rows == 4


def test_whole_row_without_a_kit(app, monkeypatch):
    """Without a V4 / V5 kit (touch, desktop) the active row is one window of all its columns: the
    whole row is lit, no window stepping; columns beyond chain control's four slots still take a
    tap and a long press"""
    from zyngui import zynthian_gui_config
    from zynqt.screens import control, control_grid_pages
    monkeypatch.setattr(zynthian_gui_config, "kit_version", "CUSTOM")
    assert control_grid_pages.encoders() is None
    monkeypatch.setattr(zynthian_gui_config, "kit_version", "V5")
    assert control_grid_pages.encoders() == 4
    monkeypatch.setattr(zynthian_gui_config, "kit_version", "CUSTOM")
    monkeypatch.setenv(control.LAYOUT_VAR, "grid")
    cm = ChainManager([Chain(1, "Lead", 5), Chain(2, "Pad", 1)])
    cc = control.ChainControl(UI(cm))
    cc.build()
    m = cc.grid_pages.model
    assert m.windows == 1 and m.window_columns() == list(range(m.columns))
    assert cc.grid_pages.windowCount == m.columns
    cc.navigate("down")
    assert (m.row, m.window) == (1, 0)         # the next row, no second window
    shown = []
    monkeypatch.setattr(cc, "show_modulation", lambda z: shown.append(z))
    # column 5: no chain control slot (there are four), still no error
    p = cc.grid_pages._cells[m.row * m.columns + 5]
    p.optionsAt(0.0)
    p.tappedAt(0.0)
    p._learn(5, 5)



def test_shared_grid_row(screen, app):
    """The Grid layout's active row is shared (shared_selection.grid_row, a driver's host pages
    in Grid mode): every change reported with the layout; a driver's request_grid_row (any
    thread) moves it in the GUI thread, with the row's screen; another layout reports none"""
    import time
    cc, a, b, cm = screen
    sel = gd.shared_selection
    m = cc.grid_pages.model
    assert sel.grid_row(1) == gd.GridRow(1, 0, 0, 0, "grid44")
    cc.navigate("down")                     # row 1 (a screen a row)
    assert sel.grid_row(1)[1:] == (0, 0, 1, "grid44")
    sel.request_grid_row(1, 0, 0, 3)
    end = time.monotonic() + 3
    while m.row != 3 and time.monotonic() < end:
        app.processEvents(QtCore.QEventLoop.AllEvents, 20)
    assert m.row == 3 and sel.grid_row(1)[1:] == (0, 0, 3, "grid44")
    assert cc.pages.entries[cc.page]["title"] == "Osc 3"     # row 3: Osc 3
    sel.request_grid_row(1, 0, 0, 5)                          # no such row: nothing
    sel.request_grid_row(2, 0, 0, 1)                          # another chain: dropped
    for _ in range(5):
        app.processEvents(QtCore.QEventLoop.AllEvents, 20)
    assert m.row == 3
    cc.set_layout_setting("v5")
    assert sel.grid_row(1) == gd.GridRow(1, -1, -1, -1, "")
    sel.request_grid_row(1, 0, 0, 1)                          # no Grid layout: dropped
    for _ in range(5):
        app.processEvents(QtCore.QEventLoop.AllEvents, 20)
    assert sel.grid_row(1) == gd.GridRow(1, -1, -1, -1, "")


def test_paging_8_lights_two_rows_and_the_window_moves_the_rows(screen, monkeypatch):
    """Controller paging 8 (zynthian_ctrl_paging): the active set is the window's two rows
    (activeRows, the cells' selected); a page move elsewhere (CTRL_PAGE, a surface's page buttons:
    move_window) moves chain control's screen and with it the rows and the 4 x 4 page"""
    from zyngui import zynthian_ctrl_paging as paging
    from zyngui import zynthian_gui_config
    cc, a, b, cm = screen
    em = cc.grid_pages
    assert em.activeRows == [0]
    monkeypatch.setattr(paging, "_announced", {})
    monkeypatch.setattr(zynthian_gui_config, "ctrl_page_size", 8, raising=False)
    cc._shown = True
    em.poll()                               # (a paging change is seen at the next poll)
    assert em.activeRows == [0, 1]
    assert [p.selected for p in em.cells[:16:4]] == [True, True, False, False]
    proc = a.procs[0]
    assert paging.move_window(proc, 1) and proc.screen == 2
    cc._refresh()
    m = em.model
    assert (m.page, m.row) == (0, 2) and em.activeRows == [2, 3]
    assert cc.pages.entries[cc.page]["title"] == "Osc 2"
    assert paging.move_window(proc, 1) and proc.screen == 4
    cc._refresh()
    assert (m.page, m.row) == (1, 0) and em.activeRows == [0]

"""zyngui.zynthian_grid_model: chains as groups, processors as slots, row-packed pages, the
active row and its encoders, state following zynthian, the input API and polling by value
(electra-one docs/zynthian-page-model.md §2, §10; docs/qt-grid-layout.md)."""

from types import SimpleNamespace

import pytest

from zyngine.zynthian_controller import zynthian_controller as Controller
from zyngui import zynthian_grid_model as em


def ctrl(symbol, **options):
    c = Controller(None, symbol, options or {"value_min": 0, "value_max": 127, "value": 64})
    c.is_dirty = False
    return c


class Proc:
    type = "MIDI Synth"

    def __init__(self, name, screens, eng_code="XX"):
        self.engine = SimpleNamespace(name=name)
        self.eng_code = eng_code
        self.screens = dict(screens)
        self.screen = 0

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
    def __init__(self, chain_id, name, procs, zctrl_pages=None):
        self.chain_id = chain_id
        self.name = name
        self.procs = procs
        self.midi_chan = chain_id - 1 if chain_id else None
        self.zctrl_pages = zctrl_pages

    def get_processors(self):
        return self.procs

    def get_name(self):
        return self.name


def synth():
    """A synth: Osc 1 (4), Osc 2 (4) one section; an envelope screen; Filter (3), with
    LV2-like groups"""
    def grouped(symbol, gsym, gname, **o):
        z = ctrl(symbol, **(o or {"value_min": 0.0, "value_max": 1.0, "value": 0.5}))
        z.group_symbol, z.group_name = gsym, gname
        return z
    screens = [
        ("Osc 1", [grouped(f"o1_{n}", "osc1", "Osc 1") for n in ("wave", "tune", "fine", "level")]),
        ("Osc 2", [grouped(f"o2_{n}", "osc2", "Osc 2") for n in ("wave", "tune", "fine", "level")]),
        ("Amp Env", [grouped(n, "env", "Amp Env") for n in ("attack", "decay", "sustain", "release")]),
        ("Filter", [grouped(n, "flt", "Filter") for n in ("cutoff", "reso", "drive")]),
    ]
    for z in screens[2][1]:
        z.name = z.short_name = z.symbol.title()
    return Proc("Synth", screens)


def mixer():
    return Proc("Mixer", [("level", [ctrl("gain"), ctrl("level"), ctrl("balance", value_min=-1.0, value_max=1.0,
                                                                         value=0.0)]),
                          ("toggles", [ctrl(s, labels=["off", "on"], value=0) for s in ("mute", "solo")])],
                eng_code="MI")


class ChainManager:
    def __init__(self, chains):
        self.chains = {c.chain_id: c for c in chains}
        self.active = chains[0]

    def get_active_chain(self):
        return self.active

    def set_active_chain_by_id(self, chain_id):
        self.active = self.chains[chain_id]


@pytest.fixture
def setup():
    a = Chain(1, "Lead", [synth(), mixer()])
    b = Chain(2, "Pad", [Proc("Empty", [])])
    cm = ChainManager([a, b])
    return cm, a, b


def model_of(cm, **kw):
    m = em.GridModel(cm, **kw)
    m.build()
    return m


def symbols(cells):
    return [[z.symbol for z in c.zctrls] for c in cells]


def test_groups_slots_pages(setup):
    cm, a, b = setup
    m = model_of(cm)
    assert [g.name for g in m.groups] == ["Lead", "Pad"] and m.group == 0
    assert [g.midi_chan for g in m.groups] == [0, 1]
    assert [(s.kind, s.name) for s in m.slots] == [("proc", "Synth"), ("mixer", "Mixer")]
    pages = m.pages_of(0)
    assert len(pages) == 1 and pages[0].rows == 4
    cells = pages[0].cells
    # Osc 1 + Osc 2 (one section) fill row 0 (6) and 2 of row 1; the envelope a row; Filter a row
    assert [(c.row, c.column, c.span) for c in cells][:8] == [(0, i, 1) for i in range(6)] + [(1, 0, 1), (1, 1, 1)]
    env = next(c for c in cells if c.kind == em.KIND_ENVELOPE)
    assert (env.row, env.column, env.span, env.envelope) == (2, 0, 4, "adsr")
    assert [z.symbol for z in env.zctrls] == ["attack", "decay", "sustain", "release"]
    assert env.screens == [2, 2, 2, 2]
    assert [c.zctrl.symbol for c in cells if c.row == 3] == ["cutoff", "reso", "drive"]
    # the mixer: level (3) and toggles (2) are sections of their own; the short toggles share
    # level's row (electra-one's short-section rule)
    mix = m.pages_of(1)[0]
    assert mix.rows == 1 and [(c.column, c.kind) for c in mix.cells][3:] == [(3, "toggle"), (4, "toggle")]


def test_slot_without_controllers_has_an_empty_page(setup):
    cm, a, b = setup
    cm.active = b
    m = model_of(cm)
    assert m.group == 1 and len(m.pages) == 1 and m.pages[0].empty


def test_chain_controllers_slot_first(setup):
    cm, a, b = setup
    osc = a.procs[0].screens["Osc 1"]
    zpages = SimpleNamespace(pages=[SimpleNamespace(name="Macros")],
                             zctrls=lambda i: [osc[0], None, osc[2]], zctrls_flat=None)
    a.zctrl_pages = zpages
    m = model_of(cm)
    assert m.slots[0].kind == em.SLOT_CHAIN
    assert symbols(m.pages_of(0)[0].cells) == [["o1_wave"], ["o1_fine"]]
    assert m.follow(chain_page=0) or m.slot == 0


@pytest.mark.parametrize("pack", [True, False])
def test_chain_own_controllers_in_the_chain_colour(setup, pack):
    """The chain controller pages and the mixer strip: colour index -1 (the chain's colour), the
    processors' sections keep theirs"""
    cm, a, b = setup
    osc = a.procs[0].screens["Osc 1"]
    a.zctrl_pages = SimpleNamespace(pages=[SimpleNamespace(name="Macros")],
                                    zctrls=lambda i: [osc[0], None, osc[2]], zctrls_flat=None)
    m = model_of(cm, pack=pack)
    kinds = [s.kind for s in m.slots]
    assert kinds == [em.SLOT_CHAIN, em.SLOT_PROC, em.SLOT_MIXER]
    for i, kind in enumerate(kinds):
        indexes = {c.color_index for p in m.pages_of(i) for c in p.cells}
        if kind in em.CHAIN_SLOTS:
            assert indexes == {em.CHAIN_COLOR_INDEX}
        else:
            assert indexes and all(x >= 0 for x in indexes)


@pytest.mark.parametrize("columns,rows", [(6, 6), (4, 2), (8, 3)])
def test_grid_size_is_a_parameter(setup, columns, rows):
    cm, a, b = setup
    m = model_of(cm, columns=columns, rows=rows)
    for page in m.pages_of(0):
        assert page.rows <= rows
        assert all(c.column + c.span <= columns for c in page.cells)
    placed = [z.symbol for p in m.pages_of(0) for c in p.cells for z in c.zctrls]
    assert len(placed) == 15


def test_mini_splits_pages(setup):
    cm, a, b = setup
    m = model_of(cm, columns=4, rows=2)
    # Osc (8: 2 rows) / the envelope (one row of 4) and Filter (a row)
    pages = m.pages_of(0)
    assert [p.rows for p in pages] == [2, 2]
    assert pages[1].cells[0].kind == em.KIND_ENVELOPE and pages[1].cells[0].span == 4


def test_follow_zynthian_screen(setup):
    cm, a, b = setup
    m = model_of(cm)
    syn = a.procs[0]
    assert not m.follow(syn, 1)             # Osc 2 starts in row 0 (column 4): shown already
    assert (m.slot, m.page, m.row, m.window) == (0, 0, 0, 0)
    assert m.follow(syn, 3)                 # Filter: row 3
    assert m.row == 3 and m.selected == 3 * 6
    assert not m.follow(syn, 3)
    assert m.follow(a.procs[1], 1)          # the mixer's toggles
    assert (m.slot, m.row) == (1, 0)          # (sharing level's row)


def test_follow_keeps_a_row_holding_the_screen(setup):
    cm, a, b = setup
    m = model_of(cm)
    syn = a.procs[0]
    m.row_select(1)                         # row 1 starts with Osc 2's controllers
    assert syn.screen == 1                  # no hook: the model set the processor's screen
    assert not m.follow(syn, 1) and m.row == 1


def test_selection_goes_through_the_owner(setup):
    cm, a, b = setup
    m = model_of(cm)
    calls = []
    m.on_screen = lambda slot, screen: calls.append((slot.name, screen))
    m.on_group = lambda chain_id: calls.append(("group", chain_id))
    m.row_select(2)
    m.page_select(0)
    m.slot_select(1)
    m.group_select(1)
    assert calls == [("Synth", 2), ("Synth", 0), ("Mixer", 0), ("group", 2)]
    assert m.group == 0                     # the owner builds and follows


def test_group_select_without_owner(setup):
    cm, a, b = setup
    m = model_of(cm)
    assert m.group_select(1) and cm.active is b and m.group == 1
    assert m.slots[0].name == "Empty"


def test_encoders_drive_the_active_row(setup):
    cm, a, b = setup
    m = model_of(cm)
    m.follow(a.procs[0], 0)
    assert [z.symbol for z in m.encoder_zctrls()] == ["o1_wave", "o1_tune", "o1_fine", "o1_level", "o2_wave", "o2_tune"]
    m.row_select(2)
    assert [z.symbol if z else None for z in m.encoder_zctrls()] == ["attack", "decay", "sustain", "release", None, None]
    z = m.encoder_turn(1, 5)
    assert z.symbol == "decay" and m.selected == 2 * 6 + 1


def test_four_encoders_window_the_row(setup):
    """zynthian's V5: 4 encoders on a row of 6: columns 0-3, then 4-5"""
    cm, a, b = setup
    m = model_of(cm, encoders=4)
    m.follow(a.procs[0], 0)
    assert m.windows == 2
    assert [z.symbol for z in m.encoder_zctrls()] == ["o1_wave", "o1_tune", "o1_fine", "o1_level"]
    m.row_step(1)
    assert (m.row, m.window) == (0, 1)
    assert [z.symbol if z else None for z in m.encoder_zctrls()] == ["o2_wave", "o2_tune", None, None]
    m.row_step(1)                           # row 1 has 2 cells: window 0 only
    assert (m.row, m.window) == (1, 0)
    m.row_step(1)
    assert (m.row, m.window) == (2, 0)
    # a screen starting in the second window: follow picks that window
    m.follow(a.procs[0], 1)
    assert (m.row, m.window) == (0, 1)
    # selecting a cell in column 5 shows its window
    m.select(5)
    assert m.window == 1 and m.selected == 5


def test_row_step_walks_pages_and_slots(setup):
    cm, a, b = setup
    m = model_of(cm)
    m.follow(a.procs[0], 0)
    stops = []
    for _ in range(10):
        if not m.row_step(1):
            break
        stops.append((m.slot, m.page, m.row))
    assert stops == [(0, 0, 1), (0, 0, 2), (0, 0, 3), (1, 0, 0)]   # (the mixer: one row)
    assert not m.row_step(1)                # the end doesn't wrap
    m.row_step(-1)
    assert (m.slot, m.row) == (0, 3)          # back to the synth's last row


def test_turn_set_press_reset(setup):
    cm, a, b = setup
    m = model_of(cm)
    m.follow(a.procs[1], 0)
    gain = m.zctrl_at(0)
    v = gain.value
    assert m.turn(0, 3) is gain and gain.value > v
    m.set(0, 0.0)
    assert gain.value == gain.value_min
    m.set(0, 1.0)
    assert gain.value == gain.value_max
    mute = m.zctrl_at(3)                    # (the toggles share level's row)
    assert m.press(3) is mute and mute.value == mute.value_max
    m.press(3)
    assert mute.value == mute.value_min
    m.select(0)
    m.selected_turn(-2)
    assert gain.value < gain.value_max
    m.selected_reset()
    assert gain.value == gain.value_default
    assert m.turn(5, 1) is None             # an empty place


def test_set_stepped_and_log(setup):
    cm, a, b = setup
    m = model_of(cm)
    m.follow(a.procs[1], 1)
    m.set(4, 0.9)                           # solo: a toggle (on level's row)
    assert m.zctrl_at(4).value == m.zctrl_at(4).value_max


def test_poll_compares_values_and_leaves_is_dirty(setup):
    cm, a, b = setup
    m = model_of(cm)
    m.follow(a.procs[0], 0)
    events = []
    m.add_listener(lambda e, d: events.append((e, d)))
    assert m.poll() == []                   # the first look takes the snapshot
    z = m.zctrl_at(2)
    z.set_value(0.9)
    z.is_dirty = True
    changed = m.poll()
    assert [c.zctrl for c in changed] == [z] and events[-1][0] == "values"
    assert z.is_dirty                       # someone else's flag
    assert m.poll() == []
    # an envelope stage changes: its cell
    m.row_select(2)
    m.poll()
    m.zctrl_at(2 * 6 + 3).set_value(0.1)
    assert [c.kind for c in m.poll()] == [em.KIND_ENVELOPE]


def test_structure_and_state_events(setup):
    cm, a, b = setup
    m = model_of(cm)
    m.follow(a.procs[0], 0)
    events = []
    m.add_listener(lambda e, d: events.append(e))
    m.row_select(1)
    m.slot_select(1)
    m.select(1)
    assert events == ["state", "structure", "state"]


def test_zctrl_control_groups_and_kinds():
    z = ctrl("cut", value_min=20.0, value_max=20000.0, value=1000.0)
    c = em.zctrl_control(z, "portamento time", 3)
    assert (c.kind, c.group_name, c.group_key, c.screen, c.zctrl) == ("float", "portamento time", "portamento time", 3, z)
    z.group_symbol, z.group_name = "flt", "Filter"
    assert em.zctrl_control(z, "Filter 1", 0).group_name == "Filter"
    lst = em.zctrl_control(ctrl("w", labels=["saw", "sqr", "tri"], value=0), "Osc", 0)
    assert lst.kind == "list" and [p[1] for p in lst.points] == ["saw", "sqr", "tri"]


def test_active_set_is_the_encoder_window(setup):
    """The Electra's dim / highlight: the cells the active row's encoders drive, the labels framing
    one of them"""
    cm, a, b = setup
    m = model_of(cm, encoders=4)
    m.follow(a.procs[0], 0)
    assert symbols(m.active_cells()) == [["o1_wave"], ["o1_tune"], ["o1_fine"], ["o1_level"]]
    m.row_step(1)                           # the second window: columns 4-5
    assert symbols(m.active_cells()) == [["o2_wave"], ["o2_tune"]]
    page = m.current_page
    active = m.labels_active()
    assert len(active) == len(page.labels)
    for (row, first, last, _text), on in zip(page.labels, active):
        assert on == (row == 0 and first <= 5 and last >= 4)
    m.row_select(2)
    assert all(c.row == 2 for c in m.active_cells())
    assert not m.cell_active(None)


def test_show_row_place_and_row_screen(setup):
    """A consumer's row (shared_selection.request_grid_row): show_row through the owner's hooks,
    place without them (a driver's own copy of the model), row_screen the zynthian screen of a row"""
    cm, a, b = setup
    m = model_of(cm)
    shown = []
    m.on_screen = lambda slot, screen: shown.append((slot.name, screen))
    assert m.place(0, 0, 1) and (m.slot, m.page, m.row) == (0, 0, 1) and shown == []
    assert not m.place(0, 0, 99) and not m.place(0, 9, 0) and not m.show_row(0, 0, 99)
    assert m.row_screen(0, 0, 1) is not None and m.row_screen(0, 9, 0) is None
    assert m.show_row(0, 0, 0) and shown == [(m.slots[0].name, m.row_screen(0, 0, 0))]

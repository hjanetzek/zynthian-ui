"""zyngui.zynthian_control_grid_data: chain control's pages, the cells' kinds and values, the value
math, the value watcher, the section colours and the shared selection."""

from types import SimpleNamespace

from zyngine.zynthian_controller import zynthian_controller as Controller
from zyngui import zynthian_control_grid_data as g


def ctrl(symbol, **options):
    c = Controller(None, symbol, options or {"value_min": 0, "value_max": 127, "value": 0})
    c.is_dirty = False
    return c


def pages(n, per=4):
    return [g.GridPage(i, f"P{i}", "S", 0, [ctrl(f"p{i}c{j}") for j in range(per)]) for i in range(n)]


def test_kinds():
    assert g.cell_kind(None) == g.KIND_EMPTY
    assert g.cell_kind(ctrl("f", value_min=0.0, value_max=1.0, value=0.5)) == g.KIND_FLOAT
    assert g.cell_kind(ctrl("i", value_min=0, value_max=127, value=3)) == g.KIND_INTEGER
    assert g.cell_kind(ctrl("t", labels=["off", "on"])) == g.KIND_TOGGLE
    assert g.cell_kind(ctrl("l", labels=["a", "b", "c"])) == g.KIND_LIST
    assert g.cell_kind(ctrl("x", labels=["go"])) == g.KIND_TRIGGER


def test_origin_and_list_index():
    assert g.cell_origin(ctrl("pan", value_min=-64, value_max=63, value=0)) > 0.4
    assert g.cell_origin(ctrl("vol", value_min=0, value_max=127, value=0)) == 0
    lst = ctrl("l", labels=["a", "b", "c"], value=1)
    assert g.cell_list_index(lst) == (1, 3)


class Cell:
    """A consumer's cell (ValueWatcher: id and zctrl)"""

    def __init__(self, id_, zctrl):
        self.id = id_
        self.zctrl = zctrl


def cells_of(pp):
    return [Cell(p * 4 + k, z) for p, page in enumerate(pp) for k, z in enumerate(page.zctrls)]


def test_watcher_compares_values_and_leaves_is_dirty():
    pp = pages(3)
    cells = cells_of(pp)
    w = g.ValueWatcher()
    assert w.changed(cells) == []      # the first look: all seen
    pp[1].zctrls[2].set_value(64)
    changed = w.changed(cells)
    assert [c.id for c in changed] == [6] and pp[1].zctrls[2].is_dirty   # the flag stays
    assert w.changed(cells) == []
    w2 = g.ValueWatcher()
    w2.changed(cells)
    pp[0].zctrls[0].set_value(5)
    assert [c.id for c in w.changed(cells)] == [0] and [c.id for c in w2.changed(cells)] == [0]


def test_watcher_sees_an_engine_range_change_at_the_same_value():
    # upstream b7bf1201 / c615f57d: the jalv engine sets a dynamic range controller's range and
    # labels (zynthian_controller.set_engine_range); the value can stay while the cell's labels,
    # arc and text change
    z = ctrl("dyn", value_min=-1, value_max=1, value=0, value_default=0, is_trigger=True)
    z.send_feedback = lambda: None
    cells = [Cell(0, z)]
    w = g.ValueWatcher()
    assert w.changed(cells) == []
    z.set_engine_range(0, 3, 0)                         # a range, the value stays 0
    assert [c.id for c in w.changed(cells)] == [0]
    assert w.changed(cells) == []
    z.set_engine_range(0, 3, 0, {0: "Sine", 1: "Saw", 2: "Square", 3: "Noise"})   # labelled now
    assert z.labels == ["Sine", "Saw", "Square", "Noise"]
    assert [c.id for c in w.changed(cells)] == [0]
    z.set_engine_range(0, 3, 0, {0: "Sine", 1: "Saw", 2: "Square", 3: "Noise"})   # the same again
    assert w.changed(cells) == []
    z.set_engine_range(None, None, None)                # a nudge again: value 0, trigger
    assert [c.id for c in w.changed(cells)] == [0]


def test_turn_and_press():
    math = g.ValueMath()
    z = ctrl("a")
    assert math.turn(z, 3) is z and z.value > 0
    t = ctrl("t", labels=["off", "on"])
    v = t.value
    math.press(t)
    assert t.value != v
    assert g.cell_items(t)[1][0] == "on"
    assert math.press(None) is None and math.set_default(None) is None


def test_press_steps_float_lists_and_wraps():
    math = g.ValueMath()
    z = ctrl("w", labels=["a", "b", "c", "d"], ticks=[0.0, 0.10000000149011612, 0.20000000298023224,
                                                     0.30000001192092896], value=0.3, is_integer=False)
    z.set_value(0.3)
    assert z.get_value2label() == "d"
    math.press(z)
    assert z.get_value2label() == "a"
    math.press(z)
    assert z.get_value2label() == "b"


def test_press_fires_triggers_without_ticks():
    # LV2 pprops:trigger ports since upstream 4a774b18: no labels, so no ticks; a nudge trigger
    # rests between its minimum and maximum
    math = g.ValueMath()
    nudge = ctrl("n", value_min=-1, value_max=1, value=0, value_default=0, is_trigger=True)
    # a one-shot as the jalv engine makes it (labels ["trig"], resting at its minimum)
    shot = ctrl("s", labels=["trig"], value_min=0, value_max=1, value=0, value_default=0, is_trigger=True)
    sent = []
    for z in (nudge, shot):
        z.send_value = lambda send=True, z=z: sent.append((z.symbol, z.value))
    assert nudge.ticks is None and nudge.is_nudge_trigger()
    assert math.press(nudge) is nudge
    assert math.press(shot) is shot
    assert sent == [("n", 1), ("s", 1)]
    assert nudge.value == 0     # rests again


# The page list without Qt

class FakeEngine:
    def __init__(self, name):
        self.name = name


class FakeProc:
    def __init__(self, name, screens):
        self.engine = FakeEngine(f"Plugin/{name}")
        self.screens = dict(screens)
        self.screen = 0

    def get_ctrl_screens(self):
        return self.screens

    def get_ctrl_screen(self, title):
        return self.screens[title]

    def get_current_screen_index(self):
        return self.screen


class FakeChain:
    """A chain with its chain controllers' pages (zyngine.zynthian_zctrl_pages) over procs"""

    def __init__(self, procs, chain_id=1):
        from zyngine.zynthian_zctrl_pages import ZctrlPages
        self.procs = procs
        self.chain_id = chain_id
        self.zctrl_pages = ZctrlPages(self)

    def get_processors(self):
        return list(self.procs)


def chain_and_procs(chain_ctrls=6):
    synth = FakeProc("Helm", [(f"S{i}", [ctrl(f"s{i}{j}") for j in range(4)]) for i in range(3)])
    empty = FakeProc("Player", [])
    fx = FakeProc("Reverb", [("Room", [ctrl("size"), None, ctrl("wet")])])
    procs = [synth, empty, fx]
    for i, p in enumerate(procs):
        p.id = i + 1
        p.controllers_dict = {z.symbol: z for zs in p.screens.values() for z in zs if z is not None}
        for z in p.controllers_dict.values():
            z.processor = p
    chain = FakeChain(procs)
    chain.zctrl_pages.from_dense([(1, f"s{i // 4}{i % 4}") for i in range(chain_ctrls)])
    return chain, procs


def test_chain_page_items_as_chain_control():
    chain, procs = chain_and_procs()
    items, selected = g.chain_page_items(chain, procs, None)
    assert [(i.title, i.separator, i.header) for i in items] == [
        ("CHAIN", True, False), ("Controllers 1", False, False), ("Controllers 2", False, False),
        ("Helm", True, False), ("S0", False, False), ("S1", False, False), ("S2", False, False),
        ("Player", False, True), ("Reverb", True, False), ("Room", False, False)]
    assert selected == 1                                # no current processor: the first page
    kind, proc, (page, zctrls) = items[2].data
    assert kind == "chain" and page == 1 and zctrls[:2] == [procs[0].controllers_dict["s10"],
                                                            procs[0].controllers_dict["s11"]]
    assert zctrls[2:] == [None, None]
    procs[0].screen = 2
    assert g.chain_page_items(chain, procs, procs[0])[1] == 6
    assert g.chain_page_items(chain, procs, procs[1])[1] == 7     # the processor without pages
    assert g.chain_page_items(None, [], None) == ([], None)


def test_grid_pages_sections_and_rows():
    chain, procs = chain_and_procs()
    items, _ = g.chain_page_items(chain, procs, procs[0])
    pages, rows = g.grid_pages(items)
    assert rows == [1, 2, 4, 5, 6, 7, 9]
    assert [(p.title, p.section, p.section_index, p.empty) for p in pages] == [
        ("Controllers 1", "Chain", 0, False), ("Controllers 2", "Chain", 0, False), ("S0", "Helm", 1, False),
        ("S1", "Helm", 1, False), ("S2", "Helm", 1, False), ("Player", "Player", 2, True), ("Room", "Reverb", 3, False)]
    # the chain controllers have a colour of their own, the processors count from 0 without them
    assert [(p.kind, p.color_index) for p in pages] == [
        ("chain", -1), ("chain", -1), ("proc", 0), ("proc", 0), ("proc", 0), ("empty", 1), ("proc", 2)]
    # the Qt UI's entry dicts give the same pages
    dicts = [{"title": i.title, "separator": i.separator, "header": i.header, "data": i.data} for i in items]
    assert [p.title for p in g.grid_pages(dicts)[0]] == [p.title for p in pages]
    pages, selected = g.chain_pages(chain, procs, procs[0])
    assert selected == 2


def test_processor_colours_without_chain_controllers():
    chain, procs = chain_and_procs(chain_ctrls=0)
    pages, _ = g.chain_pages(chain, procs, procs[0])
    assert pages[0].section == "Helm" and [p.color_index for p in pages] == [0, 0, 0, 1, 2]


def test_section_colors():
    assert g.section_color(0) == (0x5a, 0x9e, 0xf0) and g.section_color(5) == g.section_color(0)
    g.set_section_colors(["#ff0000", "#8000ff00", "bad"])
    try:
        assert g.section_colors() == ["#ff0000", "#00ff00"] and g.section_color(3) == (0, 255, 0)
    finally:
        g.set_section_colors(None)
    assert g.section_color(1) == (0xf4, 0x95, 0x00)
    # the chain controllers' own colour (color_index -1)
    assert g.section_color(-1) == g._rgb(g.DEFAULT_CHAIN_COLOR)
    g.set_chain_color("#102030")
    try:
        assert g.section_color(-1) == (0x10, 0x20, 0x30)
        assert g.page_color(g.GridPage(0, "C", "Chain", 0, kind="chain", color_index=-1)) == (0x10, 0x20, 0x30)
    finally:
        g.set_chain_color(None)
    assert g.chain_color() == g.DEFAULT_CHAIN_COLOR


def test_chain_rgb():
    """A chain's own colour: its MIDI channel's launcher colour (zynthian_gui_config's, or the
    theme's), else the chain controllers' section colour"""
    from zyngui import zynthian_gui_config
    chain = SimpleNamespace(midi_chan=1)
    assert g.chain_colors()[:16] == [c["rgb"] for c in zynthian_gui_config.LAUNCHER_COLOUR[:16]]
    assert g.chain_rgb(chain) == g._rgb(zynthian_gui_config.LAUNCHER_COLOUR[1]["rgb"])
    assert g.chain_rgb(SimpleNamespace(midi_chan=None)) == g._rgb(g.DEFAULT_CHAIN_COLOR)
    assert g.chain_rgb(None) == g._rgb(g.DEFAULT_CHAIN_COLOR)
    g.set_chain_colors(["#ff0000", "#00ff00"])
    try:
        assert g.chain_rgb(chain) == (0, 255, 0) and g.chain_hex(chain) == "#00ff00"
        assert g.chain_rgb(SimpleNamespace(midi_chan=5)) == g._rgb(g.DEFAULT_CHAIN_COLOR), "past the theme's"
    finally:
        g.set_chain_colors(None)


# turn_travel: a strip's travel

def test_turn_travel_continuous_and_fine():
    math = g.ValueMath()
    z = ctrl("f", value_min=0.0, value_max=2.0, value=0.0, is_integer=False)
    assert math.turn_travel(z, 127) is z and z.value == 2.0
    math.turn_travel(z, -127, fine=True)
    assert abs(z.value - 1.8) < 1e-9
    assert math.turn_travel(z, 0) is None


def test_turn_travel_integers_accumulate():
    math = g.ValueMath()
    z = ctrl("i", value_min=0, value_max=4, value=0)
    # 5 values: one step per 127 / 4 = 31.75 of travel
    for _ in range(3):
        math.turn_travel(z, 10)
    assert z.value == 0
    math.turn_travel(z, 2)
    assert z.value == 1
    math.turn_travel(z, -1)     # the direction turns: the rest is dropped
    assert z.value == 1
    math.turn_travel(z, 127)
    assert z.value == 4
    # a full-range integer (0..127): one step per unit of travel
    w = ctrl("w")
    math.turn_travel(w, 1)
    assert w.value == 1
    math.turn_travel(w, 1, fine=True)
    assert w.value == 1


def test_turn_travel_lists_toggles_triggers():
    math = g.ValueMath()
    wave = ctrl("l", labels=["a", "b", "c", "d", "e"])
    tog = ctrl("t", labels=["off", "on"])
    trig = ctrl("x", labels=["go"])
    math.turn_travel(wave, 20)
    assert wave.get_value2label() == "a"
    math.turn_travel(wave, 12)     # 32 > 127 / 4
    assert wave.get_value2label() == "b"
    wave.set_value(wave.ticks[3])   # changed elsewhere: no rest
    math.turn_travel(wave, 31)
    assert wave.get_value2label() == "d"
    math.turn_travel(tog, 100)
    assert tog.get_value2label() == "off"
    math.turn_travel(tog, 30)
    assert tog.get_value2label() == "on"
    assert math.turn_travel(trig, 127) is None and trig.value == trig.value_min
    # a detent drops the rest
    math.turn_travel(wave, 31)
    math.turn(wave, -1)
    v = wave.value
    math.turn_travel(wave, 1)
    assert wave.value == v


# The shared selection

def test_shared_selection_without_owner_and_signals():
    from zyngine.zynthian_signal_manager import zynsigman
    sel = g.SharedSelection()
    got = []

    def on_page(**kw):
        got.append(("page", kw))

    def on_cell(**kw):
        got.append(("cell", kw))

    def on_window(**kw):
        got.append(("window", kw))
    zynsigman.register(zynsigman.S_GUI, zynsigman.SS_GUI_CONTROL_GRID_PAGE, on_page)
    zynsigman.register(zynsigman.S_GUI, zynsigman.SS_GUI_CONTROL_GRID_CELL, on_cell)
    zynsigman.register(zynsigman.S_GUI, zynsigman.SS_GUI_CONTROL_GRID_WINDOW, on_window)
    try:
        assert sel.get(1) is None
        sel.request_page(1, 3)
        assert sel.get(1).page == 3 and sel.get(2) is None
        assert got == [("page", {"chain": 1, "page": 3, "slot": -1}), ("cell", {"chain": 1, "page": 3, "slot": -1})]
        got.clear()
        sel.request_cell(1, 3, 2)
        assert got == [("cell", {"chain": 1, "page": 3, "slot": 2})]
        got.clear()
        sel.report_cell(1, 3, 2)
        assert got == []                            # no change, no signal
        sel.request_window(1, 6)
        assert got == [("window", {"chain": 1, "first_row": 6, "rows": 0, "layout": ""})]
        got.clear()
        sel.request_open(1, 4)                      # without an owner: only selected
        assert sel.get(1).page == 4 and got[0] == ("page", {"chain": 1, "page": 4, "slot": -1})
    finally:
        zynsigman.unregister(zynsigman.S_GUI, zynsigman.SS_GUI_CONTROL_GRID_PAGE, on_page)
        zynsigman.unregister(zynsigman.S_GUI, zynsigman.SS_GUI_CONTROL_GRID_CELL, on_cell)
        zynsigman.unregister(zynsigman.S_GUI, zynsigman.SS_GUI_CONTROL_GRID_WINDOW, on_window)


def test_shared_selection_requests_go_to_the_owner():
    sel = g.SharedSelection()

    class Owner:
        def __init__(self):
            self.asked = []

        def grid_selection_request(self, *args):
            self.asked.append(args)
    owner = Owner()
    sel.set_owner(owner)
    sel.request_cell(4, 2, 1)
    sel.request_page(4, 5)
    sel.request_window(4, 12)
    sel.request_open(4, 3)
    assert owner.asked == [("cell", 4, 2, 1, 0), ("page", 4, 5, -1, 0), ("window", 4, -1, -1, 12), ("open", 4, 3, -1, 0)]
    assert sel.get(4) is None                       # only what the owner reports
    assert not sel.request_show(4)  # an owner without show requests: nothing
    owner.grid_show_request = lambda chain: owner.asked.append(("show", chain))
    assert sel.request_show(4)
    assert owner.asked[-1] == ("show", 4)
    assert not sel.owner_shown()
    owner.shown = True
    assert sel.owner_shown()
    sel.clear_owner(object())
    assert sel.owner is owner
    sel.clear_owner(owner)
    assert sel.owner is None and not sel.owner_shown()


def test_chain_controller_pages_named_with_gaps():
    chain, procs = chain_and_procs(chain_ctrls=0)
    rp = chain.zctrl_pages
    synth, fx = procs[0], procs[2]
    rp.assign(synth.controllers_dict["s21"], 0, 0)
    rp.assign(fx.controllers_dict["wet"], 0, 3)
    rp.rename_page(0, "Perform")
    rp.add_page("Empty")
    items, selected = g.chain_page_items(chain, procs, synth)
    assert [(i.title, i.separator) for i in items[:4]] == [
        ("CHAIN", True), ("Perform", False), ("Empty", False), ("Helm", True)]
    assert selected == 4                                # the current processor's screen, as before
    pages, rows = g.grid_pages(items)
    assert [(p.title, p.section, p.section_index) for p in pages[:3]] == [
        ("Perform", "Chain", 0), ("Empty", "Chain", 0), ("S0", "Helm", 1)]
    assert pages[0].zctrls == [synth.controllers_dict["s21"], None, None, fx.controllers_dict["wet"]]
    # the page shown is selected when the list is built again
    rp.set_shown(1)
    assert g.chain_page_items(chain, procs, synth)[1] == 2
    assert g.chain_pages(chain, procs, synth)[1] == 1
    rp.set_shown(None)
    assert g.chain_pages(chain, procs, synth)[1] == 2   # S0 of Helm (screen 0)


def test_zctrl_assign_maps_a_row_of_eight_onto_two_pages():
    """A driver's flat slot (the JAM's strips 1-8): 0-3 the current page, 4-7 the next one"""
    chain, procs = chain_and_procs(chain_ctrls=0)
    rp = chain.zctrl_pages
    s = procs[0].controllers_dict
    assert g.zctrl_assign(chain, s["s00"], 5) == 1
    assert len(rp.pages) == 2 and rp.pages[1].slots[1] == (1, "s00")
    rp.current = 1
    assert g.zctrl_assign(chain, s["s01"], 6) == 2 and rp.pages[2].slots[2] == (1, "s01")
    assert g.zctrl_assign(chain, s["s02"], 0, page=0) == 0 and rp.pages[0].slots[0] == (1, "s02")
    assert g.zctrl_assign(chain, s["s01"], -1) == 0 and rp.find(s["s01"]) == []
    assert len(rp.pages) == 2                           # the emptied default-named last page went


def test_no_chain_section_without_pages():
    chain, procs = chain_and_procs(chain_ctrls=0)
    assert g.chain_page_items(chain, procs, None)[0][0].title == "Helm"

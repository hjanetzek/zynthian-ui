"""Chain control's modulation UX in the Qt UI (zynqt.screens.modulation, docs/qt-grid-layout.md
"Modulation"): the electra layout's long press opens the detail view, a tap on a lane binds it
(the three-touch path), depth / mode / remove, the cells' indicator, the learn modulation mode
(cell, then a moving lane or a picked one, MIDI CC), the lanes page of a source processor and its
"bind to...", BACK, the controller options' entry."""

from types import SimpleNamespace

import pytest

QtCore = pytest.importorskip("PySide6.QtCore")
pytest.importorskip("zynqt.ui")

from zyngine.zynthian_modulation import ModulationManager, ModulationSource  # noqa: E402
from zyngui import zynthian_control_grid_data as gd  # noqa: E402
from zyngui import zynthian_modulation_ui as mui  # noqa: E402
from tests.unit import test_qt_grid_layout as base  # noqa: E402
from tests.unit.zm_helpers import lfo_source, cc_source  # noqa: E402


class Engine:
    supports_modulation = True
    modulation_max_sends_per_tick = 8
    custom_gui_fpath = None

    def __init__(self, name, sources=False):
        self.name = name
        self.provides_modulation_sources = sources
        self.sent = []

    def refresh_custom_gui(self):
        pass

    def zctrl_supports_modulation(self, zctrl):
        return True

    def send_controller_value(self, zctrl):
        self.sent.append((zctrl.symbol, zctrl.get_send_value()))


class UI(base.UI):
    def __init__(self, cm):
        super().__init__(cm)
        self.options = []

    def show_options(self, title, options, selected=0, help_fpath=None):
        self.options.append((title, options))

    def choose(self, label):
        """Run an option of the last options shown (the options screen closes first)"""
        title, options = self.options[-1]
        action = next(o[1] for o in options if o[0].startswith(label))
        action()


@pytest.fixture
def world(app, monkeypatch):
    from zynqt.screens import control
    monkeypatch.setenv(control.LAYOUT_VAR, "grid")
    from zyngui import zynthian_gui_config
    monkeypatch.setattr(zynthian_gui_config, "kit_version", "V5")   # a V5 kit: windows of 4 columns
    a, b = base.Chain(1, "Lead", 2), base.Chain(2, "Pad", 1)
    # chain 1: a source processor (lanes) before its synth
    src = base.Proc("Send LFO", [("Main", [base.ctrl("rate")])], a)
    src.engine = Engine("Anton", sources=True)
    a.procs.insert(0, src)
    pid = 1
    for chain in (a, b):
        for p in chain.procs:
            p.id = pid
            pid += 1
            p.chain_id = chain.chain_id
            if not isinstance(p.engine, Engine):
                p.engine = Engine(p.engine.name)
            for z in p.controllers_dict.values():
                z.engine = p.engine
    a.current_processor = a.procs[1]
    cm = base.ChainManager([a, b])
    cm.processors = {p.id: p for c in (a, b) for p in c.procs}
    ui = UI(cm)
    mm = ModulationManager(SimpleNamespace(chain_manager=cm))
    # new ZM modulators (new LFO, MIDI CC learn) go to a modulation chain, 9 "Mods"
    mods = SimpleNamespace(chain_id=9, is_modulation=lambda: True)
    cm.zm_added = []

    def add_zm_modulator(kind, chain_id=None, params=None):
        params = params or {}
        pid = 100 + len(cm.zm_added)
        cm.zm_added.append((kind, params))
        owner = SimpleNamespace(id=pid, chain_id=9, chain=mods, name=f"{kind} {len(cm.zm_added)}")
        if kind == "LFO":
            src = lfo_source(mm, f"zm:{pid}:out", rate=params.get("rate", 1.0), owner=owner)
        else:
            chan = params.get("channel", 0)
            src = cc_source(mm, f"zm:{pid}:out", params.get("cc", 1), chan - 1 if chan else None, owner=owner)
        owner.zm_sources = [src]
        return owner
    cm.add_zm_modulator = add_zm_modulator
    ui.state_manager = SimpleNamespace(get_midi_learn_zctrl=lambda: None, modulation=mm,
                                       enable_learn_cc=lambda z: None, disable_learn_cc=lambda: None,
                                       zctrl_x=None, zctrl_y=None)
    lane = mm.register_source(ModulationSource(f"proc:{src.id}:1.1.output", "Send LFO: output", True, src))
    other = mm.register_source(ModulationSource(f"proc:{b.procs[0].id}:1.1.gate", "Pad: gate", False, b.procs[0]))
    ui.set_current_processor(a.procs[1])
    cc = control.ChainControl(ui)
    cc.build()
    cc.grid_pages.model.slot_select(1)         # the synth
    yield SimpleNamespace(cc=cc, ui=ui, mm=mm, a=a, b=b, src=src, lane=lane, other=other)
    gd.shared_selection.clear_owner(cc)
    cc._timer.stop()
    mm.stop()


app = base.app


def cell(cc, pos):
    return cc.grid_pages.cells[pos]


def test_three_touches_bind_a_lane_from_the_electra_layout(world):
    cc, mv = world.cc, world.cc.modulation
    z = world.a.procs[1].screens["Osc 0"][1]
    assert cell(cc, 1).zctrl is z
    # 1: long press on the target
    cell(cc, 1).optionsAt(0.0)
    assert mv.shown and mv.title == z.name and mv.supported and mv.canLearn
    # the chain's lane is the first source to add
    assert mv.sources[0]["id"] == world.lane.id and mv.sources[0]["groupName"] == "This chain"
    assert [s["id"] for s in mv.sources][:2] == [world.lane.id, world.other.id]
    # 2: tap the lane: bound at the default depth
    mv.addSource(world.lane.id)
    assert [(b.source_id, b.symbol, b.depth) for b in world.mm.bindings] == [(world.lane.id, z.symbol, 0.5)]
    assert mv.bindings[0]["name"] == "Send LFO: output" and mv.bindingDepths == [0.5]
    assert world.lane.id not in [s["id"] for s in mv.sources]     # bound: not offered again
    # 3: close
    mv.close()
    assert not mv.shown and world.mm.bindings


def test_detail_depth_mode_remove_and_encoders(world):
    cc, mv = world.cc, world.cc.modulation
    z = world.a.procs[1].screens["Osc 0"][0]
    cc.show_modulation(z)
    mv.addSource(world.lane.id)
    mv.newLfo()
    # a ZM LFO in the current modulation chain
    assert world.ui.chain_manager.zm_added == [("LFO", {"rate": 1.0, "shape": "sine"})]
    assert [b["name"] for b in mv.bindings] == ["Send LFO: output", "LFO 1"] and mv.selectedBinding == 1
    assert world.mm.bindings[1].source_id == "zm:100:out"
    mv.setDepth(0, -0.25)
    assert world.mm.bindings[0].depth == pytest.approx(-0.25) and mv.bindingDepths[0] == pytest.approx(-0.25)
    # encoders: 1 the selected binding's depth (setDepth selected 0), 2 the selection, 0 the base
    assert mv.selectedBinding == 0
    cc.zynpot(1, 3)
    assert world.mm.bindings[0].depth == pytest.approx(-0.22)
    cc.zynpot(2, 1)
    cc.zynpot(1, -2)
    assert mv.selectedBinding == 1 and world.mm.bindings[1].depth == pytest.approx(0.48)
    v = z.value
    cc.zynpot(0, 2)
    assert z.value > v
    mv.toggleMode(0)
    assert mv.bindings[0]["mode"] == "set" and world.mm.bindings[0].mode == "set"
    mv.removeBinding(1)
    assert [b.source_id for b in world.mm.bindings] == [world.lane.id]
    # LFO options of an LFO binding only
    mv.sourceOptions(0)
    assert world.ui.options == []
    # BACK closes the view
    assert cc.back() and not mv.shown


def test_indicator_on_the_cells(world):
    cc = world.cc
    z = world.a.procs[1].screens["Osc 0"][2]
    world.mm.add_binding(world.lane.id, z, depth=0.5)
    cc._refresh()
    p = cell(cc, 2)
    assert p.modBound and p.modFraction == -1.0
    world.lane.push(1.0)
    world.mm.tick(0.0)
    cc._refresh()
    assert p.modFraction == pytest.approx(1.0, abs=0.01)
    assert z.value == 64     # the base stays
    # the controller column's slot shows it too
    assert cc.controllers[2].zctrl is z and cc.controllers[2].modBound
    world.mm.remove_bindings(z)
    world.mm.tick(0.01)
    cc._refresh()
    assert not p.modBound and p.modFraction == -1.0


def test_learn_modulation_touch_then_moving_lane(world, monkeypatch):
    cc, mv = world.cc, world.cc.modulation
    import time
    clock = [time.monotonic()]     # (the tracker may have sampled with the real clock already)
    monkeypatch.setattr(mui, "monotonic", lambda: clock[0])
    assert cc.cuia_learn_modulation()
    assert mv.learning and cc.learnText.startswith("Modulation learn") and cc.learnMode == "modulation"
    # touch the target: a tap selects it, no press
    z = world.a.procs[1].screens["Osc 0"][3]
    cell(cc, 3).tappedAt(0.0)
    assert mv.learnState == "source" and "move a source" in cc.learnText
    assert [s["id"] for s in mv.sources][0] == world.lane.id
    # the lane moves, the other doesn't: picked by itself
    for i in range(20):
        world.lane.push((i % 10) / 5 - 1)
        world.other.push(0.5)
        clock[0] += 0.05
        cc._refresh()
        if not mv.learning:
            break
    assert not mv.learning
    assert [(b.source_id, b.symbol) for b in world.mm.bindings] == [(world.lane.id, z.symbol)]
    # the detail view opens to adjust the depth
    assert mv.shown and mv.title == z.name and mv.selectedBinding == 0


def test_learn_modulation_picked_source_and_midi_cc(world):
    cc, mv = world.cc, world.cc.modulation
    cc.learnModulation()
    z = world.a.procs[1].screens["Osc 0"][0]
    cc.zynpot(0, 1)                         # a knob selects its controller as target
    assert mv.learnState == "source" and z.value == 64
    mv.pickSource(world.other.id)
    assert world.mm.bindings[-1].source_id == world.other.id
    mv.close()
    # MIDI CC as source
    cc.learnModulation()
    cell(cc, 1).tappedAt(0.0)
    world.ui.bridge.midiCc.emit(0, 3, 74, 100)
    src = world.mm.get_source(world.mm.bindings[-1].source_id)
    # a ZM MIDI CC modulator in the current modulation chain
    assert src.kind == "zm_cc" and src.model.cc == 74 and src.model.chan == 3
    assert world.ui.chain_manager.zm_added[-1] == ("CC", {"cc": 74, "channel": 4}) and src.owner.chain_id == 9
    # BACK stops learning
    mv.close()
    cc.learnModulation()
    assert cc.back() and not mv.learning


def test_lanes_page_and_bind_to(world):
    cc, em = world.cc, world.cc.grid_pages
    em.tapSlot(0)                           # the source processor
    pages = [p["name"] for p in em.pages]
    assert pages[-1] == "Lanes"
    em.tapPage(len(pages) - 1)
    assert em.pageKind == "lanes" and not em.pageEmpty
    assert [(l["name"], l["bindings"]) for l in em.lanes] == [("output", 0)]
    world.lane.push(-0.5)
    cc._refresh()
    assert em.lanesValues == [-0.5]
    # bind to...: a list of the chain's processors, or touch a control
    em.tapLane(0)
    title, opts = world.ui.options[-1]
    labels = [o[0] for o in opts]
    assert title == "Bind Send LFO: output to" and labels[0] == "Touch a control..."
    assert "Lead..." in labels
    # then the other chains, under their names (a source may sit in a chain of its own)
    assert labels.index("Pad") > labels.index("Lead...") and "Pad..." in labels
    world.ui.choose("Lead...")
    world.ui.choose("☐ ")                   # the synth's first controller
    z = world.a.procs[1].screens["Osc 0"][0]
    assert [(b.source_id, b.symbol) for b in world.mm.bindings] == [(world.lane.id, z.symbol)]
    assert cc.modulation.shown and cc.modulation.title == z.name
    cc.modulation.close()
    cc._refresh()
    assert em.lanes[0]["bindings"] == 1
    # reverse learn: touch a control
    em.tapLane(0)
    world.ui.choose("Touch a control")
    assert cc.modulation.learning and cc.learnText.startswith("Bind Send LFO: output")
    em.tapSlot(1)
    cell(cc, 5).tappedAt(0.0)
    assert len(world.mm.bindings) == 2 and not cc.modulation.learning


def test_controller_options_offer_modulation(world):
    from zynqt.screens.controller_options import show_controller_options
    cc = world.cc
    cm = world.ui.chain_manager
    cm.get_midi_binding_from_zctrl = lambda zctrl, *args, filter_automate=True: []
    world.a.zctrls = []
    show_controller_options(cc, 0)
    title, opts = world.ui.options[-1]
    assert any(o[0] == "Modulation..." for o in opts)
    world.ui.choose("Modulation...")
    assert cc.modulation.shown and cc.modulation.title == cc.controllers[0].zctrl.name


def test_controller_options_offer_cv_inputs_with_the_renderer(world):
    """docs/zynmod.md: while the modulation renderer runs, the controller options list the processor's
    LV2 CV inputs; one opens the detail view of that CV input, whose sources are the CV outputs"""
    from zynqt.screens.controller_options import show_controller_options
    from tests.unit.test_modulation_renderer import FakeRenderer
    cc = world.cc
    cm = world.ui.chain_manager
    cm.get_midi_binding_from_zctrl = lambda zctrl, *args, filter_automate=True: []
    world.a.zctrls = []
    proc = cc.controllers[0].zctrl.processor

    def ports(jackname, cv_in=(), cv_out=()):
        def info(sym, is_input):
            return {"symbol": sym, "name": sym.title(), "is_input": is_input, "min": -1.0, "max": 1.0,
                    "default": None, "port": f"{jackname}:{sym}"}
        return lambda: {"cv_in": [info(s, True) for s in cv_in], "cv_out": [info(s, False) for s in cv_out],
                        "ctl_out": []}
    show_controller_options(cc, 0)
    assert not any(o[0].startswith("CV inputs") for o in world.ui.options[-1][1])    # no renderer
    proc.engine.get_modulation_ports = ports("Synth-01", cv_in=["cutoff_cv"])
    world.src.engine.get_modulation_ports = ports("LFO-01", cv_out=["sine"])
    world.mm.graph_fn = lambda: {}
    world.mm.set_renderer(FakeRenderer())
    show_controller_options(cc, 0)
    world.ui.choose("CV inputs... (1)")
    assert world.ui.options[-1][1][0][0] == "Cutoff_Cv"
    world.ui.choose("Cutoff_Cv")
    assert cc.modulation.shown and cc.modulation.title == "Cutoff_Cv"
    ids = [e["id"] for e in cc.modulation._sources]
    assert ids == [f"proc:{world.src.id}:sine"]


def test_the_picker_lists_modulation_chains_sources_by_chain(world):
    cc, mv = world.cc, world.cc.modulation
    lfo = world.ui.chain_manager.add_zm_modulator("LFO")
    z = world.a.procs[1].screens["Osc 0"][2]
    cc.show_modulation(z)
    entries = {s["id"]: s for s in mv.sources}
    sid = lfo.zm_sources[0].id
    assert entries[sid]["group"] == "modulation" and entries[sid]["name"] == "LFO 1"
    # after the chain's own lane, before the other chains' lanes
    ids = [s["id"] for s in mv.sources]
    assert ids.index(world.lane.id) < ids.index(sid) < ids.index(world.other.id)
    mv.addSource(sid)
    assert world.mm.bindings[-1].source_id == sid and mv.bindings[-1]["kind"] == "zm_lfo"

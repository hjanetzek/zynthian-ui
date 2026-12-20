"""The learn UX of modulation, UI independent (zyngui.zynthian_modulation_ui; docs/modulation.md
"UX"): the cells' indicator, sources listed per chain, a controller's bindings through the UI
model (add, depth, mode, remove, new LFO), the learn modulation state machine (target then
source, reverse, MIDI CC, auto-pick of a moving lane), a source processor's lanes page."""

from types import SimpleNamespace

import pytest

from zyngine.zynthian_controller import zynthian_controller as Controller
from zyngine.zynthian_modulation import ModulationManager, ModulationSource
from zyngui import zynthian_modulation_ui as mui
from zyngui import zynthian_grid_model as em
from tests.unit.zm_helpers import lfo_source, cc_source


class Engine:
    supports_modulation = True
    modulation_max_sends_per_tick = 8

    def __init__(self, name="Synth", supports=True):
        self.name = name
        self.supports = supports
        self.sent = []

    def zctrl_supports_modulation(self, zctrl):
        return self.supports

    def send_controller_value(self, zctrl):
        self.sent.append((zctrl.symbol, zctrl.get_send_value()))


class Proc:
    def __init__(self, pid, chain_id, name, symbols, engine=None):
        self.id = pid
        self.chain_id = chain_id
        self.name = name
        self.engine = engine or Engine(name)
        self.eng_code = "XX"
        self.controllers_dict = {}
        for s in symbols:
            z = Controller(self.engine, s, {"value_min": 0.0, "value_max": 100.0, "value": 50.0})
            z.processor = self
            self.controllers_dict[s] = z
        self.screens = {"main": list(self.controllers_dict.values())}

    def get_name(self):
        return self.name

    def get_ctrl_screens(self):
        return self.screens

    def get_ctrl_screen(self, title):
        return self.screens[title]

    def get_current_screen_index(self):
        return 0

    def set_current_screen_index(self, i):
        pass


class Chain:
    def __init__(self, chain_id, title, procs, modulation=False):
        self.chain_id = chain_id
        self.title = title
        self.procs = procs
        self.midi_chan = chain_id - 1
        self.zctrl_pages = None
        self.modulation = modulation
        for p in procs:
            p.chain = self

    def get_title(self):
        return self.title

    def is_modulation(self):
        return self.modulation

    def get_modulators(self):
        return list(self.procs) if self.modulation else []

    def get_processors(self):
        return self.procs


class FakeChainManager(SimpleNamespace):
    """The chain manager's add_zm_modulator: a ZM LFO or MIDI CC (a fake processor with the real
    model and source) in the modulation chain 3, "Mods" (or a new one, 4, when there is none)"""

    def add_zm_modulator(self, kind, chain_id=None, params=None):
        params = params or {}
        self.added.append((kind, chain_id, params))
        mods = next((c for c in self.chains.values() if c.is_modulation()), None)
        if mods is None:
            mods = self.chains[4] = Chain(4, "Modulation", [], modulation=True)
        pid = max(self.processors) + 1
        proc = Proc(pid, mods.chain_id, f"{kind} {pid}", [])
        proc.chain = mods
        sid = f"zm:{pid}:out"
        if kind == "LFO":
            src = lfo_source(None, sid, rate=params.get("rate", 1.0), shape=params.get("shape", "sine"), owner=proc)
        else:
            chan = params.get("channel", 0)
            src = cc_source(None, sid, params.get("cc", 1), None if not chan else chan - 1, owner=proc)
        proc.zm_model = src.model
        proc.zm_sources = [src]
        self.processors[pid] = proc
        mods.procs.append(proc)
        self.mm.register_source(src)
        return proc

    def get_modulation_chain_ids(self):
        return [i for i, c in self.chains.items() if c.is_modulation()]

    def get_current_modulation_chain_id(self):
        ids = self.get_modulation_chain_ids()
        current = getattr(self, "current_modulation", None)
        return current if current in ids else (ids[0] if ids else None)


@pytest.fixture
def world():
    """Three chains: 1 "Lead" (an Anton source with two lanes, a synth), 2 "Bass" (a source with a
    lane, a synth), 3 "Mods" (a modulation chain: a ZM LFO, a ZM MIDI CC)"""
    src_engine = Engine("Anton")
    src_engine.provides_modulation_sources = True
    src1 = Proc(10, 1, "Send LFO", ["e1"], src_engine)
    syn1 = Proc(11, 1, "Nekobi", ["cutoff", "reso"])
    src2 = Proc(20, 2, "Euclidean", ["e2"], src_engine)
    syn2 = Proc(21, 2, "Bass", ["cutoff"])
    lfo1 = Proc(30, 3, "LFO 1", [])
    cc1 = Proc(31, 3, "MIDI CC 1", [])
    chains = {1: Chain(1, "Lead", [src1, syn1]), 2: Chain(2, "Bass", [src2, syn2]),
              3: Chain(3, "Mods", [lfo1, cc1], modulation=True)}
    procs = {p.id: p for p in (src1, syn1, src2, syn2, lfo1, cc1)}
    cm = FakeChainManager(chains=chains, processors=procs, added=[])
    sm = SimpleNamespace(chain_manager=cm)
    mm = ModulationManager(sm)
    cm.mm = mm
    mm.register_source(ModulationSource("proc:10:1.1.output", "Send LFO: output", True, src1))
    mm.register_source(ModulationSource("proc:10:1.2.env", "Send LFO: env", False, src1))
    mm.register_source(ModulationSource("proc:20:1.1.gate", "Euclidean: gate", False, src2))
    lfo = lfo_source(mm, "zm:30:out", rate=1.0, owner=lfo1).id
    cc = cc_source(mm, "zm:31:out", 74, 0, owner=cc1).id
    yield SimpleNamespace(mm=mm, cm=cm, src1=src1, syn1=syn1, src2=src2, syn2=syn2, lfo=lfo, cc=cc)
    mm.stop()


# ---------------------------------------------------------------------------
# Sources per chain, lanes
# ---------------------------------------------------------------------------

def test_sources_listed_per_chain_this_chain_first(world):
    entries = mui.list_sources(world.mm, 1, chain_manager=world.cm)
    assert [e["id"] for e in entries] == ["proc:10:1.1.output", "proc:10:1.2.env", world.lfo, world.cc,
                                          "proc:20:1.1.gate"]
    assert [e["group"] for e in entries] == ["chain", "chain", "modulation", "modulation", "other"]
    assert entries[0]["groupName"] == "This chain" and entries[4]["groupName"] == "Bass"
    # the modulation chains' sources: grouped by chain
    assert entries[2]["groupName"] == entries[3]["groupName"] == "Mods" and entries[2]["chainId"] == 3
    # from the other chain's point of view
    entries = mui.list_sources(world.mm, 2, chain_manager=world.cm)
    assert entries[0]["id"] == "proc:20:1.1.gate" and entries[0]["group"] == "chain"
    assert entries[3]["group"] == "other" and entries[3]["groupName"] == "Lead"


def test_modulation_chains_are_grouped_in_chain_order(world):
    mods2 = Chain(5, "Bass mods", [Proc(50, 5, "LFO 2", [])], modulation=True)
    world.cm.chains[5] = mods2
    lfo_source(world.mm, "zm:50:out", owner=mods2.procs[0])
    entries = [e for e in mui.list_sources(world.mm, 1, chain_manager=world.cm) if e["group"] == "modulation"]
    assert [(e["id"], e["groupName"]) for e in entries] == [(world.lfo, "Mods"), (world.cc, "Mods"),
                                                            ("zm:50:out", "Bass mods")]


def test_lanes_of_a_source_processor(world):
    assert [s.id for s in mui.lanes_of(world.mm, world.src1)] == ["proc:10:1.1.output", "proc:10:1.2.env"]
    assert mui.lanes_of(world.mm, world.syn1) == []
    assert mui.provides_lanes(world.src1) and not mui.provides_lanes(world.syn1)


def test_target_choices_are_the_modulatable_controllers(world):
    world.syn1.controllers_dict["reso"].engine = Engine(supports=False)
    choices = mui.target_choices([world.src1, world.syn1])
    assert [(p.name, [z.symbol for z in zs]) for p, zs in choices] == [("Send LFO", ["e1"]), ("Nekobi", ["cutoff"])]


def test_grid_model_has_a_lanes_page_for_a_source_processor(world):
    chain = world.cm.chains[1]
    slots = em.build_slots(chain)
    pages = em.build_pages(slots[0], chain, 6, 6)
    assert [p.name for p in pages][-1] == "Lanes" and pages[-1].kind == em.PAGE_LANES
    assert pages[-1].processor is world.src1 and pages[-1].empty
    assert all(p.kind == em.PAGE_CONTROLS for p in em.build_pages(slots[1], chain, 6, 6))


# ---------------------------------------------------------------------------
# A controller's bindings (the detail view)
# ---------------------------------------------------------------------------

def test_controller_bindings_add_depth_mode_remove(world):
    z = world.syn1.controllers_dict["cutoff"]
    d = mui.ControllerModulation(world.mm, z)
    assert d.supported and d.reason == ""
    b = d.add("proc:10:1.1.output")
    assert b.depth == mui.DEFAULT_DEPTH and b.mode == "modulate"
    d.add(world.lfo, depth=0.2)
    infos = d.infos()
    assert [i["name"] for i in infos] == ["Send LFO: output", "LFO 1"]
    assert infos[0]["depthText"] == "+0.50" and infos[1]["depth"] == pytest.approx(0.2)
    assert d.set_depth(0, -0.3) == pytest.approx(-0.3) and world.mm.bindings[0].depth == pytest.approx(-0.3)
    assert d.set_depth(0, 7) == 1.0
    assert d.nudge_depth(1, -5) == pytest.approx(0.15)
    nb = d.toggle_mode(0)
    assert nb.mode == "set" and d.bindings()[0] is nb      # keeps its place
    assert d.toggle_mode(0).mode == "modulate"
    d.remove(0)
    assert [b.source_id for b in d.bindings()] == [world.lfo]
    assert d.bound_sources() == {world.lfo}


def test_a_new_lfo_is_a_zm_lfo_in_the_current_modulation_chain(world):
    z = world.syn1.controllers_dict["cutoff"]
    sid, b = mui.ControllerModulation(world.mm, z).new_lfo(rate=2.0)
    assert world.cm.added == [("LFO", None, {"rate": 2.0, "shape": "sine"})]
    src = world.mm.get_source(sid)
    assert sid == "zm:32:out" and b.source_id == sid and src.kind == "zm_lfo"
    assert src.owner.chain is world.cm.chains[3] and src.model.clock.rate == 2.0


def test_a_new_lfo_cant_be_made_without_a_chain_manager(world):
    mm = ModulationManager(SimpleNamespace())
    z = world.syn1.controllers_dict["cutoff"]
    assert mui.ControllerModulation(mm, z).new_lfo() == (None, None)
    mm.stop()


def test_add_modulator_destination_no_one_or_several_modulation_chains(world):
    z = world.syn1.controllers_dict["cutoff"]
    # one modulation chain: that one, nothing to ask
    assert mui.modulator_destinations(world.cm, z) == [("Mods", 3)]
    # several: the current one first, then a new one
    world.cm.chains[5] = Chain(5, "Wobble", [], modulation=True)
    world.cm.current_modulation = 5
    assert mui.modulator_destinations(world.cm, z) == [("Wobble", 5), ("Mods", 3), ("New modulation chain...", None)]
    # the same title: told apart by their modulators
    world.cm.chains[5].title = "Mods"
    assert mui.modulator_destinations(world.cm, z) == [("Mods (empty)", 5), ("Mods (LFO 1, MIDI CC 1)", 3),
                                                       ("New modulation chain...", None)]
    # none: a new one
    del world.cm.chains[5]
    world.cm.chains[3].modulation = False
    assert mui.modulator_destinations(world.cm, z) == [("New modulation chain", None)]


def test_add_modulator_destinations_with_local_modulators(world, monkeypatch):
    """Chains that take local modulators (docs/modulation.md "Local modulators"): the controller's own
    chain first, alone without modulation chains"""
    for c in world.cm.chains.values():
        monkeypatch.setattr(c, "takes_modulators", lambda: True, raising=False)
        monkeypatch.setattr(c, "takes_local_modulators", lambda c=c: not c.modulation, raising=False)
    z = world.syn1.controllers_dict["cutoff"]
    assert mui.modulator_destinations(world.cm, z) == [("In this chain", 1), ("Mods", 3),
                                                       ("New modulation chain...", None)]
    world.cm.chains[3].modulation = False
    assert mui.modulator_destinations(world.cm, z) == [("In this chain", 1)]
    # a modulation chain's modulator's controller: its own chain
    world.cm.chains[3].modulation = True
    lfo_proc = world.cm.processors[30]
    lfo_proc.controllers_dict["rate"] = Controller(lfo_proc.engine, "rate", {"value_min": 0.0, "value_max": 1.0})
    lfo_proc.controllers_dict["rate"].processor = lfo_proc
    assert mui.modulator_destinations(world.cm, lfo_proc.controllers_dict["rate"]) == [("In this chain", 3)]


def test_move_destinations(world, monkeypatch):
    for c in world.cm.chains.values():
        monkeypatch.setattr(c, "takes_local_modulators", lambda c=c: not c.modulation, raising=False)
    lfo_proc = world.cm.processors[30]
    lfo_proc.type = "Modulator"
    # a modulation chain's modulator: the instrument chains
    assert mui.move_destinations(world.cm, lfo_proc) == [("Lead", 1), ("Bass", 2)]
    # a local modulator: the modulation chains, a new one
    local = Proc(40, 1, "LFO 2", [])
    local.type = "Modulator"
    world.cm.chains[1].procs.append(local)
    local.chain = world.cm.chains[1]
    assert mui.move_destinations(world.cm, local) == [("Mods", 3), ("New modulation chain...", None)]
    # not a modulator, the strip
    assert mui.move_destinations(world.cm, world.syn1) == []
    lfo_proc.eng_code = "MM"
    assert mui.move_destinations(world.cm, lfo_proc) == []


def test_modulator_outputs_main_output_first(world):
    proc = Proc(40, 3, "MIDI Note 1", [])
    proc.zm_model = SimpleNamespace(outputs=("gate", "velocity", "pitch", "aftertouch"))
    for out in ("aftertouch", "pitch", "gate", "velocity"):
        s = ModulationSource(f"zm:40:{out}", f"MIDI Note 1: {out}", False, proc)
        s.output = out
        world.mm.register_source(s)
    assert [s.id for s in mui.modulator_outputs(world.mm, proc)] == \
        ["zm:40:gate", "zm:40:velocity", "zm:40:pitch", "zm:40:aftertouch"]
    assert mui.modulator_outputs(world.mm, world.syn1) == []
    assert mui.modulator_outputs(None, proc) == []


def test_modulator_outputs_cv_outputs_in_port_order(world, monkeypatch):
    from zyngine.zynthian_modulation import PortSource
    proc = Proc(41, 3, "AMS LFO", [])
    for port in ("rect", "sine", "tri"):
        world.mm.register_source(PortSource(PortSource.make_id(41, port), "cv", 41, port, owner=proc))
    monkeypatch.setattr(world.mm, "renderer_running", lambda: True)
    monkeypatch.setattr(world.mm, "refresh_port_sources", lambda: None)
    monkeypatch.setattr(world.mm, "_mod_ports", lambda pid: {"cv_out": [{"symbol": "sine"}, {"symbol": "tri"},
                                                                        {"symbol": "rect"}]})
    assert [s.port for s in mui.modulator_outputs(world.mm, proc)] == ["sine", "tri", "rect"]
    # without the renderer: no plugin ports
    monkeypatch.setattr(world.mm, "renderer_running", lambda: False)
    assert mui.modulator_outputs(world.mm, proc) == []


def test_binding_refusal_says_why(world):
    z = world.syn1.controllers_dict["cutoff"]
    assert mui.binding_refusal(world.mm, world.mm.get_source(world.lfo), z) == ""
    cv = SimpleNamespace(id="proc:30:cv", native=True, kind="cv", owner=None, bipolar=True)
    assert "renderer" in mui.binding_refusal(world.mm, cv, z)


def test_unsupported_controller_says_why(world):
    z = world.syn1.controllers_dict["reso"]
    z.engine = Engine("Aeolus", supports=False)
    d = mui.ControllerModulation(world.mm, z)
    assert not d.supported and "Aeolus" in d.reason
    assert d.add(world.lfo) is None
    trig = Controller(Engine(), "t", {"is_trigger": True, "value_min": 0, "value_max": 127})
    assert "trigger" in mui.unsupported_reason(trig)


def test_dormant_binding_names_its_lane(world):
    z = world.syn1.controllers_dict["cutoff"]
    d = mui.ControllerModulation(world.mm, z)
    d.add("proc:10:1.1.output")
    world.mm.unregister_source("proc:10:1.1.output")
    info = d.infos()[0]
    # (its processor still there: named with it)
    assert not info["present"] and info["name"] == "Send LFO: 1.1.output (away)"


def test_indicator_follows_the_effective_value(world):
    z = world.syn1.controllers_dict["cutoff"]
    assert mui.indicator(world.mm, z) == (False, -1.0)
    world.mm.add_binding("proc:10:1.1.output", z, depth=0.5)
    assert mui.indicator(world.mm, z) == (True, -1.0)       # bound, no value yet
    world.mm.get_source("proc:10:1.1.output").push(1.0)
    world.mm.tick(0.0)
    bound, f = mui.indicator(world.mm, z)
    assert bound and f == pytest.approx(1.0, abs=0.01) and z.value == 50.0
    world.mm.get_source("proc:10:1.1.output").push(-0.5)
    world.mm.tick(0.01)
    assert mui.indicator(world.mm, z)[1] == pytest.approx(0.25, abs=0.01)


# ---------------------------------------------------------------------------
# Learn modulation
# ---------------------------------------------------------------------------

def _lfo_still(world):
    world.mm.get_source(world.lfo).model.clock.rate = 0.0


def test_learn_target_then_picked_source(world):
    bound = []
    learn = mui.LearnModulation(world.mm, on_bound=lambda b, z: bound.append((b, z)))
    assert learn.start() == mui.LEARN_TARGET and "touch a control" in learn.text()
    z = world.syn1.controllers_dict["cutoff"]
    assert learn.set_target(z) and learn.state == mui.LEARN_SOURCE and learn.chain_id == 1
    assert "move a source" in learn.text()
    b = learn.pick_source("proc:20:1.1.gate")
    assert b.source_id == "proc:20:1.1.gate" and b.depth == mui.DEFAULT_DEPTH
    assert learn.state == mui.LEARN_IDLE and bound == [(b, z)]


def test_learn_refuses_an_unsupported_target(world):
    learn = mui.LearnModulation(world.mm)
    learn.start()
    z = world.syn1.controllers_dict["reso"]
    z.engine = Engine("Aeolus", supports=False)
    assert not learn.set_target(z) and learn.state == mui.LEARN_TARGET and "Aeolus" in learn.text()


def test_learn_reverse_lane_then_target(world):
    learn = mui.LearnModulation(world.mm)
    learn.start(source_id="proc:10:1.2.env")
    assert learn.state == mui.LEARN_TARGET
    assert "Bind Send LFO: env" in learn.text(lambda sid: mui.source_name(world.mm, sid))
    z = world.syn2.controllers_dict["cutoff"]
    assert learn.set_target(z)
    assert learn.state == mui.LEARN_IDLE
    assert [(b.source_id, b.proc_id, b.symbol) for b in world.mm.bindings] == [("proc:10:1.2.env", 21, "cutoff")]


def test_learn_midi_cc_as_source(world):
    learn = mui.LearnModulation(world.mm)
    z = world.syn1.controllers_dict["cutoff"]
    learn.start(target=z)
    assert learn.state == mui.LEARN_SOURCE
    b = learn.midi_cc(2, 21, 64)
    src = world.mm.get_source(b.source_id)
    # a ZM MIDI CC modulator, made in the current modulation chain, its value the CC's
    assert world.cm.added == [("CC", None, {"cc": 21, "channel": 3})]
    assert src.kind == "zm_cc" and (src.model.cc, src.model.chan) == (21, 2) and learn.state == mui.LEARN_IDLE
    assert src.owner.chain is world.cm.chains[3] and src.get_value(0) == pytest.approx(64 / 127)
    # an existing one is reused
    learn.start(target=world.syn2.controllers_dict["cutoff"])
    assert learn.midi_cc(0, 74, 1).source_id == world.cc
    assert len(world.cm.added) == 1


def _feed(learn, t0, values, dt=0.05):
    """poll the learn mode with source values per step: values(i) -> {id: value}"""
    t = t0
    for i in range(len(values)):
        for sid, v in values[i].items():
            learn.manager.get_source(sid).push(v)
        r = learn.poll(t)
        t += dt
        if r is not None:
            return r, t
    return None, t


def test_learn_auto_picks_the_one_moving_lane(world):
    _lfo_still(world)
    learn = mui.LearnModulation(world.mm)
    learn.start(target=world.syn1.controllers_dict["cutoff"])
    # Send LFO's output moves, the others stay
    steps = [{"proc:10:1.1.output": (i % 10) / 5 - 1, "proc:10:1.2.env": 0.2, "proc:20:1.1.gate": 0.0}
             for i in range(30)]
    b, t = _feed(learn, 100.0, steps)
    assert b is not None and b.source_id == "proc:10:1.1.output" and learn.state == mui.LEARN_IDLE
    assert t - 100.0 >= learn.tracker.window     # not before the history covers the window


def test_learn_with_two_moving_waits_for_the_one_that_starts(world):
    _lfo_still(world)
    learn = mui.LearnModulation(world.mm)
    learn.start(target=world.syn1.controllers_dict["cutoff"])
    # two move from the start: no pick, the list decides ...
    both = [{"proc:10:1.1.output": (i % 10) / 5 - 1, "proc:20:1.1.gate": (i % 2) * 1.0, "proc:10:1.2.env": 0.3}
            for i in range(20)]
    b, t = _feed(learn, 0.0, both)
    assert b is None and learn.state == mui.LEARN_SOURCE
    assert learn.candidates() == {"proc:10:1.1.output", "proc:20:1.1.gate"}
    # ... until a third one starts moving (the one the user moves)
    third = [dict(both[i % 20], **{"proc:10:1.2.env": 0.3 + 0.05 * i}) for i in range(20)]
    b, t = _feed(learn, t, third)
    assert b is not None and b.source_id == "proc:10:1.2.env"


def test_learn_stop_and_no_pick_without_movement(world):
    _lfo_still(world)
    learn = mui.LearnModulation(world.mm)
    learn.start(target=world.syn1.controllers_dict["cutoff"])
    still = [{"proc:10:1.1.output": 0.1, "proc:10:1.2.env": 0.2, "proc:20:1.1.gate": 0.0}] * 30
    b, _ = _feed(learn, 0.0, still)
    assert b is None and learn.state == mui.LEARN_SOURCE
    learn.stop()
    assert not learn.active and world.mm.bindings == ()


def test_tracker_moving_scales_by_range(world):
    tr = mui.SourceTracker(world.mm, window=0.5, threshold=0.04)
    src = world.mm.get_source("proc:10:1.1.output")     # bipolar: span 2
    for i, v in enumerate((0.0, 0.05, 0.0, 0.05)):
        src.push(v)
        tr.sample(i * 0.1)
    assert not tr.is_moving(src.id)     # 0.05 of 2 = 2.5 %
    src.push(0.3)
    tr.sample(0.4)
    assert tr.is_moving(src.id) and tr.latest(src.id) == 0.3

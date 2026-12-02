"""The learn UX of modulation, UI independent (zyngui.zynthian_modulation_ui; docs/modulation.md
"UX"): the cells' indicator, sources listed per chain, a controller's bindings through the UI
model (add, depth, mode, remove, new LFO), the learn modulation state machine (target then
source, reverse, MIDI CC, auto-pick of a moving lane), a source processor's lanes page."""

from types import SimpleNamespace

import pytest

from zyngine.zynthian_controller import zynthian_controller as Controller
from zyngine.zynthian_modulation import ModulationManager, ModulationSource
from zyngui import zynthian_modulation_ui as mui
from zyngui import zynthian_electra_model as em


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
    def __init__(self, chain_id, title, procs):
        self.chain_id = chain_id
        self.title = title
        self.procs = procs
        self.midi_chan = chain_id - 1
        self.zctrl_pages = None

    def get_title(self):
        return self.title

    def get_processors(self):
        return self.procs


@pytest.fixture
def world():
    """Two chains: 1 "Lead" (an Electra source with two lanes, a synth), 2 "Bass" (a source with a
    lane, a synth); an LFO and a MIDI CC source"""
    src_engine = Engine("Electra")
    src_engine.provides_modulation_sources = True
    src1 = Proc(10, 1, "Send LFO", ["e1"], src_engine)
    syn1 = Proc(11, 1, "Nekobi", ["cutoff", "reso"])
    src2 = Proc(20, 2, "Euclidean", ["e2"], src_engine)
    syn2 = Proc(21, 2, "Bass", ["cutoff"])
    chains = {1: Chain(1, "Lead", [src1, syn1]), 2: Chain(2, "Bass", [src2, syn2])}
    procs = {p.id: p for p in (src1, syn1, src2, syn2)}
    cm = SimpleNamespace(chains=chains, processors=procs)
    sm = SimpleNamespace(chain_manager=cm)
    mm = ModulationManager(sm)
    mm.register_source(ModulationSource("proc:10:1.1.output", "Send LFO: output", True, src1))
    mm.register_source(ModulationSource("proc:10:1.2.env", "Send LFO: env", False, src1))
    mm.register_source(ModulationSource("proc:20:1.1.gate", "Euclidean: gate", False, src2))
    lfo = mm.add_lfo(rate=1.0)
    cc = mm.add_midi_cc_source(74, 0)
    yield SimpleNamespace(mm=mm, cm=cm, src1=src1, syn1=syn1, src2=src2, syn2=syn2, lfo=lfo, cc=cc)
    mm.stop()


# ---------------------------------------------------------------------------
# Sources per chain, lanes
# ---------------------------------------------------------------------------

def test_sources_listed_per_chain_this_chain_first(world):
    entries = mui.list_sources(world.mm, 1, chain_manager=world.cm)
    assert [e["id"] for e in entries] == ["proc:10:1.1.output", "proc:10:1.2.env", "proc:20:1.1.gate",
                                          world.lfo, world.cc]
    assert [e["group"] for e in entries] == ["chain", "chain", "other", "lfo", "midi_cc"]
    assert entries[0]["groupName"] == "This chain" and entries[2]["groupName"] == "Bass"
    # from the other chain's point of view
    entries = mui.list_sources(world.mm, 2, chain_manager=world.cm)
    assert entries[0]["id"] == "proc:20:1.1.gate" and entries[0]["group"] == "chain"
    assert entries[1]["group"] == "other" and entries[1]["groupName"] == "Lead"


def test_lanes_of_a_source_processor(world):
    assert [s.id for s in mui.lanes_of(world.mm, world.src1)] == ["proc:10:1.1.output", "proc:10:1.2.env"]
    assert mui.lanes_of(world.mm, world.syn1) == []
    assert mui.provides_lanes(world.src1) and not mui.provides_lanes(world.syn1)


def test_target_choices_are_the_modulatable_controllers(world):
    world.syn1.controllers_dict["reso"].engine = Engine(supports=False)
    choices = mui.target_choices([world.src1, world.syn1])
    assert [(p.name, [z.symbol for z in zs]) for p, zs in choices] == [("Send LFO", ["e1"]), ("Nekobi", ["cutoff"])]


def test_electra_model_has_a_lanes_page_for_a_source_processor(world):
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
    assert [i["name"] for i in infos] == ["Send LFO: output", "LFO lfo1"]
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


def test_a_new_lfo_is_bound(world):
    z = world.syn1.controllers_dict["cutoff"]
    sid, b = mui.ControllerModulation(world.mm, z).new_lfo()
    assert sid == "lfo2" and b.source_id == sid and world.mm.get_source(sid).kind == "lfo"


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
    assert not info["present"] and info["name"] == "1.1.output (away)"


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
    world.mm.get_source(world.lfo).configure(rate=0.0)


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
    assert src.kind == "midi_cc" and (src.cc, src.chan) == (21, 2) and learn.state == mui.LEARN_IDLE
    # an existing CC source is reused
    learn.start(target=world.syn2.controllers_dict["cutoff"])
    assert learn.midi_cc(0, 74, 1).source_id == world.cc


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

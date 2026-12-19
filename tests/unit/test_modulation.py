"""Modulation bindings on controllers (docs/modulation.md): base vs effective value per controller
kind, the engines' send paths, the echo trap, the scheduler's coalescing and per-engine cap, the
sources and the manager's state."""

import sys
import time
import types

import pytest

from zyngine.zynthian_controller import zynthian_controller as Controller
from tests.unit.zm_helpers import lfo_source, cc_source


def mod():
    import zyngine.zynthian_modulation  # noqa: F401
    return sys.modules["zyngine.zynthian_modulation"]


class FakeEngine:
    """Sends get_send_value(), like a migrated engine; records (symbol, value) per send"""

    supports_modulation = True
    modulation_max_sends_per_tick = 8
    name = "fake"

    def __init__(self, cap=8):
        self.sent = []
        self.batches = []
        self.modulation_max_sends_per_tick = cap

    def zctrl_supports_modulation(self, zctrl):
        return self.supports_modulation

    def send_controller_value(self, zctrl):
        self.sent.append((zctrl.symbol, zctrl.get_send_value()))

    def send_modulated_values(self, zctrls):
        self.batches.append([z.symbol for z in zctrls])
        for z in zctrls:
            z.send_effective()


def make(options=None, engine=None, symbol="ctl"):
    return Controller(engine, symbol, options)


# ---------------------------------------------------------------------------
# Base vs effective, per controller kind
# ---------------------------------------------------------------------------

def test_unmodulated_send_value_is_the_base():
    c = make({"value_min": 0.0, "value_max": 1.0, "value": 0.3})
    assert not c.is_modulated()
    assert c.get_send_value() == 0.3


def test_float_offset_moves_the_effective_value_not_the_base():
    c = make({"value_min": 0.0, "value_max": 2.0, "value": 0.5})
    c.mod_offset = 0.25
    assert c.get_send_value() == pytest.approx(1.0)
    assert c.value == 0.5


@pytest.mark.parametrize("offset,expected", [(1.0, 2.0), (-1.0, 0.0), (0.9, 2.0), (-0.3, 0.0)])
def test_effective_value_is_clamped_to_the_range(offset, expected):
    c = make({"value_min": 0.0, "value_max": 2.0, "value": 0.5})
    c.mod_offset = offset
    assert c.get_send_value() == pytest.approx(expected)


def test_limits_restrict_the_effective_value():
    c = make({"value_min": 0.0, "value_max": 100.0, "value": 50.0})
    c.mod_offset = 0.5
    c.mod_limits = (0.2, 0.7)
    assert c.get_send_value() == pytest.approx(70.0)
    c.mod_offset = -0.5
    assert c.get_send_value() == pytest.approx(20.0)


def test_integer_effective_value_is_rounded():
    c = make({"value_min": 0, "value_max": 10, "value": 5})
    c.mod_offset = 0.14
    assert c.get_send_value() == 6
    assert isinstance(c.get_send_value(), int)


def test_logarithmic_moves_in_log_scale():
    c = make({"value_min": 20.0, "value_max": 20000.0, "value": 20.0, "is_logarithmic": True})
    assert c.value2pos(20.0) == pytest.approx(0.0)
    assert c.value2pos(20000.0) == pytest.approx(1.0)
    c.mod_offset = 0.0
    assert c.get_send_value() == pytest.approx(20.0)
    c.mod_offset = 1.0
    assert c.get_send_value() == pytest.approx(20000.0)
    # Round trip in the middle
    pos = c.value2pos(1000.0)
    assert c.pos2value(pos) == pytest.approx(1000.0)
    c.value = 1000.0
    c.mod_offset = 0.1
    assert c.get_send_value() > 1000.0
    c.mod_offset = -0.1
    assert c.get_send_value() < 1000.0


def test_enum_moves_by_positions():
    c = make({"labels": ["a", "b", "c", "d"], "value": 0})
    c.set_value("b", False)
    c.mod_offset = 1 / 3
    assert c.get_value2label(c.get_send_value()) == "c"
    c.mod_offset = 1.0
    assert c.get_value2label(c.get_send_value()) == "d"
    c.mod_offset = -0.1  # less than half a step: stays
    assert c.get_value2label(c.get_send_value()) == "b"


def test_enum_with_reversed_ticks_moves_in_value_order():
    c = make({"labels": ["hi", "mid", "lo"], "ticks": [100, 50, 0], "value": 50})
    c.mod_offset = 0.5
    assert c.get_send_value() == 100
    c.mod_offset = -0.5
    assert c.get_send_value() == 0


def test_toggle_flips_past_half():
    c = make({"value_min": 0, "value_max": 1, "is_toggle": True, "value": 0})
    c.mod_offset = 0.4
    assert c.get_send_value() == 0
    c.mod_offset = 0.6
    assert c.get_send_value() == 1


def test_supports_modulation_per_kind():
    e = FakeEngine()
    assert make({"value_min": 0.0, "value_max": 1.0}, e).supports_modulation()
    assert not make({"value_min": 0.0, "value_max": 1.0}).supports_modulation()  # no engine
    assert not make({"is_path": True}, e).supports_modulation()
    assert not make({"labels": ["go"]}, e).supports_modulation()  # trigger
    e.supports_modulation = False
    assert not make({"value_min": 0.0, "value_max": 1.0}, e).supports_modulation()


# ---------------------------------------------------------------------------
# Send paths
# ---------------------------------------------------------------------------

def test_set_value_while_modulated_sends_base_plus_offset():
    e = FakeEngine()
    c = make({"value_min": 0.0, "value_max": 1.0, "value": 0.2}, e)
    c.mod_offset = 0.3
    c.set_value(0.4)
    assert c.value == 0.4
    assert e.sent[-1] == ("ctl", pytest.approx(0.7))


def test_send_effective_keeps_base_and_skips_device_feedback():
    e = FakeEngine()
    c = make({"value_min": 0.0, "value_max": 1.0, "value": 0.2}, e)
    fb = []
    c.feedback = types.SimpleNamespace(value_changed=lambda z: fb.append(z.value))
    c.mod_offset = 0.5
    c.send_effective()
    assert e.sent == [("ctl", pytest.approx(0.7))]
    assert c.value == 0.2 and fb == []
    assert c.mod_last_sent == pytest.approx(0.7)


def test_midi_cc_value_shown_is_the_base_the_sent_one_effective():
    c = make({"value_min": 0, "value_max": 127, "value": 10})
    c.mod_offset = 0.5
    assert c.get_ctrl_midi_val() == 10
    assert c.get_ctrl_midi_send_val() == 74  # 10 + 63.5, rounded


def test_osc_send_value_is_effective():
    c = make({"value_min": 0.0, "value_max": 1.0, "value": 0.25})
    c.mod_offset = 0.25
    assert c.get_ctrl_osc_val() == 0.25
    assert c.get_ctrl_osc_send_val() == pytest.approx(0.5)


def test_generic_fallback_engine_supports_osc_and_midi_cc_controllers(zyncore):
    """An engine without its own send_controller_value uses the controller's OSC/MIDI CC path:
    migrated, so modulation is offered there; engines with their own send path aren't, unless
    they say so"""
    from zyngine.zynthian_engine import zynthian_engine

    class Generic(zynthian_engine):
        def __init__(self):
            pass

    class Own(zynthian_engine):
        def __init__(self):
            pass

        def send_controller_value(self, zctrl):
            pass

    g, o = Generic(), Own()
    assert make({"midi_cc": 7, "value_max": 127}, g).supports_modulation()
    assert not make({"value_max": 127}, g).supports_modulation()  # nothing to send with
    assert not make({"midi_cc": 7, "value_max": 127}, o).supports_modulation()
    o.supports_modulation = True
    assert make({"midi_cc": 7, "value_max": 127}, o).supports_modulation()


def test_generic_midi_cc_fallback_sends_the_effective_value(zyncore):
    from zyngine.zynthian_engine import zynthian_engine

    class Generic(zynthian_engine):
        def __init__(self):
            pass

    c = make({"midi_cc": 7, "midi_chan": 0, "value_min": 0, "value_max": 127, "value": 20}, Generic())
    sent = []
    c.send_midi_cc = lambda mval=None: sent.append(mval)
    c.mod_offset = 0.5
    c.send_effective()
    assert sent == [83]


def test_migrated_engines_declare_support():
    from zyngine import zynthian_engine_jalv as _  # noqa: F401
    jalv = sys.modules["zyngine.zynthian_engine_jalv"]
    from zyngine import zynthian_engine_fluidsynth as _f  # noqa: F401
    from zyngine import zynthian_engine_zynaddsubfx as _z  # noqa: F401
    from zyngine import zynthian_engine_setbfree as _s  # noqa: F401
    from zyngine import zynthian_engine_aeolus as _a  # noqa: F401
    assert jalv.zynthian_engine_jalv.supports_modulation is True
    assert sys.modules["zyngine.zynthian_engine_fluidsynth"].zynthian_engine_fluidsynth.supports_modulation is True
    assert sys.modules["zyngine.zynthian_engine_zynaddsubfx"].zynthian_engine_zynaddsubfx.supports_modulation is True
    assert sys.modules["zyngine.zynthian_engine_setbfree"].zynthian_engine_setbfree.supports_modulation is True
    # Not migrated: its own send path reads zctrl.value
    aeolus = sys.modules["zyngine.zynthian_engine_aeolus"].zynthian_engine_aeolus
    assert not aeolus.zctrl_supports_modulation(aeolus.__new__(aeolus), make({"midi_cc": 1}))


# ---------------------------------------------------------------------------
# jalv: commands and the echo trap
# ---------------------------------------------------------------------------

class StdinRecorder:
    def __init__(self):
        self.lines = []

    def writelines(self, lines):
        for chunk in lines:
            self.lines.extend(chunk.rstrip("\n").split("\n"))


@pytest.fixture
def jalv_engine():
    import zyngine.zynthian_engine_jalv  # noqa: F401
    jalv = sys.modules["zyngine.zynthian_engine_jalv"]
    engine = jalv.zynthian_engine_jalv.__new__(jalv.zynthian_engine_jalv)
    engine.proc = types.SimpleNamespace(stdin=StdinRecorder())
    engine.name = engine.jackname = "jalv-test"
    zctrl = Controller(engine, "cutoff", {"value_min": 0.0, "value_max": 1.0, "value": 0.5})
    zctrl.graph_path = 3
    engine.lv2_zctrl_dict = {"cutoff": zctrl}
    return engine, zctrl


def test_jalv_sends_the_effective_value(jalv_engine):
    engine, zctrl = jalv_engine
    zctrl.mod_offset = 0.25
    engine.send_controller_value(zctrl)
    assert engine.proc.stdin.lines == ["set 3 0.750000"]
    assert zctrl.value == 0.5


def test_jalv_batches_a_ticks_values_in_one_write(jalv_engine):
    engine, zctrl = jalv_engine
    other = Controller(engine, "res", {"value_min": 0.0, "value_max": 1.0, "value": 0.1})
    zctrl.mod_offset = 0.1
    other.mod_offset = 0.2
    writes = []
    engine.proc.stdin.writelines = lambda lines: writes.append(list(lines))
    engine.send_modulated_values([zctrl, other])
    assert writes == [["set 3 0.600000\nres=0.300000\n"]]


def test_jalv_echo_of_a_modulated_value_keeps_the_base(jalv_engine):
    engine, zctrl = jalv_engine
    zctrl.mod_offset = 0.25
    zctrl.send_effective()
    engine.proc_parse_ctrl_value("3#cutoff=0.750000")
    assert zctrl.value == 0.5
    # An echo arriving late (another value sent meanwhile) is ignored too: modulated, no #CTR is the base
    engine.proc_parse_ctrl_value("3#cutoff=0.612345")
    assert zctrl.value == 0.5


def test_jalv_echo_in_flight_after_unbinding_keeps_the_base(jalv_engine):
    engine, zctrl = jalv_engine
    zctrl.mod_offset = 0.25
    zctrl.send_effective()
    zctrl.mod_offset = None
    zctrl.send_effective()  # back to the base
    engine.proc_parse_ctrl_value("3#cutoff=0.750000")
    assert zctrl.value == 0.5


def test_jalv_feedback_of_an_unmodulated_controller_still_sets_the_value(jalv_engine):
    engine, zctrl = jalv_engine
    engine.proc_parse_ctrl_value("3#cutoff=0.25")
    assert zctrl.value == 0.25
    # After the hold time a modulation leaves, plugin feedback works again
    zctrl.mod_offset = 0.1
    zctrl.send_effective()
    zctrl.mod_offset = None
    zctrl.mod_fb_hold_ts = time.monotonic() - 1
    engine.proc_parse_ctrl_value("3#cutoff=0.8")
    assert zctrl.value == 0.8


# ---------------------------------------------------------------------------
# The manager: sources, bindings, the tick
# ---------------------------------------------------------------------------

class World:
    """A state manager stand-in: processors with controllers"""

    def __init__(self):
        self.chain_manager = types.SimpleNamespace(processors={})

    def add(self, proc_id, engine, chain_id=1, **zctrls):
        proc = types.SimpleNamespace(id=proc_id, chain_id=chain_id, controllers_dict={})
        for symbol, options in zctrls.items():
            z = Controller(engine, symbol, dict(options))
            z.processor = proc
            proc.controllers_dict[symbol] = z
        self.chain_manager.processors[proc_id] = proc
        return proc


@pytest.fixture
def world():
    return World()


@pytest.fixture
def manager(world):
    m = mod().ModulationManager(world)
    m._start = lambda: None   # tick by hand
    return m


def fixed_source(m, sid, value, bipolar=True):
    s = mod().ModulationSource(sid, bipolar=bipolar)
    s.push(value)
    m.register_source(s)
    return s


def test_binding_modulates_around_the_base(world, manager):
    e = FakeEngine()
    p = world.add(1, e, cutoff={"value_min": 0.0, "value_max": 1.0, "value": 0.5})
    z = p.controllers_dict["cutoff"]
    src = fixed_source(manager, "s", 0.5)
    assert manager.add_binding("s", z, depth=0.4) is not None
    manager.tick()
    assert z.value == 0.5 and z.is_modulated()
    assert e.sent == [("cutoff", pytest.approx(0.7))]
    assert manager.get_effective_value(z) == pytest.approx(0.7)
    src.push(-1.0)
    manager.tick()
    assert e.sent[-1] == ("cutoff", pytest.approx(0.1))
    # Unchanged source: nothing sent
    manager.tick()
    assert len(e.sent) == 2


def test_bindings_on_one_target_add_up_and_limits_intersect(world, manager):
    e = FakeEngine()
    p = world.add(1, e, cutoff={"value_min": 0.0, "value_max": 100.0, "value": 50.0})
    fixed_source(manager, "a", 1.0)
    fixed_source(manager, "b", 1.0)
    manager.add_binding("a", (1, "cutoff"), depth=0.2)
    manager.add_binding("b", (1, "cutoff"), depth=0.2, hi=0.8)
    manager.tick()
    assert e.sent[-1] == ("cutoff", pytest.approx(80.0))
    assert p.controllers_dict["cutoff"].value == 50.0


def test_removing_the_binding_sends_the_base_again(world, manager):
    e = FakeEngine()
    p = world.add(1, e, cutoff={"value_min": 0.0, "value_max": 1.0, "value": 0.5})
    fixed_source(manager, "s", 1.0)
    b = manager.add_binding("s", (1, "cutoff"), depth=0.25)
    manager.tick()
    manager.remove_binding(b)
    manager.tick()
    z = p.controllers_dict["cutoff"]
    assert not z.is_modulated()
    assert e.sent == [("cutoff", pytest.approx(0.75)), ("cutoff", 0.5)]


def test_set_mode_sets_the_base_like_a_learned_cc(world, manager):
    e = FakeEngine()
    p = world.add(1, e, level={"value_min": 0, "value_max": 100, "value": 0})
    src = fixed_source(manager, "cc", 0.5, bipolar=False)
    manager.add_binding("cc", (1, "level"), mode="set", lo=0.0, hi=0.5)
    manager.tick()
    z = p.controllers_dict["level"]
    assert z.value == 25 and not z.is_modulated()
    src.push(1.0)
    manager.tick()
    assert z.value == 50


def test_unsupported_target_is_refused(world, manager):
    e = FakeEngine()
    e.supports_modulation = False
    world.add(1, e, cutoff={"value_min": 0.0, "value_max": 1.0})
    fixed_source(manager, "s", 1.0)
    assert manager.add_binding("s", (1, "cutoff")) is None
    assert manager.get_bindings() == []


def test_integer_target_sends_only_when_the_effective_value_changes(world, manager):
    e = FakeEngine()
    world.add(1, e, steps={"value_min": 0, "value_max": 10, "value": 5})
    src = fixed_source(manager, "s", 0.0)
    manager.add_binding("s", (1, "steps"), depth=1.0)
    for v in (0.01, 0.02, 0.03, 0.04):
        src.push(v)
        manager.tick()
    assert e.sent == []          # still 5: nothing to send
    src.push(0.1)
    manager.tick()
    assert e.sent == [("steps", 6)]


def test_fast_source_is_coalesced_to_one_send_per_tick(world, manager):
    e = FakeEngine()
    world.add(1, e, cutoff={"value_min": 0.0, "value_max": 1.0, "value": 0.5})
    src = fixed_source(manager, "s", 0.0)
    manager.add_binding("s", (1, "cutoff"), depth=0.5)
    for i in range(10):          # a lane at 1 kHz between two ticks
        src.push(i / 10)
    manager.tick()
    assert e.sent == [("cutoff", pytest.approx(0.5 + 0.5 * 0.9))]


def test_sends_are_capped_per_engine_and_all_targets_get_their_turn(world, manager):
    e = FakeEngine(cap=4)
    other = FakeEngine(cap=4)
    world.add(1, e, **{f"p{i}": {"value_min": 0.0, "value_max": 1.0, "value": 0.0} for i in range(10)})
    world.add(2, other, q={"value_min": 0.0, "value_max": 1.0, "value": 0.0})
    src = fixed_source(manager, "s", 1.0)
    for i in range(10):
        manager.add_binding("s", (1, f"p{i}"), depth=0.5)
    manager.add_binding("s", (2, "q"), depth=0.5)
    manager.tick()
    assert [len(b) for b in e.batches] == [4]
    assert other.batches == [["q"]]          # its own budget
    src.push(0.5)                            # changes meanwhile: the waiting ones get the latest value
    manager.tick()
    manager.tick()
    manager.tick()
    sent = {}
    for sym, val in e.sent:
        sent[sym] = val
    assert set(sent) == {f"p{i}" for i in range(10)}
    assert all(len(b) <= 4 for b in e.batches)
    # p8, p9 waited past the source change: they went with 0.25, not 0.5
    assert sent["p9"] == pytest.approx(0.25)


def test_binding_follows_a_regenerated_controller(world, manager):
    """Engines that rebuild their controllers (sfizz on preset load) get a new zctrl object: the
    binding resolves it by (processor id, symbol)"""
    e = FakeEngine()
    p = world.add(1, e, cutoff={"value_min": 0.0, "value_max": 1.0, "value": 0.5})
    fixed_source(manager, "s", 1.0)
    manager.add_binding("s", (1, "cutoff"), depth=0.25)
    manager.tick()
    new = Controller(e, "cutoff", {"value_min": 0.0, "value_max": 1.0, "value": 0.4})
    new.processor = p
    p.controllers_dict["cutoff"] = new
    manager.tick()
    assert new.is_modulated()
    assert e.sent[-1] == ("cutoff", pytest.approx(0.65))


def test_remove_processor_drops_its_bindings_and_sources(world, manager):
    e = FakeEngine()
    p = world.add(1, e, cutoff={"value_min": 0.0, "value_max": 1.0})
    world.add(2, e, cutoff={"value_min": 0.0, "value_max": 1.0})
    lane = mod().ModulationSource("proc:1:lane1", owner=p)
    manager.register_source(lane)
    manager.add_binding("proc:1:lane1", (2, "cutoff"))
    manager.add_binding("proc:1:lane1", (1, "cutoff"))
    manager.remove_processor(1)
    assert [(b.proc_id, b.symbol) for b in manager.get_bindings()] == [(2, "cutoff")]
    assert manager.get_source("proc:1:lane1") is None


def test_midi_cc_source_drives_its_value(manager):
    # (a ZM MIDI CC: tests/unit/test_zm_modulators.py has the engine's)
    src = cc_source(manager, "cc1", 74, chan=2)
    manager.midi_event(0, 0xB, 3, 74, 127)      # another channel
    assert src.get_value(0) is None
    manager.midi_event(0, 0xB, 2, 74, 127)
    assert src.get_value(0) == 1.0
    any_chan = cc_source(manager, "cc2", 1)
    manager.midi_event(5, 0xB, 9, 1, 0)
    assert any_chan.get_value(0) == 0.0
    manager.remove_midi_listener(any_chan)
    manager.midi_event(5, 0xB, 9, 1, 127)
    assert any_chan.get_value(0) == 0.0


def test_state_round_trip(world, manager):
    e = FakeEngine()
    world.add(1, e, cutoff={"value_min": 0.0, "value_max": 1.0})
    world.add(2, e, cutoff={"value_min": 0.0, "value_max": 1.0})
    lfo = lfo_source(manager, "zm:5:out", rate=2.0, shape="triangle").id
    cc = cc_source(manager, "zm:6:out", 11, chan=0).id
    manager.add_binding(lfo, (1, "cutoff"), depth=-0.3, curve="exp", lo=0.1, hi=0.9)
    manager.add_binding(cc, (2, "cutoff"), mode="set")
    state = manager.get_state()
    # no sources: their processors bring them back
    assert set(state) == {"bindings"}
    assert state["bindings"][0] == {"source": lfo, "target": [1, "cutoff"], "depth": -0.3, "curve": "exp",
                                    "range": [0.1, 0.9]}
    assert state["bindings"][1] == {"source": cc, "target": [2, "cutoff"], "depth": 0.5, "mode": "set"}
    manager.reset()
    assert manager.get_bindings() == []
    assert len(manager.get_sources()) == 2      # the sources stay with their owners
    manager.set_state(state)
    assert manager.get_state() == state


def test_an_older_state_loads_without_its_built_in_sources(world, manager, caplog):
    """M2 dropped the built-in LFO and MIDI CC sources (no migration): an older ZS3's "sources" key
    is ignored, its bindings to them go quietly (one log line), the others stay"""
    e = FakeEngine()
    world.add(1, e, cutoff={"value_min": 0.0, "value_max": 1.0})
    world.add(2, e, cutoff={"value_min": 0.0, "value_max": 1.0})
    state = {"sources": {"lfo1": {"type": "lfo", "name": "LFO lfo1", "rate": 2.0, "shape": "sine", "phase": 0.0},
                         "cc1": {"type": "midi_cc", "name": "CC74", "cc": 74, "chan": 0, "device": None},
                         "proc:3:out": {"type": "cv", "proc": 3, "port": "out", "range": [-1, 1]}},
             "bindings": [{"source": "lfo1", "target": [1, "cutoff"], "depth": 0.3},
                          {"source": "cc1", "target": [2, "cutoff"], "depth": 0.5, "mode": "set"},
                          {"source": "proc:3:out", "target": [2, "cv:freq"], "depth": 0.1},
                          {"source": "lane", "target": [2, "cutoff"], "depth": 0.2}]}
    with caplog.at_level("INFO"):
        manager.set_state(state)
    assert [(b.source_id, b.proc_id) for b in manager.get_bindings()] == [("proc:3:out", 2), ("lane", 2)]
    assert manager.get_sources() == []
    assert len([r for r in caplog.records if "former built-in" in r.getMessage()]) == 1
    assert set(manager.get_state()) == {"bindings"}


def test_set_state_replaces_only_the_restored_processors_bindings(world, manager):
    e = FakeEngine()
    world.add(1, e, cutoff={"value_min": 0.0, "value_max": 1.0})
    world.add(2, e, cutoff={"value_min": 0.0, "value_max": 1.0})
    lfo = lfo_source(manager).id
    manager.add_binding(lfo, (1, "cutoff"), depth=0.1)
    manager.add_binding(lfo, (2, "cutoff"), depth=0.2)
    state = {"bindings": [{"source": lfo, "target": [1, "cutoff"], "depth": 0.9},
                                         {"source": lfo, "target": [2, "cutoff"], "depth": 0.9}]}
    manager.set_state(state, restored=lambda pid: pid == 1)
    depths = {b.proc_id: b.depth for b in manager.get_bindings()}
    assert depths == {1: 0.9, 2: 0.2}


def test_remap_state_for_a_merged_snapshot():
    state = {"bindings": [{"source": "zm:5:out", "target": [3, "a"], "depth": 0.1},
                          {"source": "proc:3:out", "target": [4, "b"], "depth": 0.1},
                          {"source": "zm:5:gate", "target": [9, "c"], "depth": 0.1}]}
    new = mod().ModulationManager.remap_state(state, {"3": 13, "4": 14, "5": 15})
    assert [b["target"] for b in new["bindings"]] == [[13, "a"], [14, "b"]]
    assert [b["source"] for b in new["bindings"]] == ["zm:15:out", "proc:13:out"]
    assert set(new) == {"bindings"}
    # an older state: its bindings to the built-in sources go
    old = {"sources": {"lfo1": {"type": "lfo"}},
           "bindings": [{"source": "lfo1", "target": [3, "a"], "depth": 0.1},
                        {"source": "proc:3:out", "target": [4, "b"], "depth": 0.1}]}
    new = mod().ModulationManager.remap_state(old, {"3": 13, "4": 14})
    assert [b["source"] for b in new["bindings"]] == ["proc:13:out"] and set(new) == {"bindings"}


def test_scheduler_thread_ticks_at_its_rate_and_idles_without_bindings(world):
    m = mod().ModulationManager(world, tick_rate=100)
    e = FakeEngine()
    world.add(1, e, cutoff={"value_min": 0.0, "value_max": 1.0, "value": 0.5})
    lfo = lfo_source(m, rate=5.0, t0=time.monotonic()).id
    try:
        m.add_binding(lfo, (1, "cutoff"), depth=0.5)
        time.sleep(0.5)
        ticks = m.stats["ticks"]
        assert 25 <= ticks <= 60, ticks
        assert len(e.sent) >= 20
        m.remove_bindings(target=(1, "cutoff"))
        time.sleep(0.1)
        idle = m.stats["ticks"]
        time.sleep(0.2)
        assert m.stats["ticks"] == idle      # idle: no ticks
        assert e.sent[-1] == ("cutoff", 0.5)  # back at the base
    finally:
        m.stop()


# ---------------------------------------------------------------------------
# Timed sources (SampledSource: an Anton lane's timestamped samples, docs/modulation.md
# "Timed sources")
# ---------------------------------------------------------------------------

def test_a_sampled_source_interpolates_between_its_samples():
    s = mod().SampledSource("lane")
    assert s.value_at(0) is None
    s.push_samples([(1000, 0.0), (2000, 1.0), (3000, 0.0)])
    assert s.value_at(1500) == pytest.approx(0.5)
    assert s.value_at(2750) == pytest.approx(0.25)
    assert s.value_at(2000) == pytest.approx(1.0)
    assert s.value_at(500) == 0.0           # before the first: the first
    assert s.value_at(10_000_000) == 0.0    # after the last: held
    assert s.get_value(0) == 0.0            # the latest (a UI's display)
    s.push_samples([(4000, -1.0)])          # the next batch continues the curve
    assert s.value_at(3500) == pytest.approx(-0.5)


def test_a_gap_longer_than_the_max_holds_the_earlier_sample():
    # a sparse sender (a script's pipe.send now and then): its steps stay steps, at their time
    s = mod().SampledSource("lane")
    gap = int(mod().SAMPLE_MAX_GAP * 1e6)
    s.push_samples([(0, 0.0), (gap + 1000, 1.0)])
    assert s.value_at(gap // 2) == 0.0
    assert s.value_at(gap + 1000) == 1.0


def test_a_sampled_source_keeps_only_its_recent_samples():
    s = mod().SampledSource("lane")
    keep = int(mod().SAMPLE_KEEP * 1e6)
    s.push_samples([(t * 1000, t / 1000) for t in range(1000)])   # 1 s at 1 kHz
    times, _values = s._samples
    assert times[-1] - times[0] <= keep and len(times) <= keep // 1000 + 1
    s.push_samples([(times[-1] + 10 * keep, 0.5)])                # a long silence: the newest stays
    assert s._samples == ((times[-1] + 10 * keep,), (0.5,))


def test_a_restart_doesnt_interpolate_across_the_gap():
    s = mod().SampledSource("lane")
    s.push_samples([(1000, 0.0), (2000, 0.2)])
    s.restart()                             # samples lost (the ring overflowed)
    assert s.value_at(1500) == pytest.approx(0.1)   # until the next ones: as it was
    s.push_samples([(9000, 1.0), (10000, 0.8)])
    assert s.value_at(1500) == 1.0          # the old samples are gone: the first new one held
    assert s.value_at(5000) == 1.0          # no ramp from 0.2 across the gap
    assert s.value_at(9500) == pytest.approx(0.9)
    s.push_samples([(500, 0.3)])            # older than the last (another clock): starts over
    assert s._samples == ((500,), (0.3,))


def test_an_untimed_push_is_a_sample_now():
    s = mod().SampledSource("lane")
    before = time.monotonic_ns() // 1000
    s.push(0.7)
    assert s._samples[0][0] >= before and s.value_at(before + 10**9) == 0.7


def test_the_tick_reads_a_timed_source_at_now_minus_the_delay(world, manager):
    e = FakeEngine()
    p = world.add(1, e, cutoff={"value_min": 0.0, "value_max": 1.0, "value": 0.5})
    lane = mod().SampledSource("lane")
    manager.register_source(lane)
    manager.add_binding("lane", (1, "cutoff"), depth=0.5)
    now = 100.0
    delay = mod().SAMPLE_DELAY
    t = int((now - delay) * 1e6)
    # a 1 kHz ramp around t, and a newer sample the tick must not take yet
    lane.push_samples([(t - 1000, 0.0), (t + 1000, 0.4), (int(now * 1e6), 1.0)])
    manager.tick(now)
    assert e.sent == [("cutoff", pytest.approx(0.5 + 0.5 * 0.2))]
    # 10 ms later: between t + 1 ms (0.4) and now (1.0), 9 of 19 ms on
    manager.tick(now + 0.01)
    assert e.sent[-1] == ("cutoff", pytest.approx(0.5 + 0.5 * (0.4 + 0.6 * 9 / 19)))


def test_other_sources_are_read_at_now(world, manager):
    e = FakeEngine()
    world.add(1, e, cutoff={"value_min": 0.0, "value_max": 1.0, "value": 0.5},
              res={"value_min": 0.0, "value_max": 1.0, "value": 0.5})
    lfo = lfo_source(manager, rate=1.0, shape="ramp", t0=0.0).id
    fixed_source(manager, "ext", 0.5)
    assert not manager.get_source(lfo).timed and not manager.get_source("ext").timed
    manager.add_binding(lfo, (1, "cutoff"), depth=0.5)
    manager.add_binding("ext", (1, "res"), depth=0.5)
    manager.tick(0.75)      # the ramp at 0.75 (now, no delay): 0.5
    assert dict(e.sent) == {"cutoff": pytest.approx(0.75), "res": pytest.approx(0.75)}


def test_sources_know_whether_they_are_bound(world, manager):
    # an owner reading only its bound sources' samples (Anton's lane reader, API 14) is told
    # when that changes: bindings added and removed, a source registered for a dormant binding
    world.add(1, FakeEngine(), cutoff={"value_min": 0.0, "value_max": 1.0, "value": 0.5})
    changes = []
    lane = mod().SampledSource("lane")
    lane.on_bound = lambda source: changes.append((source.id, source.bound))
    manager.register_source(lane)
    assert not lane.bound and changes == []
    binding = manager.add_binding("lane", (1, "cutoff"), depth=0.5)
    assert lane.bound and changes == [("lane", True)]
    manager.add_binding("lane", (1, "cutoff"), depth=0.7)          # still bound: no change
    assert changes == [("lane", True)]
    manager.remove_bindings(source_id="lane")
    assert not lane.bound and changes[-1] == ("lane", False)
    # a dormant binding (its source registered later, e.g. after a reload): bound at once
    manager.add_binding("lane2", (1, "cutoff"), depth=0.5)
    again = mod().SampledSource("lane2")
    again.on_bound = lambda source: changes.append((source.id, source.bound))
    manager.register_source(again)
    assert again.bound and changes[-1] == ("lane2", True)
    # unregistered: no longer bound (its binding stays, dormant)
    manager.unregister_source("lane2")
    assert not again.bound and changes[-1] == ("lane2", False)
    assert binding is not None


def test_watch_sources_lasts_watch_time(manager):
    assert not manager.sources_watched()
    manager.watch_sources()
    assert manager.sources_watched()
    assert not manager.sources_watched(time.monotonic() + mod().WATCH_TIME + 0.1)

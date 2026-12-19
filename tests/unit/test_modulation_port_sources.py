"""Plugin port sources in the modulation model (docs/zynmod.md, phase 0): an LV2 CV output ("cv") or
control output ("ctl_out") of a processor. Only the modulation renderer will read them: Python has no
value for them, the tick skips their bindings, the UI doesn't offer them yet. They are stored with
the manager's state and follow their processor."""

import pytest

from tests.unit.zm_helpers import lfo_source

from tests.unit.test_modulation import FakeEngine, World, mod


@pytest.fixture
def world():
    return World()


@pytest.fixture
def manager(world):
    m = mod().ModulationManager(world)
    m._start = lambda: None
    return m


def port_source(kind="cv", proc=7, port="lane_1", **kw):
    return mod().PortSource(mod().PortSource.make_id(proc, port), kind, proc, port, **kw)


def test_ids_and_bipolarity_from_the_range():
    assert port_source().id == "proc:7:lane_1"
    assert port_source().bipolar                                  # no range: -1..1
    assert port_source(range=(-5, 5)).bipolar
    assert not port_source(range=(0, 10)).bipolar
    assert not port_source("ctl_out", 9, "env_out", range=[0.0, 1.0]).bipolar


def test_unknown_kind_is_refused():
    with pytest.raises(ValueError):
        port_source("audio")


def test_state_round_trip(world, manager):
    world.add(3, FakeEngine(), cutoff={"value_min": 0.0, "value_max": 1.0})
    cv = manager.register_source(port_source(range=(-1, 1)))
    ctl = manager.register_source(port_source("ctl_out", 9, "env_out", name="Env"))
    # (refused without the renderer: restored from a state, it waits)
    state = {"bindings": [{"source": cv.id, "target": [3, "cutoff"], "depth": 0.4, "curve": "exp"}]}
    manager.set_state(state)
    # M2: sources aren't stored; refresh_port_sources registers the CV outputs while the renderer runs
    assert manager.get_state() == state
    manager.reset()
    assert manager.get_source(ctl.id) is ctl      # a reset keeps the sources with their owners
    manager.set_state(state)
    assert manager.get_state() == state


def test_the_tick_skips_them(world, manager):
    e = FakeEngine()
    p = world.add(3, e, cutoff={"value_min": 0.0, "value_max": 1.0, "value": 0.5})
    src = manager.register_source(port_source())
    src.push(1.0)       # nothing a renderer-only source would get; still not read by Python
    manager.add_binding(src.id, (3, "cutoff"), depth=0.5)
    manager.tick()
    assert e.sent == [] and not p.controllers_dict["cutoff"].is_modulated()


def test_info_says_native():
    info = port_source(range=(0, 1)).get_info()
    assert info["kind"] == "cv" and info["native"] and info["proc"] == 7 and info["range"] == (0, 1)
    assert not lfo_source().native


def test_not_offered_by_the_source_picker(manager):
    from zyngui.zynthian_modulation_ui import list_sources
    manager.register_source(port_source())
    lfo = lfo_source(manager).id
    assert [e["id"] for e in list_sources(manager)] == [lfo]


def test_remap_state_moves_port_sources_with_their_processor():
    # an older state's "sources" (port sources were stored too) is left out
    state = {"sources": {"proc:3:lane_1": {"type": "cv", "proc": 3, "port": "lane_1"},
                         "proc:9:env": {"type": "ctl_out", "proc": 9, "port": "env"}},
             "bindings": [{"source": "proc:3:lane_1", "target": [4, "b"], "depth": 0.1}]}
    new = mod().ModulationManager.remap_state(state, {"3": 13, "4": 14})
    assert new == {"bindings": [{"source": "proc:13:lane_1", "target": [14, "b"], "depth": 0.1}]}


def test_removing_the_processor_removes_its_port_sources_and_their_bindings(world, manager):
    world.add(3, FakeEngine(), cutoff={"value_min": 0.0, "value_max": 1.0})
    src = manager.register_source(port_source(proc=7))
    manager.add_binding(src.id, (3, "cutoff"))
    manager.remove_processor(7)
    assert manager.get_source(src.id) is None and manager.get_bindings() == []


# ---------------------------------------------------------------------------
# Names (the ids stay): "<processor label>: <port>", processors of one name numbered
# ---------------------------------------------------------------------------

class NamedEngine:
    def __init__(self, subtitle=""):
        self.subtitle = subtitle

    def get_subtitle(self, proc):
        return self.subtitle


def named_proc(world, pid, name, subtitle=""):
    import types
    p = types.SimpleNamespace(id=pid, chain_id=1, controllers_dict={}, engine=NamedEngine(subtitle), name=name)
    p.get_name = lambda: name
    world.chain_manager.processors[pid] = p
    return p


def test_processor_labels_number_the_same_names_by_id(world):
    a = named_proc(world, 12, "AMS LFO")
    b = named_proc(world, 5, "AMS LFO")
    c = named_proc(world, 7, "Lua Sources", subtitle="Basic LFO")      # a Lua Sources processor: its preset
    d = named_proc(world, 9, "Lua Sources", subtitle="Basic LFO")
    e = named_proc(world, 3, "Lua Sources")                             # no preset yet
    labels = mod().processor_labels([a, b, c, d, e])
    assert labels == {5: "AMS LFO", 12: "AMS LFO 2", 7: "Basic LFO", 9: "Basic LFO 2", 3: "Lua Sources"}
    assert mod().processor_labels(world.chain_manager.processors) == labels


def test_port_sources_are_named_with_their_processor(world, manager):
    a = named_proc(world, 5, "AMS LFO")
    b = named_proc(world, 12, "AMS LFO")
    s1 = manager.register_source(port_source(proc=5, port="sine", name="Sine", owner=a))
    s2 = manager.register_source(port_source(proc=12, port="sine", name="Sine", owner=b))
    assert (s1.id, s2.id) == ("proc:5:sine", "proc:12:sine")
    assert (s1.name, s2.name) == ("AMS LFO: Sine", "AMS LFO 2: Sine")
    # a source without an owner keeps its name; ZM-like sources without a short name too
    s3 = manager.register_source(port_source(proc=30, port="x", name="X"))
    assert s3.name == "X"
    lfo = lfo_source(manager)
    assert lfo.short_name is None and lfo.name == "LFO lfo1"


def test_a_lane_is_named_after_its_preset_numbered(world, manager):
    # Lua Sources lanes (SampledSource with a short name): "<preset>: <lane>"
    c = named_proc(world, 7, "Lua Sources", subtitle="Basic LFO")
    d = named_proc(world, 9, "Lua Sources", subtitle="Basic LFO")
    l1 = mod().SampledSource("proc:7:1.1.LFO", name="Basic LFO: LFO", owner=c)
    l2 = mod().SampledSource("proc:9:1.1.LFO", name="Basic LFO: LFO", owner=d)
    l1.short_name = l2.short_name = "LFO"
    manager.register_source(l1)
    manager.register_source(l2)
    assert (l1.name, l2.name) == ("Basic LFO: LFO", "Basic LFO 2: LFO")
    # a preset changed: refresh_source_names names them anew
    d.engine.subtitle = "Euclidean"
    manager.refresh_source_names()
    assert (l1.name, l2.name) == ("Basic LFO: LFO", "Euclidean: LFO")

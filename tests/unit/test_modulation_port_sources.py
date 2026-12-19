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

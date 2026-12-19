"""The modulation manager with the renderer writing jalv's automation rings (docs/zynmod.md, phase 2):
a CV output bound to an ordinary controller of a jalv with an automation ring is configured into
the renderer (the area, a ring target, the binding), never computed by the tick; one writer per
controller (CV sources or Python sources); the base goes to the renderer; the order edge as a route
(autoconnect) unless it would close a loop or the jalv has no order port (then +1 period: the
area's mode 0); a restarted jalv (a new area) re-configures; the fallbacks without the ring or the
renderer; the pickers.

The renderer is a recording stand-in (the real library: tests/native/zynmod/test_tpi.py)."""

import types

import pytest

from tests.unit.zm_helpers import lfo_source

from tests.unit.test_modulation import World, mod
from tests.unit.test_modulation_renderer import CvEngine, FakeRenderer, mon


class RingRenderer(FakeRenderer):
    """FakeRenderer with areas and ring targets"""

    def __init__(self, name="zynmod"):
        super().__init__(name)
        self.areas = {}

    def order_port(self):
        return f"{self.name}:order_out"

    def open_area(self, fd, order_port=None):
        slot = self._free(self.areas, 32)
        self.areas[slot] = {"fd": fd, "order_port": order_port, "mode": -1}
        return slot

    def close_area(self, slot):
        del self.areas[slot]
        for t in [t for t, cfg in self.targets.items() if cfg.get("area") == slot]:
            self.remove_target(t)

    def set_area_order(self, slot, mode):
        self.areas[slot]["mode"] = mode

    def area_info(self, slot):
        return {"slot": slot, "edge": self.areas[slot]["mode"] == 1, "delay": 0}

    def add_tpi_target(self, area, control, zmap, base, flags=0):
        slot = next(i for i in range(32, 128) if i not in self.targets)
        self.targets[slot] = {"map": zmap.key(), "kind": zmap.kind, "base": base, "area": area,
                              "control": control, "flags": flags}
        return slot


class RingEngine(CvEngine):
    """A jalv with an automation ring (zynthian_engine_jalv's timed automation API)"""

    supports_timed_automation = True

    def __init__(self, jackname, cv_in=(), cv_out=(), order=True):
        super().__init__(jackname, cv_in, cv_out)
        self.fd = 40
        self.tpi_generation = 1
        self.order = order
        self.ready = True

    def timed_automation_ready(self):
        return self.ready

    def timed_automation_fd(self):
        return self.fd if self.ready else -1

    def timed_automation_order_port(self):
        return f"{self.jackname}:automation_in" if self.order and self.ready else None

    def timed_target_ok(self, zctrl):
        return zctrl.graph_path is not None and not zctrl.is_path

    def send_timed_values(self, entries):
        self.records = getattr(self, "records", []) + [(z.symbol, *rest) for z, *rest in entries]
        return []


FLOAT = {"value_min": 0.0, "value_max": 1.0, "value": 0.5}


def make_world():
    """The processors of these tests (also test_modulation_renderer_zm's)"""
    w = World()
    synth = RingEngine("SYN-01")
    old = RingEngine("OLD-01", order=False)
    for pid, engine, zctrls in (
            (1, CvEngine("LFO-01", cv_out=[("sine", -1.0, 1.0)]), {}),
            (2, synth, {"cutoff": dict(FLOAT), "res": dict(FLOAT),
                        "wave": {"value_min": 0, "value_max": 1, "value": 0, "is_toggle": True, "is_integer": True},
                        "freq": {"value_min": 20.0, "value_max": 20000.0, "value": 1000.0, "is_logarithmic": True}}),
            (3, old, {"gain": dict(FLOAT)}),
            (4, RingEngine("FX-01", cv_out=[("env", 0.0, 1.0)]), {"mix": dict(FLOAT)})):
        proc = w.add(pid, engine, **zctrls)
        proc.engine = engine
        for i, z in enumerate(proc.controllers_dict.values()):
            z.graph_path = i + 3
    for proc in w.chain_manager.processors.values():
        proc.get_ctrl_screens = lambda: {"main": None}
        proc.get_ctrl_screen = lambda title, proc=proc: list(proc.controllers_dict.values())
    return w


@pytest.fixture
def world():
    return make_world()


@pytest.fixture
def graph():
    return {}


@pytest.fixture
def manager(world, graph):
    m = mod().ModulationManager(world)
    m._start = lambda: None
    m.graph_fn = lambda: graph
    m._request_routes = lambda *a, **k: None
    return m


@pytest.fixture
def renderer(manager):
    r = RingRenderer()
    manager.set_renderer(r)
    return r


def ctl(world, pid, symbol):
    return world.chain_manager.processors[pid].controllers_dict[symbol]


def ring_targets(r):
    return {slot: cfg for slot, cfg in r.targets.items() if "area" in cfg}


# ---------------------------------------------------------------------------
# Configured into the renderer
# ---------------------------------------------------------------------------

def test_a_cv_source_drives_a_jalv_controller_through_its_ring(manager, renderer, world):
    z = ctl(world, 2, "cutoff")
    b = manager.add_binding("proc:1:sine", z, depth=0.3, curve="exp")
    assert b is not None and manager.last_refusal == ""
    assert renderer.areas == {0: {"fd": 40, "order_port": "SYN-01:automation_in", "mode": -1}}
    [(slot, cfg)] = ring_targets(renderer).items()
    assert slot >= 32 and cfg["area"] == 0 and cfg["control"] == z.graph_path and cfg["base"] == 0.5
    assert cfg["flags"] == 0 and cfg["map"][:2] == (0.0, 1.0)
    assert renderer.bindings == {0: dict(src=0, tgt=slot, depth=0.3, curve="exp", mode="modulate", lo=0.0, hi=1.0,
                                         rank=0)}
    # the routes: the CV source into the renderer, its order output to the jalv's order port
    assert manager.get_renderer_routes() == (("LFO-01:sine", "zynmod:cv_in_0"),
                                             ("zynmod:order_out", "SYN-01:automation_in"))
    assert manager.renderer_owns(z) and z.mod_renderer is manager


def test_flags_follow_the_controller_kind(manager, renderer, world):
    from zynlibs.zynmod import zynmod
    for symbol in ("wave", "freq"):
        manager.add_binding("proc:1:sine", ctl(world, 2, symbol), depth=0.5)
    flags = {cfg["control"]: cfg["flags"] for cfg in ring_targets(renderer).values()}
    assert flags == {ctl(world, 2, "wave").graph_path: zynmod.TPI_DISCRETE,
                     ctl(world, 2, "freq").graph_path: zynmod.TPI_LOG}


def test_the_tick_never_computes_ring_bindings(manager, renderer, world):
    z = ctl(world, 2, "cutoff")
    manager.add_binding("proc:1:sine", z, depth=0.5)
    manager.get_source("proc:1:sine")._value = 1.0
    manager.tick()
    assert manager.targets == {} and manager.ring_pending == {} and manager.pending == {}
    assert world.chain_manager.processors[2].engine.sent == []


def test_the_base_goes_to_the_renderer(manager, renderer, world):
    z = ctl(world, 2, "cutoff")
    manager.add_binding("proc:1:sine", z, depth=0.5)
    [slot] = ring_targets(renderer)
    assert manager.renderer_base_changed(z) is True
    z.value = 0.8
    manager.renderer_base_changed(z)
    assert renderer.targets[slot]["base"] == 0.8
    # another controller of the same engine: not the renderer's
    assert manager.renderer_base_changed(ctl(world, 2, "res")) is False


def test_the_monitor_shows_the_effective_value_and_set_bases(manager, renderer, world):
    z = ctl(world, 2, "cutoff")
    manager.add_binding("proc:1:sine", z, depth=0.5)
    [slot] = ring_targets(renderer)
    renderer.mon_targets = {slot: mon(value=0.75, pos=0.75, base=0.5)}
    manager.poll_renderer(force=True)
    assert z.mod_offset == pytest.approx(0.25) and manager.get_effective_value(z) == pytest.approx(0.75)
    assert z.ignore_engine_fb_modulated()
    # a "set" binding: the base it made is kept (shown, stored), not sent back
    r = ctl(world, 2, "res")
    manager.add_binding("proc:1:sine", r, depth=1.0, mode="set")
    rslot = next(s for s, cfg in ring_targets(renderer).items() if cfg["control"] == r.graph_path)
    renderer.mon_targets = {rslot: mon(value=0.9, pos=0.9, base=0.9)}
    calls = len(renderer.calls)
    manager.poll_renderer(force=True)
    assert r.value == 0.9 and r.mod_offset is None and r.is_dirty
    assert not [c for c in renderer.calls[calls:] if c[0] == "base"]


# ---------------------------------------------------------------------------
# One writer per controller
# ---------------------------------------------------------------------------

def test_one_writer_per_controller(manager, renderer, world):
    z = ctl(world, 2, "cutoff")
    lfo = lfo_source(manager).id
    manager.add_binding(lfo, z, depth=0.5)
    assert manager.add_binding("proc:1:sine", z) is None
    assert manager.last_refusal.startswith("a Lua Source lane or another Python source modulates this controller")
    manager.remove_bindings(z)
    assert manager.add_binding("proc:1:sine", z) is not None
    assert manager.add_binding(lfo, z) is None
    assert manager.last_refusal.startswith("the renderer drives this controller")
    # a state with both (restored): the renderer drives it, the tick leaves the LFO's binding alone
    state = {"bindings": [{"source": lfo, "target": [2, "cutoff"], "depth": 0.5},
                                         {"source": "proc:1:sine", "target": [2, "cutoff"], "depth": 0.2}]}
    manager.set_state(state)
    assert len(manager.bindings) == 2 and manager.renderer_owns(z)
    manager.tick()
    assert manager.targets == {} and manager.ring_pending == {}


def test_hand_over_from_the_tick_writes_nothing_more(manager, renderer, world):
    """An LFO drove the controller through the tick (the engine's ring); its binding replaced by a CV
    source's: the tick forgets the target without a release (the renderer's records follow)"""
    z = ctl(world, 2, "cutoff")
    lfo = lfo_source(manager).id
    manager.add_binding(lfo, z, depth=0.5)
    manager.tick()
    assert (2, "cutoff") in manager.targets
    engine = world.chain_manager.processors[2].engine
    records = list(engine.records)
    assert records and engine.sent == []       # (the tick wrote the engine's ring)
    manager.remove_bindings(z)
    manager.add_binding("proc:1:sine", z, depth=0.5)
    manager.tick()
    manager.tick()
    assert manager.targets == {} and manager.pending == {} and manager.ring_pending == {}
    assert engine.records == records and engine.sent == []


def test_removed_binding_gives_the_controller_back(manager, renderer, world):
    z = ctl(world, 2, "cutoff")
    b = manager.add_binding("proc:1:sine", z, depth=0.5)
    z.mod_offset = 0.1
    manager.remove_binding(b)
    assert ring_targets(renderer) == {} and renderer.bindings == {}
    assert not manager.renderer_owns(z) and z.mod_renderer is None and z.mod_offset is None
    assert renderer.areas == {}     # its last target gone: the area too
    assert manager.get_renderer_routes() == ()
    # Python sources again
    assert manager.add_binding(lfo_source(manager).id, z) is not None


# ---------------------------------------------------------------------------
# Graph order: the order edge, loops, jalvs without an order port
# ---------------------------------------------------------------------------

def test_a_loop_gets_no_order_edge_but_is_rendered(manager, renderer, world, graph):
    """FX-01's CV output modulates SYN-01, whose audio feeds FX-01: an edge zynmod => SYN-01 would
    close a loop. The binding is rendered without it: +1 period (the area's mode 0), no route"""
    graph.update({"SYN-01": {"FX-01"}})
    z = ctl(world, 2, "cutoff")
    assert manager.add_binding("proc:4:env", z) is not None
    assert renderer.areas[0]["mode"] == 0
    assert ("zynmod:order_out", "SYN-01:automation_in") not in manager.get_renderer_routes()
    assert ring_targets(renderer) and renderer.bindings
    # a processor modulating its own controller from its own CV output: the same
    assert manager.add_binding("proc:4:env", ctl(world, 4, "mix")) is not None
    assert all(a["mode"] == 0 for a in renderer.areas.values())
    # the loop gone (a route changed): the edge comes at the next configuration
    graph.clear()
    manager.remove_bindings(ctl(world, 4, "mix"))
    assert renderer.areas[0]["mode"] == -1
    assert ("zynmod:order_out", "SYN-01:automation_in") in manager.get_renderer_routes()


def test_a_jalv_without_order_port_is_one_period_late(manager, renderer, world):
    z = ctl(world, 3, "gain")
    assert manager.add_binding("proc:1:sine", z) is not None
    [area] = renderer.areas.values()
    assert area["order_port"] is None and area["mode"] == 0
    assert manager.get_renderer_routes() == (("LFO-01:sine", "zynmod:cv_in_0"),)


def test_ring_edges_dont_refuse_cv_bindings(manager, renderer, world, graph):
    """A CV binding's loop check counts CV targets only: a ring target feeding a CV source loses
    its edge instead"""
    graph.update({"SYN-01": {"LFO-01"}})
    manager.add_binding("proc:1:sine", ctl(world, 2, "cutoff"))
    assert renderer.areas[0]["mode"] == 0


# ---------------------------------------------------------------------------
# Restarts and fallbacks
# ---------------------------------------------------------------------------

def test_a_restarted_jalv_gets_its_new_area(manager, renderer, world):
    z = ctl(world, 2, "cutoff")
    manager.add_binding("proc:1:sine", z, depth=0.5)
    engine = world.chain_manager.processors[2].engine
    engine.fd, engine.tpi_generation = 41, 2
    manager.poll_renderer(force=True)
    assert [a["fd"] for a in renderer.areas.values()] == [41]
    [cfg] = ring_targets(renderer).values()
    assert renderer.areas[cfg["area"]]["fd"] == 41 and len(renderer.bindings) == 1
    assert manager.renderer_owns(z)
    # without a ring now (restarted without it): not rendered, dormant
    engine.ready = False
    manager.poll_renderer(force=True)
    assert renderer.areas == {} and ring_targets(renderer) == {} and not manager.renderer_owns(z)
    assert len(manager.bindings) == 1


def test_without_a_ring_a_cv_source_is_not_offered(manager, renderer, world):
    from zyngui import zynthian_modulation_ui as mui
    engine = world.chain_manager.processors[2].engine
    engine.ready = False
    z = ctl(world, 2, "cutoff")
    assert "proc:1:sine" not in [e["id"] for e in mui.list_sources(manager, 1, target=z)]
    assert manager.add_binding("proc:1:sine", z) is None
    assert manager.last_refusal == "this controller can't take a CV source (its engine has no automation ring)"


def test_without_the_renderer_ring_bindings_are_dormant(manager, renderer, world):
    z = ctl(world, 2, "cutoff")
    manager.add_binding("proc:1:sine", z, depth=0.5)
    manager.stop_renderer()
    assert not manager.renderer_owns(z) and z.mod_renderer is None
    assert len(manager.bindings) == 1
    manager.tick()
    assert manager.targets == {}
    # and Python sources aren't refused while the CV source's binding sleeps: the CV source is away
    # from the lists, but its binding is stored
    assert manager.get_state()["bindings"] == [{"source": "proc:1:sine", "target": [2, "cutoff"], "depth": 0.5}]


# ---------------------------------------------------------------------------
# The pickers
# ---------------------------------------------------------------------------

def test_pickers_offer_cv_sources_for_ring_controllers(manager, renderer, world):
    from zyngui import zynthian_modulation_ui as mui
    lfo = lfo_source(manager).id
    z = ctl(world, 2, "cutoff")
    ids = [e["id"] for e in mui.list_sources(manager, 1, target=z)]
    assert "proc:1:sine" in ids and lfo in ids
    # "bind to..." from a CV source: the ring controllers of the jalvs too
    choices = mui.target_choices(list(world.chain_manager.processors.values()), manager, cv_source(manager))
    symbols = {p.id: [x.symbol for x in zs] for p, zs in choices}
    assert symbols[2] == ["cutoff", "res", "wave", "freq"] and symbols[3] == ["gain"]
    # a renderer-driven controller: no Python sources in its list
    manager.add_binding("proc:1:sine", z)
    ids = [e["id"] for e in mui.list_sources(manager, 1, target=z)]
    assert lfo not in ids and "proc:1:sine" in ids


def cv_source(manager):
    return manager.get_source("proc:1:sine")


def test_learn_takes_only_bindable_sources(manager, renderer, world):
    from zyngui import zynthian_modulation_ui as mui
    z = ctl(world, 2, "cutoff")
    manager.add_binding("proc:1:sine", z)
    lfo = lfo_source(manager).id
    tracker = types.SimpleNamespace(moving=lambda: {lfo, "proc:1:sine"})
    learn = mui.LearnModulation.__new__(mui.LearnModulation)
    learn.manager, learn.target, learn.tracker = manager, z, tracker
    assert learn._bindable({lfo, "proc:1:sine"}) == {"proc:1:sine"}

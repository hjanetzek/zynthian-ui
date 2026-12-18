"""The modulation manager with the native renderer (docs/zynmod.md, phase 1): LV2 CV outputs as
sources and CV inputs as targets (pseudo-controllers), offered only while the renderer runs; a CV =>
CV binding configured into the renderer (sources, targets, bindings, one commit), never computed by
the tick; the fast paths for base and depth; the monitor read back for the UI; the loop check;
storage; the fallback without libzynmod.

The renderer is a recording stand-in with zynmod.Renderer's interface (the real library: the native
tests in tests/native/zynmod)."""

import types

import pytest

from tests.unit.test_modulation import FakeEngine, World, mod


class FakeRenderer:
    """zynmod.Renderer's interface: slots, a commit counter, the fast paths, a monitor to fill"""

    def __init__(self, name="zynmod"):
        self.name = name
        self.alive = True
        self.sources, self.targets, self.bindings = {}, {}, {}
        self.commits = 0
        self.mon_sources, self.mon_targets = {}, {}
        self.calls = []

    def running(self):
        return self.alive

    def client_name(self):
        return self.name

    def stop(self):
        self.alive = False

    @staticmethod
    def _free(slots, limit):
        return next(i for i in range(limit) if i not in slots)

    def add_cv_source(self, rng):
        slot = self._free(self.sources, 32)
        self.sources[slot] = (rng.vmin, rng.vmax, rng.bipolar)
        return slot

    def set_source_range(self, slot, rng):
        self.sources[slot] = (rng.vmin, rng.vmax, rng.bipolar)

    def remove_source(self, slot):
        del self.sources[slot]
        for b in [b for b, cfg in self.bindings.items() if cfg["src"] == slot]:
            del self.bindings[b]

    def source_port(self, slot):
        return f"{self.name}:cv_in_{slot}"

    def add_cv_target(self, zmap, base):
        slot = self._free(self.targets, 32)
        self.targets[slot] = {"map": zmap.key(), "kind": zmap.kind, "base": base}
        return slot

    def set_target_map(self, slot, zmap):
        self.targets[slot]["map"] = zmap.key()

    def remove_target(self, slot):
        del self.targets[slot]
        for b in [b for b, cfg in self.bindings.items() if cfg["tgt"] == slot]:
            del self.bindings[b]

    def target_port(self, slot):
        return f"{self.name}:cv_out_{slot}"

    def add_binding(self, src, tgt, depth, curve="linear", mode="modulate", lo=0.0, hi=1.0, rank=0):
        slot = self._free(self.bindings, 256)
        self.bindings[slot] = dict(src=src, tgt=tgt, depth=depth, curve=curve, mode=mode, lo=lo, hi=hi, rank=rank)
        return slot

    def update_binding(self, slot, curve="linear", mode="modulate", lo=0.0, hi=1.0, rank=0):
        self.bindings[slot].update(curve=curve, mode=mode, lo=lo, hi=hi, rank=rank)
        self.calls.append(("update", slot))

    def remove_binding(self, slot):
        self.bindings.pop(slot, None)

    def commit(self, wait_ms=0):
        self.commits += 1
        return 0

    def gc(self):
        pass

    def set_base(self, tgt, value):
        self.targets[tgt]["base"] = value
        self.calls.append(("base", tgt, value))

    def set_depth(self, binding, depth):
        self.bindings[binding]["depth"] = depth
        self.calls.append(("depth", binding, depth))

    def monitor_sources(self, reset=True):
        return dict(self.mon_sources)

    def monitor_targets(self):
        return dict(self.mon_targets)

    def stats(self):
        return {"cycles": 0}


class CvEngine(FakeEngine):
    """A jalv-like engine with modulation ports (get_modulation_ports, docs/zynmod.md)"""

    def __init__(self, jackname, cv_in=(), cv_out=()):
        super().__init__()
        self.jackname = jackname
        self.cv_in, self.cv_out = list(cv_in), list(cv_out)

    def get_modulation_ports(self):
        def info(p, is_input):
            symbol, vmin, vmax = p
            return {"symbol": symbol, "name": symbol.title(), "is_input": is_input, "min": vmin, "max": vmax,
                    "default": None, "port": f"{self.jackname}:{symbol}"}
        return {"cv_in": [info(p, True) for p in self.cv_in], "cv_out": [info(p, False) for p in self.cv_out],
                "ctl_out": []}


@pytest.fixture
def world():
    w = World()
    # chain 1: an LFO plugin (CV outputs), a filter (a CV input), a synth with a normal controller
    for pid, engine, zctrls in (
            (1, CvEngine("LFO-01", cv_out=[("sine", -1.0, 1.0), ("env", 0.0, 10.0)]), {}),
            (2, CvEngine("VCF-01", cv_in=[("freq", -5.0, 5.0)]), {"cutoff": {"value_min": 0.0, "value_max": 1.0}}),
            (3, CvEngine("VCA-01", cv_in=[("gain", None, None)], cv_out=[("out_env", 0.0, 1.0)]), {})):
        w.add(pid, engine, **zctrls).engine = engine
    for proc in w.chain_manager.processors.values():
        # one controller page with the processor's controllers (target_choices)
        proc.get_ctrl_screens = lambda: {"main": None}
        proc.get_ctrl_screen = lambda title, proc=proc: list(proc.controllers_dict.values())
    return w


@pytest.fixture
def graph():
    return {}


@pytest.fixture
def manager(world, graph):
    m = mod().ModulationManager(world)
    m._start = lambda: None
    m.graph_fn = lambda: graph
    return m


@pytest.fixture
def renderer(manager):
    r = FakeRenderer()
    manager.set_renderer(r)
    return r


def cv(manager, pid, port):
    return manager.get_source(mod().PortSource.make_id(pid, port))


# ---------------------------------------------------------------------------
# Fallback: no renderer
# ---------------------------------------------------------------------------

def test_without_the_renderer_nothing_is_offered(world, manager):
    from zyngui import zynthian_modulation_ui as mui
    manager.refresh_port_sources()
    assert not any(s.native for s in manager.sources.values())
    proc = world.chain_manager.processors[2]
    assert manager.cv_targets_of(proc) == []
    assert [z.symbol for p, zs in mui.target_choices([proc], manager) for z in zs] == ["cutoff"]
    # a CV target named directly can't be bound, and says why
    z = manager.cv_target(2, "freq")
    assert z is not None and not z.supports_modulation()
    assert mui.unsupported_reason(z) == "A CV input needs the modulation renderer (zynmod)."
    manager.register_source(mod().PortSource("proc:1:sine", "cv", 1, "sine"))
    assert manager.add_binding("proc:1:sine", z) is None
    assert "renderer" in manager.last_refusal
    # the rest works as before
    lfo = manager.add_lfo()
    assert manager.add_binding(lfo, (2, "cutoff")) is not None
    assert [e["id"] for e in mui.list_sources(manager)] == [lfo]


def test_start_renderer_falls_back_without_the_library(manager, monkeypatch):
    """The tests' fake libzynmod.so answers version 0: not this wrapper's => no renderer"""
    from zynlibs.zynmod import zynmod
    monkeypatch.setattr(zynmod, "_lib", None)
    monkeypatch.setattr(zynmod, "_lib_error", None)
    monkeypatch.delenv("ZYNTHIAN_MODULATION_RENDERER", raising=False)
    assert manager.start_renderer() is False
    assert manager.renderer is None and not manager.renderer_running()


def test_switched_off_by_the_environment(manager, monkeypatch):
    monkeypatch.setenv("ZYNTHIAN_MODULATION_RENDERER", "0")
    assert manager.start_renderer() is False


# ---------------------------------------------------------------------------
# Offered with the renderer
# ---------------------------------------------------------------------------

def test_cv_outputs_become_sources(manager, renderer, world):
    s = cv(manager, 1, "sine")
    e = cv(manager, 1, "env")
    assert s.kind == "cv" and s.bipolar and s.range == (-1.0, 1.0) and s.owner is world.chain_manager.processors[1]
    assert not e.bipolar and e.range == (0.0, 10.0)
    assert cv(manager, 3, "out_env") is not None
    # unbound ones aren't stored
    assert manager.get_state()["sources"] == {}


def test_cv_inputs_become_targets(manager, renderer, world):
    proc = world.chain_manager.processors[2]
    [z] = manager.cv_targets_of(proc)
    assert z.symbol == "cv:freq" and z.is_cv_target and z.supports_modulation()
    assert (z.value_min, z.value_max, z.value) == (-5.0, 5.0, 0.0) and not z.is_integer
    assert manager._resolve(2, "cv:freq") is z
    # no TTL range: -1..1
    [g] = manager.cv_targets_of(world.chain_manager.processors[3])
    assert (g.value_min, g.value_max) == (-1.0, 1.0)


def test_pickers_pair_cv_with_cv_only(manager, renderer, world):
    from zyngui import zynthian_modulation_ui as mui
    lfo = manager.add_lfo()
    z = manager.cv_target(2, "freq")
    cutoff = world.chain_manager.processors[2].controllers_dict["cutoff"]
    ids = [e["id"] for e in mui.list_sources(manager, 1, target=z)]
    assert lfo not in ids and "proc:1:sine" in ids and "proc:1:env" in ids
    assert "proc:2:freq" not in ids
    assert [e["id"] for e in mui.list_sources(manager, 1, target=cutoff)] == [lfo]
    # all of them without a target (a source list), grouped by their chain
    entries = {e["id"]: e for e in mui.list_sources(manager, 1)}
    assert entries["proc:1:sine"]["group"] == "chain" and lfo in entries
    # "bind to..." from a CV source: the CV inputs only
    choices = mui.target_choices(list(world.chain_manager.processors.values()), manager, cv(manager, 1, "sine"))
    assert [(p.id, [z.symbol for z in zs]) for p, zs in choices] == [(2, ["cv:freq"]), (3, ["cv:gain"])]
    choices = mui.target_choices(list(world.chain_manager.processors.values()), manager, manager.get_source(lfo))
    assert [(p.id, [z.symbol for z in zs]) for p, zs in choices] == [(2, ["cutoff"])]


def test_incompatible_bindings_are_refused(manager, renderer, world):
    lfo = manager.add_lfo()
    assert manager.add_binding("proc:1:sine", (2, "cutoff")) is None
    assert manager.last_refusal == "this controller can't take a CV source (its engine has no automation ring)"
    assert manager.add_binding(lfo, (2, "cv:freq")) is None
    assert manager.last_refusal == "a CV input can be modulated by CV outputs only (for now)"
    assert manager.bindings == ()


# ---------------------------------------------------------------------------
# The renderer's configuration
# ---------------------------------------------------------------------------

def test_a_cv_binding_is_configured_into_the_renderer(manager, renderer, world):
    z = manager.cv_target(2, "freq")
    b = manager.add_binding("proc:1:sine", z, depth=0.25, curve="exp", lo=0.1, hi=0.9)
    assert b is not None
    assert renderer.sources == {0: (-1.0, 1.0, 1)}
    assert renderer.targets[0]["base"] == 0.0 and renderer.targets[0]["map"][:2] == (-5.0, 5.0)
    assert renderer.bindings == {0: dict(src=0, tgt=0, depth=0.25, curve="exp", mode="modulate", lo=0.1, hi=0.9,
                                         rank=0)}
    assert renderer.commits >= 1
    assert manager.get_renderer_routes() == (("LFO-01:sine", "zynmod:cv_in_0"), ("zynmod:cv_out_0", "VCF-01:freq"))


def test_the_tick_never_computes_renderer_bindings(manager, renderer, world):
    z = manager.cv_target(2, "freq")
    manager.add_binding("proc:1:sine", z, depth=0.5)
    cv(manager, 1, "sine")._value = 1.0      # (what the monitor would show)
    manager.tick()
    assert manager.targets == {} and z.mod_offset is None
    assert world.chain_manager.processors[2].engine.sent == []


def test_fast_paths_and_updates(manager, renderer, world):
    from zyngui import zynthian_modulation_ui as mui
    z = manager.cv_target(2, "freq")
    b = manager.add_binding("proc:1:sine", z, depth=0.25)
    commits = renderer.commits
    # depth (the detail view's fader): the renderer's atomic, no new table
    cm = mui.ControllerModulation(manager, z)
    assert cm.set_depth(0, -0.5) == -0.5
    assert renderer.bindings[0]["depth"] == -0.5 and renderer.commits == commits
    # base (the controller's value): the renderer's atomic
    z.set_value(2.5)
    assert renderer.targets[0]["base"] == 2.5 and manager.cv_bases == {(2, "freq"): 2.5}
    # mode / curve: the binding updated in place, a new table
    cm.toggle_mode(0)
    assert renderer.bindings[0]["mode"] == "set" and renderer.commits > commits
    # removed: the binding, its source and target slots go
    manager.remove_bindings(z)
    assert renderer.bindings == {} and renderer.sources == {} and renderer.targets == {}
    assert manager.get_renderer_routes() == ()
    assert b not in manager.bindings


def test_several_bindings_keep_the_managers_order(manager, renderer):
    z = manager.cv_target(2, "freq")
    manager.add_binding("proc:1:env", z, depth=0.1)
    manager.add_binding("proc:1:sine", z, depth=0.2)
    ranks = {cfg["src"]: cfg["rank"] for cfg in renderer.bindings.values()}
    assert sorted(ranks.values()) == [0, 1] and len(renderer.sources) == 2 and len(renderer.targets) == 1


def test_removing_a_processor_removes_its_cv_targets_and_sources(manager, renderer, world):
    z = manager.cv_target(2, "freq")
    manager.add_binding("proc:1:sine", z)
    manager.remove_processor(1)
    assert manager.bindings == () and cv(manager, 1, "sine") is None
    assert renderer.bindings == {} and renderer.sources == {}
    manager.add_binding("proc:3:out_env", z)
    manager.remove_processor(2)
    assert manager.bindings == () and (2, "freq") not in manager.cv_targets and renderer.targets == {}


def test_stopping_the_renderer(manager, renderer):
    z = manager.cv_target(2, "freq")
    manager.add_binding("proc:1:sine", z)
    manager.stop_renderer()
    assert not renderer.alive and manager.renderer is None and manager.get_renderer_routes() == ()
    # the binding stays (stored, dormant)
    assert len(manager.bindings) == 1


# ---------------------------------------------------------------------------
# Loops
# ---------------------------------------------------------------------------

def test_a_target_feeding_the_source_is_refused(manager, renderer, graph):
    # VCF-01's audio goes into LFO-01 (e.g. an earlier plugin in the chain is the target)
    graph["VCF-01"] = {"Mixer"}
    graph["Mixer"] = {"LFO-01"}
    z = manager.cv_target(2, "freq")
    assert manager.add_binding("proc:1:sine", z) is None
    assert manager.last_refusal.startswith("feedback loop: VCF-01 feeds LFO-01")
    assert renderer.bindings == {}


def test_a_processor_cant_be_source_and_target(manager, renderer):
    """The renderer is one JACK node: A => R => B and B => R => C make R => B => R a loop"""
    vca_in = manager.cv_target(3, "gain")
    vcf_in = manager.cv_target(2, "freq")
    assert manager.add_binding("proc:1:sine", vca_in) is not None
    assert manager.add_binding("proc:3:out_env", vcf_in) is None
    assert "VCA-01 would be a CV source and a CV target" in manager.last_refusal
    # its own output into its own input, too
    assert manager.add_binding("proc:3:out_env", vca_in) is None


def test_a_loop_closed_later_takes_the_binding_out_of_the_renderer(manager, renderer, graph):
    z = manager.cv_target(2, "freq")
    manager.add_binding("proc:1:sine", z)
    assert len(renderer.bindings) == 1
    graph["VCF-01"] = {"LFO-01"}       # the user routes the filter into the LFO plugin
    manager._set_bindings(manager.bindings)
    assert renderer.bindings == {} and len(manager.bindings) == 1
    graph.clear()
    manager._set_bindings(manager.bindings)
    assert len(renderer.bindings) == 1


def test_watched_sources_skip_those_a_target_feeds(manager, renderer, graph):
    """Learn: while a UI watches, every CV output gets a renderer input (its value for the list),
    but not one a target feeds (it would close a loop)"""
    graph["VCF-01"] = {"VCA-01"}
    manager.add_binding("proc:1:sine", manager.cv_target(2, "freq"))
    manager.watch_sources()
    manager.poll_renderer(force=True)
    ports = {s[0] for s in manager.get_renderer_routes()}
    assert ports == {"LFO-01:sine", "LFO-01:env", "zynmod:cv_out_0"}


# ---------------------------------------------------------------------------
# The monitor
# ---------------------------------------------------------------------------

def mon(**kw):
    return types.SimpleNamespace(active=1, **kw)


def test_the_monitor_feeds_the_ui(manager, renderer, world):
    from zyngui import zynthian_modulation_ui as mui
    z = manager.cv_target(2, "freq")
    manager.add_binding("proc:1:sine", z, depth=0.5)
    renderer.mon_sources = {0: mon(value=0.5, vmin=-1.0, vmax=1.0)}
    renderer.mon_targets = {0: mon(value=2.5, pos=0.75, base=0.0)}
    assert manager.poll_renderer(force=True)
    assert cv(manager, 1, "sine").get_value(0) == 0.5
    assert z.mod_offset == pytest.approx(0.25) and manager.get_effective_value(z) == pytest.approx(2.5)
    assert mui.indicator(manager, z) == (True, pytest.approx(0.75, abs=0.01))    # (the cell's MIDI scale)
    # the tracker sees the extremes between two reads: moving
    t = mui.SourceTracker(manager)
    t.sample(10.0)
    assert t.is_moving("proc:1:sine") and t.latest("proc:1:sine") == 0.5
    # rate limited (MONITOR_RATE)
    assert not manager.poll_renderer(10.005)


def test_set_mode_bases_are_mirrored(manager, renderer):
    z = manager.cv_target(2, "freq")
    manager.add_binding("proc:1:sine", z, depth=1.0, mode="set")
    renderer.mon_targets = {0: mon(value=-2.0, pos=0.3, base=-2.0)}
    calls = len(renderer.calls)
    manager.poll_renderer(force=True)
    assert z.value == -2.0 and manager.cv_bases[(2, "freq")] == -2.0 and z.mod_offset is None
    assert not [c for c in renderer.calls[calls:] if c[0] == "base"]     # not sent back


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

def test_state_round_trip(manager, renderer, world):
    z = manager.cv_target(2, "freq")
    manager.add_binding("proc:1:sine", z, depth=0.4, curve="log")
    z.set_value(1.5)
    state = manager.get_state()
    assert state == {
        "sources": {"proc:1:sine": {"type": "cv", "name": "Sine", "proc": 1, "port": "sine", "range": [-1.0, 1.0]}},
        "bindings": [{"source": "proc:1:sine", "target": [2, "cv:freq"], "depth": 0.4, "curve": "log"}],
        "cv_bases": {"2:freq": 1.5},
    }
    manager.reset()
    assert renderer.bindings == {} and manager.cv_bases == {}
    manager.set_state(state)
    assert manager.get_state() == state
    assert manager.cv_target(2, "freq").value == 1.5 and len(renderer.bindings) == 1
    assert renderer.targets[next(iter(renderer.targets))]["base"] == 1.5


def test_state_restores_cv_bindings_without_the_renderer(manager, world):
    state = {"sources": {"proc:1:sine": {"type": "cv", "proc": 1, "port": "sine", "range": [-1, 1]}},
             "bindings": [{"source": "proc:1:sine", "target": [2, "cv:freq"], "depth": 0.4}],
             "cv_bases": {"2:freq": -1.0}}
    manager.set_state(state)
    assert len(manager.bindings) == 1 and manager.cv_bases == {(2, "freq"): -1.0}
    assert manager.get_state()["bindings"] == state["bindings"]


def test_remap_state_moves_cv_bases():
    state = {"sources": {}, "bindings": [{"source": "proc:1:sine", "target": [2, "cv:freq"], "depth": 0.1}],
             "cv_bases": {"2:freq": 0.5, "9:gone": 1.0}}
    new = mod().ModulationManager.remap_state(state, {"1": 11, "2": 12})
    assert new["cv_bases"] == {"12:freq": 0.5}
    assert new["bindings"] == [{"source": "proc:11:sine", "target": [12, "cv:freq"], "depth": 0.1}]


def test_zs3_recall_of_other_processors_keeps_their_bases(manager, renderer):
    manager.cv_target(2, "freq").set_value(1.0)
    manager.set_state({"sources": {}, "bindings": [], "cv_bases": {"2:freq": 3.0}}, restored=lambda pid: pid != 2)
    assert manager.cv_target(2, "freq").value == 1.0

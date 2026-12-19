"""The binding model for views (docs/modulation.md "The binding model"): the manager's
binding_path() and change signal, the modulation graph (zyngui.zynthian_mod_graph: sources and
targets grouped by chain and processor, an edge per binding with path, latency and state), the
matrix's rows, the chain pane's entries and the page a modulator's entry opens.

The manager runs on test_modulation's World with chains around its processors; the renderer is the
ring tests' recording stand-in."""

import types

import pytest

from tests.unit.test_modulation import FakeEngine, World, mod, fixed_source
from tests.unit.test_modulation_renderer import CvEngine
from tests.unit.test_modulation_renderer_ring import RingEngine, RingRenderer, FLOAT
from tests.unit.zm_helpers import lfo_source

from zyngui import zynthian_mod_graph as mg


class Chain:
    def __init__(self, chain_id, title, procs, mm=None):
        self.chain_id = chain_id
        self.title = title
        self.procs = procs
        self.modulation_proc = mm
        for p in procs:
            p.chain = self
            p.chain_id = chain_id

    def get_title(self):
        return self.title

    def is_modulation(self):
        return self.modulation_proc is not None

    def get_processors(self):
        return list(self.procs)


def named(proc, name, eng_code="JV/x"):
    proc.name = name
    proc.get_name = lambda: name
    proc.eng_code = eng_code
    return proc


@pytest.fixture
def world():
    """Bass (1): a jalv with a ring (2: cutoff, res), one without an order port (3: gain), a
    Python engine (5: vol), a VCF with a CV input (6); FX (2): a jalv with a CV output and a ring
    (4: env; mix); Mods (7, a modulation chain): an LFO plugin (1: sine), a ZM LFO (10), the strip"""
    w = World()
    syn, old, fx = RingEngine("SYN-01"), RingEngine("OLD-01", order=False), RingEngine("FX-01", cv_out=[("env", 0.0, 1.0)])
    for pid, engine, zctrls in (
            (1, CvEngine("LFO-01", cv_out=[("sine", -1.0, 1.0)]), {}),
            (2, syn, {"cutoff": dict(FLOAT), "res": dict(FLOAT)}),
            (3, old, {"gain": dict(FLOAT)}),
            (4, fx, {"mix": dict(FLOAT)}),
            (5, FakeEngine(), {"vol": dict(FLOAT)}),
            (6, CvEngine("VCF-01", cv_in=[("freq", -5.0, 5.0)]), {}),
            (10, FakeEngine(), {"rate": dict(FLOAT)})):
        proc = w.add(pid, engine, **zctrls)
        proc.engine = engine
        for i, z in enumerate(proc.controllers_dict.values()):
            z.graph_path = i + 3
    p = w.chain_manager.processors
    for pid, name in ((1, "AMS LFO"), (2, "JC303"), (3, "Old"), (4, "Env FX"), (5, "Dexed"), (6, "VCF")):
        named(p[pid], name)
    named(p[10], "LFO 1", "ZM/LFO")
    mm = types.SimpleNamespace(id=100, strip_amount=1.0, strip_hold=False, get_name=lambda: "Modulation Strip")
    w.chains = {1: Chain(1, "Bass", [p[2], p[3], p[5], p[6]]), 2: Chain(2, "FX", [p[4]]),
                7: Chain(7, "Mods", [mm, p[1], p[10]], mm=mm)}
    w.chain_manager.chains = w.chains
    w.mm = mm
    return w


@pytest.fixture
def graph():
    return {}


@pytest.fixture
def manager(world, graph):
    m = mod().ModulationManager(world)
    m._start = lambda: None
    m.graph_fn = lambda: graph
    m._request_routes = lambda *a, **k: None
    yield m
    m.stop()


@pytest.fixture
def renderer(manager):
    r = RingRenderer()
    manager.set_renderer(r)
    return r


@pytest.fixture
def lfo(manager, world):
    return lfo_source(manager, "zm:10:out", owner=world.chain_manager.processors[10])


def edge(manager, world, b):
    return next(e for e in mg.build_mod_graph(manager, world.chain_manager).edges if e.binding is b)


# ---------------------------------------------------------------------------
# binding_path
# ---------------------------------------------------------------------------

def test_paths_and_latencies(manager, renderer, world, lfo):
    m = manager
    cv = m.add_binding("proc:1:sine", m.cv_target(6, "freq"))
    ring = m.add_binding("proc:1:sine", (2, "cutoff"))
    late = m.add_binding("proc:1:sine", (3, "gain"))
    tick = m.add_binding(lfo.id, (5, "vol"))
    assert None not in (cv, ring, late, tick)
    assert m.binding_path(cv) == (mod().PATH_CV, mod().LATENCY_EXACT, "")
    assert m.binding_path(ring) == (mod().PATH_RING, mod().LATENCY_EXACT, "")
    path, latency, reason = m.binding_path(late)
    assert (path, latency) == (mod().PATH_RING, mod().LATENCY_PERIOD) and "order port" in reason
    assert m.binding_path(tick) == (mod().PATH_TICK, mod().LATENCY_TICK, "")


def test_ring_without_edge_is_one_period_late_with_the_loop_as_reason(manager, renderer, world, graph):
    graph.update({"SYN-01": {"FX-01"}})
    b = manager.add_binding("proc:4:env", (2, "cutoff"))
    path, latency, reason = manager.binding_path(b)
    assert (path, latency) == (mod().PATH_RING, mod().LATENCY_PERIOD)
    assert "SYN-01 feeds FX-01" in reason and "one period later" in reason
    # the loop gone: exact again
    graph.clear()
    manager.poll_renderer(force=True, now=1e9)
    assert manager.binding_path(b)[1] == mod().LATENCY_EXACT


def test_a_cv_loop_closed_later_is_refused_with_its_reason(manager, renderer, world, graph):
    b = manager.add_binding("proc:1:sine", manager.cv_target(6, "freq"))
    graph.update({"VCF-01": {"LFO-01"}})
    manager.poll_renderer(force=True, now=1e9)      # the resync sees the loop
    path, latency, reason = manager.binding_path(b)
    assert (path, latency) == (mod().PATH_CV, "") and reason.startswith("feedback loop")
    assert edge(manager, world, b).state == mg.STATE_REFUSED


def test_without_the_renderer_cv_bindings_are_refused(manager, world, lfo):
    b = mod().ModulationBinding("proc:1:sine", 6, "cv:freq")
    manager._set_bindings((b,))
    assert manager.binding_path(b) == (mod().PATH_CV, "", "needs the modulation renderer (zynmod)")
    # a Python source on a CV input (a restored state): refused, it needs a CV output
    b2 = mod().ModulationBinding(lfo.id, 6, "cv:freq")
    assert manager.binding_path(b2)[1:] == ("", "a CV input can be modulated by CV outputs and ZM modulators only")


def test_a_python_source_on_a_controller_the_renderer_drives_is_refused(manager, renderer, world, lfo):
    manager.add_binding("proc:1:sine", (2, "cutoff"))
    # (add_binding refuses it; a restored state can hold it)
    b = mod().ModulationBinding(lfo.id, 2, "cutoff")
    manager._set_bindings(manager.bindings + (b,))
    path, latency, reason = manager.binding_path(b)
    assert (path, latency) == (mod().PATH_TICK, "") and "one writer" in reason


# ---------------------------------------------------------------------------
# The change signal
# ---------------------------------------------------------------------------

def test_the_change_signal(manager, renderer, world, graph, lfo):
    seen = []
    manager.add_listener(lambda m: seen.append(m.generation))
    g0 = manager.generation
    b = manager.add_binding(lfo.id, (5, "vol"))
    assert seen and manager.generation > g0
    # a depth is a value, not a change
    n = len(seen)
    manager.set_binding_depth(b, 0.2)
    assert len(seen) == n
    # a source registered, a hold, a removal: changes
    fixed_source(manager, "ext", 0.1)
    assert len(seen) > n
    n = len(seen)
    world.mm.strip_hold = True
    manager.strip_changed(world.mm)
    assert len(seen) > n
    n = len(seen)
    world.mm.strip_amount = 0.5             # (the amount: a value)
    world.mm.strip_hold = False
    manager.strip_changed(world.mm)
    assert len(seen) == n + 1               # (the hold released)
    n = len(seen)
    manager.strip_changed(world.mm)         # nothing changed
    assert len(seen) == n
    # the renderer's paths: a loop appearing on a resync
    rb = manager.add_binding("proc:4:env", (2, "cutoff"))
    n = len(seen)
    manager.poll_renderer(force=True, now=1e9)
    assert len(seen) == n                   # (nothing changed)
    graph.update({"SYN-01": {"FX-01"}})
    manager.poll_renderer(force=True, now=2e9)
    assert len(seen) == n + 1 and manager.binding_path(rb)[1] == mod().LATENCY_PERIOD
    manager.remove_binding(b)
    assert len(seen) == n + 2


def test_a_failing_listener_doesnt_stop_the_others(manager, lfo):
    seen = []

    def bad(m):
        raise RuntimeError("boom")
    manager.add_listener(bad)
    manager.add_listener(lambda m: seen.append(1))
    manager.add_binding(lfo.id, (5, "vol"))
    assert seen
    manager.remove_listener(bad)
    assert bad not in manager.listeners


# ---------------------------------------------------------------------------
# The graph
# ---------------------------------------------------------------------------

def test_sources_modulation_chains_first_then_instrument_then_external(manager, renderer, world, lfo):
    fixed_source(manager, "ext", 0.1)
    g = mg.build_mod_graph(manager, world.chain_manager)
    assert [(s.id, s.group, s.chain_id) for s in g.sources] == [
        ("proc:1:sine", mg.GROUP_MODULATION, 7), ("zm:10:out", mg.GROUP_MODULATION, 7),
        ("proc:4:env", mg.GROUP_INSTRUMENT, 2), ("ext", mg.GROUP_EXTERNAL, None)]
    sine = g.source("proc:1:sine")
    assert sine.proc_name == "AMS LFO" and sine.label == "AMS LFO: Sine" and sine.chain_name == "Mods"
    assert g.source("zm:10:out").label == lfo.name


def test_port_sources_only_while_the_renderer_runs(manager, world, lfo):
    manager.register_source(mod().PortSource("proc:1:sine", "cv", 1, "sine"))
    g = mg.build_mod_graph(manager, world.chain_manager)
    assert [s.id for s in g.sources] == ["zm:10:out"]


def test_targets_grouped_by_chain_then_processor_then_controller(manager, renderer, world, lfo):
    m = manager
    m.add_binding(lfo.id, (4, "mix"))
    m.add_binding(lfo.id, (5, "vol"))
    m.add_binding("proc:1:sine", m.cv_target(6, "freq"))
    m.add_binding("proc:1:sine", (2, "res"))
    m.add_binding("proc:1:sine", (2, "cutoff"))
    g = mg.build_mod_graph(m, world.chain_manager)
    assert [t.key for t in g.targets] == [(2, "cutoff"), (2, "res"), (5, "vol"), (6, "cv:freq"), (4, "mix")]
    assert [(t.chain_name, t.proc_name, t.name) for t in g.targets][:2] == [("Bass", "JC303", "cutoff"),
                                                                            ("Bass", "JC303", "res")]
    assert g.target((6, "cv:freq")).cv and g.target((6, "cv:freq")).name == "Freq"
    assert len(g.edges) == 5 and [len(g.edges_of_processor(p)) for p in (2, 5, 6, 4)] == [2, 1, 1, 1]
    assert {e.target.key for e in g.edges_of_chain(2)} == {(4, "mix")}
    assert len(g.edges_of_chain(7)) == 5         # (all from the modulation chain's sources)


def test_edge_fields_and_states(manager, renderer, world, lfo):
    m = manager
    b = m.add_binding(lfo.id, (5, "vol"), depth=-0.4, curve="exp", lo=0.1, hi=0.9)
    e = edge(m, world, b)
    assert (e.depth, e.effective, e.mode, e.curve, e.lo, e.hi) == (-0.4, -0.4, "modulate", "exp", 0.1, 0.9)
    assert (e.path, e.latency, e.state, e.reason) == (mg.PATH_TICK, mg.LATENCY_TICK, mg.STATE_ACTIVE, "")
    # the strip's amount scales the effective depth; hold: held, with the chain's name
    world.mm.strip_amount = 0.5
    assert edge(m, world, b).effective == pytest.approx(-0.2)
    world.mm.strip_hold = True
    m.strip_changed(world.mm)
    e = edge(m, world, b)
    assert e.state == mg.STATE_HELD and e.reason == "Mods holds" and e.effective is None
    world.mm.strip_hold = False
    m.strip_changed(world.mm)
    # the source away: dormant (its node kept, present False, still under its processor)
    m.unregister_source(lfo.id)
    e = edge(m, world, b)
    assert e.state == mg.STATE_DORMANT and e.reason == "its source is away"
    assert not e.source.present and e.source.proc_id == 10 and e.source.group == mg.GROUP_MODULATION
    assert e.source.label.endswith("(away)")


def test_a_held_ring_binding_keeps_its_predicted_path(manager, renderer, world):
    b = manager.add_binding("proc:1:sine", (2, "cutoff"))
    world.mm.strip_hold = True
    manager.strip_changed(world.mm)
    assert not manager._r_bindings      # out of the renderer's table
    e = edge(manager, world, b)
    assert (e.state, e.path, e.latency) == (mg.STATE_HELD, mg.PATH_RING, mg.LATENCY_EXACT)
    b3 = manager.add_binding("proc:1:sine", (3, "gain"))
    assert manager.binding_path(b3)[1] == mg.LATENCY_PERIOD


def test_a_dormant_source_without_processor_is_external(manager, world):
    b = mod().ModulationBinding("proc:99:x", 5, "vol")
    manager._set_bindings((b,))
    g = mg.build_mod_graph(manager, world.chain_manager)
    [s] = g.sources
    assert (s.group, s.present, s.label) == (mg.GROUP_EXTERNAL, False, "x (away)")


# ---------------------------------------------------------------------------
# The matrix's rows
# ---------------------------------------------------------------------------

def rows_of(rows):
    return [(r["kind"], r["title"], r["level"]) for r in rows]


@pytest.fixture
def bound(manager, renderer, world, lfo):
    m = manager
    fixed_source(m, "ext", 0.1)
    m.add_binding(lfo.id, (5, "vol"))
    m.add_binding("proc:1:sine", (2, "cutoff"))
    m.add_binding("proc:4:env", (2, "res"))
    m.add_binding(lfo.id, (4, "mix"))
    return mg.build_mod_graph(m, world.chain_manager)


def test_matrix_by_target(bound):
    rows = mg.matrix_rows(bound, mg.BY_TARGET)
    assert rows_of(rows) == [("chain", "Bass", 0), ("processor", "JC303", 1), ("binding", "cutoff", 2),
                             ("binding", "res", 2), ("processor", "Dexed", 1), ("binding", "vol", 2),
                             ("chain", "FX", 0), ("processor", "Env FX", 1), ("binding", "mix", 2)]
    e = bound.edges[rows[2]["edge"]]
    assert e.source.id == "proc:1:sine" and rows[2]["item"] == [2, "cutoff"]


def test_matrix_by_target_several_sources_on_one_controller(manager, renderer, world, lfo):
    manager.add_binding(lfo.id, (5, "vol"))
    manager.add_binding(fixed_source(manager, "ext", 0.1).id, (5, "vol"))
    rows = mg.matrix_rows(mg.build_mod_graph(manager, world.chain_manager))
    assert rows_of(rows)[2:] == [("binding", "vol", 2), ("binding", "", 2)]
    assert rows[2]["item"] == rows[3]["item"] == [5, "vol"]


def test_matrix_by_source(bound):
    rows = mg.matrix_rows(bound, mg.BY_SOURCE)
    assert rows_of(rows) == [("chain", "Mods", 0), ("processor", "AMS LFO", 1), ("binding", "AMS LFO: Sine", 2),
                             ("processor", "LFO 1", 1), ("binding", bound.source("zm:10:out").label, 2),
                             ("binding", "", 2),
                             ("chain", "FX", 0), ("processor", "Env FX", 1), ("binding", "Env FX: Env", 2),
                             ("chain", "Other", 0), ("item", "ext", 2)]
    assert rows[0]["modulation"] and rows[0]["chainId"] == 7


def test_matrix_chain_filter(bound):
    # "Modulated by" Bass: the edges into it; by source the sources of those
    by_t = mg.matrix_rows(bound, mg.BY_TARGET, chain_id=1)
    assert [r["title"] for r in by_t if r["kind"] == "binding"] == ["cutoff", "res", "vol"]
    by_s = mg.matrix_rows(bound, mg.BY_SOURCE, chain_id=1)
    assert [bound.edges[r["edge"]].target.key for r in by_s if r["kind"] == "binding"] == [
        (2, "cutoff"), (5, "vol"), (2, "res")]
    assert not any(r["kind"] == "item" for r in by_s)
    # a modulation chain: all its sources, also the unbound ones
    by_s = mg.matrix_rows(bound, mg.BY_SOURCE, chain_id=2)
    assert rows_of(by_s)[0] == ("chain", "Mods", 0) and ("chain", "FX", 0) in rows_of(by_s)


def test_latency_badge(bound):
    assert sorted({mg.latency_badge(e) for e in bound.edges}) == ["exact", "tick"]


# ---------------------------------------------------------------------------
# The chain pane
# ---------------------------------------------------------------------------

def test_pane_entries_one_per_binding(bound):
    entries = mg.pane_entries(bound, 2)
    assert [(e["title"], e["state"], e["sourceId"]) for e in entries] == [
        ("AMS LFO: Sine → cutoff", "active", "proc:1:sine"), ("Env FX: Env → res", "active", "proc:4:env")]
    assert mg.pane_entries(bound, 3) == []


def test_pane_entries_collapse_to_a_count(manager, renderer, world, lfo):
    for sid in ("a", "b", "c"):
        manager.add_binding(fixed_source(manager, sid, 0.1).id, (5, "vol"))
    manager.add_binding(lfo.id, (5, "vol"))
    world.mm.strip_hold = True
    manager.strip_changed(world.mm)
    g = mg.build_mod_graph(manager, world.chain_manager)
    [entry] = mg.pane_entries(g, 5)
    assert (entry["title"], entry["count"], entry["sourceId"], entry["state"], entry["reason"]) == (
        "4 modulations", 4, None, "active", "1 not active")
    assert len(mg.pane_entries(g, 5, limit=4)) == 4


def test_pane_entry_states(manager, renderer, world, lfo):
    manager.add_binding(lfo.id, (5, "vol"))
    world.mm.strip_hold = True
    manager.strip_changed(world.mm)
    [entry] = mg.pane_entries(mg.build_mod_graph(manager, world.chain_manager), 5)
    assert entry["state"] == "held" and entry["reason"] == "Mods holds"


def test_modulator_counts(bound):
    assert mg.modulator_counts(bound, 10) == 2 and mg.modulator_counts(bound, 1) == 1
    assert mg.modulator_counts(bound, 5) == 0


def test_the_page_a_modulator_entry_opens(manager, renderer, world, lfo):
    cm = world.chain_manager
    # a ZM modulator: its controller pages; a plugin's CV output: its processor's
    assert mg.modulator_page(manager, cm, lfo.id) == (7, cm.processors[10], mg.PAGE_CONTROLS)
    assert mg.modulator_page(manager, cm, "proc:1:sine") == (7, cm.processors[1], mg.PAGE_CONTROLS)
    # a Lua Source's lane: its Lanes page
    at = cm.processors[4]
    at.engine.provides_modulation_sources = True
    at.eng_code = "AT"
    manager.register_source(mod().ModulationSource("proc:4:1.1.out", "Lane", owner=at))
    assert mg.modulator_page(manager, cm, "proc:4:1.1.out") == (2, at, mg.PAGE_LANES)
    # a dormant one: the processor its id names; none without one
    assert mg.modulator_page(manager, cm, "zm:10:gone")[1] is cm.processors[10]
    assert mg.modulator_page(manager, cm, fixed_source(manager, "ext", 0.1).id) is None


# ---------------------------------------------------------------------------
# Names: processors of one name told apart (the sources' ids stay)
# ---------------------------------------------------------------------------

def second_ams_lfo(world, pid=11):
    engine = CvEngine("LFO-02", cv_out=[("sine", -1.0, 1.0)])
    p = world.add(pid, engine)
    p.engine = engine
    named(p, "AMS LFO")
    mods = world.chains[7]
    mods.procs.append(p)
    p.chain, p.chain_id = mods, 7
    return p


def test_two_plugin_modulators_of_one_name_are_told_apart(manager, renderer, world, lfo):
    from zyngui import zynthian_modulation_ui as mui
    second_ams_lfo(world)
    manager.refresh_port_sources()
    first, second = manager.get_source("proc:1:sine"), manager.get_source("proc:11:sine")
    # the ids stay (stored in snapshots and ZS3s): only the names have the processor's label
    assert (first.id, second.id) == ("proc:1:sine", "proc:11:sine")
    assert (first.name, second.name) == ("AMS LFO: Sine", "AMS LFO 2: Sine")
    assert (first.short_name, second.short_name) == ("Sine", "Sine")
    # the picker's flat list
    names = {e["id"]: e["name"] for e in mui.list_sources(manager, 1)}
    assert names["proc:1:sine"] == "AMS LFO: Sine" and names["proc:11:sine"] == "AMS LFO 2: Sine"
    # a ZM modulator's output keeps its name (numbered by its engine: "LFO 1")
    assert names[lfo.id] == lfo.name == "LFO 1"
    # the graph: nodes, the matrix's rows, the detail view's bindings
    z = world.chain_manager.processors[2].controllers_dict["cutoff"]
    manager.add_binding("proc:1:sine", z)
    manager.add_binding("proc:11:sine", z)
    g = mg.build_mod_graph(manager, world.chain_manager)
    assert g.source("proc:11:sine").proc_name == "AMS LFO 2" and g.source("proc:11:sine").label == "AMS LFO 2: Sine"
    assert g.source("proc:1:sine").label == "AMS LFO: Sine"
    rows = rows_of(mg.matrix_rows(g, mg.BY_SOURCE))
    assert ("processor", "AMS LFO", 1) in rows and ("processor", "AMS LFO 2", 1) in rows
    assert ("binding", "AMS LFO: Sine", 2) in rows and ("binding", "AMS LFO 2: Sine", 2) in rows
    assert [i["name"] for i in mui.ControllerModulation(manager, z).infos()] == ["AMS LFO: Sine", "AMS LFO 2: Sine"]
    assert {e.source.label for e in g.edges} == {"AMS LFO: Sine", "AMS LFO 2: Sine"}
    # stored by id
    assert {b["source"] for b in manager.get_state()["bindings"]} == {"proc:1:sine", "proc:11:sine"}


def test_a_dormant_port_source_is_named_with_its_processor(manager, renderer, world):
    from zyngui import zynthian_modulation_ui as mui
    second_ams_lfo(world)
    manager.refresh_port_sources()
    z = world.chain_manager.processors[2].controllers_dict["cutoff"]
    manager.add_binding("proc:11:sine", z)
    manager.unregister_source("proc:11:sine")
    assert mui.source_name(manager, "proc:11:sine") == "AMS LFO 2: sine (away)"
    assert mui.source_name(manager, "proc:99:sine") == "sine (away)"      # its processor gone too


def test_names_follow_the_processors(manager, renderer, world):
    second_ams_lfo(world)
    manager.refresh_port_sources()
    assert manager.get_source("proc:11:sine").name == "AMS LFO 2: Sine"
    # the first one goes: the second needs no number
    del world.chain_manager.processors[1]
    manager.unregister_source("proc:1:sine")
    assert manager.get_source("proc:11:sine").name == "AMS LFO: Sine"
